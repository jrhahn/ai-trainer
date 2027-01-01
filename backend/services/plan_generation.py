"""Generating the whole plan for an athlete (ai-trainer-ops#246).

The generation lived in ``routers/ai.py`` and raised ``HTTPException``. The
nightly rebuild in ``plan_maintenance`` imported it back from the router, the
only service in the backend that imported a router, and caught HTTP errors in a
scheduler job. Here it raises what went wrong in the domain's terms; the router
turns that into a status code, and the nightly run into a log line.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from services import (
    ai_service,
    freshness_allocation,
    heart_rate_caution,
    heart_rate_zones,
    plan_context,
    plan_inputs,
    plan_pipeline,
    race_rebuild,
    rest_days,
    summary_pipeline,
)
from services.dates import app_today, app_today_iso
from services.llm import resolve_user_provider
from services.prompts import ride_metrics_context_section
from services.token_accounting import track_llm_usage
from services.weather_service import training_weather_context_for_user

logger = logging.getLogger(__name__)


class RebuildLimitReached(Exception):
    """Today's full rebuilds are used up (ai-trainer-ops#175)."""


class PlanGenerationFailed(Exception):
    """The model's answer could not be used as a plan, or was empty (#113)."""


def rebuild_day(user: models.User, timezone_name: str | None) -> str:
    """The athlete's own day that rebuilds are counted on (ai-trainer-ops#175).

    The zone the app last reported for the athlete, so a request claiming
    another zone does not open a new day; the request's only when none is known.
    """
    return app_today_iso(timezone_name=user.timezone_name or timezone_name)


async def rebuilds_left(
    db: AsyncSession, user: models.User, timezone_name: str | None
) -> int:
    """How many full rebuilds the athlete has left on their own day."""
    return plan_inputs.rebuilds_left(
        await crud.get_training_plan(db, user.id), rebuild_day(user, timezone_name)
    )


# Said once in the chat for a plan rebuilt without a record: the athlete may have
# changed nothing that day, and the dashboard's notice goes after a few days.
REBUILT_UNRECORDED = {
    "German": (
        "Ich habe deinen Plan einmal neu aufgebaut, damit er alle deine "
        "Einstellungen, Ziele und Rennen berücksichtigt. Erledigte Einheiten und "
        "Tage, die du selbst festgelegt hast, bleiben, wie sie sind."
    ),
    "English": (
        "I've rebuilt your plan once, so that it takes in all your settings, goals "
        "and races. Done sessions and days you set yourself stay as they are."
    ),
}


async def mark_rebuilt(
    db: AsyncSession, user: models.User, reasons: list[str], at: str
) -> None:
    """Record that the plan was rebuilt for ``reasons`` (ai-trainer-ops#206)."""
    row = await crud.get_training_plan(db, user.id)
    if row is None:
        return
    plan_inputs.mark_rebuilt(row, reasons, at)
    if plan_inputs.UNRECORDED in reasons:
        language = (
            await summary_pipeline.athlete_language_of(db, user.id)
            or user.interface_language
        )
        await crud.create_chat_message(
            db,
            user.id,
            role="assistant",
            content=REBUILT_UNRECORDED.get(
                language or "English", REBUILT_UNRECORDED["English"]
            ),
            timestamp=at,
        )
    await db.flush()


# The athletes whose plan is being generated on their own request right now, in
# this process alone (docs/multi_replica.md). An import that ends meanwhile asks.
_generating: Counter[str] = Counter()


def is_generating(user_id: str) -> bool:
    return _generating[user_id] > 0


async def generate_plan_for_user(
    db: AsyncSession, user: models.User, timezone_name: str | None
) -> plan_pipeline.PlanCommitResult:
    """Generate and commit a whole new plan, and return it. When a race came, went
    or moved since the last one, the chat says so (``services.race_rebuild``).

    Raises :class:`RebuildLimitReached` before the model is called when today's
    rebuilds are used up, :class:`PlanGenerationFailed` when the model's answer
    is no plan, and lets ``AIRateLimitError`` through.
    """
    user_id = user.id
    _generating[user_id] += 1
    try:
        return await rebuild_plan(db, user, timezone_name, source="generate")
    finally:
        _generating[user_id] -= 1
        if not _generating[user_id]:
            del _generating[user_id]


