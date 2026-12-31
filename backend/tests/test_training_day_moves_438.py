"""A session on a day that is no training day moves to a free one (ai-trainer-ops#438).

A writer can put its rides on Tuesday and Thursday for an athlete who trains on
Monday, Wednesday and the weekend, with rest on Monday and Wednesday. The
training-day guard refused the rides, the rest days stayed, and the week was
empty until Saturday.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

import crud
import models
from services import (
    ai_service,
    plan_generation,
    plan_pipeline,
    plan_translations,
    rest_days,
    training_day_moves,
)
from services.dates import app_today, plan_window_calendar
from services.plan_priors import INTENSITY_TYPES
from tests.conftest import TestSessionLocal

MONDAY = date(2027, 5, 3)
TODAY = (MONDAY - timedelta(days=3)).isoformat()
TRAINS = ["monday", "wednesday", "saturday", "sunday"]


def _day(offset: int, kind: str = "rest", minutes: int = 0, **extra) -> dict:
    return {
        "date": (MONDAY + timedelta(days=offset)).isoformat(),
        "slot": 0,
        "sport": "strength" if kind == "strength" else "cycling",
        "workoutType": kind,
        "title": f"{kind} {minutes}",
        "description": "x",
        "durationMinutes": minutes,
        **extra,
    }


def _week(*days: tuple[str, int]) -> list[dict]:
    return [_day(i, kind, minutes) for i, (kind, minutes) in enumerate(days)]


REST = ("rest", 0)


def _moved(plan: list[dict], **over) -> tuple[list[dict], dict]:
    args = {
        "training_days": TRAINS,
        "no_data_yet": False,
        "today": TODAY,
        "protected": set(),
        "closed": set(),
        "allows": lambda day: True,
        **over,
    }
    return training_day_moves.onto_training_days(plan, **args)


def _shape(plan: list[dict]) -> list[tuple[str, int]]:
    return [
        ("rest", 0)
        if rest_days.is_rest(d)
        else (d["workoutType"], d["durationMinutes"])
        for d in sorted(plan, key=lambda d: d["date"])
    ]


def test_rides_on_other_weekdays_fill_the_empty_training_days():
    plan, reasons = _moved(
        _week(
            REST,
            ("recovery", 50),
            REST,
            ("endurance", 75),
            ("recovery", 35),
            ("endurance", 115),
            ("endurance", 90),
        )
    )
    # The longest first. The third ride has no training day left.
    assert _shape(plan) == [
        ("recovery", 50),
        REST,
        ("endurance", 75),
        REST,
        REST,
        ("endurance", 115),
        ("endurance", 90),
    ]
    assert set(reasons.values()) == {training_day_moves.MOVED_REASON}


def test_a_session_already_on_its_day_stays_there():
    week = _week(("tempo", 60), REST, ("endurance", 60), REST, REST, REST, REST)
    assert _moved(week) == (week, {})


def test_a_hard_session_gets_no_hard_neighbour():
    # Friday is nearest to Saturday, but Sunday is hard: Wednesday it is.
    plan, _ = _moved(
        _week(
            ("endurance", 60), REST, REST, REST, ("threshold", 60), REST, ("tempo", 60)
        )
    )
    assert _shape(plan)[2] == ("threshold", 60)
    assert _shape(plan)[5] == REST


def test_where_only_a_day_beside_a_hard_one_is_left_the_session_goes_easy():
    plan, _ = _moved(
        _week(
            ("endurance", 60),
            REST,
            ("endurance", 50),
            REST,
            ("threshold", 60),
            REST,
            ("tempo", 60),
        )
    )
    assert _shape(plan)[5] == ("recovery", 60)
    assert plan[5]["description"] == training_day_moves.EASY_DESCRIPTION


def test_gym_work_beside_a_hard_day_is_left_out():
    plan, _ = _moved(
        _week(
            ("endurance", 60),
            REST,
            ("endurance", 50),
            REST,
            ("strength", 40),
            REST,
            ("tempo", 60),
        )
    )
    assert _shape(plan)[4:6] == [REST, REST]


def test_the_same_session_does_not_stand_twice_in_a_row():
    plan, _ = _moved(
        _week(REST, REST, REST, REST, ("endurance", 60), REST, ("endurance", 60)),
        closed={_day(0)["date"], _day(2)["date"]},
    )
    assert _shape(plan)[5] == ("recovery", 60)


@pytest.mark.parametrize(
    "why",
    [
        {"closed": {_day(0)["date"], _day(2)["date"]}},
        {"allows": lambda day: day["date"] not in {_day(0)["date"], _day(2)["date"]}},
    ],
)
def test_a_closed_day_stays_as_it_is(why):
    plan, _ = _moved(
        _week(REST, REST, REST, ("endurance", 60), REST, ("endurance", 90), REST),
        **why,
    )
    assert _shape(plan)[:5] == [REST] * 5
    assert _shape(plan)[6] == ("endurance", 60)


def test_a_protected_session_and_a_race_are_not_moved():
    week = _week(REST, ("endurance", 60), REST, ("race", 90), REST, REST, REST)
    assert _moved(week, protected={week[1]["date"]}) == (week, {})


def test_a_long_ride_goes_to_the_weekend_or_is_shortened_on_a_weekday():
    long_ride = _day(3, "endurance", 170, description="Ride 170 minutes on Thursday.")
    free = [_day(i) for i in (0, 1, 2)]
    plan, _ = _moved([*free, long_ride, _day(4), _day(5), _day(6)])
    assert _shape(plan)[5] == ("endurance", 170)

    plan, _ = _moved(
        [*free, long_ride, _day(4), _day(5, "endurance", 90), _day(6, "endurance", 91)]
    )
    assert plan[2]["durationMinutes"] == 120
    assert plan[2]["description"] == "Ride 120 min on Wednesday."


def test_a_session_that_leaves_its_day_is_no_neighbour():
    """Tuesday's and Thursday's hard rides both go: Monday and Wednesday are free."""
    plan, _ = _moved(
        _week(REST, ("tempo", 60), REST, ("threshold", 60), REST, REST, REST)
    )
    assert sum(kind in INTENSITY_TYPES for kind, _ in _shape(plan)) == 2


def test_without_data_three_days_in_a_row_stay_the_limit():
    days = ["tuesday", "wednesday", "thursday", "friday"]
    plan, _ = _moved(
        _week(
            REST,
            ("endurance", 60),
            ("endurance", 50),
            ("endurance", 40),
            REST,
            ("endurance", 70),
            REST,
        ),
        training_days=days,
        no_data_yet=True,
    )
    assert _shape(plan)[4:6] == [REST, REST]


_KINDS = st.sampled_from(["recovery", "endurance", "tempo", "threshold"])
_SLOT = st.one_of(
    st.just(REST), st.tuples(_KINDS, st.integers(4, 24).map(lambda n: n * 10))
)


@settings(max_examples=300, deadline=None)
@given(
    st.lists(_SLOT, min_size=14, max_size=14),
    st.sets(st.sampled_from([d.lower() for d in rest_days.WEEKDAYS_EN]), min_size=1),
)
def test_no_ride_is_lost_while_a_training_day_stands_empty(days, trains):
    """The guarantee, for any fortnight of rides and any training days."""
    before = _week(*days)
    moved, _ = _moved(before, training_days=sorted(trains))
    after, _ = rest_days.guard(
        moved,
        training_days=sorted(trains),
        no_data_yet=False,
        today=TODAY,
        protected=set(),
    )
    assert len({d["date"] for d in after}) == len(after) == 14
    for week in (0, 7):
        planned = sum(kind != "rest" for kind, _ in days[week : week + 7])
        kept = [d for d in after[week : week + 7] if not rest_days.is_rest(d)]
        assert len(kept) == min(planned, len(trains))
        # No hard day was put beside another by the move.
        for day in kept:
            when = date.fromisoformat(day["date"])
            original = before[(when - MONDAY).days]
            if day["workoutType"] in INTENSITY_TYPES and rest_days.is_rest(original):
                assert not any(
                    other["workoutType"] in INTENSITY_TYPES
                    for other in after
                    if abs((date.fromisoformat(other["date"]) - when).days) == 1
                )


def test_the_fixed_words_have_their_german():
    german = plan_translations.FIXED["de"]
    for text in (
        training_day_moves.MOVED_REASON,
        training_day_moves.EASY_DESCRIPTION,
        training_day_moves.EASY_TITLE,
        *training_day_moves.EASY_TITLES.values(),
    ):
        assert german[text]


def test_the_dates_in_the_prompt_say_which_are_training_days():
    calendar = plan_window_calendar(MONDAY, 6, TRAINS).splitlines()[1:]
    assert calendar[0].endswith("(Monday): training day")
    assert calendar[1].endswith("(Tuesday): no training day, rest")
    assert calendar[5].endswith("(Saturday, weekend): training day")
    assert "training day" not in plan_window_calendar(MONDAY, 6)


# --- through the real pipeline, the model's answer stubbed ---------------------


def _next_monday() -> date:
    today = app_today()
    return today + timedelta(days=7 - today.weekday())


def _answer(monday: date, week: list[tuple[str, int]]) -> list[dict]:
    """A fortnight from today: rest up to ``monday``, then ``week``."""
    today = app_today()
    first = (monday - today).days
    return [
        {
            "date": (today + timedelta(days=i)).isoformat(),
            "sport": "cycling",
            "workoutType": kind,
            "title": f"Ride {i}" if minutes else "Rest Day",
            "description": "Steady." if minutes else "Rest.",
            "durationMinutes": minutes,
        }
        for i in range(14)
        for kind, minutes in [
            week[i - first] if first <= i < first + len(week) else REST
        ]
    ]


OFF_DAYS = [
    REST,
    ("recovery", 50),
    REST,
    ("endurance", 75),
    ("recovery", 35),
    ("endurance", 115),
    ("endurance", 90),
]
STANDING = [("strength", 50), REST, ("tempo", 65), REST, REST, REST, REST]


async def _stored_week(monday: date) -> list[tuple[str, int]]:
    async with TestSessionLocal() as db:
        plan = (await db.scalar(select(models.TrainingPlan))).plan
    last = monday + timedelta(days=7)
    return _shape([d for d in plan if str(monday) <= d["date"] < str(last)])


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["generate", "history_rebuild"])
async def test_a_generated_plan_keeps_its_week(
    auth_headers, monkeypatch, source, client
):
    monday = _next_monday()

    async def chat(*_args, **_kwargs):
        return json.dumps({"plan": _answer(monday, OFF_DAYS)})

    monkeypatch.setattr(ai_service, "_chat", chat)
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        user.training_days = TRAINS
        if source == "history_rebuild":
            await crud.upsert_training_plan(db, user.id, _answer(monday, STANDING))
        await db.commit()
        user = await crud.get_user_by_id(db, user.id)
        await plan_generation.rebuild_plan(db, user, None, source=source)
        await db.commit()

    assert await _stored_week(monday) == [
        ("recovery", 50),
        REST,
        ("endurance", 75),
        REST,
        REST,
        ("endurance", 115),
        ("endurance", 90),
    ]


@pytest.mark.asyncio
async def test_the_nightly_run_keeps_a_session_it_moved_to_another_weekday(
    auth_headers, client
):
    monday = _next_monday()
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        user.training_days = TRAINS
        plan = _answer(monday, STANDING)
        await crud.upsert_training_plan(db, user.id, plan)
        await db.commit()
        wednesday, thursday = (
            (monday + timedelta(days=offset)).isoformat() for offset in (2, 3)
        )
        await plan_pipeline.commit_plan_updates(
            db,
            user,
            [
                {"date": wednesday, "workoutType": "rest", "durationMinutes": 0},
                {
                    "date": thursday,
                    "workoutType": "tempo",
                    "title": "Tempo",
                    "durationMinutes": 55,
                },
            ],
            base_plan=plan,
            source="nightly_maintenance",
        )
        await db.commit()
    assert ("tempo", 55) in await _stored_week(monday)


@pytest.mark.asyncio
async def test_a_day_the_athlete_pinned_free_is_not_filled(auth_headers, client):
    monday = _next_monday()
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        user.training_days = TRAINS
        plan = _answer(monday, [REST] * 7)
        pinned = monday.isoformat()
        for day in plan:
            if day["date"] == pinned:
                day["source"] = "user"
        await crud.upsert_training_plan(db, user.id, plan)
        await db.commit()
        await plan_pipeline.commit_plan(
            db,
            user,
            _answer(monday, OFF_DAYS),
            base_plan=plan,
            source="history_rebuild",
        )
        await db.commit()
    week = await _stored_week(monday)
    assert week[0] == REST
    assert week[2] == ("endurance", 75)
