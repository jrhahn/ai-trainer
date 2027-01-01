"""A long ride grows only where its week has room for it.

The two-to-four-hour window was set from the weekday's history alone: in a
recovery week a two-hour ride became two to four hours, and two long weekend
days could pass the hours the athlete stated.
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import crud
import models
from domain import ride_terrain
from services import long_sessions, plan_context, plan_pipeline, training_phase
from tests.conftest import TestSessionLocal
from tests.test_plan_fits_the_rider_391 import _coming_weekday, _rider, _week

TODAY = date(2026, 12, 21)  # a Monday
SATURDAY = "2026-12-26"
SUNDAY = "2026-12-27"
WEEKEND = frozenset({"saturday", "sunday"})


def _ride(day: str, minutes: int = 90, **fields) -> dict:
    return {
        "date": day,
        "workoutType": "endurance",
        "title": "Endurance ride",
        "description": "Ride steady.",
        "durationMinutes": minutes,
        **fields,
    }


def _widened(plan: list[dict], **fields) -> dict[str, dict]:
    values: dict = {
        "widen": {(SATURDAY, 0), (SUNDAY, 0)},
        "days": WEEKEND,
        "window": (120, 240),
        "light_weeks": frozenset(),
        "weekly_minutes": None,
        "done_minutes": {},
        "today": TODAY,
    }
    values.update(fields)
    result = ride_terrain.with_long_ride_windows(plan, **values)
    return {day["date"]: day for day in result}


def _window(day: dict) -> tuple:
    return day.get("durationMinMinutes"), day.get("durationMaxMinutes")


def test_without_stated_hours_both_days_get_the_whole_window():
    days = _widened([_ride(SATURDAY), _ride(SUNDAY)])
    assert _window(days[SATURDAY]) == _window(days[SUNDAY]) == (120, 240)


def test_a_light_week_keeps_the_writers_length_and_the_next_one_does_not():
    later = "2027-01-02"
    days = _widened(
        [_ride(SATURDAY, 120), _ride(later, 120)],
        widen={(SATURDAY, 0), (later, 0)},
        light_weeks=frozenset({TODAY}),
    )
    assert days[SATURDAY] == _ride(SATURDAY, 120)
    assert _window(days[later]) == (120, 240)


def test_the_window_stops_at_the_stated_hours_and_saturday_goes_first():
    # Eight hours, 150 min of them on weekdays: 330 left. Saturday may take 240
    # beside Sunday's 90, which leaves Sunday no room to grow. Sunday comes
    # first in the plan, and still second in the week.
    plan = [
        _ride(SUNDAY),
        _ride(SATURDAY),
        _ride("2026-12-22", 75),
        _ride("2026-12-23", 75),
    ]
    days = _widened(plan, weekly_minutes=480)
    assert _window(days[SATURDAY]) == (120, 240)
    assert days[SUNDAY] == _ride(SUNDAY)


def test_the_room_is_rounded_down_to_the_quarter_hour():
    # 400 − 200 on Tuesday = 200 left: 195.
    days = _widened(
        [_ride(SATURDAY), _ride("2026-12-22", 200)],
        weekly_minutes=400,
    )
    assert _window(days[SATURDAY]) == (120, 195)


@pytest.mark.parametrize(
    ("weekly", "length"),
    [
        (120, 90),  # the room is the window's lower end: no window left
        (180, 180),  # no room for more than the ride already has
    ],
)
def test_a_ride_without_room_to_grow_keeps_its_length(weekly, length):
    days = _widened([_ride(SATURDAY, length)], weekly_minutes=weekly)
    assert days[SATURDAY] == _ride(SATURDAY, length)


def test_what_is_ridden_counts_and_todays_session_counts_once():
    today = date(2026, 12, 23)
    # 100 min on Monday and today's hour, already ridden as 70: 170 used, 230
    # of 400 left, 225 on the quarter hour. A ride booked on a later day than
    # today is no ride done.
    days = _widened(
        [_ride(SATURDAY), _ride(today.isoformat(), 60), _ride("2026-12-21", 300)],
        weekly_minutes=400,
        done_minutes={
            date(2026, 12, 21): 100,
            today: 70,
            date(2026, 12, 25): 500,
        },
        today=today,
    )
    assert _window(days[SATURDAY]) == (120, 225)


def test_rest_and_finished_sessions_and_unreadable_dates_take_no_room():
    plan = [
        _ride(SATURDAY),
        {"date": "2026-12-22", "workoutType": "rest", "durationMinutes": 200},
        _ride("2026-12-24", 200, completed=True),
        _ride("someday", 200),
    ]
    days = _widened(plan, weekly_minutes=240, widen={(SATURDAY, 0), ("someday", 0)})
    assert _window(days[SATURDAY]) == (120, 240)
    assert days["someday"] == _ride("someday", 200)


def _season_week(**fields) -> SimpleNamespace:
    saturday = date.fromisoformat(_coming_weekday(5))
    values = {
        "start": saturday - timedelta(days=5),
        "phase": training_phase.BASE,
        "recovery": False,
        "return_share": None,
    }
    fields.setdefault(
        "light",
        fields.get("recovery", False)
        or fields.get("return_share") is not None
        or fields.get("phase") in ("taper", "transition"),
    )
    return SimpleNamespace(**{"long_sessions": (), "hours": None, **values, **fields})


async def _saturday(monkeypatch, week, weekly_hours=None, others=()) -> dict:
    """The coming Saturday's 150 minutes as a rebuild stores them."""

    async def season_weeks(*_args, **_kwargs):
        return [week, *others]

    monkeypatch.setattr(plan_context, "season_weeks_for_user", season_weeks)
    async with TestSessionLocal() as db:
        user = await _rider(db)
        user.weekly_hours = weekly_hours
        result = await plan_pipeline.commit_plan(
            db, user, _week(), base_plan=[], source="generate"
        )
    return next(d for d in result.plan if d["date"] == _coming_weekday(5))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("week", "light"),
    [
        ({}, False),
        ({"recovery": True}, True),
        ({"return_share": 0.9}, True),
        ({"phase": training_phase.TAPER}, True),
        ({"phase": training_phase.TRANSITION}, True),
    ],
)
async def test_a_plan_write_leaves_the_long_ride_alone_in_a_light_week(
    client, auth_headers, monkeypatch, week, light
):
    saturday = await _saturday(monkeypatch, _season_week(**week))
    assert _window(saturday) == ((None, None) if light else (120, 240))
    assert saturday["durationMinutes"] == (150 if light else 180)