# For this long after the coach's first message, a rebuild leaves the first session
# where the athlete has read it.
FIRST_SESSION_HOLDS_DAYS = 3


def keep_first_session(
    proposed: list[dict], standing: list[dict], today: str
) -> list[dict]:
    """``proposed`` with the standing plan's first session, when it would put the
    first one off.

    The plan is rebuilt minutes after sign-up, from the answers to the starting
    questions or the rides a connection brought in. The coach had just announced
    a first ride on Friday, the rebuild made Friday a rest day, and a motivated
    athlete read five empty days. A first session on that day or before it is the
    rebuild's to choose. What else holds, such as training days and constraints,
    is enforced on the result as on any plan.
    """

    def ahead(plan: list[dict]) -> list[str]:
        return sorted(
            str(day.get("date"))
            for day in plan
            if str(day.get("date") or "") >= today and not rest_days.is_rest(day)
        )

    announced = ahead(standing)
    if not announced or any(day <= announced[0] for day in ahead(proposed)):
        return proposed
    first = announced[0]
    return sorted(
        [day for day in proposed if str(day.get("date")) != first]
        + [day for day in standing if str(day.get("date")) == first],
        key=lambda day: (str(day.get("date")), day.get("slot") or 0),
    )


async def _holds_first_session(db: AsyncSession, user: models.User) -> bool:
    """In the first days, and unless the athlete changed what the plan is for:
    new training days or another sport move the first session rightly."""
    told = user.opening_message_at
    if told is None:
        return False
    if told.tzinfo is None:
        told = told.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - told > timedelta(days=FIRST_SESSION_HOLDS_DAYS):
        return False
    changed = await plan_inputs.changes_since_generation(db, user)
    return not plan_inputs.ATHLETE_REASONS.intersection(changed)


