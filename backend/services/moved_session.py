"""Offer, and on the athlete's tap make, a move of a session ridden on another day.

ai-trainer-ops#391 C6. The rules for what counts as a moved session, and for how
the plan looks after the move, live in :mod:`domain.moved_session`; this module
reads the plan and the rides they need, and writes the move through the plan
pipeline once the athlete has accepted it.

Nothing changes without that tap. The offer is worked out every time the rides
are read, so it follows the plan and the rides as they are now: once the nearby
session is ridden on its own day, or the plan moves it, the offer is gone. A
dismissed offer stays dismissed for that ride.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain import moved_session, plan_compliance
from services import logged_sessions, plan_pipeline, rest_days
from services.dates import app_today
from services.ride_matching import (
    MATCH_AUTO,
    MATCH_MANUAL,
    MATCH_UNMATCHED,
    _group_sessions_by_date,
    _matched_slot,
    _session_accepts_ride,
    resolve_manual_match,
)


# The plan-change source of an accepted move (see ``plan_pipeline``).
SOURCE = "moved_session"


def _rows_by_date(plan: list[dict] | None) -> dict[str, list[dict]]:
    rows: dict[str, list[dict]] = {}
    for day in plan or []:
        if isinstance(day, dict) and day.get("date"):
            rows.setdefault(str(day["date"]), []).append(day)
    return rows


def _session_taken(
    rides: Iterable[models.RideMetric], when: str, slot: int, *, besides: int
) -> bool:
    """Whether a ride other than ``besides`` is matched to ``(when, slot)``."""
    return any(
        other.id != besides
        and other.plan_match_status in (MATCH_AUTO, MATCH_MANUAL)
        and str(other.matched_plan_date or "") == when
        and _matched_slot(other) == slot
        for other in rides
    )


def _fits_own_day(ride: models.RideMetric) -> bool:
    """Whether the ride already reads at least "Close to plan" on its own day.

    The level shown on the card decides, a coach's label included: a ride the
    coach called "As planned" was the session planned for that day.
    """
    level = plan_compliance.match_level(ride.label_override) or ride.match_label
    return level in (plan_compliance.AS_PLANNED, plan_compliance.CLOSE_TO_PLAN)


def offer_for(
    ride: models.RideMetric,
    plan: list[dict] | None,
    rides: list[models.RideMetric],
    today: date,
) -> moved_session.MovedSession | None:
    """The nearby session ``ride`` clearly was, if the athlete may move it.

    ``rides`` are the athlete's rides around the ride's date, to see which
    sessions are already ridden. Only a ride the matcher placed itself is
    considered: one the athlete matched by hand, entered, or left ambiguous
    already has the athlete's word or question on it. Its own day must hold at
    most one session, which this ride either rode or nobody did, so that the
    swap moves nothing another ride has claimed.
    """
    if (
        getattr(ride, "moved_session_dismissed", False)
        or ride.plan_match_status not in (MATCH_UNMATCHED, MATCH_AUTO)
        or logged_sessions.is_logged_placeholder(ride)
        or not moved_session.within_offer_age(ride.activity_date, today)
    ):
        return None
    rows = _rows_by_date(plan)
    own_rows = rows.get(ride.activity_date, [])
    if len(own_rows) > 1:
        return None
    if own_rows:
        own = own_rows[0]
        own_slot = schemas.day_slot(own)
        if ride.plan_match_status == MATCH_UNMATCHED and (
            own.get("completed")
            or _session_taken(rides, ride.activity_date, own_slot, besides=ride.id)
        ):
            return None
        if ride.plan_match_status == MATCH_AUTO and _session_taken(
            rides, ride.activity_date, own_slot, besides=ride.id
        ):
            # The other half of a split session: the two rides are one.
            return None
    fits_own_day = ride.plan_match_status == MATCH_AUTO and _fits_own_day(ride)
    sessions_by_date = _group_sessions_by_date(plan, training_only=True)
    nearby: list[moved_session.NearbySession] = []
    for _offset, when in moved_session.nearby_dates(ride.activity_date):
        sessions = sessions_by_date.get(when, [])
        if len(sessions) != 1 or len(rows.get(when, [])) != 1:
            continue
        session = sessions[0]
        slot = schemas.day_slot(session)
        if (
            session.get("completed")
            or not _session_accepts_ride(session, ride)
            or _session_taken(rides, when, slot, besides=ride.id)
        ):
            continue
        nearby.append(moved_session.NearbySession(when, slot, session))
    return moved_session.moved_session_for(
        ride, fits_own_day=fits_own_day, nearby=nearby
    )


def offer_schema(
    offer: moved_session.MovedSession | None,
    ride: models.RideMetric,
    plan: list[dict] | None,
) -> schemas.MovedSessionOffer | None:
    """The offer as the activity card shows it."""
    if offer is None:
        return None
    own = _rows_by_date(plan).get(ride.activity_date, [])
    swapped = own[0] if own and not rest_days.is_rest(own[0]) else None
    return schemas.MovedSessionOffer(
        from_date=offer.date,
        from_slot=offer.slot,
        title=offer.session.get("title"),
        workout_type=offer.session.get("workoutType"),
        level=offer.label,
        score=offer.score,
        swapped_title=(swapped.get("title") or None) if swapped else None,
    )


async def offers_for_rides(
    db: AsyncSession,
    user: models.User,
    rides: list[models.RideMetric],
    plan: list[dict] | None,
) -> dict[int, schemas.MovedSessionOffer]:
    """The offer for each ride that has one, by the ride's row id.

    Each offer is judged on the rides of its own day and the days around it,
    read the way :func:`accept` reads them, so the card never shows an offer
    that the tap would then refuse (review of PR #1455): ``rides`` is only the
    dashboard's window, and a ride that took the nearby session may lie
    outside it.
    """
    if not plan or not rides:
        return {}
    today = app_today(None, user.timezone_name)
    by_date: dict[str, list[models.RideMetric]] = {}
    offers: dict[int, schemas.MovedSessionOffer] = {}
    for ride in rides:
        if not moved_session.within_offer_age(ride.activity_date, today):
            continue
        around = await _rides_around(db, user.id, ride.activity_date, by_date)
        shown = offer_schema(offer_for(ride, plan, around, today), ride, plan)
        if shown is not None:
            offers[ride.id] = shown
    return offers


async def _rides_around(
    db: AsyncSession,
    user_id: str,
    activity_date: str,
    by_date: dict[str, list[models.RideMetric]] | None = None,
) -> list[models.RideMetric]:
    """Every ride on ``activity_date`` and the days a moved session may come
    from; ``by_date`` keeps the days already read."""
    cache = by_date if by_date is not None else {}
    dates = [activity_date] + [
        when for _offset, when in moved_session.nearby_dates(activity_date)
    ]
    rides: list[models.RideMetric] = []
    for when in dates:
        if when not in cache:
            cache[when] = await crud.get_ride_metrics_by_date(db, user_id, when)
        rides.extend(cache[when])
    return rides


class OfferGone(LookupError):
    """The ride no longer has the offer the athlete accepted."""


async def accept(
    db: AsyncSession,
    user: models.User,
    ride: models.RideMetric,
    *,
    from_date: str,
    from_slot: int,
) -> models.RideMetric:
    """Move the session at ``(from_date, from_slot)`` to the ride's date and rate it.

    The offer is worked out again first: if the plan or the rides changed since
    the card showed it, nothing is moved (:class:`OfferGone`). The two days trade
    places (:func:`domain.moved_session.plan_with_session_moved`), written as the
    athlete's own change with the session ticked done, then the ride is matched
    to the session it rode, as if the athlete had picked it. No model is asked.
    """
    plan_row = await crud.get_training_plan(db, user.id)
    plan = plan_row.plan if plan_row is not None else []
    today = app_today(None, user.timezone_name)
    rides = await _rides_around(db, user.id, ride.activity_date)
    offer = offer_for(ride, plan, rides, today)
    if offer is None or (offer.date, offer.slot) != (from_date, from_slot):
        raise OfferGone(ride.activity_date)

    moved = moved_session.plan_with_session_moved(
        plan,
        ride_date=ride.activity_date,
        from_date=offer.date,
        from_slot=offer.slot,
        vacated_day=rest_days.free_day(offer.date),
    )
    # One savepoint for the move and the match: when the write did not put the
    # session on the ride's day (a hard constraint on that day, say), neither
    # stays, and the plan and the ride are as they were.
    async with db.begin_nested():
        committed = await plan_pipeline.commit_plan(
            db, user, moved, base_plan=plan, source=SOURCE
        )
        matched = await resolve_manual_match(
            db,
            user.id,
            planned_date=ride.activity_date,
            strava_activity_id=ride.strava_activity_id,
            plan=committed.plan,
            planned_slot=offer.slot,
            external_activity_id=ride.external_activity_id,
        )
        if matched is None:
            raise OfferGone(ride.activity_date)
    return matched


async def dismiss(db: AsyncSession, ride: models.RideMetric) -> models.RideMetric:
    """The athlete said no: this ride offers no move again."""
    ride.moved_session_dismissed = True
    await db.flush()
    return ride
