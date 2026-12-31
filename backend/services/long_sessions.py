"""How long the week's long ride, or long run, is meant to be (ai-trainer-ops#433).

The base phase asked for "a longer ride each week that grows step by step", and
no number said how long. In sixteen simulated weeks with the real model the long
ride rose once and then stayed at two and a half hours. So the length is worked
out here, for each week the season plan lays out:

- **The usual length** is the longest session of the four weeks before the
  current block. One far longer than every other counts for two steps more than
  the second longest: a single event is no usual length.
- **A load week** adds a step to the one before it. A block starts a step above
  the start of the last one, so three load weeks and a recovery week leave the
  athlete one step further.
- **A recovery week** has an upper limit, clearly below that, and no long ride
  to reach.

- **Towards a race** whose length is known the ride keeps growing after the base
  phase, up to 80-85 % of that time in the largest week, about three weeks out, and
  a step below it before (ai-trainer-ops#452). Without a length it holds what the
  base phase reached, and the coach is told to ask. **Runs do not grow towards the
  race**: what limits them is the tissue, which carries less than the heart asks
  for, a marathon at this share would be a run of three hours and more, and the
  hours' own steps already raise a runner's week. They keep their steps, their caps
  and the run ceilings.

What holds it back, in this order: what the athlete said about length; illness,
injury and the way back after a break; a share of the hours they have; the phase;
a cap by level and sport. Where the growth stops, ``held_by`` says at what, so
the coach can tell an athlete whose hours leave no room that more length needs
more hours.

Every number here is a heuristic. Nothing found supports one step size over
another; running's is smaller because its limit is the tissue, not the hours
(``run_durability``, which still holds every run to its own ceiling).

Pure: rows and weeks in, targets out.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

from domain.activity_identity import SPORT_CYCLING, SPORT_RUNNING, training_sport
from services.training_phase import (
    BASE,
    HEALTH,
    TAPER,
    TRANSITION,
    WEEK_DAYS,
    Comeback,
    _as_date,
    weeks_to_race,
)

# The weeks the usual length is read from, a block of three and its recovery
# week; and how far back to look when those hold no such session.
USUAL_WEEKS = 4
LOOKBACK_WEEKS = 8
# How many steps the longest session may count beyond the second longest.
OUTLIER_STEPS = 2
RIDE_STEP_MINUTES = 15
RUN_STEP_MINUTES = 10
# A short long run grows by less: ten minutes on thirty is a third.
SHORT_RUN_MINUTES = 60
SHORT_RUN_STEP_MINUTES = 5
# A recovery week's upper limit, as a share of the usual length: what the season
# plan's recovery band is to its load band.
RECOVERY_SHARE = 0.65
# The same for the week before race week, whose volume is about 80 %.
BEFORE_RACE_SHARE = 0.7
# The longest ride before a race, as a share of the time the race is expected to
# take: 80-85 %. Heuristic, as is the horizon from which on it counts.
RACE_SHARE = 0.825
RACE_BUILD_WEEKS = 14
# A longest session below this share of the usual length is a light week's.
LOAD_WEEK_RATIO = 0.75
# A load week asks for no ride shorter than this, as before the target existed.
RIDE_FLOOR_MINUTES = 90
# The share of the hours the athlete has in a week that one session may take. In
# the week's own target it leaves an hour for each hard session allowed,
# or half the week where that would leave less.
HOURS_SHARE = {SPORT_CYCLING: 0.45, SPORT_RUNNING: 0.35}
HARD_SESSION_MINUTES = 60
WEEK_SHARE = 0.5
# The longest a plan grows to by itself. An athlete who already goes longer keeps
# the length they have.
LEVEL_CAP_MINUTES = {
    SPORT_CYCLING: {"beginner": 180, "intermediate": 240, "advanced": 300},
    SPORT_RUNNING: {"beginner": 90, "intermediate": 120, "advanced": 150},
}
DEFAULT_LEVEL = "intermediate"
# The target is a window this far to either side of its middle.
HALF_WINDOW_MINUTES = {SPORT_CYCLING: 15, SPORT_RUNNING: 5}

HELD_BY_ATHLETE = "athlete"
HELD_BY_INJURY = "injury"
HELD_BY_HOURS = "hours"
HELD_BY_PHASE = "phase"
HELD_BY_RACE = "race"
HELD_BY_UNKNOWN_RACE = "race length"
HELD_BY_LEVEL = "level"


@dataclass(frozen=True, slots=True)
class LongSession:
    """The week's target for one sport, in minutes."""

    sport: str
    low: int
    minutes: int
    high: int
    # An upper limit rather than a length to reach: a recovery week, and the
    # first weeks back after a break.
    at_most: bool = False
    # What kept it from growing, or ``None``.
    held_by: str | None = None