async def rebuild_plan(
    db: AsyncSession,
    user: models.User,
    timezone_name: str | None,
    *,
    source: str,
) -> plan_pipeline.PlanCommitResult:
    """:func:`generate_plan_for_user` under another trigger, with what it changed.

    A rebuild the athlete did not ask for is told in the chat, and the telling
    needs the commit's batch and changes (``coach_summary``; ai-trainer-ops#306).
    """
    # At most a handful of full rebuilds on the athlete's own day, refused here
    # before the model is called (ai-trainer-ops#175).
    day = rebuild_day(user, timezone_name)
    if plan_inputs.rebuilds_left(await crud.get_training_plan(db, user.id), day) <= 0:
        raise RebuildLimitReached()
    # The new plan is written to the zones the rides give now (ai-trainer-ops#449):
    # an import has just stored its rides.
    await heart_rate_zones.refresh(db, user, timezone_name=timezone_name)
    profile = schemas.UserProfileSchema.from_user(user).model_dump(by_alias=True)
    profile = heart_rate_caution.prompt_profile(profile, user.heart_rate_targets_off)
    rider_assessment = None
    if user.rider_assessment is not None:
        rider_assessment = schemas.RiderAssessmentSchema.model_validate(
            user.rider_assessment, from_attributes=True
        ).model_dump(by_alias=True)
    # Kept as they are read: rides an import stores while the model writes are not
    # in this plan, nor is a race added meanwhile. Recorded afterwards, that race
    # counted as known and never reached the plan (ai-trainer-ops#429).
    inputs_read = await plan_inputs.current_inputs(db, user)
    recent_metrics = await crud.get_ride_metrics_history(db, user.id, limit=30)
    metrics_section = ride_metrics_context_section(
        recent_metrics, timezone_name=timezone_name
    )
    weather_section = await training_weather_context_for_user(db, user.id)
    race_events = await plan_context.race_events_for_prompt(db, user.id)
    availability_constraints = await plan_context.active_availability_constraints(
        db, user.id, timezone_name
    )
    profile = plan_context.profile_with_availability_constraints(
        profile, availability_constraints
    )
    # Who this athlete is and what their freshness is for (#602) — the same block
    # the nightly regen builds, so the two triggers plan for the same person.
    athlete_model_section = await freshness_allocation.athlete_model_section_for_user(
        db, user, timezone_name=timezone_name
    )
    # A regeneration builds no writer context, so it reads the phase and the goals
    # itself; the nightly run then plans inside the same phase rather than undoing
    # this one (ai-trainer-ops#64, #65).
    today = app_today(timezone_name=timezone_name)
    phase_section = await plan_context.training_phase_section_for_user(
        db, user.id, today
    )
    # The weeks the new days must fit (ai-trainer-ops#98). No plan to depart from.
    season_section, week_labels = await plan_context.season_for_user(
        db, user.id, None, today
    )
    goal_section = await plan_context.goal_section_for_user(db, user.id, today)
    # No plan to depart from yet, so this is the athlete's stated state only (#18).
    state_section = await plan_context.priors_section_for_user(
        db, user.id, None, today, []
    )
    athlete_model_section = "\n".join(
        part
        for part in (
            athlete_model_section,
            phase_section,
            season_section,
            goal_section,
            state_section,
        )
        if part
    )
    async with track_llm_usage(db, user, source="api:generate-plan"):
        try:
            plan = await ai_service.generate_training_plan(
                profile,
                provider=resolve_user_provider(user),
                rider_assessment=rider_assessment,
                metrics_history_section=metrics_section,
                weather_context_section=weather_section,
                race_events=race_events,
                timezone_name=timezone_name,
                athlete_model_section=athlete_model_section,
                week_labels=week_labels,
                # A new plan is held to the hard priors on every day (ai-trainer-ops#87).
                prior_check=plan_pipeline.full_plan_prior_check(
                    await plan_context.prior_check_for_user(db, user.id, today)
                ),
            )
        except ai_service.AIResponseFormatError as exc:
            raise PlanGenerationFailed() from exc
    # Never commit an empty plan as the athlete's first one (ai-trainer-ops#113).
    # The generator no longer returns one; this is the second lock.
    if not plan:
        raise PlanGenerationFailed()
    existing_plan = await crud.get_training_plan(db, user.id)
    base_plan = existing_plan.plan if existing_plan is not None else []
    if base_plan and await _holds_first_session(db, user):
        plan = keep_first_session(
            plan, base_plan, app_today_iso(timezone_name=timezone_name)
        )
    commit = await plan_pipeline.commit_plan(
        db,
        user,
        plan,
        base_plan=base_plan,
        source=source,
        timezone_name=timezone_name,
    )
    # Read under the lock the commit took: a rebuild that landed while this one
    # was generated has told its races, and they are not told twice.
    row = await crud.get_training_plan(db, user.id)
    read_before = row.generated_inputs if row is not None else None
    # What this plan was built from, so the dashboard can tell when the coach
    # has learned enough to offer a rebuild (ai-trainer-ops#158).
    await plan_inputs.record(db, user, inputs=inputs_read)
    # In the transaction that stores the plan and the record: a request that ends
    # early leaves both or neither, and a retry finds nothing to tell. A rebuild
    # under another trigger is told by who asked for it.
    if source == "generate":
        try:
            async with db.begin_nested():
                commit.told = await race_rebuild.tell(
                    db,
                    user,
                    commit,
                    before=read_before,
                    now=inputs_read,
                    today=date.fromisoformat(day),
                )
        except Exception:  # noqa: BLE001 - the plan stands without the message
            logger.warning("Race message failed user_id=%s", user.id, exc_info=True)
    if row is not None:
        plan_inputs.count_rebuild(row, day)
        await db.flush()
    return commit
