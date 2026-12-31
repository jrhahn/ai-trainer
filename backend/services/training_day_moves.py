"""A session planned on a day that is no training day moves to one that stands
empty (ai-trainer-ops#438).

The training-day guard (``rest_days.guard``) turns such a session into rest. A
writer that put its rides on other weekdays than the athlete's, and rest on the
training days, left the week empty: the rides were refused and the rest days
stayed. In recorded plans of a simulated athlete about every third had a session
on such a day, most often in a recovery week.

So the session is moved first, to a free training day of the same calendar week,
and the guard rests only what found no place:

- The heaviest session is placed first, on the nearest day it fits.
- A hard session or gym work gets no hard session or gym work next to it, and no
  session is followed by the same one.
- Where only such a day is left, a ride, run or walk goes there as an easy
  session. Gym work does not: it is left out.
- A ride of over two hours is shortened to two hours on a weekday, for an athlete
  who trains on a weekend day.

After this a training day the write left free stays empty only when the week has
no session left for it, when it is closed (pinned, done, agreed on, ruled out by
the athlete), when three training days in a row are the limit, or when only gym
work is left and does not fit there.

Pure: the caller says which days are closed.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date, timedelta

import schemas
from domain.activity_identity import SPORT_STRENGTH
from domain.duration_range import duration_range
from domain.plan_day import INTENSITY_TYPES, planned_minutes, workout_type
from services import plan_coherence, plan_constraints, rest_days

# As the plan writer is told (``prompts.TRAINING_PLAN_PRINCIPLES``).
WEEKDAY_MAX_MINUTES = 120

MOVED_REASON = "Moved here from a day that is not one of your training days."
EASY_DESCRIPTION = (
    "Easy, because the day before or after is a hard one: an effort you could talk "
    "through the whole time."
)
EASY_TITLES = {"cycling": "Easy ride", "running": "Easy run", "walking": "Easy walk"}
EASY_TITLE = "Easy session"
# Fixed words, so the German is fixed too (``plan_translations.FIXED``). The
# titles are ``illness_guard``'s and have theirs there.
GERMAN = {
    MOVED_REASON: "Hierher verlegt von einem Tag, der keiner deiner Trainingstage ist.",
    EASY_DESCRIPTION: (
        "Locker, weil der Tag davor oder danach hart ist: so, dass du dich die ganze "
        "Zeit unterhalten könntest."
    ),
}

_HARD_ONLY = frozenset(
    {"intervals", "targetPower", "targetHeartRate", "workoutPurpose", "keyFocusPoints"}
)
_TEXTS = ("title", "description", "workoutPurpose")


def _is_strength(day: dict) -> bool:
    return workout_type(day) == "strength" or schemas.day_sport(day) == SPORT_STRENGTH


def _is_hard(day: dict) -> bool:
    return workout_type(day) in INTENSITY_TYPES or bool(day.get("intervals"))


def _loads(day: dict) -> bool:
    return _is_hard(day) or _is_strength(day)


def _weight(day: dict) -> int:
    """The week's key session first, then the longest."""
    return planned_minutes(day) * (2 if _is_hard(day) else 1)


def as_easy(day: dict) -> dict:
    return {
        **{key: value for key, value in day.items() if key not in _HARD_ONLY},
        "workoutType": "recovery",
        "title": EASY_TITLES.get(schemas.day_sport(day), EASY_TITLE),
        "description": EASY_DESCRIPTION,
    }


def _on(day: dict, target: date) -> dict:
    """``day`` on ``target``, its texts naming that weekday where they named its own."""
    old = date.fromisoformat(str(day["date"])).weekday()
    words = [
        (names[old], names[target.weekday()])
        for names in (rest_days.WEEKDAYS_EN, rest_days.WEEKDAYS_DE)
    ]

    def renamed(value: object) -> object:
        if isinstance(value, list):
            return [renamed(item) for item in value]
        if not isinstance(value, str):
            return value
        for before, after in words:
            value = re.sub(rf"\b{before}\b", after, value)
        return value

    return {
        **day,
        **{key: renamed(day[key]) for key in (*_TEXTS, "keyFocusPoints") if key in day},
        "date": target.isoformat(),
        "slot": 0,
    }


