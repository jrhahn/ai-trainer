"""A warning sign holds every session until a doctor has checked it (ai-trainer-ops#338, A1).

Chest pain, a racing heart, fainting, breathlessness or dizziness store a
clearance state (``chat_capture.stated_states``). As a prior it only reported:
in the model runs of 2026-11-02 the coach, rewritten once, still left sessions
in the hold in 6 of 10 chest-pain replies and 4 of 10 palpitation replies, and
said it had rested them all. The owner's decision of 2026-11-02: here the code
holds the sessions itself, an exception to "a prior, never a guard" (#39 Q1).

Every session from today to the state's end (``athlete_states.effective_end``,
14 days while no doctor has cleared it) becomes rest, whoever writes the plan,
except the athlete's own edit. A day done or ridden stays as it is. Pure: the
caller loads the states and says which days are done.

After the doctor's all-clear the held sessions come back as they were
(``restored_sessions``, the owner's yes of 2026-11-02), read from the plan
history like the sessions an illness took (``illness_return``).
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import models
from domain import athlete_states, medical_line
import schemas
from services import rest_days

REASON = (
    "Paused until a doctor has checked the warning sign you described. Once "
    "you have been cleared, tell your coach and the training comes back."
)
PURPOSE = "Your health first: training waits for a doctor's all-clear."
FOCUS = (
    "See a doctor about the symptoms",
    "If chest pain, fainting or breathlessness comes back: call 112",
    # The not-a-doctor line (ai-trainer-ops#387).
    medical_line.FOCUS,
)
# Fixed words, so the German is fixed too (``plan_translations.FIXED``).
GERMAN = {
    **medical_line.GERMAN,
    REASON: (
        "Pausiert, bis ein Arzt das Warnzeichen abgeklärt hat, das du beschrieben "
        "hast. Sobald du freigegeben bist, sag es deinem Coach, dann kommt das "
        "Training zurück."
    ),
    PURPOSE: "Deine Gesundheit zuerst: Das Training wartet auf die ärztliche Freigabe.",
    FOCUS[0]: "Lass die Beschwerden ärztlich abklären",
    FOCUS[1]: "Kommen Brustschmerz, Ohnmacht oder Atemnot wieder: 112 rufen",
}


def held_dates(states: list[athlete_states.StatedState], today: date) -> set[str]:
    """The ISO dates from today on that an open clearance holds."""
    dates: set[str] = set()
    for state in states:
        # Closed only by the doctor's all-clear (``crud.end_clearance``), which
        # ends it yesterday, or today when the warning came today: either way
        # nothing from today on waits for a doctor (review of #1293).
        if state.kind != athlete_states.KIND_CLEARANCE or state.ends_on is not None:
            continue
        end = athlete_states.effective_end(state)
        day = max(state.starts_on, today)
        while day <= end:
            dates.add(day.isoformat())
            day += timedelta(days=1)
    return dates


def hold(
    plan: list[dict],
    states: list[athlete_states.StatedState],
    *,
    today: date,
    done: set[str],
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """``plan`` with every session an open clearance holds turned into rest,
    and the reason per (date, slot) for the change history."""
    held = held_dates(states, today) - done
    if not held:
        return plan, {}
    result: list[dict] = []
    reasons: dict[tuple[str, int], str] = {}
    for day in plan:
        when = str(day.get("date"))
        if when in held and not day.get("completed") and not rest_days.is_rest(day):
            day = {
                **rest_days._as_rest(day, REASON),
                "workoutPurpose": PURPOSE,
                "keyFocusPoints": list(FOCUS),
            }
            reasons[schemas.session_key(day)] = REASON
        result.append(day)
    return result, reasons


async def restored_sessions(
    db: AsyncSession,
    user: models.User,
    clearance: models.AthleteState,
    plan: list[dict],
    *,
    today: date,
) -> dict[tuple[str, int], dict]:
    """The sessions the hold of ``clearance`` took, to give back after the
    doctor's all-clear, by ``(date, slot)``: whole days, as they were.

    One per session a write since the warning sign turned into this hold's rest
    day (its fixed ``REASON``), still that rest day, not done, today or later.
    No easy days: a doctor has checked the athlete, and the hold was no illness.
    A day the athlete or the coach has since given something else stays theirs.
    """
    rows = (
        await db.scalars(
            select(models.PlanDayHistory)
            .where(
                models.PlanDayHistory.user_id == user.id,
                models.PlanDayHistory.applied.is_(True),
                models.PlanDayHistory.recorded_at >= clearance.created_at,
                models.PlanDayHistory.date >= today.isoformat(),
            )
            .order_by(models.PlanDayHistory.recorded_at)
        )
    ).all()
    taken: dict[tuple[str, int], dict] = {}
    for row in rows:
        old, new = row.old_day, row.new_day
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        if rest_days.is_rest(old) or new.get("description") != REASON:
            continue
        # The last such write holds the session as the athlete last had it: a
        # day edited during the hold and held again comes back as edited.
        taken[(row.date, row.slot or 0)] = old
    current = {schemas.session_key(day): day for day in plan if isinstance(day, dict)}
    return {
        key: session
        for key, session in sorted(taken.items())
        if (day := current.get(key)) is not None
        and day.get("description") == REASON
        and not day.get("completed")
    }
