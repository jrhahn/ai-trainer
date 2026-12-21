"""A session ridden on another day than planned (ai-trainer-ops#391 C6).

On 16.12. the athlete rode Wednesday's session on Tuesday, a rest day. The ride
stayed unmatched and unrated, and Wednesday kept the session as open. The rules
here are pure (``domain.moved_session``); the offer and the move it makes are
tested through the API in ``test_moved_session_api_391.py``.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from domain import moved_session, plan_compliance
from domain.moved_session import NearbySession

TUESDAY = "2026-12-15"
WEDNESDAY = "2026-12-16"
THURSDAY = "2026-12-17"
MONDAY = "2026-12-14"


def _ride(minutes: int = 120, *, power: int | None = 170, sport: str = "Ride"):
    return SimpleNamespace(
        duration_seconds=minutes * 60,
        normalized_power_w=power,
        avg_power_w=power,
        intensity_factor=None,
        tss=None,
        avg_heart_rate_bpm=None,
        distance_km=None,
        sport_type=sport,
        activity_name="Ride",
    )


def _endurance(when: str = WEDNESDAY, minutes: int = 120, **extra) -> dict:
    return {
        "date": when,
        "slot": 0,
        "workoutType": "endurance",
        "title": "Endurance ride",
        "durationMinutes": minutes,
        "targetPower": {"low": 150, "high": 190},
        **extra,
    }


def _rest(when: str) -> dict:
    return {"date": when, "slot": 0, "workoutType": "rest", "title": "Rest day"}


def test_the_ride_of_the_reported_day_is_wednesdays_session():
    offer = moved_session.moved_session_for(
        _ride(),
        fits_own_day=False,
        nearby=[NearbySession(WEDNESDAY, 0, _endurance())],
    )
    assert offer is not None
    assert (offer.date, offer.slot) == (WEDNESDAY, 0)
    assert offer.label == plan_compliance.AS_PLANNED
    assert offer.score == 100


def test_a_ride_that_fits_its_own_day_offers_nothing():
    assert (
        moved_session.moved_session_for(
            _ride(),
            fits_own_day=True,
            nearby=[NearbySession(WEDNESDAY, 0, _endurance())],
        )
        is None
    )


def test_a_ride_that_only_resembles_the_session_offers_nothing():
    # Half the planned time reads "Very different": that is no move, that is a
    # short ride.
    assert (
        moved_session.moved_session_for(
            _ride(60),
            fits_own_day=False,
            nearby=[NearbySession(WEDNESDAY, 0, _endurance())],
        )
        is None
    )


def test_close_to_plan_is_the_lowest_level_that_counts():
    # 15 % over on the clock and within the watts: "Close to plan".
    offer = moved_session.moved_session_for(
        _ride(150),
        fits_own_day=False,
        nearby=[NearbySession(WEDNESDAY, 0, _endurance(minutes=120))],
    )
    assert offer is not None
    assert offer.label == plan_compliance.CLOSE_TO_PLAN
    assert moved_session.fits(plan_compliance.CLOSE_TO_PLAN_MIN_SCORE)
    assert not moved_session.fits(plan_compliance.CLOSE_TO_PLAN_MIN_SCORE - 1)
    assert not moved_session.fits(None)


def test_rest_recovery_gym_and_unspecified_days_are_not_recognisable():
    recovery = {**_endurance(), "workoutType": "recovery", "durationMinutes": 120}
    strength = {
        "date": WEDNESDAY,
        "workoutType": "strength",
        "title": "Gym",
        "durationMinutes": 60,
    }
    unspecified = {"date": WEDNESDAY, "workoutType": "endurance", "title": "Ride"}
    for session in (_rest(WEDNESDAY), recovery, strength, unspecified):
        assert not moved_session.is_distinct_session(session)
        assert (
            moved_session.moved_session_for(
                _ride(),
                fits_own_day=False,
                nearby=[NearbySession(WEDNESDAY, 0, session)],
            )
            is None
        )
    assert moved_session.is_distinct_session(_endurance())


def test_the_best_fit_wins_and_a_tie_goes_to_the_nearer_day():
    long_thursday = _endurance(THURSDAY, minutes=180)
    offer = moved_session.moved_session_for(
        _ride(180),
        fits_own_day=False,
        nearby=[
            NearbySession(WEDNESDAY, 0, _endurance()),
            NearbySession(THURSDAY, 0, long_thursday),
        ],
    )
    assert offer is not None and offer.date == THURSDAY

    tie = moved_session.moved_session_for(
        _ride(),
        fits_own_day=False,
        nearby=[
            NearbySession(WEDNESDAY, 0, _endurance()),
            NearbySession(MONDAY, 0, _endurance(MONDAY)),
        ],
    )
    assert tie is not None and tie.date == WEDNESDAY


def test_on_terrain_the_watts_are_not_judged():
    # An MTB ride far below the session's watts still is the session: on
    # terrain only the clock counts (ai-trainer-ops#391 C3).
    session = _endurance()
    road = _ride(power=90)
    assert (
        moved_session.moved_session_for(
            road, fits_own_day=False, nearby=[NearbySession(WEDNESDAY, 0, session)]
        )
        is None
    )
    mtb = _ride(power=90, sport="MountainBikeRide")
    offer = moved_session.moved_session_for(
        mtb, fits_own_day=False, nearby=[NearbySession(WEDNESDAY, 0, session)]
    )
    assert offer is not None and offer.label == plan_compliance.AS_PLANNED


def test_the_nearby_days_are_the_next_the_previous_and_the_one_after():
    assert moved_session.nearby_dates(TUESDAY) == [
        (1, WEDNESDAY),
        (-1, MONDAY),
        (2, THURSDAY),
    ]


def test_only_a_ride_of_the_last_week_offers_a_move():
    today = date(2026, 12, 21)
    assert moved_session.within_offer_age("2026-12-21", today)
    assert moved_session.within_offer_age("2026-12-14", today)
    assert not moved_session.within_offer_age("2026-12-13", today)
    assert not moved_session.within_offer_age("2026-12-22", today)
    assert not moved_session.within_offer_age("not a date", today)


def _free(when: str) -> dict:
    return {"date": when, "slot": 0, "workoutType": "rest", "title": "Free"}


def test_a_rest_day_and_the_session_trade_places():
    plan = [
        _endurance(MONDAY, title="Monday"),
        _rest(TUESDAY),
        _endurance(WEDNESDAY),
        _endurance(THURSDAY, title="Thursday"),
    ]
    moved = moved_session.plan_with_session_moved(
        plan,
        ride_date=TUESDAY,
        from_date=WEDNESDAY,
        from_slot=0,
        vacated_day=_free(WEDNESDAY),
    )
    by_date = {d["date"]: d for d in moved}
    assert by_date[TUESDAY]["title"] == "Endurance ride"
    assert by_date[TUESDAY]["completed"] is True
    assert by_date[WEDNESDAY]["workoutType"] == "rest"
    assert by_date[WEDNESDAY]["title"] == "Rest day"
    # Nothing else moves.
    assert by_date[MONDAY] == plan[0]
    assert by_date[THURSDAY] == plan[3]
    assert [d["date"] for d in moved] == [MONDAY, TUESDAY, WEDNESDAY, THURSDAY]


def test_a_session_the_athlete_did_not_ride_goes_to_the_free_day():
    tempo = {
        "date": TUESDAY,
        "slot": 0,
        "workoutType": "tempo",
        "title": "Tempo",
        "durationMinutes": 60,
        "completed": True,
        "feedback": {"notes": "x"},
        "source": "user",
    }
    moved = moved_session.plan_with_session_moved(
        [tempo, _endurance(WEDNESDAY, source="generate")],
        ride_date=TUESDAY,
        from_date=WEDNESDAY,
        from_slot=0,
        vacated_day=_free(WEDNESDAY),
    )
    by_date = {d["date"]: d for d in moved}
    assert by_date[WEDNESDAY]["title"] == "Tempo"
    # The tick belonged to the date the ride was matched on, not to the tempo.
    for key in ("completed", "feedback", "source"):
        assert key not in by_date[WEDNESDAY]
    assert "source" not in by_date[TUESDAY]
    assert by_date[TUESDAY]["completed"] is True


def test_a_day_without_a_row_leaves_a_rest_row_behind():
    moved = moved_session.plan_with_session_moved(
        [_endurance(WEDNESDAY)],
        ride_date=TUESDAY,
        from_date=WEDNESDAY,
        from_slot=0,
        vacated_day=_free("ignored"),
    )
    assert moved == [
        {**_endurance(TUESDAY), "completed": True},
        _free(WEDNESDAY),
    ]


def test_only_the_named_slot_moves():
    evening = {**_endurance(WEDNESDAY, title="Evening"), "slot": 1}
    moved = moved_session.plan_with_session_moved(
        [_rest(TUESDAY), evening],
        ride_date=TUESDAY,
        from_date=WEDNESDAY,
        from_slot=1,
        vacated_day=_free(WEDNESDAY),
    )
    titles = {(d["date"], d["slot"]): d["title"] for d in moved}
    assert titles == {(TUESDAY, 1): "Evening", (WEDNESDAY, 0): "Rest day"}


def test_an_unreadable_slot_is_the_single_session():
    assert moved_session._slot(None) == 0
    assert moved_session._slot("x") == 0
    assert moved_session._slot(True) == 0
    assert moved_session._slot(-3) == 0
    assert moved_session._slot("2") == 2
