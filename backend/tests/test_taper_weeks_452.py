"""The two lighter weeks before a race keep to their target, by code
(ai-trainer-ops#452).

The limit held recovery weeks only (ai-trainer-ops#445). With the recovery week
before the taper gone, a writer that ignored the targets sent the athlete to the
start more tired than before.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

import crud
import models
from domain.athlete_states import KIND_FEVER, StatedState
from scripts import periodisation_sim as sim
from services import (
    ai_service,
    chat_capture,
    coach_chat,
    history_review,
    illness_guard,
    illness_return,
    plan_generation,
    plan_pipeline,
    plan_priors,
    plan_translations,
    season_plan,
    session_structure,
)
from services import recovery_week_limit as limit
from services.dates import app_today
from services.plan_priors import PRIOR_RECOVERY_WEEK, PRIOR_TAPER_WEEK
from tests.conftest import TestSessionLocal
from tests.test_history_review_306 import FORTNIGHT, THURSDAY
from tests.test_recovery_week_limit_445 import (
    MONDAY,
    TODAY,
    _day,
    _fortnight,
    _minutes,
    _next_monday,
    _rider,
    _stored,
    _week,
)

RACE_WEEK = {MONDAY: (3.5, 4.0)}
TAPER = limit.TAPER
# The week before is a load week: no lower limit from it.
LOAD_BEFORE = [_day(offset, 150) for offset in range(-4, 0)]


def _held(plan, *, targets=RACE_WEEK, closed=(), hard=2):
    loads = plan_priors.recovery_week_loads(
        [*LOAD_BEFORE, *plan], TODAY, targets, {}, 600
    )
    return limit.within_limits(
        plan,
        loads,
        {},
        today=TODAY,
        closed=set(closed),
        hard_sessions=hard,
        words=TAPER,
    )


STEPS = [{"duration": 180, "power": 260, "rest": 120}] * 4


def _short(offset: int, minutes: int = 45) -> dict:
    return _day(
        offset, minutes, "threshold", description="4 x 3 min hard.", intervals=STEPS
    )


# --- The week -------------------------------------------------------------------


def test_the_easy_rides_give_and_the_short_efforts_stay_as_they_are():
    plan = [
        _day(0, 0),
        _short(1),
        _day(2, 100),
        _short(3),
        _day(4, 90),
        _day(5, 60),
        _day(6, 240, "race"),
    ]

    held, reasons = _held(plan)

    assert held[1] is plan[1] and held[3] is plan[3]
    assert held[6] is plan[6]
    # The race is no training: 4 h are for the days before it.
    assert sum(_minutes(held)[:6]) <= 4 * 60 + 10
    assert set(reasons.values()) <= {TAPER.shorter, TAPER.rest}
    assert {d["workoutPurpose"] for d in held if "workoutPurpose" in d} <= {
        TAPER.purpose,
        TAPER.rest,
    }


def test_a_long_hard_session_gives_only_after_the_easy_ones_and_stays_hard():
    plan = [_short(1, 120), _day(2, 60), _short(3, 120), _day(5, 60)]

    held, _ = _held(plan)

    assert [d["workoutType"] for d in held if d["durationMinutes"]].count(
        "threshold"
    ) == 2
    assert held[0]["intervals"] == STEPS
    assert _minutes(held)[1] <= 30 and _minutes(held)[3] <= 30
    assert min(_minutes(held)[0], _minutes(held)[2]) >= limit.EASY_FLOOR_MINUTES


def test_a_third_hard_session_goes_easy_and_says_why():
    plan = [_short(n, 60 + n) for n in (1, 2, 3, 4)] + [_day(5, 90)]

    held, reasons = _held(plan)

    easy = [
        d for d in held if d["workoutType"] == "endurance" and d["date"][-2:] < "12"
    ]
    assert len(easy) == 2
    assert {d["description"] for d in easy} == {TAPER.easy_instead}
    assert TAPER.easy in reasons.values()


def test_a_day_the_athlete_set_stays_and_counts():
    plan = _week(0, 90, 0, 90, 0, 150, 0)
    pinned = plan[5]["date"]

    held, reasons = _held(plan, closed={pinned})

    assert held[5] is plan[5]
    assert sum(_minutes(held)) <= 4 * 60 + 10
    assert (pinned, 0) not in reasons


@settings(max_examples=60, deadline=None)
@given(
    days=st.lists(
        st.tuples(st.integers(20, 240), st.booleans()), min_size=1, max_size=7
    ),
    high=st.integers(4, 16),
)
def test_no_short_hard_session_is_ever_touched(days, high):
    plan = [
        _short(n, minutes) if hard else _day(n, minutes)
        for n, (minutes, hard) in enumerate(days)
    ]
    held, _ = _held(plan, targets={MONDAY: (0, high / 2)}, hard=7)
    assert sum(_minutes(held)) <= sum(_minutes(plan))
    for before, after in zip(plan, held):
        if before["workoutType"] == "threshold":
            assert after["workoutType"] == "threshold"
            if before["durationMinutes"] <= limit.EASY_FLOOR_MINUTES:
                assert after is before


# --- What it says ---------------------------------------------------------------


def test_no_word_of_it_calls_the_week_a_recovery_week():
    german = [limit.GERMAN[text] for text in limit.TAPER_GERMAN]
    said = " ".join([*limit.TAPER_GERMAN, *german]).lower()
    assert "recovery" not in said and "erholung" not in said
    assert "race" in said and "rennen" in said
    assert set(limit.TAPER_GERMAN) <= set(plan_translations.FIXED["de"])


def test_the_fixed_words_of_a_long_ride_go_when_it_is_long_no_more():
    ride = session_structure.completed(_day(0, 170, description=""), 240)
    assert ride["description"] == session_structure.EASY_LONG
    cut = limit.shortened(ride, 60, TAPER)
    assert cut["description"] == TAPER.easy_description
    assert cut["workoutPurpose"] == TAPER.purpose


def test_the_message_after_a_rebuild_names_the_race_as_the_reason():
    weeks = frozenset({date(2027, 1, 4)})
    german = history_review.message(FORTNIGHT, THURSDAY, "German", taper_weeks=weeks)
    english = history_review.message(FORTNIGHT, THURSDAY, "English", taper_weeks=weeks)
    assert "statt Tempo (weniger Training vor dem Rennen)" in german
    assert "instead of tempo (less training before the race)" in english
    assert "Erholungswoche" not in german and "recovery week" not in english


def test_the_check_names_the_week_and_what_stays():
    plan = [*LOAD_BEFORE, *_week(0, 90, 90, 90, 90, 90, 90)]
    found = plan_priors.find_prior_departures(plan, TODAY, taper_weeks=RACE_WEEK)
    (week,) = [d for d in found if d.prior == PRIOR_TAPER_WEEK]
    assert "one of the two lighter weeks before the race" in week.statement
    assert "recovery" not in week.statement
    assert week.week_hours == (9.0, 4.0)
    assert not [d for d in found if d.prior == PRIOR_RECOVERY_WEEK]


def test_the_note_under_a_reply_speaks_of_the_race():
    plan = [*LOAD_BEFORE, *_week(0, 90, 90, 90, 90, 90, 90)]
    found = plan_priors.find_prior_departures(plan, TODAY, taper_weeks=RACE_WEEK)
    weeks = tuple(d for d in found if d.prior == PRIOR_TAPER_WEEK)
    findings = ai_service._Findings([], [], [], None, recovery_weeks=weeks)
    for language, words in (
        ("German", "leichte Woche vor dem Rennen"),
        ("English", "lighter week before the race"),
    ):
        notes = ai_service._findings_notes(findings, language)
        assert any(words in note["text"] for note in notes)


# --- Which weeks ----------------------------------------------------------------


def _targets(*races: date, today=sim.START) -> dict:
    weeks = season_plan.season_weeks(
        today, list(races), sim._history(sim.STEADY), weekly_hours=8
    )
    return season_plan.taper_targets(weeks)


def test_the_two_weeks_before_the_race_are_held_and_no_other():
    race = sim.START + timedelta(weeks=8, days=-1)
    found = _targets(race)
    assert list(found) == [sim.START + timedelta(weeks=n) for n in (6, 7)]
    before, race_week = found.values()
    assert before[1] <= 0.85 * 8 and race_week[1] <= 0.55 * 8
    assert _targets() == {}


# --- Several races: the level holds ---------------------------------------------


@pytest.mark.parametrize("every", [1, 2, 3, 4])
def test_races_every_few_weeks_do_not_take_the_level_with_them(every):
    """7.5 h a week had become 2 to 3 h after four months of racing."""
    races = tuple(sim.START + timedelta(weeks=n, days=-1) for n in range(6, 25, every))
    days = {race.isoformat() for race in races}

    def writer(week, athlete):
        plan = sim.write_week(week, athlete)
        for day in plan:
            if day["date"] in days:
                day.update(workoutType="race", durationMinutes=120)
        return plan

    athlete = replace(sim.STEADY, races=races, weeks=22)
    weeks = sim.simulate(athlete, writer=writer, repair=False, every_day=False)
    tops: dict = {}
    for week in weeks:
        if week.target.weeks_to_race is not None:
            tops.setdefault(week.target.weeks_to_race, []).append(week.target.hours[1])
    for left in (0, 1, 2):
        assert tops[left][-1] >= tops[left][0] - 1.0
    assert all(week.target.hours[1] <= 8.0 for week in weeks)


def test_the_weeks_before_a_break_do_not_set_the_level_after_it():
    """8 h a week in summer, little since the autumn, and a race near."""
    monday = sim.START
    weekly = {monday - timedelta(weeks=n): 8.0 for n in range(20, 30)}
    weekly |= {monday - timedelta(weeks=n): 3.0 for n in range(1, 6)}

    def level(raced):
        return season_plan._level_between_races(weekly, monday, raced, 8.0)

    assert level([]) == 3.0
    assert level([monday - timedelta(days=1)]) == 3.0
    # Races in every week there is: nothing to read but the usual week.
    always = [monday - timedelta(weeks=n, days=1) for n in range(60)]
    assert level(always) == 8.0


# --- Through the pipeline -------------------------------------------------------


async def _racer(db, race: date) -> models.User:
    user = await _rider(db)
    db.add(
        models.RaceEvent(
            user_id=user.id,
            date=race.isoformat(),
            name="Race",
            duration_minutes=240,
        )
    )
    await db.flush()
    return user


def _with_race(monday: date) -> list[dict]:
    plan = _fortnight(monday, (60, 45, 120, 45, 100, 60, 240))
    for day in plan:
        at = (date.fromisoformat(day["date"]) - monday).days
        if at in (1, 3):
            day.update(
                workoutType="threshold",
                description="4 x 3 min hard.",
                intervals=STEPS,
            )
        if at == 6:
            day.update(workoutType="race", title="Race")
    return plan


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["generate", "history_rebuild"])
async def test_a_race_week_that_stays_too_long_is_stored_inside_its_target(
    monkeypatch, source
):
    monday = _next_monday()

    async def chat(_provider, _system, _user_msg, **_kwargs):
        return json.dumps({"plan": _with_race(monday)})

    monkeypatch.setattr(ai_service, "_chat", chat)
    async with TestSessionLocal() as db:
        rider = await _racer(db, monday + timedelta(days=6))
        await db.commit()
        user = await crud.get_user_by_id(db, rider.id)
        await plan_generation.rebuild_plan(db, user, None, source=source)
        week = await _stored(db, user, monday)
        reasons = {
            row.date: row.reason
            for row in await db.scalars(
                select(models.PlanDayHistory).where(
                    models.PlanDayHistory.user_id == user.id,
                    models.PlanDayHistory.applied.is_(True),
                )
            )
        }

    # 5.7 h a week ridden: about half of it, the race not counted.
    assert sum(_minutes(week)[:6]) <= 3 * 60 + 10
    assert week[6]["workoutType"] == "race" and week[6]["durationMinutes"] == 240
    assert [week[n]["durationMinutes"] for n in (1, 3)] == [45, 45]
    assert [week[n]["workoutType"] for n in (1, 3)] == ["threshold"] * 2
    assert not any(PRIOR_TAPER_WEEK in d.get("priorNotes", []) for d in week)
    changed = {reasons[week[n]["date"]] for n in (0, 2, 4, 5)}
    assert changed & {TAPER.shorter, TAPER.rest}
    assert not changed & {limit.SHORTER_REASON, limit.REST_REASON}


@pytest.mark.asyncio
async def test_the_athletes_own_change_in_race_week_stays():
    monday = _next_monday()
    async with TestSessionLocal() as db:
        user = await _racer(db, monday + timedelta(days=6))
        await plan_pipeline.commit_plan(
            db, user, _with_race(monday), base_plan=[], source="user_edit"
        )
        week = await _stored(db, user, monday)
    assert _minutes(week) == [60, 45, 120, 45, 100, 60, 240]


def _all_long(monday: date) -> list[dict]:
    """A race week of long rides: far over its target of about 3 h."""
    plan = _fortnight(monday, (170,) * 6 + (240,))
    for day in plan:
        if day["date"] == str(monday + timedelta(days=6)):
            day.update(workoutType="race", title="Race")
    return plan


async def _reasons(db, user) -> dict[str, str]:
    """The last reason the plan history holds for each day."""
    rows = await db.scalars(
        select(models.PlanDayHistory)
        .where(
            models.PlanDayHistory.user_id == user.id,
            models.PlanDayHistory.applied.is_(True),
        )
        .order_by(models.PlanDayHistory.recorded_at)
    )
    return {row.date: row.reason for row in rows}


@pytest.mark.asyncio
async def test_a_fever_s_reason_wins_in_race_week():
    """The limit shortens the easy days after a fever further: the history and the
    words still name the fever."""
    monday = _next_monday()
    async with TestSessionLocal() as db:
        user = await _racer(db, monday + timedelta(days=6))
        fever = StatedState(
            KIND_FEVER,
            monday - timedelta(days=7),
            monday - timedelta(days=1),
            said_on=app_today(),
        )
        await crud.record_state(db, user.id, fever, app_today())
        await plan_pipeline.commit_plan(
            db, user, _all_long(monday), base_plan=[], source="generate"
        )
        week = (await _stored(db, user, monday))[:6]
        why = await _reasons(db, user)

    words = {illness_guard.PROVISIONAL_DESCRIPTION, illness_guard.RETURN_DESCRIPTION}
    # The first three sessions are the ones the fever makes short.
    trained = [d for d in week[:3] if d["durationMinutes"]]
    # Shorter than the fever alone made them, so the limit was at work.
    assert trained and sum(_minutes(week)) <= 3 * 60 + 10
    assert {d["description"] for d in trained} <= words
    assert {why[d["date"]] for d in trained} <= words


# --- An illness taken back ------------------------------------------------------


async def _ill_and_taken_back(db, plan: list[dict], monday: date):
    """A fever rests the stored ``plan``, then the athlete was never ill."""
    user = await _racer(db, monday + timedelta(days=6))
    await crud.upsert_training_plan(db, user.id, plan)
    fever = StatedState(KIND_FEVER, app_today(), None, said_on=app_today())
    row = await crud.record_state(db, user.id, fever, app_today())
    held = await plan_pipeline.commit_plan(
        db, user, plan, base_plan=plan, source="illness_hold"
    )
    _, recorded_at = await crud.retract_illness(db, user.id, app_today())
    assert row is not None
    stored, restored = await chat_capture.restore_withdrawn_illness(
        db, user, held.plan, recorded_at, None
    )
    return user, held.plan, stored, restored


@pytest.mark.asyncio
async def test_sessions_an_illness_gives_back_keep_race_week_light():
    monday = _next_monday()
    async with TestSessionLocal() as db:
        user, held, stored, restored = await _ill_and_taken_back(
            db, _all_long(monday), monday
        )
        week = (await _stored(db, user, monday))[:6]
        why = await _reasons(db, user)

    def total(plan):
        days = {str(monday + timedelta(days=n)) for n in range(6)}
        return sum(d["durationMinutes"] or 0 for d in plan if d["date"] in days)

    assert total(held) < 60 < total(week) <= 3 * 60 + 10
    # Never silently: the history, the day and the reply say why.
    shorter = [d for d in week if 0 < d["durationMinutes"] < 170]
    assert shorter and {why[d["date"]] for d in shorter} == {TAPER.shorter}
    assert {d["workoutPurpose"] for d in shorter} == {TAPER.purpose}
    assert "Wochen vor deinem Rennen leicht" in coach_chat._light_week_note(
        restored, stored, True
    )
    assert "weeks before your race stay light" in coach_chat._light_week_note(
        restored, stored, False
    )


@pytest.mark.asyncio
async def test_a_race_week_inside_its_target_comes_back_whole():
    monday = _next_monday()
    plan = _fortnight(monday, (0, 60, 0, 45, 0, 45, 240))
    for day in plan:
        if day["durationMinutes"] == 240:
            day.update(workoutType="race")
        elif day["durationMinutes"] == 400:
            # This week is light as well.
            day.update(durationMinutes=60, description="Ride for 60 minutes.")
    async with TestSessionLocal() as db:
        user, held, stored, restored = await _ill_and_taken_back(db, plan, monday)
        week = await _stored(db, user, monday)

    assert _minutes(week) == [0, 60, 0, 45, 0, 45, 240]
    assert coach_chat._light_week_note(restored, stored, True) == ""


@pytest.mark.asyncio
async def test_a_race_week_nothing_came_back_to_stays_as_it_is():
    """An illness taken back shortens no week it had not touched."""
    monday = _next_monday()
    plan = _all_long(monday)
    async with TestSessionLocal() as db:
        user = await _racer(db, monday + timedelta(days=6))
        await crud.upsert_training_plan(db, user.id, plan)
        base = [{**d} for d in plan]
        today = [
            {**d, "durationMinutes": 30} if d["date"] == str(app_today()) else d
            for d in plan
        ]
        await plan_pipeline.commit_plan(
            db, user, today, base_plan=base, source="illness_return"
        )
        week = await _stored(db, user, monday)
    assert _minutes(week) == [170] * 6 + [240]


def test_a_recovery_week_s_note_names_it_and_a_day_without_a_date_costs_no_reply():
    plan = [{"title": "No date"}, {**_day(0, 60), "workoutPurpose": limit.PURPOSE}]
    restored = {(plan[1]["date"], 0): plan[1]}
    for german, words in ((True, "Erholungswoche"), (False, "recovery week")):
        assert words in coach_chat._light_week_note(restored, plan, german)
    assert coach_chat._light_week_note({("2020-01-06", 0): {}}, plan, True) == ""


@pytest.mark.parametrize("words", [TAPER, limit.RECOVERY])
def test_a_short_day_the_light_week_rested_still_comes_back(words):
    """The fever made it short, the week then had no room for it: taken back, the
    session returns, and the week is held again."""
    day = {**_day(0, 0, "rest"), "description": words.rest}
    assert illness_return._left_by_the_guard(day)
    assert not illness_return._left_by_the_guard({**day, "description": "A trip."})
