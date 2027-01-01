"""Backend-owned daily maintenance for stale training plans."""

from __future__ import annotations

import logging
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from services import ai_service
from services.ai_service import AIRateLimitError
from services import coach_summary
from services import freshness_allocation
from services import heart_rate_zones
from services import logged_sessions
from services.dates import app_today_iso
from services.llm import resolve_user_provider
from services import plan_context
from services import phase_announcement
from services import plan_generation
from services import plan_inputs
from services import plan_pipeline
from services.plan_constraints import (
    blocked_dates,
    ride_blocked_dates,
    sanitize_plan_for_constraints,
)
from services import plan_translations
from services import rest_days
from services import ride_matching
from services import season_plan
from services import week_goals
from services.prompts import PLAN_HORIZON_DAYS, ride_metrics_context_section
from services.weather_service import training_weather_context_for_user
from services.token_accounting import track_llm_usage
from services.per_user_jobs import PerUserJob

logger = logging.getLogger(__name__)

DAILY_PLAN_MAINTENANCE_HOUR = 2


def has_stale_incomplete_days(plan: list[dict], today: str) -> bool:
    return any(day.get("date", "") < today and not day.get("completed") for day in plan)


# A session missed last week has already been dealt with, or has not and will
# not be. Re-triggering a full plan review over it every night for the rest of
# the plan's life is what turned this job into 30 batches in 30 days.
MISSED_SESSION_LOOKBACK_DAYS = 3


def recently_missed_sessions(
    plan: list[dict],
    today: str,
    *,
    lookback_days: int = MISSED_SESSION_LOOKBACK_DAYS,
    trained_dates: Collection[str] = (),
) -> list[dict]:
    """Sessions in the last ``lookback_days`` that were scheduled and not done.

    Activity import marks a day completed when a matching ride lands (#473), so
    an uncompleted past day means the athlete did not train — something a coach
    would react to. Bounded, because :func:`has_stale_incomplete_days` was true
    for the entire remaining life of the plan once any single day was missed.

    ``trained_dates`` are dates with a recorded activity. A session on such a
    date is not called missed even when no flag says it was done: a ride that
    matched nothing, or a day whose flag a plan save cleared before
    ai-trainer-ops#111, was still a day the athlete trained. Copying its
    session forward is the worse mistake.
    """
    try:
        cutoff = (date.fromisoformat(today) - timedelta(days=lookback_days)).isoformat()
    except (TypeError, ValueError):
        return []
    trained = set(trained_dates)
    return [
        day
        for day in plan
        if isinstance(day, dict)
        and cutoff <= str(day.get("date") or "") < today
        and not day.get("completed")
        and str(day.get("date") or "") not in trained
        and str(day.get("workoutType") or "").strip().lower() not in ("rest", "off", "")
    ]


def missing_window_dates(
    plan: list[dict], today: str, *, horizon_days: int = PLAN_HORIZON_DAYS
) -> list[str]:
    """The dates of the coming ``horizon_days``, today first, the plan holds no
    entry for (ai-trainer-ops#391 C4).

    The plan is promised to cover the next fortnight. The nightly run used to
    count the plan's rows from today on and refill below ten: a calendar day is
    what the athlete sees, and a plan a few rows short ran the whole adaptation
    every night without growing. Coverage is the dates, the athlete's own today
    first.
    """
    try:
        start = date.fromisoformat(today)
    except (TypeError, ValueError):
        return []
    planned = {
        str(day.get("date"))
        for day in plan
        if isinstance(day, dict) and day.get("date")
    }
    window = (
        (start + timedelta(days=offset)).isoformat() for offset in range(horizon_days)
    )
    return [iso for iso in window if iso not in planned]


