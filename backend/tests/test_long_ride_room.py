"""A long ride grows only where its week has room for it.

The two-to-four-hour window was set from the weekday's history alone: in a
recovery week a two-hour ride became two to four hours, and two long weekend
days could pass the hours the athlete stated.
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from domain import ride_terrain
from services import plan_context, plan_pipeline, training_phase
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
    return SimpleNamespace(**{**values, **fields})


async def _saturday(monkeypatch, week, weekly_hours=None) -> dict:
    """The coming Saturday's 150 minutes as a rebuild stores them."""

    async def season_weeks(*_args, **_kwargs):
        return [week]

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
