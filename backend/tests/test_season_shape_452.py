"""The shape of a season towards a race (ai-trainer-ops#452).

The rhythm was counted from the start, so a recovery week could stand right before
the taper; the peak phase cut the volume for six weeks; the hours stood still inside
a block and from block to block; and the long ride stayed at two thirds of the race.
The seasons here are played forward without a model (``scripts/periodisation_sim``).
All athletes are made up.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from functools import cache
from types import SimpleNamespace

import pytest

import models
from domain.passwords import hash_password
from scripts import periodisation_sim as sim
from services import long_sessions, plan_context, plan_priors, season_plan
from services.dates import app_today
from services.long_sessions import LongSession
from services.training_phase import (
    LOADING_WEEKS_BEFORE_RECOVERY,
    PEAK,
    TAPER,
    TRANSITION,
    load_rhythm,
    weeks_to_race,
)
from tests.conftest import TestSessionLocal

RACE = sim.RACE_DAY
WITH_LENGTH = replace(sim.WITH_RACE, race_minutes=(240,))


@cache
def _season(athlete: sim.Athlete, position: float = 0.5) -> list[sim.Week]:
    return sim.simulate(replace(athlete, position=position), every_day=False)


def _racing(weeks: int, **fields) -> sim.Athlete:
    race = sim.START + timedelta(weeks=weeks, days=-1)
    return replace(
        sim.STEADY, races=(race,), race_minutes=(240,), weeks=weeks, **fields
    )


def _out(week: sim.Week, race: date = RACE) -> int:
    return weeks_to_race(week.target.start, race)


def _load(weeks: list[sim.Week]) -> list[sim.Week]:
    return [w for w in weeks if w.target.load_week is not None]


# --- 1. The rhythm is counted back from the race ------------------------------


@pytest.mark.parametrize(
    ("race", "monday"),
    [
        (date(2027, 4, 18), date(2027, 4, 12)),  # Sunday
        (date(2027, 4, 15), date(2027, 4, 12)),  # Thursday
        (date(2027, 4, 14), date(2027, 4, 5)),  # Wednesday: the days before it
        (date(2027, 4, 12), date(2027, 4, 5)),  # Monday
    ],
)
def test_race_week_is_the_week_with_the_days_before_the_race(race, monday):
    assert weeks_to_race(monday, race) == 0
    assert weeks_to_race(monday - timedelta(weeks=3), race) == 3


@pytest.mark.parametrize("weeks", range(5, 24))
def test_every_build_up_ends_in_load_weeks_with_the_largest_last(weeks):
    athlete = _racing(weeks)
    season = _season(athlete)
    race = athlete.races[0]
    last = {_out(w, race): w for w in season}
    assert not any(last[n].target.recovery for n in (0, 1, 2, 3))
    assert last[2].target.largest and last[1].target.before_race_week
    for w in season:
        if _out(w, race) >= 2:
            assert w.ridden_hours <= last[2].ridden_hours + 0.25


@pytest.mark.parametrize("weeks", range(5, 24))
def test_no_block_is_longer_than_three_load_weeks(weeks):
    """The rider comes from fourteen load weeks, so the first week may ease."""
    run = 0
    for w in _season(_racing(weeks)):
        run = run + 1 if w.target.load_week is not None else 0
        assert run <= LOADING_WEEKS_BEFORE_RECOVERY


def test_the_week_before_race_week_and_race_week_come_down_in_two_steps():
    weeks = {_out(w): w for w in _season(WITH_LENGTH) if w.target.start <= RACE}
    largest = weeks[2].ridden_hours
    assert 0.72 <= weeks[1].ridden_hours / largest <= 0.88
    assert 0.42 <= weeks[0].ridden_hours / largest <= 0.58
    assert weeks[0].target.phase == TAPER
    assert weeks[0].target.key_session == "short race-pace openers"
    # The hard sessions stay allowed in both weeks: only the volume comes down.
    assert weeks[1].target.hard_sessions[1] >= 1
    assert weeks[0].target.hard_sessions[1] >= 1


def test_without_a_race_every_fourth_week_is_a_recovery_week():
    light = [w.number for w in _season(sim.STEADY) if w.target.recovery]
    assert light == [1, 5, 9, 13]


# --- 2. Peak is no cut in volume ----------------------------------------------


def test_the_peak_holds_the_volume_and_race_morning_is_fitter_than_the_start():
    weeks = _season(WITH_LENGTH)
    peak = [w for w in _load(weeks) if w.target.phase == PEAK]
    earlier = [w.ridden_hours for w in _load(weeks) if w.target.phase != PEAK]
    assert peak and min(w.ridden_hours for w in peak) >= max(earlier) - 0.5
    race_week = next(w for w in weeks if w.target.phase == TAPER)
    assert race_week.ctl > weeks[0].ctl
    assert race_week.tsb > 0


# --- 3. The long ride towards the length of the race --------------------------


def test_the_long_ride_reaches_the_share_of_the_race_in_the_largest_week():
    weeks = {_out(w): w for w in _season(WITH_LENGTH) if w.target.start <= RACE}
    longest = max(weeks.values(), key=lambda w: w.longest)
    assert longest is weeks[2]
    assert 0.8 <= longest.longest / 240 <= 0.85
    lengths = [w.longest for w in _load(list(weeks.values()))]
    assert max(b - a for a, b in zip(lengths, lengths[1:])) <= 30
    assert weeks[1].longest <= 0.75 * longest.longest


def test_riding_the_top_of_the_window_does_not_push_the_goal_up():
    """Three hours and a quarter became 3:45 for a race of four hours, a step with
    every block."""

    def top_of_the_window(week, athlete):
        rides = tuple(replace(t, minutes=t.high) for t in week.long_sessions)
        return sim.write_week(replace(week, long_sessions=rides), athlete)

    athlete = replace(_racing(14), stated=10.0, history=(9.0,) * 14)
    weeks = sim.simulate(
        athlete, writer=top_of_the_window, repair=False, every_day=False
    )
    assert max(w.longest for w in _load(weeks)) == 195 + 15


def test_an_athlete_who_goes_well_beyond_a_cap_keeps_the_length():
    assert long_sessions._kept(240, 225, 15) == 225
    assert long_sessions._kept(255, 225, 15) == 255


def test_after_a_block_of_two_load_weeks_the_next_long_ride_starts_higher():
    lengths = [
        long_sessions._load_week_minutes("cycling", 150, [90, 135, 150, 105], number)
        for number in (1, 2)
    ]
    assert lengths == [150, 165]


def _long_rides(athlete_minutes, **fields) -> list[LongSession]:
    """The peak's long rides for a race in six weeks, from three hours."""
    rows = sim._history(replace(sim.STEADY, history=(10.0,) * 14))
    for row in rows:
        when = date.fromisoformat(row.activity_date)
        if when.weekday() == 5:
            row.duration_seconds = 180 * 60
    race = sim.START + timedelta(weeks=6, days=-1)
    hours = fields.pop("hours", 12)
    weeks = season_plan.season_weeks(
        sim.START,
        [race],
        rows,
        weekly_hours=hours,
        athlete=long_sessions.Athlete(races=((race, athlete_minutes),), **fields),
    )
    return [
        w.long_sessions[0]
        for w in weeks
        if w.load_week and w.long_sessions and w.next_race
    ]


