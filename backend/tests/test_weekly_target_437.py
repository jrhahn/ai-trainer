"""The weekly hours hold for an athlete who trains in the middle of them (ai-trainer-ops#437).

The targets came from the average of the last four weeks, one of which is a
recovery week. So the middle of a load week's target lay 12 % below the load
weeks just ridden, and an athlete who did what the app asked was asked for less
every month: 9.0 h became 5.2 h in sixteen weeks. The seasons here are played
forward without a model (``scripts/periodisation_sim``).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from functools import cache

import pytest

from scripts import periodisation_sim as sim
from services import plan_priors, season_plan
from services.season_plan import SeasonWeek
from services.training_phase import BASE, BUILD, PEAK


def _rider(name: str, stated: float | None, ridden: float) -> sim.Athlete:
    return replace(sim.STEADY, name=name, stated=stated, history=(ridden,) * 14)


FOUR = _rider("4 h", 4.0, 3.5)
EIGHT = _rider("8 h", 8.0, 8.0)
TWELVE = _rider("12 h", 12.0, 10.0)
ROOM = _rider("5 h ridden, 8 h stated", 8.0, 5.0)
UNSTATED = _rider("no hours stated", None, 7.0)
RIDERS = [*sim.ATHLETES, FOUR, EIGHT, TWELVE, ROOM, UNSTATED]
IDS = ["a", "b", "c", "4h", "8h", "12h", "5h of 8h", "unstated"]
MIDDLE, TOP, TENTH_LESS = "middle", "top", "a tenth less"

every_rider = pytest.mark.parametrize("athlete", RIDERS, ids=IDS)
# Days are written up to a fortnight before they come (``Athlete.written_ahead``).
written_ahead = pytest.mark.parametrize("ahead", [0, 2])


def _write(week: SeasonWeek, athlete: sim.Athlete) -> list[dict]:
    """A tenth less than the middle of the target, wherever the band lies."""
    low, high = week.hours or (0.0, 0.0)
    hours = 0.9 * (low + high) / 2
    return sim.write_week(replace(week, hours=(hours, hours)), athlete)


def _still_by_the_way_back(week: sim.Week, athlete: sim.Athlete) -> bool:
    """The way back, and the four weeks after it, have the level of #431."""
    return athlete is sim.AFTER_BREAK and week.number <= 12


@cache
def _season(athlete: sim.Athlete, plans: str, ahead: int = 0) -> list[sim.Week]:
    return sim.simulate(
        replace(athlete, written_ahead=ahead, position=1.0 if plans == TOP else 0.5),
        writer=_write if plans == TENTH_LESS else sim.write_week,
        repair=False,
        every_day=False,
    )


def _load_weeks(weeks: list[sim.Week]) -> list[sim.Week]:
    """Base and build, without recovery weeks and the way back after a break."""
    return [
        w
        for w in weeks
        if w.target.phase in (BASE, BUILD)
        and not w.target.recovery
        and w.target.return_share is None
    ]


@every_rider
@written_ahead
def test_who_rides_the_middle_holds_the_level(athlete, ahead):
    load = _load_weeks(_season(athlete, MIDDLE, ahead))
    # What is ridden decides, not the first week, whose target the history set.
    assert load[-1].ridden_hours >= load[0].ridden_hours
    for before, week in zip(load, load[1:]):
        # Half an hour is the rounding of the targets.
        assert week.ridden_hours >= before.ridden_hours - 0.5
        assert week.ridden_hours <= before.ridden_hours * 1.1 + 0.25


def test_who_rides_the_middle_grows_slowly_towards_the_stated_hours():
    load = _load_weeks(_season(ROOM, MIDDLE))
    growth = load[-1].ridden_hours / load[0].ridden_hours
    assert 1.2 <= growth <= 1.4
    assert load[-1].ridden_hours < ROOM.stated


@every_rider
@pytest.mark.parametrize("plans", [MIDDLE, TOP, TENTH_LESS])
@written_ahead
def test_no_target_passes_the_stated_hours_or_the_ramp_limit(athlete, plans, ahead):
    ridden = list(athlete.history)
    for week in _season(athlete, plans, ahead):
        average = sum(ridden[-4:]) / 4
        ridden.append(week.ridden_hours)
        if athlete.stated is not None:
            assert week.target.hours[1] <= athlete.stated
        if (
            average >= plan_priors.RAMP_MIN_BASELINE_HOURS
            and not _still_by_the_way_back(week, athlete)
        ):
            # The app reads each week's hours rounded to a tenth.
            limit = plan_priors.RAMP_RATIO_MAX * (average + 0.05)
            assert week.target.hours[1] <= limit
            assert week.planned_hours <= limit


@every_rider
@written_ahead
def test_who_rides_a_tenth_less_sinks_slowly(athlete, ahead):
    load = _load_weeks(_season(athlete, TENTH_LESS, ahead))
    weeks = load[-1].number - load[0].number
    # The formula before took 7 % a week from them.
    assert load[-1].ridden_hours >= load[0].ridden_hours * 0.96**weeks


