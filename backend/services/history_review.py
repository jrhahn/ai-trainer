"""The plan is rebuilt once from the rides an intervals.icu connect brought in.

Connecting intervals.icu in Settings checked the key and nothing more: the
rides came in on the next dashboard visit, unseen, and the plan was only read
again (ai-trainer-ops#306). The connect imports the last months
(``routers.intervals``), and the coach looked at them once and adapted the
coming days. The owner's answer on #136, 2026-10-26, (c): the connect rebuilds
the whole plan at once from the new history, through the generation the night
uses (#206), and the coach says so in the chat. The generation records what the
plan was built from, so the night does not rebuild it again for the same
history: one change, told once, not a second one in the morning.

What changed is read from the two plans and said in fixed words, with no model call
(ai-trainer-ops#448). The model was given the same changes and told a new athlete of
long rides moved to the weekend that had been there before, and of a body that
needed more recovery; the two rides that grew by an hour it left out.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import crud
import models
from services.dates import app_today
from services import (
    dropped_sessions,
    opening_message,
    plan_context,
    plan_generation,
    plan_inputs,
    race_rebuild,
    season_plan,
    summary_pipeline,
)
from services.plan_pipeline import PlanCommitResult

logger = logging.getLogger(__name__)

# The plan-change trigger, told in the chat here.
SOURCE = "history_rebuild"

# Why the plan was rebuilt, as the dashboard names it (``plan_inputs.REASONS``).
REBUILT_FOR = "history"

# Said when the rebuilt plan came out as it was: the athlete waited for the
# import, and silence read as nothing having happened.
REBUILT_UNCHANGED = {
    "German": (
        "Ich habe deinen Plan aus deinen Fahrten der letzten Monate neu aufgebaut. "
        "Er ist dabei gleich geblieben, also bleibt er, wie er ist."
    ),
    "English": (
        "I've rebuilt your plan from your rides of the last few months. It came out "
        "the same, so it stays as it is."
    ),
}

_FROM_YOUR_RIDES = {
    "German": "Ich habe deinen Plan aus deinen Fahrten der letzten Monate neu aufgebaut.",
    "English": "I've rebuilt your plan from your rides of the last few months.",
}
_MAIN_CHANGES = {
    "German": "Das ändert sich vor allem:",
    "English": "The main changes:",
}
# Only a few minutes more or less, or new days at the end.
REBUILT_LITTLE = {
    "German": (
        f"{_FROM_YOUR_RIDES['German']} Dabei haben sich nur kleinere Dinge "
        "geändert. Sie stehen bei den Planänderungen."
    ),
    "English": (
        f"{_FROM_YOUR_RIDES['English']} Only smaller things changed. "
        "They are listed under the plan changes."
    ),
}

# Said when days changed but the changes could not be put into words: a rebuild is
# never silent (jrhahn/ai-trainer#664).
REBUILT = {
    "German": (
        "Ich habe deinen Plan aus deinen Fahrten der letzten Monate neu aufgebaut. "
        "Was sich geändert hat, steht bei den Planänderungen."
    ),
    "English": (
        "I've rebuilt your plan from your rides of the last few months. What changed "
        "is listed under the plan changes."
    ),
}


@dataclass(frozen=True)
class HistoryReview:
    """Whether the plan was rebuilt from the rides, and how many days changed."""

    analysed: bool
    plan_changes: int = 0


NOT_REVIEWED = HistoryReview(analysed=False)


async def _advance_cursor(db: AsyncSession, user: models.User, newest: dict) -> None:
    """Put the sync's cursor on *newest*, never back in time.

    The ids are hashes, so a larger one is not a later ride: the cursor's own
    ride is looked up and kept when it started after *newest*, as on a second
    connect (review of #1177).
    """
    current = user.last_intervals_activity_id
    if current is not None:
        stored = await crud.get_ride_metric_by_strava_id(db, user.id, current)
        started = stored and (stored.activity_start_datetime or stored.activity_date)
        if started and started > (newest.get("start_date_local") or ""):
            return
    user.last_intervals_activity_id = newest["id"]


# How long the end of an import waits for an onboarding in progress, and how
# often it looks. Writing the first plan and the first message takes about half
# a minute.
ONBOARDING_WAIT_S = 120.0
ONBOARDING_LOOK_S = 2.0


async def let_onboarding_finish(
    session_maker: async_sessionmaker[AsyncSession], user_id: str
) -> bool:
    """Return once no first plan is being written for this athlete: whether they
    were in the onboarding when the import ended.

    A connect in the onboarding runs beside it. An import that ended while the
    first plan was being generated found no plan to rebuild, and that plan
    stood on the part of the history that was there when it was begun. So the
    rebuild waits for the plan and for the coach's first message, which comes
    first. With no plan and none on the way there is nothing to wait for: the
    generation still to come reads the whole import. Asked twice, because a
    generated plan is committed a moment after the generation ends.
    """
    deadline = time.monotonic() + ONBOARDING_WAIT_S
    idle = 0
    waited = False
    while time.monotonic() < deadline:
        async with session_maker() as db:
            user = await crud.get_user_by_id(db, user_id)
            if user is None or user.is_onboarded:
                return waited
            planned = await crud.get_training_plan(db, user_id) is not None
        waited = True
        idle = 0 if planned or plan_generation.is_generating(user_id) else idle + 1
        if idle == 2:
            break
        await asyncio.sleep(ONBOARDING_LOOK_S)
    return waited


# Said when the first plan was announced as provisional and could not be rebuilt:
# the coach had promised to come back.
NOT_REBUILT = {
    "German": (
        "Deine Fahrten sind jetzt alle da. Den Plan konnte ich damit gerade nicht neu "
        "aufbauen. Ich sehe ihn mir heute Nacht noch einmal an; bis dahin gilt er, wie "
        "er ist."
    ),
    "English": (
        "Your rides are all in now. I couldn't rebuild your plan from them just yet. "
        "I'll look at it again tonight; until then it stands as it is."
    ),
}


async def say_not_rebuilt(db: AsyncSession, user_id: str) -> None:
    """Keep the promise of the opening message when the rebuild failed, in its
    language. Nothing without a plan, or when nothing was promised.

    Asked of the message itself, not of when the onboarding ended: it often ends
    while the import still runs, and the promise stands all the same.
    """
    row = await crud.get_training_plan(db, user_id)
    language = await opening_message.promised_rebuild(db, user_id)
    if row is None or not row.plan or language is None:
        return
    await crud.create_chat_message(
        db,
        user_id,
        role="assistant",
        content=NOT_REBUILT[language],
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


def message(
    commit: PlanCommitResult,
    today: date,
    language: str,
    *,
    recovery_weeks: frozenset[date] = frozenset(),
    taper_weeks: frozenset[date] = frozenset(),
) -> str | None:
    """What the rebuild changed most, German or English; ``None`` when no session
    changed enough to mention."""
    lines, gone = race_rebuild.plan_lines(
        commit,
        today,
        language,
        recovery_weeks=recovery_weeks,
        taper_weeks=taper_weeks,
    )
    if not lines and not gone:
        return None
    text = _FROM_YOUR_RIDES[language]
    if lines:
        text += f" {_MAIN_CHANGES[language]}\n\n" + "\n".join(lines)
    return dropped_sessions.with_the_dropped(text, gone, language, plan=commit.plan)


async def _light_weeks(
    db: AsyncSession, user: models.User, today: date
) -> dict[str, frozenset[date]]:
    """The Mondays of the recovery weeks and of the two weeks before a race."""
    weeks = await plan_context.season_weeks_for_user(db, user.id, today)
    return {
        "recovery_weeks": frozenset(week.start for week in weeks if week.recovery),
        "taper_weeks": frozenset(season_plan.taper_targets(weeks)),
    }


async def _tell(
    db: AsyncSession,
    user: models.User,
    commit: PlanCommitResult,
    *,
    language: str,
    today: date,
) -> None:
    """The one message about the rebuild, whatever it changed."""
    text = None
    if commit.applied_changes:
        try:
            async with db.begin_nested():
                text = message(
                    commit,
                    today,
                    language,
                    **await _light_weeks(db, user, today),
                )
                if text is not None:
                    await race_rebuild.post(db, user, commit, text, source=SOURCE)
                    return
            text = REBUILT_LITTLE[language]
        except Exception:  # noqa: BLE001 - the rebuild stands without the details
            logger.warning("Rebuild message failed user_id=%s", user.id, exc_info=True)
            text = REBUILT[language]
    await crud.create_chat_message(
        db,
        user.id,
        role="assistant",
        content=text or REBUILT_UNCHANGED[language],
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


async def rebuild_from_imported_rides(
    db: AsyncSession,
    user: models.User,
    rides: list[dict],
    *,
    timezone_name: str | None,
    language: str | None,
    in_onboarding: bool = False,
) -> HistoryReview:
    """Rebuild the plan once from the history the connect brought in, and say so.

    *rides* are the imported rides, newest first. The import has stored them
    with their streams, and the generation reads them from there. Without a
    plan nothing happens: onboarding builds the first plan itself, and its
    opening message comes first. With *in_onboarding* a first plan that had read
    every ride stands as well, unless the opening message promised a rebuild.

    Raises what the generation raises (today's rebuilds used up, an answer that
    is no plan, a rate limit); the caller rolls back, and the dashboard's
    analysis runs instead, as it did when the look failed.
    """
    plan_row = await crud.get_training_plan(db, user.id)
    if plan_row is None or not plan_row.plan or not rides:
        return NOT_REVIEWED
    if (
        in_onboarding
        and await plan_inputs.read_every_ride(db, plan_row)
        and await opening_message.promised_rebuild(db, user.id) is None
    ):
        user.intervals_analysis_complete = True
        await _advance_cursor(db, user, rides[0])
        return NOT_REVIEWED
    # Their chat words first, the interface next (ai-trainer-ops#121, #258).
    reply_language = (
        await summary_pipeline.athlete_language_of(db, user.id)
        or language
        or user.interface_language
    )
    commit = await plan_generation.rebuild_plan(db, user, timezone_name, source=SOURCE)
    await plan_generation.mark_rebuilt(
        db, user, [REBUILT_FOR], datetime.now(timezone.utc).isoformat()
    )
    # The dashboard's own analysis has nothing left to do, and the sync starts
    # after the newest ride rather than at it.
    user.intervals_analysis_complete = True
    await _advance_cursor(db, user, rides[0])
    await _tell(
        db,
        user,
        commit,
        language="German" if reply_language == "German" else "English",
        today=app_today(timezone_name=user.timezone_name or timezone_name),
    )
    return HistoryReview(analysed=True, plan_changes=len(commit.applied_changes))