@pytest.mark.asyncio
async def test_a_plan_write_holds_the_long_ride_to_the_stated_hours(
    client, auth_headers, monkeypatch
):
    # Two and a half hours a week: Saturday's 150 min have no room to grow.
    saturday = await _saturday(monkeypatch, _season_week(), weekly_hours=2.5)
    assert _window(saturday) == (None, None)
    assert saturday["durationMinutes"] == 150


# --- The week's own length for the long ride (ai-trainer-ops#433) -------------


def _target(low: int = 150, high: int = 180) -> dict:
    return {"targets": {TODAY: (low, high)}}


def test_a_week_with_a_length_sets_its_longest_ride_to_it_and_only_that():
    days = _widened([_ride(SATURDAY, 90), _ride(SUNDAY, 120)], **_target())
    assert days[SATURDAY] == _ride(SATURDAY, 90)
    assert _window(days[SUNDAY]) == (150, 180)
    # Equal lengths: the first of them.
    days = _widened([_ride(SATURDAY), _ride(SUNDAY)], **_target())
    assert _window(days[SATURDAY]) == (150, 180)
    assert days[SUNDAY] == _ride(SUNDAY)


def test_a_ride_the_writer_made_longer_is_not_cut():
    days = _widened([_ride(SATURDAY, 240)], **_target())
    assert days[SATURDAY] == _ride(SATURDAY, 240)


@pytest.mark.parametrize("done", [False, True])
def test_a_week_with_its_long_day_already_gets_no_second_one(done):
    friday = date(2026, 12, 25)
    if done:
        fields = {"done_minutes": {TODAY: 150}}
        plan = [_ride(SATURDAY)]
    else:
        fields = {}
        plan = [_ride(SATURDAY), _ride(friday.isoformat(), 150)]
    assert _widened(plan, **fields, **_target())[SATURDAY] == _ride(SATURDAY)


def test_the_length_does_not_push_the_week_over_its_own_hours():
    plan = [
        _ride(SATURDAY, 120),
        _ride("2026-12-22", 90),
        _ride("2026-12-23", 90),
    ]
    room = _widened(plan, week_limits={TODAY: 345}, **_target())
    assert _window(room[SATURDAY]) == (150, 165)
    none = _widened(plan, week_limits={TODAY: 330}, **_target())
    assert none[SATURDAY] == _ride(SATURDAY, 120)


def test_a_single_length_is_no_window():
    days = _widened([_ride(SATURDAY, 60)], **_target(90, 90))
    assert days[SATURDAY] == _ride(SATURDAY, 60)


@pytest.mark.asyncio
async def test_a_plan_write_takes_the_weeks_length_not_the_habit(
    client, auth_headers, monkeypatch
):
    length = long_sessions.LongSession("cycling", 150, 165, 180)
    saturday = await _saturday(monkeypatch, _season_week(long_sessions=(length,)))
    assert _window(saturday) == (150, 180)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("phase", "light"), [(training_phase.BASE, True), (training_phase.HEALTH, False)]
)
async def test_a_week_without_a_length_among_others_is_light(
    client, auth_headers, monkeypatch, phase, light
):
    this = _season_week(phase=phase)
    length = long_sessions.LongSession("cycling", 150, 165, 180)
    after = _season_week(start=this.start + timedelta(days=7), long_sessions=(length,))
    saturday = await _saturday(monkeypatch, this, others=[after])
    assert _window(saturday) == ((None, None) if light else (120, 240))


