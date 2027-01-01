"""The weeks ahead: targets the daily plan fits into (ai-trainer-ops#98).

#64 tells every plan writer the phase, the load rhythm and a focus. It works
them out for "this fortnight", afresh on every run. So nothing said what the
weeks after the plan window are for, the athlete saw no direction, and nothing
checked the days against the week they fall in. The owner on 2026-10-14:
planning every day for months makes no sense. A coarse plan by week, with a
clear goal and focus, is the direction, and the days must fit it.

This module lays out the current calendar week and the ones after it, with the
rules #64 already has:

- **Phase and focus.** ``training_phase`` at the week's Monday. The current
  week uses today instead, so a taper starts on the day the prompt says it does.
  The focus is the maintenance rotation or the emphasis of the phase.
- **Load or recovery.** The 3-up, 1-down rhythm, continued from the calendar
  weeks actually ridden. With a race ahead it is counted back from the race
  (``_recovery_now``, ai-trainer-ops#452): the largest week lies about three weeks
  before it, no recovery week comes after that, and an earlier block gives way
  where the weeks do not divide by four. A transition or a taper starts a new
  cycle. The way back after time off has none: each of its weeks is below the
  earlier volume.
- **Hours.** A band around the stated weekly hours, or around the recent load
  weeks when none is stated. Load weeks step up inside a block, and each block
  starts a little above the start of the last one (``_load_level``,
  ai-trainer-ops#437, #452), below the jump the ramp prior reports; a recovery
  week, the week before race week and race week are shares of them. After
  time off it starts from the volume before the break, less the longer the break
  was (``training_phase.comeback``, ai-trainer-ops#431).
- **The long ride**, or run: the week's length for it (``long_sessions``,
  ai-trainer-ops#433).
- **Hard sessions** as a minimum and a maximum, and the key session in words.

The model writes one goal sentence per week and nothing else. The goal is
stored with :func:`fingerprint` and rewritten only when the week's phase, focus,
rhythm or next race changes. A new race therefore rewrites the goals of the
weeks it moves, and no others.

Where the plan departs from the targets is reported to the writer like the
planning priors (#26). One target is held as well: a recovery week planned
above its hours costs the writer one rewrite (``plan_priors``, ai-trainer-ops#419).

Pure: rows in, weeks out. ``plan_context`` reads the database.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from functools import cache
from itertools import islice
from math import floor
from statistics import median

from schemas import day_sport
from services import long_sessions, plan_priors
from domain.activity_identity import SPORT_CYCLING
from domain.duration_range import duration_range
from services.dates import week_span
from services.prompts import PLAN_HORIZON_DAYS
from services.training_phase import (
    BASE,
    BUILD,
    HEALTH,
    LOADING_WEEKS_BEFORE_RECOVERY,
    MAINTENANCE,
    PEAK,
    PEAK_DAYS,
    RACE_HORIZON_DAYS,
    RETURN_GROWTH,
    TAPER,
    TRANSITION,
    WEEK_DAYS,
    TrainingPhase,
    _activity_days,
    _as_date,
    comeback,
    load_rhythm,
    training_phase,
    weeks_to_race,
)

SEASON_WEEKS = 12

# The share of the reference hours a week holds.
LOAD_BAND = (0.8, 1.0)
# Heuristic, about what practice calls a recovery week. It was 50-65 %, and two of
# those before a race cost more fitness than they gave freshness (ai-trainer-ops#452).
RECOVERY_BAND = (0.65, 0.7)
# The first week of an athlete with no training on record (ai-trainer-ops#128).
# It aimed at 80-100 % of the stated hours with two hard sessions and a long ride
# of a quarter of the week, while the phase prompt and the dashboard promise a
# moderate first week: inside the hours, at most one harder session. Heuristic.
COLD_START_BAND = (0.6, 0.8)
COLD_START_MAX_HARD_SESSIONS = 1
COLD_START_KEY_SESSION = (
    "one easy long ride of about 90 minutes; the first rides measure the athlete"
)
PHASE_BANDS = {TRANSITION: (0.0, 0.5)}
# The last two weeks before a race, by the weeks to race week, as a share of the
# load weeks before them. Heuristic; the volume comes down by about 40-60 % in all,
# which is the well-shown part (Bosquet et al. 2007).
RACE_BANDS = {1: (0.75, 0.85), 0: (0.45, 0.55)}
# The largest week lies this many weeks before race week: its Monday is 20 days
# before a race on a Sunday. No recovery week from there on. Heuristic.
LARGEST_WEEK = 2
# How good a block of so many load weeks is when the weeks up to the largest one are
# shared out, the lower the better: three load weeks are the rule, two are fine, one
# is hardly a block, and more than three are never planned. Heuristic.
TOO_LONG = 100.0
BLOCK_COST = {0: TOO_LONG, 1: 4.0, 2: 1.0, 3: 0.0}
# Load weeks of a block, against its first: 5 % more each. The next block starts from
# the second-largest week of the last one, and 3 % above it, so from block to block it
# is about 8 %. Both heuristic, inside what the ramp prior allows.
STEP_IN_BLOCK = 0.05
STEP_TO_NEXT_BLOCK = 0.03
# After a race the weeks around it say little about what the athlete carries: for so
# many weeks the level is at least this share of the load weeks before. At 90 % the
# level still sank from race to race; at this share it holds. Heuristic.
AFTER_RACE_WEEKS = 5
AFTER_RACE_LEVEL = 0.97
# The weeks a level is read from where a race made others light. Heuristic.
LEVEL_WEEKS = 6
# Heuristic: on the way back after a break, into a taper and through a transition,
# a target further ahead is at most a tenth higher for each week.
PROGRESSION_PER_WEEK = RETURN_GROWTH
# The window of a load week where the athlete's level is known: its bottom as a share
# of its top (ai-trainer-ops#437, #452). Its middle is what the steps ask for.
LEVEL_BAND = (0.9, 1.0)
LEVEL_MIDDLE = sum(LEVEL_BAND) / 2
# Without hours the athlete stated (ai-trainer-ops#116) the target is an estimate
# from what is ridden. It grows up to this share above the athlete's usual week, the
# median of the last year as far as it is on record: without that, a season at the
# top of the target went from 11.5 h to 15 h in ten weeks (ai-trainer-ops#452). The
# median follows only after more than half of those weeks held more, so the ceiling
# itself rises by about this share a year, not a month. Who rides more all the same
# keeps their level, and can state their hours. Heuristic.
UNSTATED_GROWTH = 0.15
USUAL_WEEKS_BACK = 52
UNSTATED_HEADROOM = plan_priors.RAMP_RATIO_MAX - 1

HARD_SESSIONS = {
    TRANSITION: (0, 0),
    BASE: (0, 1),
    BUILD: (2, 2),
    PEAK: (1, 2),
    # The taper prior already reports a taper that drops intensity.
    TAPER: (0, 2),
    MAINTENANCE: (1, 2),
    # At most one, and none until the athlete asks (ai-trainer-ops#182).
    HEALTH: (0, 1),
}
RECOVERY_HARD_SESSIONS = (0, 1)

KEY_SESSIONS = {
    TRANSITION: "none; easy riding or another sport, if the athlete wants to",
    BASE: "one long endurance ride",
    BUILD: "two quality sessions and one long ride",
    PEAK: "one long session on terrain like the event's, with its pace and its food",
    TAPER: "short race-pace openers",
    MAINTENANCE: "one session for the block's focus and one long ride",
    HEALTH: "a longer walk or ride at a pace you can talk at, and two strength sessions",
}
# The WHO's 150-300 minutes of moderate activity a week, for a health goal with
# no stated hours and nothing ridden yet (ai-trainer-ops#182).
HEALTH_HOURS = (2.5, 5.0)
# On the way back after a break (ai-trainer-ops#431), below this share of the
# earlier volume: one hard session at most and no long ride asked for, whatever
# the phase. Heuristic: volume first, intensity after it.
RETURN_EASY_SHARE = 0.75
RETURN_KEY_SESSION = "none; easy riding, the volume comes back before the intensity"
HEALTH_FOCUS = "moderate activity on most days, strength on two"
EASING_KEY_SESSION = "one shorter session at race pace; the volume comes down"
RECOVERY_KEY_SESSION = "none; easy riding and at most one short quality session"
# The weeks whose key session holds a long ride, and how long it has to be: a
# quarter of the week's lower bound, never under 90 minutes. Heuristic.
LONG_RIDE_PHASES = frozenset({BASE, BUILD, MAINTENANCE})
LONG_RIDE_SHARE = 0.25
LONG_RIDE_FLOOR_MINUTES = 90

PHASE_FOCUS = {
    TRANSITION: "rest and unstructured riding",
    BASE: "aerobic endurance",
    PEAK: "race-specific efforts",
    TAPER: "freshness for the race",
}
# #64's build guidance: threshold and sweet spot, "later VO2max". Later is the
# last four build weeks.
LATE_BUILD_DAYS = PEAK_DAYS + 4 * WEEK_DAYS
EARLY_BUILD_FOCUS = "threshold and sweet spot"
LATE_BUILD_FOCUS = "VO2max and race intensity"

# What a stored goal may hold, for the prompt and the page alike.
GOAL_MAX_CHARS = 300


@dataclass(frozen=True, slots=True)
class SeasonWeek:
    start: date
    phase: str
    focus: str
    recovery: bool
    # 1 to 3 in a load week; None in a recovery, transition or taper week.
    load_week: int | None
    hours: tuple[float, float] | None
    hard_sessions: tuple[int, int]
    key_session: str
    next_race: date | None
    # The first week of an athlete with no training on record.
    cold_start: bool = False
    # On the way back after a break: the share of the earlier volume this week
    # is worth (ai-trainer-ops#431). None otherwise.
    return_share: float | None = None
    # How long the long ride, and the long run, are meant to be (#433).
    long_sessions: tuple[long_sessions.LongSession, ...] = ()
    # Weeks until race week, 0 for race week; None without a race that shapes it.
    weeks_to_race: int | None = None

    @property
    def before_race_week(self) -> bool:
        return self.weeks_to_race == 1

    @property
    def largest(self) -> bool:
        """The largest week of the build-up (ai-trainer-ops#452)."""
        return (
            self.weeks_to_race == LARGEST_WEEK
            and not self.recovery
            and self.return_share is None
        )

    @property
    def light(self) -> bool:
        """Light on purpose, so a long ride the app itself widened there would undo
        the week it falls in (ai-trainer-ops#431, #452)."""
        return (
            self.recovery
            or self.before_race_week
            or self.phase in (TAPER, TRANSITION)
            or self.return_share is not None
        )

    @property
    def easing_in(self) -> bool:
        return self.return_share is not None and self.return_share < RETURN_EASY_SHARE


@dataclass(frozen=True, slots=True)
class WeekDeparture:
    week: date
    statement: str


def _focus(phase: TrainingPhase, reference: date) -> str:
    if phase.phase == HEALTH:
        return HEALTH_FOCUS
    if phase.phase == MAINTENANCE:
        return phase.focus or ""
    # Spring build without a race in the window carries its own focus (#1381);
    # a race beyond the window still sets ``next_race``.
    if phase.phase == BUILD and phase.focus:
        return phase.focus
    if phase.phase == BUILD:
        days = (phase.next_race - reference).days
        return EARLY_BUILD_FOCUS if days > LATE_BUILD_DAYS else LATE_BUILD_FOCUS
    return PHASE_FOCUS[phase.phase]


def _half_hours(hours: float) -> float:
    return round(hours * 2) / 2


def _hours_label(hours: tuple[float, float]) -> str:
    """ "7-8 h", or "5 h" where the half hours leave one value."""
    low, high = hours
    return f"{high:g} h" if low == high else f"{low:g}-{high:g} h"


def _load_level(weekly_hours: list[float]) -> float:
    """What the athlete rides in a normal load week: the second-highest of four
    weeks, or their average where that is more.

    The four hold a recovery week and may hold a lost one, and neither says what
    the athlete can carry. Nor does one exceptional week, so not the highest; it
    counts only through the average. Three weeks of really riding less are followed.
    """
    return max(_second_highest(weekly_hours), sum(weekly_hours) / 4)


def _second_highest(weekly_hours: list[float]) -> float:
    return sorted(weekly_hours)[-2] if len(weekly_hours) > 1 else 0.0


def _hours_by_week(rows: list, this_monday: date) -> dict[date, float]:
    """The hours of the weeks trained in the last year, by their Monday."""
    weekly: dict[date, float] = {}
    for day, hours in _activity_days(rows).items():
        monday = day - timedelta(days=day.weekday())
        if this_monday - timedelta(weeks=USUAL_WEEKS_BACK) <= monday < this_monday:
            weekly[monday] = weekly.get(monday, 0.0) + hours
    return {monday: hours for monday, hours in weekly.items() if hours}


def _level_between_races(
    weekly: dict[date, float], monday: date, raced: list[date], usual: float
) -> float:
    """What the athlete rides in a normal load week, read past the weeks a race made
    light: the second-highest of the last six others, or the usual week.

    Each race took its two light weeks for the level, so with a race every month the
    targets fell from one to the next (ai-trainer-ops#452).
    """

    def light(week: date) -> bool:
        return any(
            day >= week and weeks_to_race(week, day) in RACE_BANDS for day in raced
        )

    # Calendar weeks: one without a ride counts, or the weeks before a break would
    # set the level after it.
    back = (monday - timedelta(weeks=n) for n in range(1, USUAL_WEEKS_BACK + 1))
    others = list(islice((week for week in back if not light(week)), LEVEL_WEEKS))
    if not others:
        return usual
    return _second_highest([weekly.get(week, 0.0) for week in others])


@cache
def _blocks(done: int, left: int) -> tuple[float, bool]:
    """The cost of sharing out the ``left`` weeks up to and with the largest one,
    after ``done`` load weeks, and whether the first of them is a recovery week.

    The largest week ends the last block. Of two ways as good, the shorter block
    comes first: the full ones belong close to the race.
    """
    if left == 0:
        return BLOCK_COST[done], False
    ways = []
    if left > 1:
        ways.append((BLOCK_COST[done] + _blocks(0, left - 1)[0], True))
    if done < LOADING_WEEKS_BEFORE_RECOVERY:
        ways.append((_blocks(done + 1, left - 1)[0], False))
    # Three load weeks behind and the largest week now: it would be a fourth.
    return min(ways, key=lambda way: way[0], default=(TOO_LONG, False))


def _recovery_now(done: int, to_race: int | None) -> bool:
    """Whether the week is a recovery week after ``done`` load weeks: the fourth,
    or, with a race ahead, the one that leaves whole blocks before it (#452)."""
    if to_race is None:
        return done >= LOADING_WEEKS_BEFORE_RECOVERY
    if to_race <= LARGEST_WEEK:
        return False
    done = min(done, LOADING_WEEKS_BEFORE_RECOVERY)
    return _blocks(done, to_race - LARGEST_WEEK + 1)[1]


def season_weeks(
    today: date,
    race_dates: Iterable[object],
    rows: Iterable[object],
    *,
    weekly_hours: float | None = None,
    latitude: float | None = None,
    count: int = SEASON_WEEKS,
    health: bool = False,
    athlete: long_sessions.Athlete | None = None,
) -> list[SeasonWeek]:
    rows = list(rows or [])
    races = list(race_dates or [])
    this_monday = today - timedelta(days=today.weekday())
    # Calendar weeks, the last one ending on Sunday, so a week's rhythm does not
    # change on Thursday.
    rhythm = load_rhythm(rows, this_monday)
    back = comeback(rows, today)
    # As the phase prompt's cold-start note counts it.
    no_history = not any(rhythm.weekly_hours) and back is None
    recent = sum(rhythm.weekly_hours[-4:]) / 4
    # Ridden, and from here on as asked for.
    weekly = _hours_by_week(rows, this_monday)
    usual = median(weekly.values()) if weekly else 0.0
    raced = sorted({day for day in map(_as_date, races) if day})
    ridden = recent >= plan_priors.RAMP_MIN_BASELINE_HOURS
    stated = weekly_hours if weekly_hours and weekly_hours > 0 else None
    reference = stated or (recent if ridden or back is not None else None)
    done = rhythm.loading_weeks or 0
    # The hours of the weeks before each week: ridden, and from here on as asked for.
    seen = list(rhythm.weekly_hours)

    weeks = []
    for index in range(count):
        monday = this_monday + timedelta(weeks=index)
        # Later weeks have no rides yet, and an empty history reads as "the
        # autumn break is taken", which is the projection: base after it.
        day = today if index == 0 else monday
        phase = training_phase(
            day, races, rows if index == 0 else (), latitude=latitude, health=health
        )
        share = back.share_in(index) if back is not None else 1.0
        to_race = (
            weeks_to_race(monday, phase.next_race)
            if phase.next_race is not None
            and phase.phase not in (TRANSITION, HEALTH)
            and (phase.next_race - monday).days <= RACE_HORIZON_DAYS
            else None
        )
        since_race = [(monday - day).days for day in raced if day < monday]
        just_raced = bool(since_race) and since_race[-1] <= WEEK_DAYS
        # A transition and a taper are light by their own band and say why.
        if phase.phase in (TRANSITION, TAPER):
            share = 1.0
        if phase.phase == HEALTH:
            # The same week all year: no load cycle to count.
            recovery, load_week = False, None
        elif share < 1:
            # Every week of the way back is lighter than the athlete was used to,
            # so none is a recovery week. The first one comes when it is done.
            done += 1
            recovery, load_week = False, None
        elif phase.phase in (TRANSITION, TAPER):
            recovery, load_week, done = False, None, 0
        elif to_race == 1:
            recovery, load_week, done = False, None, 0
        elif _recovery_now(done, to_race) or (
            # A race the season goes on after is followed by a recovery week,
            # where the next one leaves room for it (ai-trainer-ops#452).
            to_race is not None and to_race > LARGEST_WEEK and just_raced
        ):
            recovery, load_week, done = True, None, 0
        else:
            done += 1
            recovery = False
            load_week = min(done, LOADING_WEEKS_BEFORE_RECOVERY)
        cold_start = no_history and index == 0
        hours = None
        if reference is not None:
            lately = sum(seen[-4:]) / 4
            easing = RACE_BANDS.get(to_race) if to_race is not None else None
            low, high = easing or (
                RECOVERY_BAND if recovery else PHASE_BANDS.get(phase.phase, LOAD_BAND)
            )
            growth = PROGRESSION_PER_WEEK * (index + 1)
            if back is not None:
                # Weeks off pull the average down, and below the baseline the
                # stated hours came back in full at once: from the volume before
                # the break instead, until the rides carry more (ops#431).
                ceiling = max(
                    recent * (1 + min(growth, UNSTATED_HEADROOM)),
                    back.before_hours * back.share_in(index),
                )
                if recovery:
                    # Lighter than what is ridden now, not than what was once.
                    ceiling = min(ceiling, _second_highest(seen[-4:]))
                ceiling = min(ceiling, stated or ceiling)
            elif stated is not None and not ridden:
                ceiling = stated
            elif phase.phase == TRANSITION:
                if stated is None:
                    growth = min(growth, UNSTATED_HEADROOM)
                ceiling = recent * (1 + growth)
            elif easing is not None:
                # The load weeks before them, whatever the week in between held.
                ceiling = _level_between_races(weekly, monday, raced, usual)
            else:
                # The block's level is that of the weeks before it, so it does not
                # move with the block's own weeks.
                block = 0 if recovery else (load_week or 1) - 1
                level = _load_level(seen[: len(seen) - block][-4:])
                if since_race and since_race[-1] <= AFTER_RACE_WEEKS * WEEK_DAYS:
                    between = _level_between_races(weekly, monday, raced, usual)
                    level = max(level, AFTER_RACE_LEVEL * between)
                ceiling = level
                if not recovery:
                    low, high = LEVEL_BAND
                    ceiling = (
                        level
                        * (1 + STEP_TO_NEXT_BLOCK)
                        * (1 + STEP_IN_BLOCK * block)
                        / LEVEL_MIDDLE
                    )
                    if stated is None:
                        ceiling = min(
                            ceiling, max(level, usual * (1 + UNSTATED_GROWTH))
                        )
                    # A light week or two in the average must not make the target
                    # a jump the ramp prior reports.
                    ceiling = min(ceiling, lately * plan_priors.RAMP_RATIO_MAX)
            if stated is not None:
                ceiling = min(stated, ceiling)
            if cold_start:
                low, high = min(low, COLD_START_BAND[0]), min(high, COLD_START_BAND[1])
            bottom, top = _half_hours(low * ceiling), _half_hours(high * ceiling)
            if recovery:
                # Rounded up, a short week would be no recovery any more.
                top = max(floor(high * ceiling * 2) / 2, 0.5)
                bottom = min(bottom, top)
            if ridden and back is None:
                # Rounded up, the top would pass the ramp limit after all.
                limit = plan_priors.RAMP_RATIO_MAX * lately
                if top > limit:
                    top = floor(limit * 2) / 2
                    bottom = min(bottom, top)
            hours = (bottom, top)
        elif phase.phase == HEALTH:
            hours = HEALTH_HOURS
        hard_sessions = (
            RECOVERY_HARD_SESSIONS if recovery else HARD_SESSIONS[phase.phase]
        )
        key_session = RECOVERY_KEY_SESSION if recovery else KEY_SESSIONS[phase.phase]
        if to_race == 1 and phase.phase == PEAK:
            key_session = EASING_KEY_SESSION
        if cold_start:
            hard_sessions = (0, min(hard_sessions[1], COLD_START_MAX_HARD_SESSIONS))
            if phase.phase in LONG_RIDE_PHASES or phase.phase == PEAK:
                key_session = COLD_START_KEY_SESSION
        if share < RETURN_EASY_SHARE and phase.phase != HEALTH:
            hard_sessions = (0, min(hard_sessions[1], 1))
            key_session = RETURN_KEY_SESSION
        weeks.append(
            SeasonWeek(
                start=monday,
                phase=phase.phase,
                focus=_focus(phase, monday),
                recovery=recovery,
                load_week=load_week,
                hours=hours,
                hard_sessions=hard_sessions,
                key_session=key_session,
                next_race=phase.next_race,
                cold_start=cold_start,
                return_share=share if share < 1 else None,
                weeks_to_race=to_race,
            )
        )
        seen.append(sum(hours) / 2 if hours is not None else recent)
        weekly[monday] = seen[-1]
    athlete = replace(athlete or long_sessions.Athlete(), stated_hours=stated)
    by_sport = [
        long_sessions.targets(weeks, rows, sport, athlete, back)
        for sport in long_sessions.sports_with_long_sessions(athlete)
    ]
    return [
        replace(
            week,
            long_sessions=tuple(
                found[week.start] for found in by_sport if week.start in found
            ),
        )
        for week in weeks
    ]


def long_session_targets(
    weeks: list[SeasonWeek],
) -> dict[date, tuple[long_sessions.LongSession, ...]]:
    """Each week's targets a plan is held to, by its Monday (ai-trainer-ops#433)."""
    return {week.start: week.long_sessions for week in weeks if week.long_sessions}


def ride_windows(weeks: list[SeasonWeek]) -> dict[date, tuple[int, int]]:
    """The window of each week's long ride, by its Monday, for the app's own
    adjustment after a write (ai-trainer-ops#433)."""
    return {
        week.start: (target.low, target.high)
        for week in weeks
        for target in week.long_sessions
        if target.sport == SPORT_CYCLING and not target.at_most
    }


def week_limits(weeks: list[SeasonWeek]) -> dict[date, int]:
    """The top of each week's target hours in minutes, which the app's own
    long-ride window does not push a week over (finding of ai-trainer-ops#428)."""
    return {
        week.start: round(week.hours[1] * 60) + plan_priors.STATED_HOURS_SLACK_MINUTES
        for week in weeks
        if week.hours is not None
    }


def recovery_targets(weeks: list[SeasonWeek]) -> dict[date, tuple[float, float]]:
    """The target hours of each recovery week that has any, by its Monday."""
    return {
        week.start: week.hours
        for week in weeks
        if week.recovery and week.hours is not None
    }


def taper_targets(weeks: list[SeasonWeek]) -> dict[date, tuple[float, float]]:
    """The target hours of the week before a race week and of race week, by their
    Monday: held like a recovery week's (ai-trainer-ops#452)."""
    return {
        week.start: week.hours
        for week in weeks
        if week.weeks_to_race in RACE_BANDS and week.hours is not None
    }


def fingerprint(week: SeasonWeek) -> str:
    """What a week's goal was written for. Hours are left out: they follow the
    rides, and a goal that names no number does not go stale with them."""
    race = week.next_race.isoformat() if week.next_race else "-"
    rhythm = "recovery" if week.recovery else "load"
    if week.return_share is not None:
        rhythm += ", return"
    elif week.before_race_week or week.largest:
        rhythm += f", {week.weeks_to_race} before race week"
    return f"{week.phase}|{week.focus}|{rhythm}|{race}"


def current_goals(weeks: list[SeasonWeek], stored: dict) -> dict[date, str]:
    """The stored goals that still fit their week.

    ``stored`` maps the ISO Monday to a row with ``fingerprint`` and ``goal``.
    """
    return {
        week.start: row.goal
        for week in weeks
        if (row := stored.get(week.start.isoformat())) is not None
        and row.fingerprint == fingerprint(week)
    }


def week_label(week: SeasonWeek) -> str:
    if week.recovery:
        return f"{week.phase}, recovery week"
    if week.before_race_week:
        return f"{week.phase}, the lighter week before race week"
    if week.largest:
        return f"{week.phase}, the largest week before the race"
    if week.load_week is not None:
        return f"{week.phase}, load week {week.load_week} of {LOADING_WEEKS_BEFORE_RECOVERY}"
    return week.phase


def week_labels(weeks: list[SeasonWeek]) -> dict[date, str]:
    """Each week's label by its Monday, for the plan days a prompt shows
    (ai-trainer-ops#445)."""
    return {week.start: week_label(week) for week in weeks}


def _hard_label(low: int, high: int) -> str:
    if high == 0:
        return "no hard sessions"
    if low == high:
        return f"{high} hard sessions" if high > 1 else "1 hard session"
    if low == 0:
        return f"at most {high} hard session{'s' if high > 1 else ''}"
    return f"{low}-{high} hard sessions"


def week_summary(week: SeasonWeek) -> str:
    """The week's targets in one line, for the writer and the goal writer.

    A week the plan holds moderate says so before the block's focus: Lena's
    cold-start week read only "Focus: VO2max and race intensity", and its goal
    promised the groundwork for both (ai-trainer-ops#238).
    """
    focus = week.focus
    if week.cold_start:
        focus = (
            "a moderate first week, the first rides measure the athlete; "
            f"the block's focus ({week.focus}) comes after it"
        )
    elif week.recovery:
        focus = f"recovery, to absorb the load; the block's focus ({week.focus}) goes on after it"
    elif week.return_share is not None:
        focus = (
            "coming back after time off, on purpose at about "
            f"{round(100 * week.return_share)} % of the volume before it; "
            f"the block's focus ({week.focus}) comes back with the volume"
        )
    parts = [f"{week_label(week)}.", f"Focus: {focus}."]
    if week.hours is not None:
        parts.append(f"{_hours_label(week.hours)}.")
    parts.append(f"{_hard_label(*week.hard_sessions).capitalize()}.")
    parts.append(f"Key session: {week.key_session}.")
    return " ".join(parts)


def _long_name(sport: str) -> str:
    return "long ride" if sport == SPORT_CYCLING else "long run"


# Why a week's long session does not grow, for the coach to say (#433).
_HELD_BY = {
    long_sessions.HELD_BY_ATHLETE: "the athlete's own limit on length",
    long_sessions.HELD_BY_INJURY: (
        "no longer than usual while the injury the athlete named is open"
    ),
    long_sessions.HELD_BY_HOURS: (
        "held there by the weekly hours: it only gets longer with more hours, so "
        "say that when the athlete asks for more length"
    ),
    long_sessions.HELD_BY_RACE: (
        "80-85 % of the time the race is expected to take; no longer ride is needed"
    ),
    long_sessions.HELD_BY_UNKNOWN_RACE: (
        "it holds the length reached, because nobody said how long the race will take: "
        "ask the athlete for the time they expect, and it can be built towards it"
    ),
    long_sessions.HELD_BY_PHASE: (
        "it holds the length reached; in this phase something else grows"
    ),
    long_sessions.HELD_BY_LEVEL: (
        "as long as this app lets it grow by itself; longer is the athlete's call"
    ),
}


def long_session_line(target: long_sessions.LongSession) -> str:
    """The week's long ride or run in one sentence, for the writer and the coach."""
    name = _long_name(target.sport).capitalize()
    if target.at_most:
        text = f"{name}: none needed, at most {plan_priors.length(target.high)}"
    elif target.low == target.high:
        text = f"{name}: {plan_priors.length(target.minutes)}"
    else:
        text = (
            f"{name}: {plan_priors.length(target.low)} to "
            f"{plan_priors.length(target.high)}"
        )
    if target.held_by is not None:
        text += f" ({_HELD_BY[target.held_by]})"
    return f"{text}."


def _workout_type(day: dict) -> str:
    return str(day.get("workoutType") or day.get("workout_type") or "").strip().lower()


def find_week_departures(
    plan: list[dict] | None, weeks: list[SeasonWeek], today: date
) -> list[WeekDeparture]:
    """Where ``plan`` leaves the targets of a week it covers from today to Sunday.

    A full regeneration keeps only the past days the athlete trained, so the
    current week often starts at today. What the plan holds is then a floor:
    too many hours or hard sessions is already a departure. Too few, or no long
    ride, is judged only on a week the plan holds from Monday to Sunday.

    A race is the event, not the training around it, so it counts toward
    neither the hours nor the hard sessions.
    """
    by_date: dict[date, list[dict]] = {}
    for day in plan or []:
        if isinstance(day, dict) and (when := _as_date(day.get("date"))) is not None:
            by_date.setdefault(when, []).append(day)
    found = []
    has_lengths = any(week.long_sessions for week in weeks)
    for week in weeks:
        days = [week.start + timedelta(days=offset) for offset in range(WEEK_DAYS)]
        if days[-1] < today or not all(day in by_date for day in days if day >= today):
            continue
        whole = all(day in by_date for day in days)
        sessions = [
            s
            for day in days
            for s in by_date.get(day, [])
            if _workout_type(s) != "race"
        ]
        span = week_span(week.start)
        label = week_label(week)
        minutes = sum(plan_priors.planned_minutes(s) for s in sessions)
        if (
            week.hours is not None
            and minutes > week.hours[1] * 60 + plan_priors.STATED_HOURS_SLACK_MINUTES
        ):
            found.append(
                WeekDeparture(
                    week.start,
                    f"The week {span} plans {minutes / 60:.1f} h; its target is "
                    f"{_hours_label(week.hours)} ({label}).",
                )
            )
        hard = sum(_workout_type(s) in plan_priors.INTENSITY_TYPES for s in sessions)
        low, high = week.hard_sessions
        if hard > high or (whole and hard < low):
            found.append(
                WeekDeparture(
                    week.start,
                    f"The week {span} plans {hard} hard session(s); this week "
                    f"({label}) asks for {_hard_label(low, high)}.",
                )
            )
        # Where no week has a length, this one still wants a long ride: a cold
        # start, whose floor is also the most the ride-length prior allows that
        # week (ai-trainer-ops#128), and an athlete with no ride on record. A week
        # without one beside weeks that have it has its reason, an illness say.
        if (
            whole
            and not week.recovery
            and not week.easing_in
            and not has_lengths
            and week.phase in LONG_RIDE_PHASES
        ):
            floor = LONG_RIDE_FLOOR_MINUTES
            if week.hours is not None and not week.cold_start:
                floor = max(floor, LONG_RIDE_SHARE * week.hours[0] * 60)
            longest = max(
                (
                    duration_range(s)[1] or 0
                    for s in sessions
                    if _workout_type(s) not in ("", "rest", "off", "strength")
                    and day_sport(s) == SPORT_CYCLING
                ),
                default=0,
            )
            if longest < floor:
                found.append(
                    WeekDeparture(
                        week.start,
                        f"The week {span} has no ride of {floor / 60:.1f} h or "
                        f"longer; its key session is {week.key_session}.",
                    )
                )
    found.extend(
        WeekDeparture(d.week, d.statement)
        for d in plan_priors.long_session_departures(
            plan, today, long_session_targets(weeks)
        )
    )
    return found


def season_section(
    weeks: list[SeasonWeek],
    goals: dict[date, str],
    departures: list[WeekDeparture],
    today: date,
) -> str:
    """The weeks as a prompt block: the plan window in full, the rest in a line."""
    if not weeks:
        return ""
    last_planned = today + timedelta(days=PLAN_HORIZON_DAYS - 1)
    lines = [
        "Season plan (week targets computed from the race calendar, the stated "
        "weekly hours and the calendar weeks ridden). Every week runs from Monday to "
        "Sunday, its weekend included; where a day says which week it is in, that "
        "holds. The days you write must fit the week they fall in. The athlete's state and the planning priors come "
        "first; these weeks are the direction:"
    ]
    later = []
    for week in weeks:
        if week.start > last_planned:
            later.append(
                f"{week.start} to {week.start + timedelta(days=WEEK_DAYS - 1)} "
                f"{week_label(week)}"
                + "".join(
                    f", {_long_name(t.sport)} {plan_priors.length(t.minutes)}"
                    for t in week.long_sessions
                    if not t.at_most
                )
            )
            continue
        when = "This week" if week.start <= today else "Week"
        line = f"- {when} {week_span(week.start)}: {week_summary(week)}"
        line += "".join(f" {long_session_line(t)}" for t in week.long_sessions)
        if goal := goals.get(week.start):
            line += f' Goal: "{goal}"'
        lines.append(line)
    # The goals are the athlete's text, in their language; the plan texts are
    # English. One in seven rebuilds for a German athlete copied a goal into a
    # session's description ("pace Diese moderate erste Woche dient als
    # Einstieg.. Keep"), one in fifty with this sentence (ai-trainer-ops#335).
    if any('Goal: "' in line for line in lines[1:]):
        lines[0] = (
            f"{lines[0][:-1]}. A week's goal is the athlete's text, in their "
            "language, shown above the week: never repeat it in a day's text:"
        )
    if any(week.long_sessions for week in weeks if week.start <= last_planned):
        lines[0] = (
            f"{lines[0][:-1]}. The long ride or run has its own length per week, the "
            "longest session of that week; what the athlete says about length, cold "
            "or time comes before it:"
        )
    if later:
        lines.append(f"- Then: {'; '.join(later)}.")
    if departures:
        lines.append("The plan departs from the week targets here:")
        lines.extend(f"  - {d.statement}" for d in departures)
        lines.append(
            "Bring those days inside their week's targets, or keep the departure "
            "and tell the athlete why in one sentence."
        )
    return "\n".join(lines)