def test_a_race_of_unknown_length_holds_the_ride_and_has_the_coach_ask():
    rides = _long_rides(None)
    assert rides and max(r.minutes for r in rides) == 180
    held = [r for r in rides if r.held_by == long_sessions.HELD_BY_UNKNOWN_RACE]
    assert held
    assert "ask the athlete for the time they expect" in season_plan.long_session_line(
        held[0]
    )


def test_a_short_race_asks_for_no_longer_ride_than_there_is():
    assert max(r.minutes for r in _long_rides(120)) == 180


def test_a_long_race_is_built_towards_within_the_other_limits():
    free = max(r.minutes for r in _long_rides(300, level="advanced"))
    assert free > 180
    # The level, the hours and the athlete's own word each hold it lower.
    assert max(r.high for r in _long_rides(600, level="beginner")) == 180
    assert max(r.minutes for r in _long_rides(600, hours=7)) <= 0.45 * 12 * 60
    limits = {sim.START + timedelta(weeks=n): 120 for n in range(12)}
    assert max(r.high for r in _long_rides(600, limits=limits)) == 120
    injured = {sim.START + timedelta(days=n) for n in range(60)}
    assert max(r.minutes for r in _long_rides(600, injured_days=injured)) == 180


def test_a_longer_race_behind_a_short_one_still_counts():
    first, second = sim.START + timedelta(days=41), sim.START + timedelta(days=69)
    athlete = long_sessions.Athlete(races=((first, 90), (second, 300)))
    monday = sim.START + timedelta(weeks=1)
    assert long_sessions._race_length(athlete, monday) == (240, False)