@dataclass(frozen=True)
class Athlete:
    """What the targets need to know beside the rides and the weeks."""

    level: str | None = None
    # The sports the athlete trains; empty when they never said.
    sports: tuple[str, ...] = ()
    stated_hours: float | None = None
    # By Monday: the longest session the athlete's words allow in that week, and
    # the long session they asked for in it.
    limits: Mapping[date, int] = field(default_factory=dict)
    asked: Mapping[date, int] = field(default_factory=dict)
    # Days an illness or lasting tiredness keeps easy, and days with an injury.
    easy_days: Collection[date] = frozenset()
    injured_days: Collection[date] = frozenset()
    # The bike races ahead and the minutes they are expected to take, or None.
    races: tuple[tuple[date, int | None], ...] = ()


def stated_lengths(
    today: date,
    training_days: object,
    limit_on: Callable[[date], int | None],
    asked_on: Callable[[date], int],
    count: int,
) -> tuple[dict[date, int], dict[date, int]]:
    """``limits`` and ``asked`` of an :class:`Athlete` for ``count`` weeks.

    The long session may fall on any day the athlete trains, so a week is limited
    only as far as its freest day is. A day already past is none of them.
    """
    names = {str(day).strip().lower() for day in training_days or ()}
    monday = today - timedelta(days=today.weekday())
    limits: dict[date, int] = {}
    asked: dict[date, int] = {}
    for number in range(count):
        start = monday + timedelta(weeks=number)
        days = [
            day
            for offset in range(WEEK_DAYS)
            if (day := start + timedelta(days=offset)) >= today
        ]
        if longest := max(asked_on(day) for day in days):
            asked[start] = longest
        open_days = [d for d in days if not names or f"{d:%A}".lower() in names]
        allowed = [limit_on(day) for day in open_days]
        if allowed and all(limit is not None for limit in allowed):
            limits[start] = max(limit for limit in allowed if limit is not None)
    return limits, asked


def sports_with_long_sessions(athlete: Athlete) -> list[str]:
    """Riding and running, of those the athlete trains; riding when unsaid."""
    return [
        sport
        for sport in (SPORT_CYCLING, SPORT_RUNNING)
        if sport in (athlete.sports or (SPORT_CYCLING,))
    ]


def _step(sport: str, usual: float) -> int:
    if sport == SPORT_CYCLING:
        return RIDE_STEP_MINUTES
    return SHORT_RUN_STEP_MINUTES if usual < SHORT_RUN_MINUTES else RUN_STEP_MINUTES


def _grid(sport: str) -> int:
    return RIDE_STEP_MINUTES if sport == SPORT_CYCLING else SHORT_RUN_STEP_MINUTES


def _nearest(minutes: float, grid: int) -> int:
    return int(minutes / grid + 0.5) * grid


def _longest_by_week(rows: Iterable[object], sport: str) -> dict[date, float]:
    longest: dict[date, float] = {}
    for row in rows or []:
        when = _as_date(getattr(row, "activity_date", None))
        seconds = getattr(row, "duration_seconds", None) or 0
        if (
            when is None
            or seconds <= 0
            or training_sport(getattr(row, "sport_type", None)) != sport
        ):
            continue
        monday = when - timedelta(days=when.weekday())
        longest[monday] = max(longest.get(monday, 0.0), seconds / 60)
    return longest


