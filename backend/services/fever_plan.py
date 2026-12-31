"""What the plan holds in a fever and after it, as the reply says it (ai-trainer-ops#446).

An athlete with a fever was told "the coming days" are rest, not until when nor
what follows, and later that the plan held only rest days while it held a ride.
The app reads both from the stored plan and says them under the reply.

A plan, not a clearance: the note promises no day on which training is safe and
sends that question to a doctor. Pure: the caller loads the plan and the states.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from domain import athlete_states
from domain.plan_day import planned_minutes
from services import rest_days

# How many of the sessions after the rest days the note names.
NAMED_SESSIONS = 3

# A question about the plan: the answer comes with the stored days.
_PLAN_WORD = re.compile(
    r"\b(?:plan|plans|trainingsplan\w*|wochenplan\w*|woche|wochen|wochenende"
    r"|week|weeks|weekend|schedule)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FeverPlan:
    """The rest days' last day, and what the stored plan holds after it."""

    rest_until: date
    # (date, minutes, inside the easy days), the first ones in the plan.
    sessions: tuple[tuple[date, int, bool], ...]
    # The last day without intensity.
    easy_until: date


def asks_about_plan(message: str) -> bool:
    return "?" in message and _PLAN_WORD.search(message) is not None


def read(
    plan: list[dict],
    states: list[athlete_states.StatedState],
    *,
    today: date,
    done: set[str],
) -> FeverPlan | None:
    """The facts of the note, or None when no fever holds today, a warning sign
    holds the plan as well (its own note speaks then), or a session stands today."""
    running = [
        state
        for state in states
        if state.kind == athlete_states.KIND_FEVER
        and state.starts_on <= today <= athlete_states.effective_end(state)
        # "Well again" on the fever's first day ends it today.
        and state.ends_on != today
    ]
    if not running or any(
        state.kind == athlete_states.KIND_CLEARANCE
        and athlete_states.effective_end(state) >= today
        for state in states
    ):
        return None
    fever_end = max(athlete_states.effective_end(state) for state in running)
    easy_until = max(athlete_states.return_window(state)[1] for state in running)
    minutes: dict[date, int] = {}
    for day in plan:
        try:
            when = date.fromisoformat(str(day.get("date")))
        except ValueError:
            continue
        if when < today or day.get("completed") or when.isoformat() in done:
            continue
        if not rest_days.is_rest(day):
            minutes[when] = minutes.get(when, 0) + planned_minutes(day)
    coming = sorted(minutes)
    rest_until = coming[0] - timedelta(days=1) if coming else fever_end
    if rest_until < today:
        return None
    named = [when for when in coming if when <= easy_until] or coming[:1]
    return FeverPlan(
        rest_until,
        tuple(
            (when, minutes[when], when <= easy_until) for when in named[:NAMED_SESSIONS]
        ),
        easy_until,
    )