def test_a_long_run_is_not_scaled_to_the_race():
    def runs(minutes):
        rows = [
            SimpleNamespace(
                activity_date=(sim.START - timedelta(weeks=ago, days=-day)).isoformat(),
                duration_seconds=length * 60,
                sport_type="Run",
                tss=None,
            )
            for ago in range(1, 13)
            for day, length in ((1, 50), (3, 50), (5, 80))
        ]
        race = sim.START + timedelta(weeks=9, days=-1)
        weeks = season_plan.season_weeks(
            sim.START,
            [race],
            rows,
            weekly_hours=6,
            athlete=long_sessions.Athlete(
                sports=("running",), races=((race, minutes),) if minutes else ()
            ),
        )
        return [t for w in weeks for t in w.long_sessions if t.sport == "running"]

    assert runs(300) == runs(None)
    assert max(r.minutes for r in runs(300)) <= 80 + 2 * long_sessions.RUN_STEP_MINUTES


# --- 4. The hours step up -----------------------------------------------------


ROOM = replace(sim.STEADY, name="5 h of 8 h", history=(5.0,) * 14)


def test_the_hours_rise_inside_a_block_and_from_block_to_block():
    blocks: list[list[float]] = [[]]
    for w in _season(ROOM):
        if w.target.recovery:
            blocks.append([])
        elif w.target.load_week:
            blocks[-1].append(w.ridden_hours)
    blocks = [block for block in blocks if len(block) == 3]
    assert len(blocks) >= 3
    assert all(block[2] >= block[0] for block in blocks)
    assert any(block[2] > block[0] for block in blocks)
    assert [b[2] for b in blocks] == sorted(b[2] for b in blocks)
    assert blocks[-1][2] > blocks[0][2]
    assert blocks[-1][2] <= ROOM.stated


@pytest.mark.parametrize("position", [0.5, 1.0])
def test_stated_hours_are_never_passed(position):
    athlete = replace(ROOM, weeks=30)
    assert all(w.target.hours[1] <= 8.0 for w in _season(athlete, position))


@pytest.mark.parametrize("ridden", [5.0, 7.0, 10.5])
def test_without_stated_hours_the_top_of_the_target_has_a_ceiling(ridden):
    athlete = replace(sim.STEADY, stated=None, history=(ridden,) * 14, weeks=26)
    ceiling = ridden * (1 + season_plan.UNSTATED_GROWTH)
    tops = [w.target.hours[1] for w in _season(athlete, 1.0)]
    assert max(tops) <= ceiling + 0.25
    assert max(tops) > ridden


def test_who_rides_more_than_the_ceiling_keeps_their_level():
    """Months at 6 h, then four weeks at 9 h: nobody is sent back to 7 h."""
    history = (6.0,) * 10 + (9.0, 9.0, 9.0, 6.0)
    rows = sim._history(replace(sim.STEADY, history=history))
    weeks = season_plan.season_weeks(sim.START, [], rows)
    first = next(w for w in weeks if w.load_week)
    assert first.hours[1] == pytest.approx(9.0, abs=0.5)


@pytest.mark.parametrize("weeks", [12, 20])
@pytest.mark.parametrize("position", [0.5, 1.0])
def test_no_target_passes_the_ramp_prior(weeks, position):
    ridden = list(sim.STEADY.history)
    for w in _season(_racing(weeks), position):
        average = sum(ridden[-4:]) / 4
        if average >= plan_priors.RAMP_MIN_BASELINE_HOURS:
            limit = plan_priors.RAMP_RATIO_MAX * (average + 0.05)
            assert w.target.hours[1] <= limit
        ridden.append(w.ridden_hours)


# --- 5. Recovery weeks --------------------------------------------------------


@pytest.mark.parametrize("ridden", [4.0, 5.5, 7.0, 9.0, 12.0])
@pytest.mark.parametrize("position", [0.0, 0.5, 1.0])
def test_a_recovery_week_is_clearly_lighter_and_counts_as_one(ridden, position):
    athlete = replace(sim.STEADY, stated=None, history=(ridden,) * 14)
    weeks = _season(athlete, position)
    for before, w in zip(weeks[3:], weeks[4:]):
        if w.target.recovery:
            assert not before.target.recovery
            assert 0.55 <= w.target.hours[1] / before.ridden_hours <= 0.75