# --- With a session moved off a day that is no training day (ai-trainer-ops#438)


async def _week_with_a_friday_ride(
    monkeypatch, minutes: dict[int, int], *, pinned=None, cap=None, **changes
) -> dict[int, dict]:
    """The week after next Saturday's as a rebuild stores it, by weekday.

    ``minutes`` are the writer's rides by weekday, rest on the others. Friday is
    no training day. ``pinned`` are the minutes of a Saturday ride the athlete set
    before, ``cap`` the most they allow that day.
    """
    saturday = date.fromisoformat(_coming_weekday(5)) + timedelta(days=7)
    monday = saturday - timedelta(days=5)
    length = long_sessions.LongSession("cycling", 150, 165, 180)
    fields = {"start": monday, "long_sessions": (length,), **changes}

    async def season_weeks(*_args, **_kwargs):
        return [_season_week(**fields)]

    monkeypatch.setattr(plan_context, "season_weeks_for_user", season_weeks)
    plan = [
        _ride((monday + timedelta(days=day)).isoformat(), minutes[day])
        if day in minutes
        else {
            "date": (monday + timedelta(days=day)).isoformat(),
            "workoutType": "rest",
            "title": "Rest",
            "durationMinutes": 0,
        }
        for day in range(7)
    ]
    days = ["tuesday", "thursday", "saturday", "sunday"]
    async with TestSessionLocal() as db:
        user = await _rider(db, training_days=days)
        user.weekly_hours = 10
        stored = []
        if pinned:
            stored = [_ride(saturday.isoformat(), pinned, source="user")]
            await crud.upsert_training_plan(db, user.id, stored)
        if cap:
            db.add(
                models.AthleteAvailabilityConstraint(
                    user_id=user.id,
                    constraint_type="max_session_minutes",
                    constraint_date=saturday.isoformat(),
                    required_workout={"maxDurationMinutes": cap},
                )
            )
        await db.flush()
        result = await plan_pipeline.commit_plan(
            db, user, plan, base_plan=stored, source="generate"
        )
    return {
        (date.fromisoformat(d["date"]) - monday).days: d
        for d in result.plan
        if d["date"] >= monday.isoformat()
    }


@pytest.mark.asyncio
async def test_a_long_ride_moved_to_saturday_gets_the_weeks_length(
    client, auth_headers, monkeypatch
):
    week = await _week_with_a_friday_ride(monkeypatch, {1: 60, 3: 60, 4: 100})
    assert week[4]["workoutType"] == "rest"
    assert _window(week[5]) == (150, 180)


@pytest.mark.asyncio
async def test_saturday_becomes_the_long_ride_when_fridays_is_cut_for_a_weekday(
    client, auth_headers, monkeypatch
):
    # Long enough on Friday, two hours at most on the Thursday it goes to.
    week = await _week_with_a_friday_ride(monkeypatch, {1: 60, 4: 160, 5: 90, 6: 45})
    assert week[4]["workoutType"] == "rest"
    assert week[3]["durationMinutes"] == 120
    assert _window(week[5]) == (150, 180)
    assert week[6]["durationMinutes"] == 45


@pytest.mark.asyncio
async def test_a_moved_ride_that_is_long_enough_stays_the_only_long_one(
    client, auth_headers, monkeypatch
):
    week = await _week_with_a_friday_ride(monkeypatch, {1: 60, 3: 60, 4: 160, 6: 90})
    assert _window(week[5]) == (150, 180)
    assert week[6]["durationMinutes"] == 90


@pytest.mark.asyncio
async def test_a_moved_ride_keeps_its_length_in_a_recovery_week(
    client, auth_headers, monkeypatch
):
    week = await _week_with_a_friday_ride(
        monkeypatch, {1: 45, 3: 45, 4: 70}, recovery=True
    )
    assert week[5]["durationMinutes"] == 70


@pytest.mark.asyncio
async def test_a_saturday_the_athlete_set_keeps_its_length_beside_a_moved_ride(
    client, auth_headers, monkeypatch
):
    # The longest of the week, so the one the week's length would go to.
    week = await _week_with_a_friday_ride(
        monkeypatch, {1: 60, 3: 60, 4: 100, 5: 130}, pinned=120
    )
    assert week[4]["workoutType"] == "rest"
    assert week[6]["durationMinutes"] == 100
    assert (week[5]["durationMinutes"], _window(week[5])) == (120, (None, None))


@pytest.mark.asyncio
async def test_the_athletes_cap_wins_over_the_length_of_a_moved_ride(
    client, auth_headers, monkeypatch
):
    week = await _week_with_a_friday_ride(monkeypatch, {1: 60, 3: 60, 4: 100}, cap=130)
    assert week[5]["workoutType"] != "rest"
    assert max(week[5]["durationMinutes"], _window(week[5])[1] or 0) <= 130