def maintenance_reasons(
    plan: list[dict],
    today: str,
    *,
    lookback_days: int = MISSED_SESSION_LOOKBACK_DAYS,
    trained_dates: Collection[str] = (),
) -> list[str]:
    """Why tonight's run is worth making. Empty means: leave the plan alone.

    Decidable from the plan itself. Days the plan does not cover yet are no
    reason to adapt: :func:`fill_plan_window` writes them, a step of its own
    (ai-trainer-ops#391 C4). A new
    availability constraint is *not* one: constraints are enforced at the
    pipeline gate on every write (``sanitize_plan_for_constraints``), so they
    take effect without an LLM run. Weather is not one either — recognising a
    *relevant* change needs a stored forecast baseline that does not exist yet;
    until it does, claiming to react to weather nightly would just be the old
    unconditional rewrite wearing a reason.
    """
    reasons: list[str] = []
    if recently_missed_sessions(
        plan, today, lookback_days=lookback_days, trained_dates=trained_dates
    ):
        reasons.append("missed_session")
    return reasons


async def _week_targets_moved(
    db: AsyncSession, user: models.User, plan: list[dict], today: date
) -> bool:
    """Whether a week the plan covers changed under its days (ai-trainer-ops#98).

    A new race, say, turns next week into a taper. The goals of the weeks
    ahead are written here too, for an athlete who has not opened the
    dashboard since. A week that moved counts once: the run it starts may keep
    the days as they are, and asking again every night is the churn of #666.
    """
    weeks = await plan_context.season_weeks_for_user(db, user.id, today)
    try:
        await week_goals.ensure_week_goals(
            db, user, weeks, today, source="step:week-goals"
        )
    except Exception:
        # The goal is a sentence on the dashboard; the plan does not wait for it.
        logger.warning("Week goals failed user_id=%s", user.id, exc_info=True)
    last_planned = today + timedelta(days=PLAN_HORIZON_DAYS - 1)
    covered = [week for week in weeks if week.start <= last_planned]
    # A week with no goal row yet has no fitted mark to move from. Its days were
    # written against it as it is, and it is picked up once a goal is written.
    moved = await week_goals.moved_weeks(db, user.id, covered)
    if not moved:
        return False
    week_goals.mark_fitted(moved)
    departing = {
        d.week.isoformat()
        for d in season_plan.find_week_departures(plan, covered, today)
    }
    return any(row.week_start in departing for row, _ in moved)


def apply_maintenance_updates(
    plan: list[dict],
    plan_updates: list[dict] | None,
    today: str,
    *,
    horizon_days: int = PLAN_HORIZON_DAYS,
) -> list[dict] | None:
    """Fold this run's updates into the stored plan. ``None`` when it changed nothing.

    Two kinds of update, and the distinction matters. A day already in the plan
    is *patched* through the canonical merge, so a day the run did not name comes
    out byte-identical — that is the whole point of #666, and the reason the
    nightly job stopped handing back eleven freshly-worded days every night.

    A date not yet in the plan is an *addition*, which extends the rolling window.
    ``apply_plan_updates`` cannot do that (it iterates the existing plan), and
    until now only the sync-driven full regeneration lengthened the plan at all —
    the trigger removed in #664. Additions are accepted only inside
    ``[today, today + horizon_days]``: a run that wants to append last Tuesday, or
    a day three months out, has lost track of the calendar and is not extending
    anything.
    """
    if not plan_updates:
        return None
    try:
        today_date = date.fromisoformat(today)
    except (TypeError, ValueError):
        return None
    horizon = (today_date + timedelta(days=horizon_days)).isoformat()

    existing_dates = {
        str(day.get("date"))
        for day in plan
        if isinstance(day, dict) and day.get("date")
    }
    patches = [u for u in plan_updates if str(u.get("date")) in existing_dates]
    additions = plan_pipeline.valid_additions(
        [
            u
            for u in plan_updates
            if str(u.get("date")) not in existing_dates
            and today <= str(u.get("date") or "") <= horizon
        ]
    )
    if not patches and not additions:
        return None

    patched = plan_pipeline.apply_plan_updates(plan, patches)
    proposed = list(patched if patched is not None else plan)
    proposed.extend(additions)
    return proposed