def test_a_week_at_the_top_of_the_recovery_target_and_its_slack_is_a_light_week():
    """Not recognised, the athlete would be asked for a second one."""
    rows = sim._history(replace(sim.STEADY, history=(8.0,) * 13 + (6.1,)))
    assert load_rhythm(rows, sim.START).loading_weeks == 0


# --- Seasons that must stay sensible ------------------------------------------


def test_a_race_far_away_leaves_the_rhythm_alone():
    far = replace(sim.STEADY, races=(sim.START + timedelta(weeks=60),))
    recovery = [w.target.recovery for w in _season(far)]
    assert recovery == [w.target.recovery for w in _season(sim.STEADY)]


def test_a_race_after_a_race_gets_a_recovery_week_first_and_no_endless_taper():
    second = RACE + timedelta(weeks=5)
    athlete = replace(
        sim.WITH_RACE, races=(RACE, second), race_minutes=(240, 240), weeks=25
    )
    weeks = [w for w in _season(athlete) if w.target.start > RACE]
    assert weeks[0].target.recovery
    assert [w.target.load_week is not None for w in weeks[1:3]] == [True, True]
    assert weeks[2].target.largest
    assert weeks[3].target.before_race_week and weeks[4].target.phase == TAPER


def test_an_illness_inside_a_block_costs_no_second_recovery_week():
    athlete = replace(WITH_LENGTH, off_weeks=frozenset({8}))
    weeks = _season(athlete)
    recovery = [w.target.recovery for w in weeks]
    assert not any(a and b for a, b in zip(recovery, recovery[1:]))
    # The first week back asks for less than the last one before it.
    assert weeks[9].target.hours[1] < weeks[7].target.hours[1]
    assert next(w for w in weeks if _out(w) == 2).target.largest


def test_a_new_athlete_with_a_race_stays_inside_the_stated_hours():
    athlete = _racing(12, stated=6.0)
    weeks = _season(replace(athlete, history=(0.0,) * 14))
    assert weeks[0].target.cold_start
    assert weeks[0].target.hard_sessions[1] <= 1
    assert all(w.target.hours[1] <= 6.0 for w in weeks)
    assert not any(w.target.recovery for w in weeks if _out(w, athlete.races[0]) <= 2)


# --- What the prompt and the stored goals see ---------------------------------


def test_the_two_weeks_are_named_and_their_goals_are_written_anew():
    weeks = {_out(w): w.target for w in _season(WITH_LENGTH) if w.target.start <= RACE}
    assert season_plan.week_label(weeks[2]) == "peak, the largest week before the race"
    assert "the lighter week before race week" in season_plan.week_summary(weeks[1])
    prints = {season_plan.fingerprint(weeks[n]) for n in (1, 2, 3)}
    assert len(prints) == 3


def test_one_value_is_not_written_as_a_range():
    assert season_plan._hours_label((5.0, 5.0)) == "5 h"
    assert season_plan._hours_label((7.0, 8.0)) == "7-8 h"


@pytest.mark.asyncio
async def test_the_calendar_gives_the_bike_races_with_their_lengths():
    today = app_today()
    days = [today + timedelta(weeks=n) for n in (6, 8, 10)]
    async with TestSessionLocal() as db:
        user = models.User(
            email="season-shape@example.com",
            name="Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            race_date=days[2].isoformat(),
        )
        db.add(user)
        await db.flush()
        for day, minutes, discipline in (
            (days[0], 240, None),
            (days[1], 110, "run_road"),
        ):
            db.add(
                models.RaceEvent(
                    user_id=user.id,
                    date=day.isoformat(),
                    name="Race",
                    duration_minutes=minutes,
                    discipline=discipline,
                )
            )
        await db.flush()
        athlete = await plan_context._long_session_athlete(db, user, today)
    # The profile's date has no length; a running race is no ride to build to.
    assert athlete.races == ((days[0], 240), (days[2], None))


def test_the_transition_after_the_race_is_as_it_was():
    after = [w for w in _season(WITH_LENGTH) if w.target.start > RACE]
    assert after and all(w.target.phase == TRANSITION for w in after)
