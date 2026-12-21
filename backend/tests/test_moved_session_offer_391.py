"""Which rides offer a moved session, ride by ride (ai-trainer-ops#391 C6).

``services.moved_session.offer_for`` decides from the plan and the rides
around the ride's day; these cases keep a move from taking a session another
ride claimed, or one the athlete already answered for.
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from services import moved_session
from services.ride_matching import MATCH_AUTO, MATCH_MANUAL, MATCH_UNMATCHED

TODAY = date(2026, 12, 21)
D = (TODAY - timedelta(days=1)).isoformat()
NEXT = TODAY.isoformat()


def _ride(ride_id: int = 1, *, when: str = D, status: str = MATCH_UNMATCHED, **extra):
    fields = {
        "id": ride_id,
        "activity_date": when,
        "plan_match_status": status,
        "duration_seconds": 7200,
        "normalized_power_w": None,
        "avg_power_w": None,
        "intensity_factor": None,
        "tss": 80.0,
        "avg_heart_rate_bpm": None,
        "distance_km": None,
        "sport_type": "Ride",
        "activity_source": "strava",
        "external_activity_id": str(ride_id),
        "matched_plan_date": None,
        "matched_plan_slot": None,
        "label_override": None,
        "match_label": None,
        "moved_session_dismissed": False,
    }
    fields.update(extra)
    return SimpleNamespace(**fields)


def _endurance(when: str = NEXT, **extra) -> dict:
    return {
        "date": when,
        "slot": 0,
        "workoutType": "endurance",
        "title": "Endurance ride",
        "durationMinutes": 120,
        **extra,
    }


def _rest(when: str = D) -> dict:
    return {"date": when, "slot": 0, "workoutType": "rest", "durationMinutes": 0}


def _offer(ride, plan, rides=None):
    return moved_session.offer_for(ride, plan, rides or [ride], TODAY)


def test_the_plain_case_offers():
    offer = _offer(_ride(), [_rest(), _endurance()])
    assert offer is not None and offer.date == NEXT


def test_a_ride_the_athlete_answered_for_offers_nothing():
    plan = [_rest(), _endurance()]
    assert _offer(_ride(moved_session_dismissed=True), plan) is None
    assert _offer(_ride(status=MATCH_MANUAL), plan) is None
    assert _offer(_ride(status="ambiguous"), plan) is None
    logged = _ride(activity_source="logged", external_activity_id="logged:x#0")
    assert _offer(logged, plan) is None


@pytest.mark.asyncio
async def test_no_plan_offers_nothing():
    assert _offer(_ride(), None) is None
    user = SimpleNamespace(id="u", timezone_name=None)
    assert await moved_session.offers_for_rides(None, user, [_ride()], None) == {}


def test_a_two_session_day_is_left_alone():
    own = [_rest(), {**_endurance(D), "slot": 1}]
    assert _offer(_ride(), [*own, _endurance()]) is None
    nearby = [_endurance(), {**_endurance(), "slot": 1, "title": "Evening"}]
    assert _offer(_ride(), [_rest(), *nearby]) is None


def test_a_session_on_the_rides_day_that_is_done_or_taken_stays():
    done = {**_endurance(D, title="Gym", workoutType="strength"), "completed": True}
    assert _offer(_ride(), [done, _endurance()]) is None
    gym = _endurance(D, title="Gym", workoutType="strength")
    other = _ride(2, status=MATCH_AUTO, matched_plan_date=D, matched_plan_slot=0)
    assert _offer(_ride(), [gym, _endurance()], [_ride(), other]) is None
    # Nobody rode the gym session: it may go to the free day.
    assert _offer(_ride(), [gym, _endurance()]) is not None


def test_the_other_half_of_a_split_session_offers_nothing():
    ride = _ride(status=MATCH_AUTO, matched_plan_date=D, matched_plan_slot=0)
    half = _ride(2, status=MATCH_AUTO, matched_plan_date=D, matched_plan_slot=0)
    plan = [_endurance(D, durationMinutes=45, title="Short"), _endurance()]
    assert _offer(ride, plan, [ride, half]) is None
    assert _offer(ride, plan, [ride]) is not None


def test_a_coach_label_that_fits_counts_as_the_own_day():
    plan = [_endurance(D, durationMinutes=45, title="Short"), _endurance()]
    ride = _ride(
        status=MATCH_AUTO,
        matched_plan_date=D,
        matched_plan_slot=0,
        match_label="Very different",
        label_override="As planned",
    )
    assert _offer(ride, plan) is None


def test_a_nearby_session_that_is_done_taken_or_another_sport_is_not_offered():
    assert _offer(_ride(), [_rest(), _endurance(completed=True)]) is None
    run = _endurance(sport="running", workoutType="endurance")
    assert _offer(_ride(), [_rest(), run]) is None
    rider = _ride(2, when=NEXT, status=MATCH_MANUAL, matched_plan_date=NEXT)
    assert _offer(_ride(), [_rest(), _endurance()], [_ride(), rider]) is None
    # A day holding a rest row beside the session is not a plain session day.
    assert _offer(_ride(), [_rest(), _endurance(), {**_rest(NEXT), "slot": 1}]) is None


def test_the_card_names_what_moves_in_exchange():
    gym = _endurance(D, title="Gym", workoutType="strength")
    ride = _ride()
    offer = _offer(ride, [gym, _endurance()])
    shown = moved_session.offer_schema(offer, ride, [gym, _endurance()])
    assert shown.swapped_title == "Gym"
    assert shown.from_date == NEXT
    rest_day = moved_session.offer_schema(
        _offer(ride, [_rest(), _endurance()]), ride, [_rest(), _endurance()]
    )
    assert rest_day.swapped_title is None
    assert moved_session.offer_schema(None, ride, []) is None