def _usual(sport: str, weeks: list[float]) -> int:
    """The usual length over ``weeks``, 0 when they hold no such session."""
    ridden = sorted((week for week in weeks if week), reverse=True)
    if not ridden:
        return 0
    usual = ridden[0]
    if len(ridden) > 1:
        usual = min(usual, ridden[1] + OUTLIER_STEPS * _step(sport, ridden[1]))
    return _nearest(usual, _grid(sport))


def _load_week_minutes(sport: str, usual: int, weeks: list[float], number: int) -> int:
    """Load week ``number`` (1 to 3) of a block after ``weeks``.

    The block starts a step above the start of the last one, which is the
    shortest of its load weeks: one step below the usual length after a
    block that grew, and at it after weeks that were all the same.
    """
    step = _step(sport, usual)
    load_weeks = sorted((week for week in weeks if week), reverse=True)[:3]
    # After a block of two load weeks the third longest is a recovery week's, and
    # the next block would start where the last one did (ai-trainer-ops#452).
    load_weeks = [w for w in load_weeks if w >= LOAD_WEEK_RATIO * usual]
    last_start = _nearest(min(load_weeks, default=usual), _grid(sport))
    start = min(usual, max(usual - step, last_start + step))
    return start + (number - 1) * step


def _kept(usual: int, cap: float, half: int) -> float:
    """``cap``, or the usual length of an athlete who already goes well beyond it.

    Riding the top of the window is not beyond: it would lift the cap by a step with
    every block (ai-trainer-ops#452).
    """
    return usual if usual > cap + half else cap


def _race_length(athlete: Athlete, monday: date) -> tuple[int, bool]:
    """How long the ride of the week of ``monday`` may get for the races ahead, 0
    for none, and whether one of them has no length. Of several the longest counts,
    not the next: a short race on the way does not stop the build-up to a long one."""
    longest, unknown = 0, False
    for race, minutes in athlete.races:
        to_race = weeks_to_race(monday, race)
        if race < monday or not 1 < to_race <= RACE_BUILD_WEEKS:
            continue
        if not minutes:
            unknown = True
            continue
        goal = _nearest(RACE_SHARE * minutes, RIDE_STEP_MINUTES)
        # The longest ride belongs in the largest week; before it, a step less.
        longest = max(longest, goal - (RIDE_STEP_MINUTES if to_race > 2 else 0))
    return longest, unknown


