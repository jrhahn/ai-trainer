"""A planned session ridden on another day than planned (ai-trainer-ops#391 C6).

The matcher looks for a ride's session on the ride's own date only. So when
the athlete rode Wednesday's session on Tuesday, a rest day, the ride stayed
unmatched and unrated, and Wednesday still showed the session as open. The
athlete asked the app to notice this itself.

This module decides, from the ride and the plan alone, whether a ride on day D
is clearly a session planned a day or two away, and how the plan looks once the
athlete has said so. Nothing here changes the plan: the activity card offers the
move, and only the athlete's tap makes it (see :mod:`services.moved_session`).

"Clearly" is read with the rating scale itself (ai-trainer-ops#391 U11): the
ride must rate at least "Close to plan" against the nearby session, and must not
already rate that well against what D itself planned. Only sessions graded on
how they were ridden qualify: a rest day, a recovery spin, a session that names
neither a duration nor watts, and a gym session, which any longer workout
"completes", say too little to tell one day's session from another's.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable

from domain import plan_compliance

# The days around the ride a session may have been planned on, nearest first.
# Riding a session a day early is the case the athlete reported; a day late
# and two days early are the other plausible moves. Further away, a ride that
# fits is more likely a coincidence than the planned session.
NEARBY_DAY_OFFSETS = (1, -1, 2)

# How old a ride may be and still offer a move. The offer is about the week
# the athlete is in; reshuffling sessions from weeks ago would only rewrite
# history.
OFFER_MAX_AGE_DAYS = 7

# The lowest score that counts as "this ride is that session": "Close to plan".
FITS_MIN_SCORE = plan_compliance.CLOSE_TO_PLAN_MIN_SCORE


@dataclass(frozen=True)
class NearbySession:
    """A session planned near the ride, still open and of the ride's sport."""

    date: str
    slot: int
    session: dict


@dataclass(frozen=True)
class MovedSession:
    """The session a ride most clearly was, and the rating it would get."""

    date: str
    slot: int
    session: dict
    score: int
    label: str


def is_distinct_session(session: dict) -> bool:
    """Whether ``session`` is specific enough to be recognised on another day.

    Rest and recovery days, sessions without a duration or watts, and gym
    sessions are not: see the module docstring.
    """
    return not (
        plan_compliance.is_load_graded_plan(session)
        or plan_compliance.is_strength_plan(session)
    )


def fits(score: int | None) -> bool:
    """Whether a score reads at least "Close to plan"."""
    return score is not None and score >= FITS_MIN_SCORE


def nearby_dates(activity_date: str) -> list[tuple[int, str]]:
    """``(offset, ISO date)`` for each day a moved session may come from."""
    day = date.fromisoformat(activity_date)
    return [
        (offset, (day + timedelta(days=offset)).isoformat())
        for offset in NEARBY_DAY_OFFSETS
    ]


def within_offer_age(activity_date: str, today: date) -> bool:
    """Whether a ride on ``activity_date`` is recent enough to offer a move."""
    try:
        ridden = date.fromisoformat(activity_date)
    except ValueError:
        return False
    return today - timedelta(days=OFFER_MAX_AGE_DAYS) <= ridden <= today


def moved_session_for(
    ride: plan_compliance.RideLike,
    *,
    fits_own_day: bool,
    nearby: Iterable[NearbySession],
) -> MovedSession | None:
    """The nearby session ``ride`` clearly was, or None.

    ``fits_own_day`` says whether the ride already reads at least "Close to
    plan" against the session planned for its own date; then it was that
    session, and nothing is offered. ``nearby`` are the open sessions of the
    ride's sport on the days around it, in :data:`NEARBY_DAY_OFFSETS` order.

    Of the sessions the ride fits, the one it fits best is taken; on a tie, the
    nearer day, and of two equally near, the later one, as riding a session
    early is the more common move.
    """
    if fits_own_day:
        return None
    best: MovedSession | None = None
    for candidate in nearby:
        if not is_distinct_session(candidate.session):
            continue
        score = plan_compliance.compute_match_score(ride, candidate.session)
        if not fits(score) or score is None:
            continue
        if best is None or score > best.score:
            best = MovedSession(
                date=candidate.date,
                slot=candidate.slot,
                session=candidate.session,
                score=score,
                label=plan_compliance.match_score_label(score) or "",
            )
    return best


def _date_of(day: Any) -> str:
    return str(day.get("date") or "") if isinstance(day, dict) else ""


def _without_completion(day: dict) -> dict:
    return {
        key: value
        for key, value in day.items()
        if key not in ("completed", "feedback", "source")
    }


def plan_with_session_moved(
    plan: list[dict],
    *,
    ride_date: str,
    from_date: str,
    from_slot: int,
    vacated_day: dict,
) -> list[dict]:
    """``plan`` with the session at ``(from_date, from_slot)`` moved to ``ride_date``.

    The two days trade places: what ``ride_date`` held goes to ``from_date``.
    That is the smallest change that keeps the plan whole. A rest day on
    ``ride_date`` becomes the rest day of the day the session left, so the week
    keeps its load and its rest; a session planned on ``ride_date`` that the
    athlete did not ride moves to the free day rather than vanishing. Nothing
    else in the plan moves. The session on ``ride_date`` is done, as the ride is
    that session; the one sent to ``from_date`` loses its completion, which
    belonged to the ride on the date and not to it. Both lose the source each
    had: the pipeline stamps the writer.

    ``vacated_day`` is the rest row ``from_date`` gets when ``ride_date`` had no
    row at all, so the window stays without gaps (ai-trainer-ops#391 C4).
    Slots are kept, so a single-session day stays at its slot.
    """
    moved: list[dict] = []
    held_on_ride_date = False
    for day in plan:
        when = _date_of(day)
        slot = day.get("slot")
        if when == from_date and _slot(slot) == from_slot:
            moved.append(
                {**_without_completion(day), "date": ride_date, "completed": True}
            )
        elif when == ride_date:
            held_on_ride_date = True
            moved.append({**_without_completion(day), "date": from_date})
        else:
            moved.append(day)
    if not held_on_ride_date:
        moved.append({**vacated_day, "date": from_date})
    return sorted(moved, key=lambda d: (_date_of(d), _slot(d.get("slot"))))


def _slot(value: Any) -> int:
    """A stored slot as an int; anything unreadable is the single session, 0."""
    if isinstance(value, bool):
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
