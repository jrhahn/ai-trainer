"""The sessions an illness took come back when the athlete is well again (ai-trainer-ops#232).

Mia said she was ill, and the coach turned Sunday, Tuesday and Thursday into
"Rest Day - Illness". Two days later she was well again: Sunday became a
30-minute spin, the easy days ended on the 26th, and Tuesday and Thursday stayed
illness rest days, with the next real session a week away.

The owner's (a), 2026-10-24: every day the illness turned into rest gets its
session back from the plan history. Inside the easy days the session comes back
easy and no longer than before; the reply names the days. Deterministic, not
left to the model.

"Turned into rest by the illness" is read from ``plan_day_history``: a write
after the illness was recorded, by a writer that answers an illness (the chat or
an automatic run, never the athlete's own edit), that made a session a rest day
which names the illness. A rest day the athlete asked for while ill, for a trip
say, is theirs and stays (review of #1057), and so does a day that is no
training day. What the illness guard took (``illness_guard``, ai-trainer-ops#384)
comes back too, whichever write ran it: a session a fever turned into rest, and
a hard session an illness without fever made easy, and one the way back from a
fever made short (ai-trainer-ops#446).
"""

from __future__ import annotations

import re
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import models
import schemas
from services import illness_guard, plan_priors, recovery_week_limit, rest_days

# An intense session inside the easy days comes back as one of these, by sport.
EASY_TITLES = illness_guard.EASY_TITLES
EASY_TITLE = illness_guard.EASY_TITLE
EASY_DESCRIPTION = (
    "Easy, as you come back from the illness: an effort you could talk through."
)
# Fixed texts, so their German is fixed too (``plan_translations.FIXED``).
GERMAN = {
    "Easy ride": "Lockere Ausfahrt",
    "Easy run": "Lockerer Lauf",
    "Easy walk": "Lockerer Spaziergang",
    EASY_TITLE: "Lockere Einheit",
    EASY_DESCRIPTION: (
        "Locker, weil du gerade von der Krankheit zurückkommst: so, dass du dich "
        "dabei unterhalten könntest."
    ),
}

# The writers that answer an illness: the chat, and the automatic runs that read
# it as a prior. Not the athlete's edit, a sync or a logged session.
_ILLNESS_WRITERS = frozenset(
    {
        "coach_chat",
        "generate",
        "adapt",
        "auto_adapt",
        "nightly_maintenance",
        "ride_review",
        # A connect's look, and the rebuild that replaced it, can rest an ill
        # athlete's days as a generation does (review of #1188).
        "history_review",
        "history_rebuild",
    }
)
# How a rest day for the illness says so: "Rest Day - Illness", "fight the
# infection", "Krankheit". The rest-day guard's own rest days do not.
_ILLNESS_WORDS = re.compile(
    r"\b(?:ill|illness|sick\w*|fever\w*|infection\w*|krank\w*|erkält\w*|fieber\w*|infekt\w*)\b",
    re.IGNORECASE,
)


def _names_the_illness(day: dict) -> bool:
    return any(
        _ILLNESS_WORDS.search(str(day.get(key) or ""))
        for key in ("title", "description", "workoutPurpose")
    )


def _easy(day: dict) -> dict:
    """``day`` as an easy session, no longer than it was. A session already easy
    stays as it was."""
    return illness_guard.easy(day, EASY_DESCRIPTION)


def _taken_by_the_guard(old: dict, new: dict) -> bool:
    """A session the illness guard turned into rest (fever), made easy (ill
    without fever) or made short (the way back from a fever), whichever writer's
    write ran it (ai-trainer-ops#384, #446)."""
    if new.get("description") in illness_guard.RETURN_TEXTS:
        return not rest_days.is_rest(old)
    if new.get("description") == illness_guard.FEVER_REASON:
        return not rest_days.is_rest(old)
    return new.get("description") == illness_guard.EASY_DESCRIPTION and (
        illness_guard.is_intense(old)
    )


def _left_by_the_guard(day: dict) -> bool:
    """The day is still what the guard, or a rest day for the illness, left
    there: a day the athlete or the coach has since given something else, a
    trip's rest day say, stays theirs."""
    if day.get("description") == illness_guard.EASY_DESCRIPTION:
        return True
    if day.get("description") in illness_guard.RETURN_TEXTS:
        return True
    if day.get("description") in recovery_week_limit.REST_REASONS:
        # A short session of the way back that a light week then had no room for.
        return True
    return rest_days.is_rest(day) and _names_the_illness(day)


async def restored_sessions(
    db: AsyncSession,
    user: models.User,
    recorded_at: datetime,
    plan: list[dict],
    *,
    today: date,
    easy_until: date | None,
) -> dict[tuple[str, int], dict]:
    """The sessions that give back what an illness recorded at ``recorded_at``
    took, as of ``today``, by ``(date, slot)``: whole days, to replace the rest
    days with. Without ``easy_until`` every one comes back as it was: the athlete
    took the illness back, and there is nothing to return from
    (ai-trainer-ops#454).

    One per session a write after the illness was recorded turned into a rest
    day that names the illness, by a writer that answers one, and that is still
    rest, not done, today or later, on a training day. Inside the easy days it
    comes back easy (:func:`_easy`); after them as it was.
    """
    rows = (
        await db.scalars(
            select(models.PlanDayHistory)
            .where(
                models.PlanDayHistory.user_id == user.id,
                models.PlanDayHistory.applied.is_(True),
                models.PlanDayHistory.recorded_at >= recorded_at,
                models.PlanDayHistory.date >= today.isoformat(),
            )
            .order_by(models.PlanDayHistory.recorded_at)
        )
    ).all()
    current = {schemas.session_key(day): day for day in plan if isinstance(day, dict)}
    training_days = {d.lower() for d in user.training_days or [] if isinstance(d, str)}
    # The session as it was before the illness, and whether the guard took it.
    taken: dict[tuple, tuple[dict, bool]] = {}
    for row in rows:
        old, new = row.old_day, row.new_day
        if not isinstance(old, dict) or not isinstance(new, dict):
            continue
        by_guard = _taken_by_the_guard(old, new)
        if not by_guard:
            if rest_days.is_rest(old) or not rest_days.is_rest(new):
                continue
            if row.source not in _ILLNESS_WRITERS or not _names_the_illness(new):
                continue
        key = (row.date, row.slot or 0)
        # The first such write holds the session as it was before the illness.
        taken.setdefault(key, (old, by_guard))
    restored: dict[tuple[str, int], dict] = {}
    for key, (session, by_guard) in sorted(taken.items()):
        day = current.get(key)
        if day is None or day.get("completed"):
            continue
        if not (_left_by_the_guard(day) if by_guard else rest_days.is_rest(day)):
            continue
        when = date.fromisoformat(key[0])
        if training_days and plan_priors.WEEKDAYS[when.weekday()] not in training_days:
            continue
        if easy_until is not None and when <= easy_until:
            # A session the guard made easy is easy already: nothing comes back.
            if day.get("description") == illness_guard.EASY_DESCRIPTION:
                continue
            session = _easy(session)
        restored[key] = session
    return restored