def targets(
    weeks: list,
    rows: Iterable[object],
    sport: str,
    athlete: Athlete,
    back: Comeback | None = None,
) -> dict[date, LongSession]:
    """The target of each of ``weeks`` (``season_plan.SeasonWeek``) that has one.

    None in a taper, a transition, a health week and a week an illness reaches
    into: those have rules of their own. None for a sport with no session on
    record in the last weeks either, where there is no length to grow from.
    A week later than this one builds on the targets before it.
    """
    if not weeks:
        return {}
    grid, half = _grid(sport), HALF_WINDOW_MINUTES[sport]
    longest = _longest_by_week(rows, sport)
    first = weeks[0].start
    seen = [
        longest.get(first - timedelta(weeks=ago), 0.0)
        for ago in range(LOOKBACK_WEEKS + USUAL_WEEKS, 0, -1)
    ]
    # A week's target hours follow the four weeks before it and dip after a
    # recovery week; without stated hours the best week ahead is the measure.
    budget = athlete.stated_hours or max(
        (week.hours[1] for week in weeks if week.hours), default=None
    )
    cap = LEVEL_CAP_MINUTES[sport]
    level_cap = cap.get(athlete.level or DEFAULT_LEVEL, cap[DEFAULT_LEVEL]) - half
    before_break = 0
    if back is not None and back.last_week is not None:
        before_break = _usual(
            sport,
            [
                longest.get(back.last_week - timedelta(weeks=ago), 0.0)
                for ago in range(USUAL_WEEKS)
            ],
        )

    found: dict[date, LongSession] = {}
    for week in weeks:
        days = {week.start + timedelta(days=offset) for offset in range(WEEK_DAYS)}
        ridden = (week.load_week or 1) - 1
        block = seen[-USUAL_WEEKS - ridden : len(seen) - ridden]
        usual = _usual(sport, block) or _usual(sport, seen[-LOOKBACK_WEEKS:])
        returning = week.return_share is not None and before_break
        if (
            week.phase in (TRANSITION, HEALTH)
            or (week.phase == TAPER and not week.before_race_week)
            or week.cold_start
            or days.intersection(athlete.easy_days)
            or not (usual or returning)
        ):
            seen.append(0.0)
            continue

        at_most = week.recovery or week.easing_in or week.before_race_week
        if returning:
            wanted = _nearest(week.return_share * before_break, grid)
        elif at_most:
            usual = _usual(sport, seen[-USUAL_WEEKS:]) or usual
            share = RECOVERY_SHARE if week.recovery else BEFORE_RACE_SHARE
            wanted = _nearest(share * usual, grid)
        else:
            wanted = _load_week_minutes(sport, usual, block, ridden + 1)
            if sport == SPORT_CYCLING:
                wanted = max(wanted, RIDE_FLOOR_MINUTES)

        # The later in this list, the weaker: an earlier one that holds the
        # target as low is the reason named.
        limits = []
        if days.intersection(athlete.injured_days):
            limits.append((HELD_BY_INJURY, usual))
        if budget is not None:
            # An athlete who already goes longer than the share keeps the length,
            # as far as this week's own target has room for it.
            room = HOURS_SHARE[sport] * budget * 60
            if not at_most:
                room = _kept(usual, room, half)
            if week.hours is not None:
                middle = sum(week.hours) / 2 * 60
                hard = week.hard_sessions[1] * HARD_SESSION_MINUTES
                room = min(room, max(middle - hard, WEEK_SHARE * middle))
            limits.append((HELD_BY_HOURS, int(room / grid) * grid))
        if week.phase != BASE and not at_most and not returning:
            floor = RIDE_FLOOR_MINUTES if sport == SPORT_CYCLING else 0
            reached = max(usual, floor)
            goal, unknown = (0, False)
            if sport == SPORT_CYCLING:
                goal, unknown = _race_length(athlete, week.start)
            if goal and _kept(reached, goal, half) == goal:
                limits.append((HELD_BY_RACE, goal))
            else:
                held = HELD_BY_UNKNOWN_RACE if unknown and not goal else HELD_BY_PHASE
                limits.append((held, reached))
        limits.append((HELD_BY_LEVEL, _kept(usual, level_cap, half)))
        held_by, limit = min(limits, key=lambda item: item[1])
        minutes = min(wanted, limit)
        low, high = (0, minutes) if at_most else (minutes - half, minutes + half)
        target = LongSession(
            sport, low, minutes, high, at_most, held_by if limit < wanted else None
        )

        stated = athlete.limits.get(week.start)
        if stated is not None and stated < target.high:
            target = LongSession(
                sport,
                min(target.low, stated),
                min(target.minutes, stated),
                stated,
                at_most,
                HELD_BY_ATHLETE,
            )
        # A long session asked for on a date is the more particular word: it
        # stands beside a general limit, as in "an hour a day, but three on Saturday".
        asked = athlete.asked.get(week.start)
        if asked is not None and sport == SPORT_CYCLING and asked > target.minutes:
            target = LongSession(sport, asked, asked + half, asked + 2 * half)
        if target.minutes > 0:
            found[week.start] = target
        seen.append(float(target.minutes))
    return found
