"""Sixteen simulated weeks of the season frame, without a model (ai-trainer-ops#428).

The first half holds what is sound today. The second half is what the simulation
found broken: each is ``xfail(strict=True)``, so the change that mends one turns
its test red until the marker is taken off.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta

import pytest

from scripts import periodisation_sim as sim
from services import long_sessions, season_plan
from services.training_phase import BASE, BUILD, PEAK, TAPER, TRANSITION


def _load_runs(weeks: list[sim.Week]) -> list[int]:
    """How many weeks lie between the recovery weeks. The way back after a break
    is a ramp of its own and no block (ai-trainer-ops#431)."""
    runs, run = [], 0
    for week in weeks:
        if week.target.recovery:
            runs.append(run)
            run = 0
        elif week.target.return_share is None:
            run += 1
    return runs


@pytest.mark.parametrize("athlete", sim.ATHLETES, ids=["a", "b", "c"])
@pytest.mark.parametrize("ahead", [0, 1, 2])
def test_a_plan_on_target_has_lighter_recovery_weeks(athlete, ahead):
    """Only for a writer that keeps to the target: whether the model does is #419."""
    weeks = sim.simulate(replace(athlete, written_ahead=ahead))
    for before, week in zip(weeks, weeks[1:]):
        if week.target.recovery:
            assert not before.target.recovery
            assert week.planned_hours < before.planned_hours
            assert week.longest < before.longest


@pytest.mark.parametrize("athlete", sim.ATHLETES, ids=["a", "b", "c"])
def test_never_more_than_three_load_weeks_in_a_row(athlete):
    assert max(_load_runs(sim.simulate(athlete))) == 3


def test_without_a_race_base_turns_into_build_in_march():
    weeks = sim.simulate(sim.STEADY)
    assert {w.target.phase for w in weeks if w.target.start < date(2027, 3, 1)} == {
        BASE
    }
    assert {w.target.phase for w in weeks if w.target.start >= date(2027, 3, 1)} == {
        BUILD
    }


def test_a_race_lays_out_every_phase_once_and_in_order():
    phases = [w.target.phase for w in sim.simulate(sim.WITH_RACE)]
    order = [
        phase for i, phase in enumerate(phases) if i == 0 or phases[i - 1] != phase
    ]
    assert order == [BASE, BUILD, PEAK, TAPER, TRANSITION]


def test_the_race_week_is_about_half_of_the_week_before():
    weeks = sim.simulate(sim.WITH_RACE)
    taper = next(i for i, w in enumerate(weeks) if w.target.phase == TAPER)
    share = weeks[taper].planned_hours / weeks[taper - 1].planned_hours
    # Half, give or take the half hours the targets are rounded to.
    assert 0.4 <= share <= 2 / 3


# --- The long ride (ai-trainer-ops#433) ----------------------------------------

FOUR_HOURS = replace(sim.STEADY, name="4 h", stated=4.0, history=(3.5,) * 14)
TWELVE_HOURS = replace(sim.STEADY, name="12 h", stated=12.0, history=(10.0,) * 14)
RIDERS = [*sim.ATHLETES, FOUR_HOURS, TWELVE_HOURS]
RIDER_IDS = ["a", "b", "c", "4h", "12h"]


def _base_blocks(weeks: list[sim.Week]) -> list[list[sim.Week]]:
    blocks: list[list[sim.Week]] = [[]]
    for week in weeks:
        if week.target.recovery:
            blocks.append([])
        elif week.target.phase == BASE and week.target.return_share is None:
            blocks[-1].append(week)
    return [block for block in blocks if block]


@pytest.mark.parametrize("athlete", RIDERS, ids=RIDER_IDS)
@pytest.mark.parametrize("ahead", [0, 2])
def test_the_long_ride_rises_over_the_load_weeks_until_its_cap(athlete, ahead):
    blocks = _base_blocks(sim.simulate(replace(athlete, written_ahead=ahead)))
    assert blocks
    for block in blocks:
        for before, week in zip(block, block[1:]):
            held = sim.long_ride_target(week.target).held_by is not None
            at_floor = week.longest == long_sessions.RIDE_FLOOR_MINUTES
            assert week.longest > before.longest or held or at_floor
    # The next block starts above the last one's start, until something holds it.
    for before, block in zip(blocks, blocks[1:]):
        held = sim.long_ride_target(before[-1].target).held_by is not None
        assert block[0].longest > before[0].longest or held


@pytest.mark.parametrize("athlete", RIDERS, ids=RIDER_IDS)
@pytest.mark.parametrize("ahead", [0, 2])
def test_the_longest_ride_never_falls_in_a_recovery_week(athlete, ahead):
    weeks = sim.simulate(replace(athlete, written_ahead=ahead))
    for before, week in zip(weeks, weeks[1:]):
        if week.target.recovery:
            assert week.longest < before.longest


def test_an_eight_hour_rider_reaches_three_hours_in_the_base_phase():
    weeks = sim.simulate(replace(sim.STEADY, written_ahead=2))
    assert max(w.longest for w in weeks if w.target.phase == BASE) >= 180


def test_with_four_hours_a_week_the_hours_hold_the_long_ride():
    weeks = sim.simulate(replace(FOUR_HOURS, written_ahead=2))
    assert max(w.longest for w in weeks) <= 0.45 * 4 * 60
    assert any(
        sim.long_ride_target(w.target).held_by == long_sessions.HELD_BY_HOURS
        for w in weeks
    )


# --- Found broken -----------------------------------------------------------


@pytest.mark.xfail(strict=True, reason="ops#428: the month decides, not the athlete")
def test_an_athlete_back_from_a_break_starts_to_build_later():
    def first_build(athlete: sim.Athlete) -> date:
        return next(
            w.target.start
            for w in sim.simulate(athlete)
            if w.target.hard_sessions == season_plan.HARD_SESSIONS[BUILD]
        )

    assert first_build(sim.AFTER_BREAK) > first_build(sim.STEADY)


def test_a_longer_break_never_gives_a_bigger_first_week():
    tops = [week.hours[1] for off, week in sim.break_sweep() if off >= 1]
    assert tops == sorted(tops, reverse=True)


def test_target_hours_do_not_halve_from_one_load_week_to_the_next():
    weeks = sim.simulate(sim.AFTER_BREAK)
    for before, week in zip(weeks, weeks[1:]):
        if not before.target.recovery and not week.target.recovery:
            assert week.target.hours[1] >= 0.75 * before.target.hours[1]


def test_the_apps_own_long_ride_window_keeps_the_week_inside_its_target():
    slack = season_plan.plan_priors.STATED_HOURS_SLACK_MINUTES / 60
    for week in sim.simulate(sim.STEADY):
        assert week.planned_hours <= week.target.hours[1] + slack


@pytest.mark.xfail(strict=True, reason="ops#419, #428: a heavy one does not count")
def test_one_heavy_recovery_week_does_not_make_the_next_one_recovery_too():
    athlete = replace(sim.STEADY, recovery_hours=7.0, weeks=2)
    first, second = sim.simulate(athlete)
    assert first.target.recovery
    assert not second.target.recovery


def test_a_phase_changes_inside_a_week_only_for_the_race_itself():
    """Into the taper and into the break after the race (ai-trainer-ops#434)."""
    for week in sim.simulate(sim.WITH_RACE):
        assert {day.phase for day in week.by_day[1:]} - {week.by_day[0].phase} <= {
            TAPER,
            TRANSITION,
        }


def test_sunday_does_not_ask_the_finished_week_for_another_hard_session():
    week = next(w for w in sim.simulate(sim.WITH_RACE) if w.number == 6)
    plan = sim.write_week(week.target, sim.WITH_RACE)
    sunday = week.target.start + timedelta(days=6)
    found = season_plan.find_week_departures(plan, [week.by_day[6]], sunday)
    assert not [d for d in found if "hard session" in d.statement]