async def _mark_done_sessions(
    db: AsyncSession, user: models.User, plan: list[dict]
) -> list[dict]:
    """``plan`` with every session a log or a matched ride shows was done marked so.

    Both writers already do this when the log or the ride arrives. Running them
    here heals the plans written before ai-trainer-ops#111: a plan save used to
    clear ``completed`` on every day, and a hand-logged session was never marked
    at all. Idempotent, and a no-op on the common night.
    """

    async def reread() -> list[dict]:
        row = await crud.get_training_plan(db, user.id)
        return row.plan if row is not None else plan

    if await logged_sessions.complete_logged_sessions(db, user, plan=plan):
        plan = await reread()
    rides = await crud.get_ride_metrics_history(db, user.id, limit=30)
    if await ride_matching.mark_matched_days_completed(db, user, plan, rides):
        plan = await reread()
    return plan


async def _gate_blocked_days(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    today: str,
    *,
    now: datetime | None,
    timezone_name: str | None,
) -> list[dict] | None:
    """``plan`` with every coming day the athlete blocked written as blocked, or
    ``None`` when each one already is.

    The constraints are applied on every write, so a day stays as the last write
    left it until something writes again. An athlete away for weeks rides
    nothing and the model has nothing to change, so a blocked day an older gate
    wrote wrongly (a 180-minute rest, #1302) stayed so until it had passed. This
    write needs no model call and says nothing in the chat: the athlete already
    said the day is free.
    """
    constraints = await plan_pipeline.load_active_constraints(db, user.id, today=today)
    # A day the bike is not along too: a ride written there before the trip
    # was said stays a ride until a write comes (ai-trainer-ops#136).
    blocked = blocked_dates(constraints) | ride_blocked_dates(constraints)
    if not blocked:
        return None
    gated = sanitize_plan_for_constraints(plan, constraints)
    stale = [
        str(day.get("date") or "") >= today
        and str(day.get("date")) in blocked
        and not day.get("completed")
        and fixed != schemas.canonical_plan_day(day)
        for day, fixed in zip(plan, gated)
    ]
    if not any(stale):
        return None
    commit = await plan_pipeline.commit_plan(
        db,
        user,
        [fixed if wrong else day for day, fixed, wrong in zip(plan, gated, stale)],
        base_plan=plan,
        source="nightly_maintenance",
        now=now,
        timezone_name=timezone_name,
    )
    return commit.plan if commit.plan != plan else None


async def _trained_dates(
    db: AsyncSession, user_id: str, plan: list[dict], today: str
) -> set[str]:
    """The plan's recent past dates on which the athlete has a recorded activity."""
    cutoff = (
        date.fromisoformat(today) - timedelta(days=MISSED_SESSION_LOOKBACK_DAYS)
    ).isoformat()
    recent = sorted(
        {
            str(day.get("date"))
            for day in plan
            if isinstance(day, dict) and cutoff <= str(day.get("date") or "") < today
        }
    )
    if not recent:
        return set()
    return await crud.get_recorded_activity_dates(db, user_id, recent)