@every_rider
@written_ahead
def test_a_recovery_week_stays_a_share_of_the_load_weeks(athlete, ahead):
    """The room above the level is a load week's, and does not lift this one."""
    weeks = _season(athlete, MIDDLE, ahead)
    for number, week in enumerate(weeks):
        if _still_by_the_way_back(week, athlete):
            continue
        if week.target.recovery and number >= 4:
            before = max(w.ridden_hours for w in weeks[number - 3 : number])
            low, high = season_plan.RECOVERY_BAND
            assert week.target.hours[0] >= low * before - 0.75
            assert week.target.hours[1] <= high * before + 0.3


def _from(week: int, hours: float, until: int = 99):
    first = sim.START + timedelta(weeks=week - 1)
    last = sim.START + timedelta(weeks=until - 1)

    def writer(target: SeasonWeek, athlete: sim.Athlete) -> list[dict]:
        if first <= target.start <= last and not target.recovery:
            target = replace(target, hours=(hours, hours))
        return sim.write_week(target, athlete)

    return writer


def test_a_peak_holds_the_load_weeks_before_it():
    """It was cut to 70-90 % of them for six weeks (ai-trainer-ops#452)."""
    weeks = _season(sim.WITH_RACE, MIDDLE)
    build = [w.ridden_hours for w in weeks if w.target.phase == BUILD]
    peak = [w for w in weeks if w.target.phase == PEAK and not w.target.recovery]
    load = [w for w in peak if not w.target.before_race_week]
    assert load and all(w.ridden_hours >= max(build) - 0.5 for w in load)


def test_who_really_rides_less_sees_the_target_follow():
    """7.5 h become 4 h from week 6 on."""
    weeks = sim.simulate(
        sim.STEADY, writer=_from(6, 4.0), repair=False, every_day=False
    )
    targets = {w.number: w.target.hours for w in weeks}
    assert targets[6] == (7.0, 8.0)
    assert targets[8][1] <= 6.0
    assert targets[10][1] <= 5.0
    assert all(w.target.hours[1] <= 5.0 for w in weeks[9:])


@pytest.mark.parametrize("ridden", [0.0, 2.0])
def test_one_lost_week_neither_lifts_nor_sinks_the_target(ridden):
    weeks = sim.simulate(
        sim.STEADY,
        writer=_from(7, ridden, until=7),
        repair=False,
        every_day=False,
    )
    before = weeks[5].target.hours
    assert before == (7.0, 8.0)
    after = [w.target.hours for w in _load_weeks(weeks) if w.number > 7]
    assert all(hours[1] <= before[1] for hours in after)
    # Lighter at first, by the ramp limit or the way back; then it comes back.
    tops = [hours[1] for hours in after]
    assert tops == sorted(tops)
    assert tops[-1] >= 7.0


def test_one_exceptional_week_lifts_the_target_by_an_hour_at_most():
    def top(*lately: float) -> float:
        rows = sim._history(replace(sim.STEADY, history=((7.0,) * 9 + lately)))
        weeks = season_plan.season_weeks(sim.START, [], rows, weekly_hours=14)
        return next(w for w in weeks if w.load_week).hours[1]

    assert top(4.0, 7.0, 14.0, 7.0) <= top(4.0, 7.0, 7.0, 7.0) + 1.0


def test_the_way_back_after_a_break_is_as_it_was():
    """The targets of ai-trainer-ops#431, week by week, before this change."""
    weeks = _season(sim.AFTER_BREAK, MIDDLE)
    assert [w.target.hours for w in weeks[:12]] == [
        (3.0, 3.5),
        (3.0, 4.0),
        (3.5, 4.0),
        (3.5, 4.5),
        (4.0, 5.0),
        (4.5, 5.5),
        (5.0, 6.0),
        (5.5, 7.0),
        # A recovery week, 65-70 % of what is ridden now (ai-trainer-ops#452).
        (3.5, 3.5),
        (5.5, 7.0),
        (5.5, 7.0),
        (5.5, 7.0),
    ]


def test_without_stated_hours_the_target_grows_up_to_a_ceiling():
    """At the top of the target 11.5 h became 15 h in ten weeks (ops#452)."""
    middle = _load_weeks(_season(UNSTATED, MIDDLE))
    top = _load_weeks(_season(UNSTATED, TOP))
    ceiling = 7.0 * (1 + season_plan.UNSTATED_GROWTH)
    for weeks in (middle, top):
        assert weeks[-1].ridden_hours > weeks[0].ridden_hours
        assert max(w.target.hours[1] for w in weeks) <= ceiling + 0.25


@every_rider
def test_the_long_ride_fits_the_week_it_is_in(athlete):
    """Its length follows the hours (ai-trainer-ops#433), and they no longer sink."""
    for week in _load_weeks(_season(athlete, MIDDLE)):
        target = sim.long_ride_target(week.target)
        if target is not None and not target.at_most:
            assert target.minutes <= 0.55 * sum(week.target.hours) / 2 * 60
