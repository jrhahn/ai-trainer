"""A generated recovery week keeps to its target, by code (ai-trainer-ops#445).

A new plan got one rewrite when its recovery week was too long, and what came
back was stored, however long. And a writer told only the Monday a week starts on
can end it before its weekend.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

import crud
import models
import schemas
from domain.athlete_states import KIND_FEVER, StatedState
from domain.passwords import hash_password
from services import (
    ai_service,
    illness_guard,
    plan_context,
    plan_generation,
    plan_pipeline,
    plan_priors,
    plan_translations,
    prompts,
    rest_days,
    season_plan,
    session_structure,
)
from services import recovery_week_limit as limit
from services.dates import annotate_plan_days, app_today, plan_window_calendar
from services.long_sessions import LongSession
from services.plan_priors import PRIOR_RECOVERY_WEEK
from tests.conftest import TestSessionLocal

TODAY = date(2027, 6, 3)  # a Thursday
MONDAY = date(2027, 6, 7)
SUNDAY = MONDAY + timedelta(days=6)
SIX_HOURS = {MONDAY: (4.5, 6.0)}
RIDE_LIMIT = {MONDAY: (LongSession("cycling", 0, 95, 95, at_most=True),)}


def _day(offset: int, minutes: int, kind: str = "endurance", **extra) -> dict:
    return {
        "date": (MONDAY + timedelta(days=offset)).isoformat(),
        "workoutType": kind if minutes else "rest",
        "title": f"Session {offset}",
        "description": f"Ride for {minutes} minutes in Zone 2.",
        "durationMinutes": minutes,
        **extra,
    }


def _week(*minutes: int) -> list[dict]:
    return [_day(offset, length) for offset, length in enumerate(minutes)]


def _held(
    plan, *, targets=SIX_HOURS, long=None, closed=(), today=TODAY, last=600, hard=1
):
    # The week before is as long as it was ridden: no lower limit from it.
    before = [_day(offset, 150) for offset in range(-4, 0)]
    loads = plan_priors.recovery_week_loads(
        [*before, *plan] if today < MONDAY else plan, today, targets, {}, last
    )
    return limit.within_limits(
        plan,
        loads,
        long or {},
        today=today,
        closed=set(closed),
        hard_sessions=hard,
    )


def _minutes(plan) -> list[int]:
    return [d["durationMinutes"] for d in plan]


# --- The week -------------------------------------------------------------------


def test_the_longest_rides_give_the_most_and_the_week_reaches_its_limit():
    plan = [
        _day(0, 50, "strength", sport="strength"),
        *_week(0, 60, 80, 0, 90, 150, 180)[1:],
    ]

    held, reasons = _held(plan)

    after = _minutes(held)
    assert 350 <= sum(after) <= 360
    # Gym work is not touched while rides can give, and the long day stays the longest.
    assert after[0] == 50
    assert after[6] == max(after) > after[5] > after[2]
    given_up = [b - a for b, a in zip(_minutes(plan), after)]
    assert given_up[6] == max(given_up)
    assert min(m for m in after if m) >= limit.EASY_FLOOR_MINUTES
    assert set(reasons.values()) == {limit.SHORTER_REASON}
    assert held[3] is plan[3]


def test_a_week_inside_its_target_and_a_load_week_stay_as_written():
    plan = _week(0, 60, 0, 60, 60, 90, 100)

    assert _held(plan) == (plan, {})
    # Ten minutes over are rounding, as for the check.
    assert _held(_week(0, 60, 0, 60, 60, 90, 100), targets={MONDAY: (4, 6)})[1] == {}
    long = _week(0, 90, 90, 90, 90, 180, 240)
    assert _held(long, targets={}) == (long, {})


def test_no_ride_stays_longer_than_the_weeks_limit_for_one():
    held, _ = _held(_week(0, 45, 0, 45, 0, 45, 180), long=RIDE_LIMIT)

    assert _minutes(held) == [0, 45, 0, 45, 0, 45, 95]
    # A length to reach is no limit.
    reach = {MONDAY: (LongSession("cycling", 80, 95, 110),)}
    assert _held(_week(0, 45, 0, 45, 0, 45, 180), long=reach)[1] == {}


@pytest.mark.parametrize("why", ["closed", "completed", "race", "past"])
def test_what_is_not_this_writes_to_change_stays_and_counts(why):
    plan = _week(0, 60, 60, 60, 60, 120, 180)
    today, closed = TODAY, ()
    if why == "closed":
        closed = (plan[6]["date"],)
    elif why == "completed":
        plan[6]["completed"] = True
    elif why == "race":
        plan[6]["workoutType"] = "race"
    else:
        plan = _week(0, 180, 60, 60, 60, 60, 120)
        today = MONDAY + timedelta(days=2)
    kept = 1 if why == "past" else 6

    held, _ = _held(plan, today=today, closed=closed)

    assert held[kept] is plan[kept]
    if why == "closed":
        assert sum(_minutes(held)) <= 360


def test_a_hard_session_keeps_its_steps_and_loses_the_easy_time_around_them():
    steps = [{"duration": 480, "power": 240, "rest": 240}] * 3  # 36 min
    hard = _day(
        3, 100, "threshold", description="100 min with 3 x 8 min.", intervals=steps
    )
    plan = _week(0, 50, 60, 0, 60, 60, 60)
    plan[3] = hard

    held, _ = _held(plan, targets={MONDAY: (3.0, 4.5)})

    assert held[3]["intervals"] == steps
    assert 36 + limit.AROUND_STEPS_MINUTES <= held[3]["durationMinutes"] < 100
    assert held[3]["description"] == f"{held[3]['durationMinutes']} min with 3 x 8 min."


def test_a_hard_session_goes_easy_before_any_session_goes():
    steps = [{"duration": 600, "power": 240, "rest": 300}] * 4
    plan = _week(0, 45, 45, 0, 45, 45, 0)
    plan[3] = _day(3, 90, "threshold", intervals=steps, targetPower={"low": 1})

    held, reasons = _held(plan, targets={MONDAY: (2.0, 2.5)})

    assert _minutes(held) == [0, 30, 30, 30, 30, 30, 0]
    assert held[3]["workoutType"] == "endurance"
    assert "intervals" not in held[3] and "targetPower" not in held[3]
    # It was the week's one hard session: its words do not say there is another.
    assert held[3]["description"] == limit.EASY_DESCRIPTION
    assert set(reasons.values()) == {limit.SHORTER_REASON}


def _hard_days(plan) -> list[int]:
    return [i for i, d in enumerate(plan) if limit._is_hard(d)]


def test_a_week_over_its_hours_keeps_one_hard_session_the_shortest():
    steps = [{"duration": 600, "power": 220, "rest": 300}] * 2
    plan = _week(0, 90, 60, 0, 100, 120, 120)
    for day, kind in ((1, "sweet_spot"), (2, "threshold"), (4, "tempo")):
        plan[day] = _day(
            day,
            plan[day]["durationMinutes"],
            kind,
            title=f"{kind} 2x10",
            intervals=steps,
            targetPower={"low": 210, "high": 230},
            targetHeartRate={"low": 150, "high": 165},
            keyFocusPoints=["Hold the power"],
        )

    held, reasons = _held(plan)

    assert _hard_days(held) == [2]
    assert held[2]["intervals"] == steps
    assert 350 <= sum(_minutes(held)) <= 360
    for day in (held[1], held[4]):
        assert (day["workoutType"], day["title"]) == ("endurance", "Easy ride")
        assert day["description"] == limit.EASY_INSTEAD_DESCRIPTION
        assert not {"intervals", "targetPower", "targetHeartRate"} & set(day)
        assert "keyFocusPoints" not in day
        assert reasons[(day["date"], 0)] == limit.EASY_REASON


def test_going_easy_comes_before_the_cut_and_happens_without_one_too():
    """The ride's own length has room once another one gives; it is easy all the
    same."""
    plan = _week(0, 45, 45, 0, 45, 45, 240)
    plan[1]["workoutType"] = plan[2]["workoutType"] = "tempo"

    held, _ = _held(plan)

    assert _hard_days(held) == [1]
    assert held[2]["durationMinutes"] == 45
    assert held[2]["workoutType"] == "endurance"


@pytest.mark.parametrize("why", ["closed", "completed"])
def test_a_hard_session_that_stays_is_the_weeks_one(why):
    plan = _week(0, 90, 60, 0, 90, 120, 120)
    plan[1]["workoutType"] = plan[2]["workoutType"] = "tempo"
    closed = [plan[1]["date"]] if why == "closed" else []
    if why == "completed":
        plan[1]["completed"] = True

    held, _ = _held(plan, closed=closed, targets={MONDAY: (3.0, 4.0)})

    assert _hard_days(held) == [1]
    assert held[1] is plan[1]


def test_a_race_is_no_hard_session_and_a_week_inside_its_hours_is_left_alone():
    plan = _week(0, 90, 60, 0, 90, 120, 120)
    plan[1]["workoutType"], plan[6]["workoutType"] = "tempo", "race"
    held, _ = _held(plan, targets={MONDAY: (3.0, 4.0)})
    assert held[1]["workoutType"] == "tempo" and held[6] is plan[6]

    inside = _week(0, 60, 60, 0, 60, 60, 60)
    inside[1]["workoutType"] = inside[2]["workoutType"] = "tempo"
    assert _held(inside) == (inside, {})


def test_a_session_becomes_rest_only_where_that_brings_the_week_to_its_limit():
    held, reasons = _held(_week(60, 60, 60, 60, 60, 60, 60), targets={MONDAY: (1, 1.5)})

    assert sorted(_minutes(held)) == [0, 0, 0, 0, 30, 30, 30]
    rested = [d for d in held if not d["durationMinutes"]]
    assert all(rest_days.is_rest(d) for d in rested)
    assert {d["description"] for d in rested} == {limit.REST_REASON}
    assert limit.REST_REASON in reasons.values()

    # The athlete's own four hours fill the week: resting the others would not help.
    plan = _week(60, 60, 0, 0, 0, 0, 240)
    held, reasons = _held(plan, targets={MONDAY: (1, 1.5)}, closed=[plan[6]["date"]])
    assert _minutes(held) == [30, 30, 0, 0, 0, 0, 240]
    assert set(reasons.values()) == {limit.SHORTER_REASON}


KINDS = ["rest", "recovery", "endurance", "tempo", "strength"]


@settings(max_examples=150, deadline=None)
@given(
    days=st.lists(
        st.tuples(st.sampled_from(KINDS), st.integers(20, 300)), min_size=7, max_size=7
    ),
    closed=st.sets(st.integers(0, 6), max_size=3),
    high=st.sampled_from([2.0, 3.5, 5.0, 6.5]),
)
def test_every_week_the_open_days_can_bring_inside_is_inside(days, closed, high):
    plan = [
        _day(i, 0 if kind == "rest" else minutes, kind)
        for i, (kind, minutes) in enumerate(days)
    ]
    shut = {plan[i]["date"] for i in closed}

    held, _ = _held(plan, targets={MONDAY: (high - 1, high)}, closed=shut)

    fixed = sum(d["durationMinutes"] for d in plan if d["date"] in shut)
    if fixed <= high * 60:
        assert sum(_minutes(held)) <= high * 60 + 10
    if held != plan and sum(_minutes(plan)) > high * 60 + 10:
        pinned = sum(limit._is_hard(d) for d in plan if d["date"] in shut)
        assert len(_hard_days(held)) <= max(1, pinned)
    for before, after in zip(plan, held):
        assert after["durationMinutes"] <= before["durationMinutes"]
        if before["date"] in shut:
            assert after is before
        elif after["durationMinutes"]:
            assert after["durationMinutes"] >= min(30, before["durationMinutes"])


# --- The words ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Ride for 120 minutes at 150 W.", "Ride for 70 min at 150 W."),
        ("A two-hour ride in Zone 2.", "A 70 min ride in Zone 2."),
        ("2 h 00 easy, heart rate low.", "70 min easy, heart rate low."),
        ("Eine zweistündige Ausfahrt.", "Eine 70-minütige Ausfahrt."),
        ("120-minütige Einheit, Zone 2.", "70-minütige Einheit, Zone 2."),
        ("Drink every 20 minutes.", "Drink every 20 minutes."),
        ("Stay under 2.5 hours.", "Stay under 2.5 hours."),
        # What no longer fits is replaced whole.
        ("15 min easy, 90 min steady, 15 min easy.", limit.EASY_DESCRIPTION),
        ("A long ride through the hills.", limit.EASY_DESCRIPTION),
        ("Eine lange Ausfahrt.", limit.EASY_DESCRIPTION),
        ("Cover 60 km in Zone 2.", limit.EASY_DESCRIPTION),
        ("Keep it at 28 km/h.", "Keep it at 28 km/h."),
    ],
)
def test_the_description_says_the_new_length_or_is_replaced(text, said):
    assert limit.shortened(_day(6, 120, description=text), 70)["description"] == said


def test_a_window_the_title_and_the_focus_points_follow():
    day = _day(
        6,
        135,
        title="Long Sunday ride",
        description="Ride for 120–150 min in Zone 2.",
        durationMinMinutes=120,
        durationMaxMinutes=150,
        workoutPurpose="This long ride builds endurance.",
        keyFocusPoints=["Eat after 90 minutes", "Cadence 85-95", "2 to 2.5 hours easy"],
    )

    held = schemas.canonical_plan_day(limit.shortened(day, 75))

    assert held["title"] == "Easy ride"
    assert held["description"] == "Ride for 75 min in Zone 2."
    assert held["durationMinutes"] == 75
    assert not held.get("durationMinMinutes") and not held.get("durationMaxMinutes")
    assert held["workoutPurpose"] == limit.PURPOSE
    assert held["keyFocusPoints"] == ["Cadence 85-95", "75 min easy"]


def test_shorter_gym_work_has_fewer_sets_and_says_no_other_number():
    day = _day(
        0,
        60,
        "strength",
        sport="strength",
        description="Squats, 3 sets of 8, then planks.",
        keyFocusPoints=["3 x 8 squats", "Breathe out on the way up"],
        strengthExercises=[
            {"exercise": "squat", "sets": 3, "reps": 8},
            {"exercise": "plank", "sets": 1, "reps": 1},
        ],
    )

    held = limit.shortened(day, 40)

    assert [e["sets"] for e in held["strengthExercises"]] == [2, 1]
    assert held["description"] == limit.STRENGTH_DESCRIPTION
    assert held["keyFocusPoints"] == ["Breathe out on the way up"]
    # Without sets in its words it keeps them.
    plain = limit.shortened({**day, "description": "Core for 60 minutes."}, 40)
    assert plain["description"] == "Core for 40 min."


def test_the_fixed_words_have_their_german():
    assert limit.GERMAN.items() <= plan_translations.FIXED["de"].items()


# --- Through the pipeline -------------------------------------------------------


def _next_monday() -> date:
    today = app_today()
    return today + timedelta(days=7 - today.weekday())


@pytest.fixture
def recovery_next_week(monkeypatch):
    """Next week is a recovery week of 4.5 to 6 h, one ride 95 min at most."""
    monday = _next_monday()

    async def weeks(*_args, **_kwargs):
        return [
            SimpleNamespace(
                start=monday - timedelta(days=7) + timedelta(days=7 * n),
                phase="base",
                focus="aerobic endurance",
                recovery=n == 1,
                load_week=None if n == 1 else 3,
                hours=(4.5, 6.0) if n == 1 else (8.0, 10.0),
                hard_sessions=(0, 1),
                key_session="one long ride",
                next_race=None,
                cold_start=False,
                easing_in=False,
                return_share=None,
                before_race_week=False,
                weeks_to_race=None,
                largest=False,
                light=n == 1,
                long_sessions=(LongSession("cycling", 0, 95, 95, at_most=True),)
                if n == 1
                else (LongSession("cycling", 165, 180, 195),),
            )
            for n in range(3)
        ]

    monkeypatch.setattr(plan_context, "season_weeks_for_user", weeks)
    return monday


LONG = (45, 60, 75, 45, 80, 150, 170)


def _fortnight(monday: date, week=LONG) -> list[dict]:
    today = app_today()
    days = []
    for offset in range(14):
        when = today + timedelta(days=offset)
        at = (when - monday).days
        # Load before it: the week before is no lower limit.
        minutes = week[at] if 0 <= at < 7 else 400 if when < monday else 0
        days.append(
            {
                "date": when.isoformat(),
                "workoutType": "endurance" if minutes else "rest",
                "title": f"Ride {offset}",
                "description": f"Ride for {minutes} minutes." if minutes else "Rest.",
                "durationMinutes": minutes,
            }
        )
    return days


async def _rider(db, **fields) -> models.User:
    user = models.User(
        email="recovery-limit@example.com",
        name="Rider",
        hashed_password=hash_password("Str0ng!Pass"),
        current_ftp=240,
        **fields,
    )
    db.add(user)
    await db.flush()
    # Rides of the weeks before on every weekend: long-ride days by habit.
    monday = _next_monday() - timedelta(days=7)
    for back in range(1, 7):
        for day in (5, 6):
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=95_000 + 10 * back + day,
                    activity_date=(
                        monday - timedelta(weeks=back) + timedelta(days=day)
                    ).isoformat(),
                    sport_type="Ride",
                    duration_seconds=170 * 60,
                )
            )
    await db.flush()
    return user


async def _stored(db, user, monday: date) -> list[dict]:
    plan = (await crud.get_training_plan(db, user.id)).plan
    last = monday + timedelta(days=6)
    return [d for d in plan if str(monday) <= d["date"] <= str(last)]


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["generate", "history_rebuild"])
@pytest.mark.parametrize("trains", [None, ["tuesday", "thursday", "saturday"]])
async def test_a_rebuild_that_stays_too_long_is_stored_inside_the_limit(
    monkeypatch, recovery_next_week, source, trains
):
    monday = recovery_next_week
    calls = []

    async def chat(_provider, _system, user_msg, **_kwargs):
        calls.append(user_msg)
        return json.dumps({"plan": _fortnight(monday)})

    monkeypatch.setattr(ai_service, "_chat", chat)
    async with TestSessionLocal() as db:
        rider = await _rider(db, training_days=trains)
        await db.commit()
        user = await crud.get_user_by_id(db, rider.id)
        await plan_generation.rebuild_plan(db, user, None, source=source)
        week = await _stored(db, user, monday)

    # One rewrite, as before; the code does the rest, after the training-day moves.
    assert len(calls) == 2
    assert sum(_minutes(week)) <= 370
    assert max(_minutes(week)) <= 105
    if trains:
        weekdays = {
            date.fromisoformat(d["date"]).strftime("%A").lower()
            for d in week
            if d["durationMinutes"]
        }
        assert weekdays <= set(trains)
    for day in week:
        assert PRIOR_RECOVERY_WEEK not in day.get("priorNotes", [])
        if stated := re.search(r"for (\d+) min", day["description"]):
            assert int(stated[1]) == day["durationMinutes"]
    # Each date in the order carries its week, the recovery week's Sunday too.
    sunday = monday + timedelta(days=6)
    line = next(x for x in calls[0].splitlines() if x.startswith(f"- {sunday} "))
    assert line.endswith("base, recovery week")


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["threshold", "endurance"])
async def test_a_hard_ride_made_easy_gets_the_watts_of_an_easy_one(
    recovery_next_week, kind
):
    monday = recovery_next_week
    plan = _fortnight(monday)
    for day in plan:
        if day["date"] in {str(monday + timedelta(days=n)) for n in (1, 4)}:
            day.update(
                workoutType=kind,
                title="Steps 2x10",
                description="2 x 10 min at 230 W.",
                intervals=[{"duration": 600, "power": 230, "rest": 300}] * 2,
            )
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await plan_pipeline.commit_plan(db, user, plan, base_plan=[], source="generate")
        week = await _stored(db, user, monday)

    assert [week[n]["workoutType"] for n in (1, 4)] == [kind, "endurance"]
    easy = week[4]
    # 55 to 75 % of 240 W, on the app's own grid.
    assert easy["targetPower"] == next(
        d["targetPower"] for d in week if d["title"].startswith("Ride")
    )
    assert not easy.get("intervals")
    assert easy["title"] == "Easy ride"
    assert easy["description"] == limit.EASY_INSTEAD_DESCRIPTION


@pytest.mark.asyncio
async def test_pinned_agreed_and_asked_days_stay_and_the_others_give(
    monkeypatch, recovery_next_week
):
    monday = recovery_next_week
    pinned, agreed, asked = (monday + timedelta(days=n) for n in (1, 2, 5))
    standing = _fortnight(monday, (0, 65, 70, 0, 0, 0, 0))
    for day in standing:
        if day["date"] == pinned.isoformat():
            day["source"] = "user"
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await crud.upsert_training_plan(db, user.id, standing)
        db.add(
            models.PlanCommitment(
                user_id=user.id,
                start_date=agreed.isoformat(),
                end_date=agreed.isoformat(),
                text="Wednesday stays as it is.",
            )
        )
        db.add(
            models.AthleteAvailabilityConstraint(
                user_id=user.id,
                constraint_type="required_workout",
                constraint_date=asked.isoformat(),
                required_workout={
                    "workoutType": "endurance",
                    "minDurationMinutes": 120,
                },
            )
        )
        await db.flush()
        await plan_pipeline.commit_plan(
            db, user, _fortnight(monday), base_plan=standing, source="generate"
        )
        week = _minutes(await _stored(db, user, monday))

    assert (week[1], week[2], week[5]) == (65, 70, 150)
    assert sum(week) <= 370


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["coach_chat", "nightly_maintenance"])
async def test_a_single_change_is_not_overruled(recovery_next_week, source):
    """The athlete asks for three hours on the recovery Sunday and gets them."""
    monday = recovery_next_week
    standing = _fortnight(monday, (0, 60, 60, 0, 60, 80, 80))
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await crud.upsert_training_plan(db, user.id, standing)
        await plan_pipeline.commit_plan_updates(
            db,
            user,
            [
                {
                    "date": (monday + timedelta(days=6)).isoformat(),
                    "workoutType": "endurance",
                    "title": "Sunday ride",
                    "durationMinutes": 180,
                }
            ],
            base_plan=standing,
            source=source,
        )
        week = _minutes(await _stored(db, user, monday))

    assert week == [0, 60, 60, 0, 60, 80, 180]


@pytest.mark.asyncio
async def test_a_failed_read_costs_the_limit_and_not_the_plan(
    monkeypatch, recovery_next_week
):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("no rides today")

    monkeypatch.setattr(plan_context, "prior_inputs", broken)
    monday = recovery_next_week
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await plan_pipeline.commit_plan(
            db, user, _fortnight(monday), base_plan=[], source="generate"
        )
        assert len(await _stored(db, user, monday)) == 7


# --- Which week a day is in -----------------------------------------------------

LABELS = {
    MONDAY - timedelta(days=7): "base, load week 3 of 3",
    MONDAY: "base, recovery week",
}


def test_each_day_of_the_calendar_and_the_plan_names_its_week():
    calendar = plan_window_calendar(TODAY, 14, ["monday"], LABELS).splitlines()[1:]

    assert calendar[3] == (
        "- 2027-06-06 (Sunday, weekend): no training day, rest; base, load week 3 of 3"
    )
    assert calendar[4] == "- 2027-06-07 (Monday): training day; base, recovery week"
    assert calendar[10].endswith("; base, recovery week")
    # The week after has no label here.
    assert calendar[11] == "- 2027-06-14 (Monday): training day"
    alone = plan_window_calendar(MONDAY, 1, None, LABELS)
    assert alone.endswith("- 2027-06-07 (Monday): base, recovery week")

    shown = annotate_plan_days(_week(60, 0, 0, 0, 0, 0, 60), TODAY, LABELS)
    assert {d["trainingWeek"] for d in shown} == {"base, recovery week"}
    assert "trainingWeek" not in annotate_plan_days(_week(60), TODAY)[0]


def test_a_label_copied_back_by_a_writer_is_not_stored():
    day = schemas.canonical_plan_day(_day(0, 60, trainingWeek="base, recovery week"))
    assert "trainingWeek" not in day


def test_the_adaptation_shows_the_week_of_each_day_and_date():
    text = prompts.adapt_plan_user(
        {"name": "Rider"}, str(TODAY), [], _week(60), week_labels=LABELS
    )
    assert '"trainingWeek": "base, recovery week"' in text
    assert f"- {SUNDAY} (Sunday, weekend): base, recovery week" in text


@pytest.mark.asyncio
async def test_the_chat_shows_the_week_of_each_day(monkeypatch):
    seen = {}
    build = ai_service.ask_trainer_system_sections

    def sections(profile, today, past, ahead, *args, **kwargs):
        seen.update(past=past, ahead=ahead)
        return build(profile, today, past, ahead, *args, **kwargs)

    async def chat(*_args, **_kwargs):
        return json.dumps({"response": "Fine.", "planUpdates": None})

    monkeypatch.setattr(ai_service, "ask_trainer_system_sections", sections)
    monkeypatch.setattr(ai_service, "_chat_history", chat)
    monkeypatch.setattr(ai_service, "app_today", lambda **_kwargs: TODAY)
    plan = [_day(-5, 60), _day(-1, 60), _day(0, 60)]
    await ai_service.ask_trainer("Hi", plan, {"name": "Rider"}, week_labels=LABELS)

    assert [d.get("trainingWeek") for d in [*seen["past"], *seen["ahead"]]] == [
        "base, load week 3 of 3",
        "base, load week 3 of 3",
        "base, recovery week",
    ]


@pytest.mark.asyncio
async def test_the_chat_and_the_nightly_run_get_the_labels(recovery_next_week):
    monday = recovery_next_week
    async with TestSessionLocal() as db:
        user = await _rider(db)
        context = await plan_context.plan_writer_context(db, user.id, [])

    assert context.week_labels[monday] == "base, recovery week"
    span = f"from Monday {monday} to Sunday {monday + timedelta(days=6)}"
    assert f"- Week {span}: base, recovery week." in context.coherence


def test_the_check_names_both_ends_of_the_week():
    (found,) = [
        d
        for d in plan_priors.find_prior_departures(
            _week(0, 90, 90, 90, 90, 90, 90), MONDAY, recovery_weeks=SIX_HOURS
        )
        if d.prior == PRIOR_RECOVERY_WEEK
    ]
    assert "from Monday 2027-06-07 to Sunday 2027-06-13 is a recovery" in (
        found.statement
    )
    assert season_plan.week_labels([]) == {}


# --- Beside a fever's way back (ai-trainer-ops#446) -------------------------------


@pytest.mark.parametrize(
    "words",
    [
        illness_guard.PROVISIONAL_DESCRIPTION,
        illness_guard.RETURN_DESCRIPTION,
        illness_guard.EASY_DESCRIPTION,
        illness_guard.MONO_DESCRIPTION,
    ],
)
def test_a_session_an_illness_eased_keeps_its_words(words):
    """The way back is found again by these words when the athlete is well."""
    focus = list(illness_guard.RETURN_FOCUS)
    eased = _day(0, 90, "recovery", description=words, keyFocusPoints=focus)

    cut = limit.shortened(eased, 40)

    assert (cut["durationMinutes"], cut["description"]) == (40, words)
    assert cut["keyFocusPoints"] == focus


@pytest.mark.asyncio
async def test_a_fever_s_easy_days_in_a_recovery_week_keep_the_fever_s_words(
    recovery_next_week,
):
    monday = recovery_next_week
    plan = _fortnight(monday, (170,) * 7)
    for day in plan:
        if day["durationMinutes"] == 170:
            day.update(
                workoutType="threshold",
                description="2 x 10 min at 230 W.",
                intervals=[{"duration": 600, "power": 230, "rest": 300}] * 2,
            )
    async with TestSessionLocal() as db:
        user = await _rider(db)
        # Gone by the Sunday before: every day of the week is an easy one.
        fever = StatedState(
            KIND_FEVER,
            monday - timedelta(days=7),
            monday - timedelta(days=1),
            said_on=app_today(),
        )
        await crud.record_state(db, user.id, fever, app_today())
        await plan_pipeline.commit_plan(db, user, plan, base_plan=[], source="generate")
        week = await _stored(db, user, monday)
        rows = (
            await db.scalars(
                select(models.PlanDayHistory).where(
                    models.PlanDayHistory.user_id == user.id,
                    models.PlanDayHistory.applied.is_(True),
                )
            )
        ).all()

    minutes = _minutes(week)
    # Short for the fever, and shorter still for the week: it follows one of rest.
    assert max(minutes[:3]) <= 45 and max(minutes) <= 105 and sum(minutes) <= 280
    assert not any(d.get("intervals") for d in week)
    words = {illness_guard.PROVISIONAL_DESCRIPTION, illness_guard.RETURN_DESCRIPTION}
    assert {d["description"] for d in week} == words
    why = {row.date: row.reason for row in rows}
    assert {why[d["date"]] for d in week} == words


# --- Beside the fixed words of a session that had none (ai-trainer-ops#451) -------


def test_the_fixed_words_of_a_long_ride_go_when_it_is_long_no_more():
    ride = session_structure.completed(_day(0, 170, description=""), 240)
    assert ride["description"] == session_structure.EASY_LONG

    assert limit.shortened(ride, 125)["description"] == session_structure.EASY_LONG
    assert limit.shortened(ride, 90)["description"] == limit.EASY_DESCRIPTION


@pytest.mark.parametrize("kind", ["tempo", "sweet_spot", "threshold", "vo2max"])
def test_the_fixed_blocks_still_fit_the_session_when_it_is_shortened(kind):
    day = _day(0, 90, kind, description="Hard.")
    session = session_structure.completed(day, 240)
    floor = limit._floor(session)

    cut = limit.shortened(session, floor)

    assert floor < 90
    assert cut["description"] == session["description"]
    assert cut["intervals"] == session["intervals"]
    assert session_structure.missing(cut) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("feverish", [False, True])
async def test_no_blocks_are_filled_into_a_session_the_plan_makes_easy(
    monkeypatch, recovery_next_week, feverish
):
    """The writer leaves hard sessions without blocks, twice. They get the fixed
    ones, and what the week or a fever then makes easy loses them again."""
    monday = recovery_next_week
    plan = _fortnight(monday, (80,) * 7)
    for day in plan:
        if day["durationMinutes"] == 80:
            day.update(
                workoutType="threshold",
                title="Hard ride",
                description="Threshold intervals at 216-250 W.",
            )

    async def chat(_provider, _system, _user_msg, **_kwargs):
        return json.dumps({"plan": plan})

    monkeypatch.setattr(ai_service, "_chat", chat)
    async with TestSessionLocal() as db:
        rider = await _rider(db)
        if feverish:
            fever = StatedState(
                KIND_FEVER,
                monday - timedelta(days=7),
                monday - timedelta(days=1),
                said_on=app_today(),
            )
            await crud.record_state(db, rider.id, fever, app_today())
        await db.commit()
        user = await crud.get_user_by_id(db, rider.id)
        await plan_generation.rebuild_plan(db, user, None, source="history_rebuild")
        week = await _stored(db, user, monday)

    hard = [d for d in week if limit._is_hard(d)]
    assert len(hard) == (0 if feverish else 1)
    for day in hard:
        assert day["intervals"] and session_structure.missing(day) is None
    easy = [d for d in week if d["durationMinutes"] and d not in hard]
    assert easy
    for day in easy:
        assert not day.get("intervals")
        assert day["description"] in {
            limit.EASY_INSTEAD_DESCRIPTION,
            illness_guard.PROVISIONAL_DESCRIPTION,
            illness_guard.RETURN_DESCRIPTION,
        }
        assert session_structure.missing(day) is None