async def rebuild_if_inputs_changed(
    db: AsyncSession,
    user: models.User,
    *,
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> bool:
    """Rebuild the whole plan once when what it was built from moved
    (ai-trainer-ops#206).

    The nightly half of the automatic rebuild: new rides and answered questions
    nobody made by hand are batched here into one rebuild a night, not one per
    ride. A change the athlete made and that has not been rebuilt yet (today's
    rebuilds were used up) goes along. Within the same daily cap as every
    rebuild. False when nothing moved, the cap is reached or generation failed.
    """
    reasons = await plan_inputs.changes_since_generation(db, user)
    if not reasons:
        return False
    # Counted on the same day as every rebuild, the athlete's own.
    if await plan_generation.rebuilds_left(db, user, timezone_name) <= 0:
        return False

    try:
        await plan_generation.generate_plan_for_user(db, user, timezone_name)
    except (
        plan_generation.RebuildLimitReached,
        plan_generation.PlanGenerationFailed,
        AIRateLimitError,
    ) as exc:
        logger.warning(
            "Nightly rebuild skipped user_id=%s reason=%s", user.id, type(exc).__name__
        )
        return False
    except Exception:  # noqa: BLE001 - a provider error must not cost the night's adaptation
        logger.warning("Nightly rebuild failed user_id=%s", user.id, exc_info=True)
        return False
    await plan_generation.mark_rebuilt(
        db, user, reasons, (now or datetime.now(timezone.utc)).isoformat()
    )
    logger.info("Nightly rebuild user_id=%s reasons=%s", user.id, ",".join(reasons))
    return True


@dataclass(frozen=True)
class _WriterInputs:
    """What a plan run reads, and the narration after it."""

    profile: dict
    rider_assessment: dict | None
    metrics_section: str
    weather_section: str
    # The rest of :func:`ai_service.adapt_training_plan`'s keywords.
    call: dict


async def _writer_inputs(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    *,
    now: datetime | None,
    timezone_name: str | None,
) -> _WriterInputs:
    """The context every plan run gets (ai-trainer-ops#246): the rides' load,
    the weather, the races, the availability constraints, who the athlete is
    and what their freshness is for (#602), the plan's recent changes and
    collisions (#666), what the athlete and the coach agreed in the chat, and
    the athlete's own words (#152)."""
    rider_assessment = None
    if user.rider_assessment is not None:
        rider_assessment = schemas.RiderAssessmentSchema.model_validate(
            user.rider_assessment, from_attributes=True
        ).model_dump(by_alias=True)

    recent_metrics = await crud.get_ride_metrics_history(db, user.id, limit=30)
    metrics_section = ride_metrics_context_section(recent_metrics, timezone_name)
    weather_section = await training_weather_context_for_user(db, user.id)
    constraints = await plan_context.active_availability_constraints(
        db, user.id, timezone_name, now=now
    )
    profile = plan_context.profile_with_availability_constraints(
        schemas.UserProfileSchema.from_user(user).model_dump(by_alias=True),
        constraints,
    )
    # Who this athlete is and what their freshness is for (#602).
    athlete_model_section = await freshness_allocation.athlete_model_section_for_user(
        db, user, timezone_name=timezone_name
    )
    # The blocks the chat coach has had since #652/#659: without them a writer
    # plans the week knowing nothing of what the athlete and the coach agreed,
    # and cannot see a collision it is about to inherit or create (#666).
    writer_context = await plan_context.plan_writer_context(
        db, user.id, plan, now=now, timezone_name=timezone_name
    )
    call = dict(
        provider=resolve_user_provider(user),
        rider_assessment=rider_assessment,
        metrics_history_section=metrics_section,
        weather_context_section=weather_section,
        race_events=await plan_context.race_events_for_prompt(db, user.id),
        timezone_name=timezone_name,
        athlete_model_section=athlete_model_section,
        plan_change_history=writer_context.change_history,
        plan_coherence_warnings=writer_context.coherence,
        plan_commitments=writer_context.commitments,
        week_labels=writer_context.week_labels,
        # Held to the hard priors once (ai-trainer-ops#87).
        # The plan the commit would store, the athlete's limits applied: a
        # week over the stated hours before a per-session limit shortens it is
        # no departure (ai-trainer-ops#336, review of 2026-11-01 C5).
        prior_check=plan_pipeline.update_prior_check(
            writer_context.prior_check, plan, constraints=constraints
        ),
        # What the athlete said in the chat, not only what was extracted from
        # it (ai-trainer-ops#152).
        athlete_words=await plan_context.athlete_words_for_user(
            db, user.id, now=now, timezone_name=timezone_name
        ),
    )
    return _WriterInputs(
        profile, rider_assessment, metrics_section, weather_section, call
    )


async def fill_plan_window(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    *,
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> list[dict] | None:
    """``plan`` covering every day of the coming fortnight, or ``None`` when it
    already did (ai-trainer-ops#391 C4).

    Its own step, apart from adapting: the adaptation returns only what it
    changes, and asking the same run to append days as well left the plan ending
    after a week. Which days are missing is decided here, on the calendar:

    - A missing day before the plan's last one is a rest day a writer left out.
      It becomes a rest row, without asking the model. Not today: the athlete
      is already in it, and an automated write leaves it as they read it (#651);
      a missed session may still be moved onto it.
    - The days after the plan's last one are the model's to plan. A day it
      leaves out is a rest row too; when the call fails they stay missing and
      the next night asks again.

    Says nothing in the chat: no session the athlete had was changed.
    """
    today = app_today_iso(now, timezone_name)
    missing = missing_window_dates(plan, today)
    if not missing:
        return None
    last = max(
        (
            str(day.get("date"))
            for day in plan
            if isinstance(day, dict) and day.get("date")
        ),
        default="",
    )
    interior = [iso for iso in missing if today < iso < last]
    trailing = [iso for iso in missing if iso > last]
    written: list[dict] = []
    if trailing:
        inputs = await _writer_inputs(
            db, user, plan, now=now, timezone_name=timezone_name
        )
        try:
            async with track_llm_usage(db, user, source="step:plan-fill"):
                proposed = await ai_service.fill_training_plan(
                    plan, inputs.profile, trailing, **inputs.call
                )
        except Exception:  # noqa: BLE001 - the missing days wait for the next night
            logger.warning("Plan fill failed user_id=%s", user.id, exc_info=True)
            trailing = []
        else:
            written = plan_pipeline.valid_additions(
                [day for day in proposed if str(day.get("date")) in trailing]
            )
    covered = {str(day.get("date")) for day in written}
    days = [
        *written,
        *(
            rest_days.free_day(iso)
            for iso in [*interior, *trailing]
            if iso not in covered
        ),
    ]
    if not days:
        return None
    # In a savepoint of its own (#281): a failed fill leaves the night's
    # adaptation to run on the plan as it was.
    try:
        async with db.begin_nested():
            commit = await plan_pipeline.commit_plan(
                db,
                user,
                [*plan, *days],
                base_plan=plan,
                source="nightly_maintenance",
                now=now,
                timezone_name=timezone_name,
            )
    except Exception:
        logger.warning("Plan fill write failed user_id=%s", user.id, exc_info=True)
        return None
    # The adaptation asks the model next: not with the plan row locked (C2,
    # ai-trainer-ops#338).
    await plan_pipeline.release_plan_lock(db)
    logger.info(
        "Plan fill user_id=%s planned=%d rest=%d",
        user.id,
        len(written),
        len(days) - len(written),
    )
    return commit.plan if commit.plan != plan else None


async def adapt_plan(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    *,
    feedback: list[dict],
    source: str,
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> plan_pipeline.PlanCommitResult | None:
    """Have the model adapt the coming days, commit what it proposes and say so
    in the chat: the one adapt path (ai-trainer-ops#246).

    The nightly run and the adaptation after a session that signals fatigue,
    illness or pain both take it, with the same context (:func:`_writer_inputs`).
    Returns the commit, or ``None`` when the model changed nothing.
    """
    today = app_today_iso(now, timezone_name)
    inputs = await _writer_inputs(db, user, plan, now=now, timezone_name=timezone_name)
    profile = inputs.profile
    rider_assessment = inputs.rider_assessment
    metrics_section = inputs.metrics_section
    weather_section = inputs.weather_section
    plan_updates = await ai_service.adapt_training_plan(
        plan, feedback, profile, **inputs.call
    )
    # A day sent back reworded, the session as it was, is no change: no history
    # row, no chat message naming it (ai-trainer-ops#391 C5). When nothing real
    # is left the run wrote nothing and says nothing.
    plan_updates, unchanged = plan_pipeline.material_updates(plan, plan_updates)
    if unchanged:
        logger.info(
            "Plan adaptation dropped %d update(s) that changed no session "
            "user_id=%s source=%s",
            len(unchanged),
            user.id,
            source,
        )
    proposed_plan = apply_maintenance_updates(plan, plan_updates, today)
    if proposed_plan is None:
        return None

    # Hard-constraint enforcement, concurrent-edit protection and persistence
    # are owned by the shared plan pipeline so every trigger behaves identically.
    commit = await plan_pipeline.commit_plan(
        db,
        user,
        proposed_plan,
        base_plan=plan,
        source=source,
        now=now,
        timezone_name=timezone_name,
    )
    # The narration asks the model: not with the plan row still locked (C2,
    # ai-trainer-ops#338). Inside the savepoint of an adaptation after
    # feedback this does nothing.
    await plan_pipeline.release_plan_lock(db)
    # Explain the change to the athlete in one chat message. In a savepoint of
    # its own (#281): a failed narration never undoes the plan it explains.
    try:
        async with db.begin_nested():
            await coach_summary.narrate_plan_changes(
                db,
                user,
                batch_id=commit.batch_id,
                source=source,
                applied_changes=commit.applied_changes,
                plan=commit.plan,
                profile=profile,
                rider_assessment=rider_assessment,
                training_load_section=metrics_section,
                # The same forecast the adaptation acted on, so a session moved
                # off a 38 C day is explained as exactly that.
                weather_context_section=weather_section,
            )
    except Exception:
        logger.warning(
            "Plan-change narration failed user_id=%s source=%s",
            user.id,
            source,
            exc_info=True,
        )
    return commit


async def adapt_after_feedback(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    feedback_entry: dict,
    *,
    timezone_name: str | None = None,
) -> None:
    """Adapt the plan after a session whose feedback signals fatigue, illness or
    pain, by the one adapt path (ai-trainer-ops#246). Best-effort: the rating
    that triggered it stands if this fails."""
    try:
        async with db.begin_nested():
            await adapt_plan(
                db,
                user,
                plan,
                feedback=[feedback_entry],
                source="auto_adapt",
                timezone_name=timezone_name,
            )
    except Exception:
        logger.warning("Auto-adaptation after flagged workout failed", exc_info=True)


async def maintain_user_training_plan(
    db: AsyncSession,
    user: models.User,
    *,
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> bool:
    plan_row = await crud.get_training_plan(db, user.id)
    plan = plan_row.plan if plan_row is not None else []
    if not plan or not user.is_onboarded:
        return False

    today = app_today_iso(now, timezone_name)
    # "Done" has to be true in the plan before anything reads it: the reasons
    # below, the adapt prompt, which asks the model to reschedule every past
    # session not marked completed (ai-trainer-ops#111), and the rebuild, which
    # keeps done days as they are.
    plan = await _mark_done_sessions(db, user, plan)
    gated = await _gate_blocked_days(
        db, user, plan, today, now=now, timezone_name=timezone_name
    )
    if gated is not None:
        plan = gated
    # Marking and gating locked the plan row, and every step below asks the
    # model first.
    await plan_pipeline.release_plan_lock(db)
    # The zones the night's rides give, and the coming sessions at them, before
    # anything is written to them (ai-trainer-ops#449).
    zoned = await heart_rate_zones.refresh(
        db, user, now=now, timezone_name=timezone_name
    )
    if zoned is not None:
        plan = zoned
    # A plan built from outdated inputs is rebuilt whole, once, instead of
    # adapted (ai-trainer-ops#206): the rebuild already plans the coming days.
    if await rebuild_if_inputs_changed(db, user, now=now, timezone_name=timezone_name):
        rebuilt = await crud.get_training_plan(db, user.id)
        if rebuilt is not None:
            await fill_plan_window(
                db, user, rebuilt.plan, now=now, timezone_name=timezone_name
            )
        await _translate_for_the_reader(db, user, today)
        return True
    # Every day of the coming fortnight is in the plan before anything adapts
    # it: a step of its own, so the adaptation returns only what it changes
    # (ai-trainer-ops#391 C4).
    filled = await fill_plan_window(
        db, user, plan, now=now, timezone_name=timezone_name
    )
    if filled is not None:
        plan = filled
    written = gated is not None or filled is not None or zoned is not None
    trained = await _trained_dates(db, user.id, plan, today)
    # No reason, no run — and therefore no message. The old condition was true
    # for the rest of the plan's life once any single day had been missed, which
    # is why this fired on 30 nights out of 30 (#666).
    reasons = maintenance_reasons(plan, today, trained_dates=trained)
    if await _week_targets_moved(db, user, plan, date.fromisoformat(today)):
        reasons.append("week_targets_moved")
    if not reasons:
        if written:
            await _translate_for_the_reader(db, user, today)
        return written

    before_row = await crud.get_training_plan(db, user.id)
    before_plan = before_row.plan if before_row is not None else []
    async with track_llm_usage(db, user, source="step:plan-maintenance"):
        commit = await adapt_plan(
            db,
            user,
            plan,
            feedback=[],
            source="nightly_maintenance",
            now=now,
            timezone_name=timezone_name,
        )
    if commit is None:
        logger.info(
            "Daily plan maintenance found nothing to change user_id=%s reasons=%s",
            user.id,
            ",".join(reasons),
        )
        if written:
            await _translate_for_the_reader(db, user, today)
        return written

    changed = commit.plan != before_plan or written
    if changed:
        await _translate_for_the_reader(db, user, today)
    return changed


async def _translate_for_the_reader(
    db: AsyncSession, user: models.User, today: str
) -> None:
    """Write the night's new plan texts in the language the athlete last read
    the app in, so the morning's first view is not English until the page asks
    (ai-trainer-ops#271). Best-effort, like the page's own write."""
    language = user.interface_language
    if language and language in plan_translations.LANGUAGE_CODES:
        # The translation is a model call: the night's plan write is committed
        # first, so the row is not locked through it (C2, ai-trainer-ops#338).
        await plan_pipeline.release_plan_lock(db)
        await plan_translations.translate_new_plan(
            db,
            user,
            language,
            date.fromisoformat(today),
            source="step:plan-translations",
        )


async def _nightly_step(
    db: AsyncSession,
    user: models.User,
    *,
    now: datetime | None,
    timezone_name: str | None,
) -> bool:
    """The night's plan, then the word about a new phase (ai-trainer-ops#434),
    which reads the plan as the night left it. A failed announcement leaves the
    plan as written and is tried again the next night."""
    updated = await maintain_user_training_plan(
        db, user, now=now, timezone_name=timezone_name
    )
    if user.is_onboarded:
        try:
            async with db.begin_nested():
                await phase_announcement.announce(
                    db, user, date.fromisoformat(app_today_iso(now, timezone_name))
                )
        except Exception:
            logger.warning(
                "Phase announcement failed user_id=%s", user.id, exc_info=True
            )
    return updated


# Run for every athlete with a plan by the shared loop (ai-trainer-ops#252). The
# step is looked up when the job runs, so a test can replace it.
JOB = PerUserJob(
    name="daily-plan-maintenance",
    label="Daily plan maintenance",
    step=lambda db, user, *, now, timezone_name: _nightly_step(
        db,
        user,
        now=now,
        # The athlete's day: at 02:00 in Berlin it is 20:00 in New York, and
        # that evening's session is not missed yet (ai-trainer-ops#128).
        timezone_name=user.timezone_name or timezone_name,
    ),
    counts=("updated",),
    hour=DAILY_PLAN_MAINTENANCE_HOUR,
)
run_daily_plan_maintenance = JOB.run