def onto_training_days(
    plan: list[dict],
    *,
    training_days: list[str] | None,
    no_data_yet: bool,
    today: str,
    protected: set[str],
    closed: set[str],
    allows: Callable[[dict], bool],
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """``plan`` with the sessions off the training days moved to free ones of
    their week; and why, per ``(date, slot)`` of where they went.

    ``protected`` are the dates ``rest_days.guard`` leaves alone, so no session
    is taken from them: done, ridden, pinned, or untouched by this write.
    ``closed`` are the dates nothing may land on. A rest day this write left as
    it was is protected and not closed: the writer wanted one more session in
    that week. ``allows`` says whether the athlete's limits let a session stand
    on its date.
    """
    allowed = {d.lower() for d in training_days or [] if isinstance(d, str)}
    dated = [str(day.get("date")) for day in plan if day.get("date")]
    if not allowed or not dated:
        return plan, {}
    last = date.fromisoformat(max(dated))
    now = date.fromisoformat(today)

    def is_training_day(when: date) -> bool:
        return rest_days.WEEKDAYS_EN[when.weekday()].lower() in allowed

    result = list(plan)
    reasons: dict[tuple[str, int], str] = {}

    def sessions(when: date) -> list[dict]:
        return [
            day
            for day in result
            if day.get("date") == when.isoformat() and not rest_days.is_rest(day)
        ]

    def beside(when: date) -> list[dict]:
        return [
            *sessions(when - timedelta(days=1)),
            *sessions(when + timedelta(days=1)),
        ]

    def repeats(day: dict, when: date) -> bool:
        own = plan_coherence.session_signature(day)
        return own is not None and any(
            plan_coherence.session_signature(other) == own for other in beside(when)
        )

    def days_in_a_row(when: date) -> int:
        length = 1
        for step in (-1, 1):
            other = when + timedelta(days=step)
            while sessions(other):
                length += 1
                other += timedelta(days=step)
        return length

    def shortened(day: dict, when: date) -> dict:
        longest = duration_range(day)[1] or 0
        if (
            when.weekday() >= 5
            or longest <= WEEKDAY_MAX_MINUTES
            or not allowed & {"saturday", "sunday"}
        ):
            return day
        return plan_constraints.capped(day, WEEKDAY_MAX_MINUTES)

    def free_days(day: dict) -> list[date]:
        """The days ``day`` may go to, the best first."""
        origin = date.fromisoformat(str(day["date"]))
        monday = origin - timedelta(days=origin.weekday())
        long = (duration_range(day)[1] or 0) > WEEKDAY_MAX_MINUTES
        week = [monday + timedelta(days=offset) for offset in range(7)]
        return sorted(
            (
                when
                for when in week
                if now < when <= last
                and is_training_day(when)
                and when.isoformat() not in closed
                and not sessions(when)
                and allows({**day, "date": when.isoformat()})
                and not (
                    no_data_yet and days_in_a_row(when) > rest_days.MAX_DAYS_IN_A_ROW
                )
            ),
            # Later on a tie: a session put off is not brought forward.
            key=lambda when: (
                long and when.weekday() < 5,
                abs((when - origin).days),
                -when.toordinal(),
            ),
        )

    def placed(day: dict) -> dict | None:
        free = free_days(day)
        for when in free:
            moved = shortened(_on(day, when), when)
            spaced = not _loads(day) or not any(map(_loads, beside(when)))
            if spaced and not repeats(moved, when):
                return moved
        if _is_strength(day):
            return None
        for when in free:
            moved = as_easy(shortened(_on(day, when), when))
            # Two easy rides of one length side by side: a shorter one.
            while repeats(moved, when) and planned_minutes(moved) > 20:
                moved = plan_constraints.capped(moved, planned_minutes(moved) - 5)
            if not repeats(moved, when):
                return moved
        return None

    def to_move(day: dict) -> bool:
        iso = str(day.get("date") or "")
        return (
            iso > today
            and iso not in protected
            and not day.get("completed")
            and not rest_days.is_rest(day)
            # A race is on the day it is on.
            and workout_type(day) != "race"
            and not is_training_day(date.fromisoformat(iso))
        )

    # All of them off their days first: a session that leaves is no neighbour.
    moving = [day for day in plan if to_move(day)]
    result = [rest_days.off_day(day) if to_move(day) else day for day in plan]
    for day in sorted(moving, key=lambda d: (-_weight(d), str(d.get("date")))):
        moved = placed(day)
        if moved is None:
            continue
        # The rest rows of the day it lands on go: it has a session now.
        result = [other for other in result if other.get("date") != moved["date"]]
        result.append(moved)
        reasons[(moved["date"], 0)] = MOVED_REASON
    return (
        sorted(result, key=lambda d: (str(d.get("date")), d.get("slot") or 0)),
        reasons,
    )
