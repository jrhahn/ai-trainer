"""Sixteen weeks of the season frame, played forward without a model (ai-trainer-ops#428).

Run from ``backend/``; no database, no key, no network:

    uv run python -m scripts.periodisation_sim

Every simulated Monday this asks the app's own rules what the week should be
(``season_plan.season_weeks``, which calls ``training_phase``), writes a week of
sessions, lets the synthetic athlete ride it, books the load in the app's
ledger (``domain.fitness_ledger``) and moves on a week. The next week's targets
then follow from what was "ridden", as they do in production.

**What the frame decides**, and what this therefore shows: the phase, load or
recovery week, the band of hours, how many hard sessions are allowed, the
length of the long ride, and the long-ride window the app sets
after a write (``domain.ride_terrain``).

**What only the model decides**, and what this cannot show: which sessions, on
which day, how long each one is, and whether the plan keeps to the targets at
all. :func:`write_week` stands in for it with a fixed rule: the middle of the
band, as many hard sessions of an hour as allowed, a Saturday long ride at the
week's target, the rest spread over the other days. So a good table
here is no proof of a good plan; a bad one is a fault no model can be blamed for.

Synthetic athletes only.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import zip_longest
from types import SimpleNamespace

from domain import ride_terrain
from domain.fitness_ledger import LoadLedger
from domain.plan_day import INTENSITY_TYPES, planned_minutes
from domain.training_load import DEFAULT_LOAD_PER_HOUR
from services import season_plan
from services.long_sessions import Athlete as LongSessionAthlete
from services.long_sessions import LongSession
from services.season_plan import SeasonWeek
from services.training_phase import TAPER, TRANSITION

START = date(2026, 12, 7)
WEEKS = 16
HARD_MINUTES = 60
# An easy hour at the app's own default; an hour with intervals at 75, an
# assumption of this script (sweet spot, about 87 % of threshold on average).
EASY_LOAD = DEFAULT_LOAD_PER_HOUR["cycling"]
HARD_LOAD = 75.0
TUE, WED, THU, SAT, SUN = 1, 2, 3, 5, 6
TRAINING_DAYS = ("tuesday", "wednesday", "thursday", "saturday", "sunday")


@dataclass(frozen=True)
class Athlete:
    """``history`` is hours a week before the start, oldest first."""

    name: str
    stated: float | None = 8.0
    history: tuple[float, ...] = (7.0,) * 14
    races: tuple[date, ...] = ()
    # The minutes each of ``races`` is expected to take; none stated when empty.
    race_minutes: tuple[int | None, ...] = ()
    start: date = START
    weeks: int = WEEKS
    # Weeks of the run (from 0) in which nothing is ridden.
    off_weeks: frozenset[int] = frozenset()
    # From this week of the run on, the race calendar is this instead.
    moved_races: tuple[int, tuple[date, ...]] | None = None
    # Where in the band the writer plans: 0 the bottom, 1 the top.
    position: float = 0.5
    # The same for a recovery week, when it differs.
    recovery_position: float | None = None
    # How many weeks ahead the week is written. In production the nightly run adds
    # the fourteenth day, so most days are written against the target the week had
    # one or two weeks earlier; a rebuild (about every ten rides) writes them anew
    # against the target of the day. 0 is the target on the week's own Monday.
    written_ahead: int = 0
    # Hours the writer puts in a recovery week whatever its target (#419).
    recovery_hours: float | None = None


@dataclass(frozen=True)
class Week:
    number: int
    target: SeasonWeek
    long_ride: int | None
    planned_hours: float
    ridden_hours: float
    longest: int
    hard: int
    ctl: float
    atl: float
    departures: tuple[str, ...]
    # The same week as the season plan showed it one and two weeks earlier,
    # when most of its days were written.
    foreseen: tuple[SeasonWeek | None, SeasonWeek | None]
    # The week's target as asked for on each of its days, Monday first.
    by_day: tuple[SeasonWeek, ...]

    @property
    def tsb(self) -> float:
        return self.ctl - self.atl


def long_ride_target(week: SeasonWeek) -> LongSession | None:
    return next((t for t in week.long_sessions if t.sport == "cycling"), None)


def long_ride_length(week: SeasonWeek) -> int | None:
    """The long ride the week asks for, or ``None``: its target, or the shortest
    one ``find_week_departures`` accepts where it has none."""
    target = long_ride_target(week)
    if target is not None:
        return target.minutes
    if week.recovery or week.phase not in season_plan.LONG_RIDE_PHASES:
        return None
    floor = season_plan.LONG_RIDE_FLOOR_MINUTES
    if week.hours is not None and not week.cold_start:
        floor = max(floor, season_plan.LONG_RIDE_SHARE * week.hours[0] * 60)
    return round(floor)


def _day(when: date, kind: str, minutes: int) -> dict:
    return {
        "date": when.isoformat(),
        "sport": "cycling",
        "workoutType": kind,
        "durationMinutes": minutes,
    }


def write_week(week: SeasonWeek, athlete: Athlete) -> list[dict]:
    """The stand-in for the model: one fixed rule, see the module docstring."""
    low, high = week.hours or (0.0, 0.0)
    position = athlete.position
    if week.recovery and athlete.recovery_position is not None:
        position = athlete.recovery_position
    hours = low + position * (high - low)
    if week.recovery and athlete.recovery_hours is not None:
        hours = athlete.recovery_hours
    minutes = round(hours * 60)
    # A recovery week, a taper and a transition get none: their number is a
    # ceiling. A taper's openers are left out for simplicity.
    light = week.recovery or week.phase in (TAPER, TRANSITION)
    hard = 0 if light else week.hard_sessions[1]
    lengths = {day: 0 for day in range(7)}
    kinds = {day: "rest" for day in range(7)}
    for day in (TUE, THU)[:hard]:
        lengths[day], kinds[day] = HARD_MINUTES, "sweet_spot"
    easy = max(minutes - hard * HARD_MINUTES, 0)
    long = min(long_ride_length(week) or round(minutes * 0.3), easy)
    others = [day for day in (SUN, WED, THU, TUE) if not lengths[day]]
    share = (easy - long) // len(others)
    # The longest ride is the Saturday one: what does not fit beside it goes on it.
    share = min(share, long)
    for day in others:
        lengths[day] = share
        kinds[day] = "endurance" if share else "rest"
    lengths[SAT] = easy - share * len(others)
    kinds[SAT] = "endurance" if lengths[SAT] else "rest"
    return [
        _day(week.start + timedelta(days=d), kinds[d], lengths[d]) for d in range(7)
    ]


def widen_long_rides(
    plan: list[dict], weeks: list[SeasonWeek], rows: list, athlete: Athlete, now: date
) -> list[dict]:
    """The app's own repair after a write, as ``plan_pipeline._with_long_ride_windows``
    calls it for a new plan."""
    days = ride_terrain.long_ride_days(rows, training_days=TRAINING_DAYS, today=now)
    if not days:
        return plan
    return ride_terrain.with_long_ride_windows(
        plan,
        widen={
            (d["date"], 0)
            for d in plan
            if ride_terrain.weekday_name(d["date"]) in ride_terrain.WEEKEND
        },
        days=days,
        window=ride_terrain.long_ride_window(rows, today=now),
        targets=season_plan.ride_windows(weeks),
        week_limits=season_plan.week_limits(weeks),
        light_weeks=frozenset(w.start for w in weeks if w.light),
        weekly_minutes=round(athlete.stated * 60) if athlete.stated else None,
        done_minutes={},
        today=now,
    )


def _row(when: date, minutes: int, load: float) -> SimpleNamespace:
    return SimpleNamespace(
        activity_date=when.isoformat(),
        duration_seconds=minutes * 60,
        sport_type="Ride",
        tss=load,
    )


def _history(athlete: Athlete) -> list[SimpleNamespace]:
    """The weeks before the start: a third of each on Saturday."""
    rows = []
    for back, hours in enumerate(reversed(athlete.history), start=1):
        monday = athlete.start - timedelta(weeks=back)
        for day, share in (
            (TUE, 0.14),
            (WED, 0.14),
            (THU, 0.14),
            (SAT, 0.33),
            (SUN, 0.25),
        ):
            if hours:
                minutes = round(hours * 60 * share)
                rows.append(
                    _row(
                        monday + timedelta(days=day), minutes, minutes / 60 * EASY_LOAD
                    )
                )
    return sorted(rows, key=lambda row: row.activity_date)


def _ledger_on(rows: list, first: date, last: date, seed: float) -> LoadLedger:
    """The app's ledger over ``rows``, read at the end of ``last``."""
    ledger = LoadLedger.seeded(cycling_ctl=seed, atl=seed)
    before = first
    for row in rows:
        when = date.fromisoformat(row.activity_date)
        ledger = ledger.advance(
            sport="Ride", load=row.tss, days_since_previous=(when - before).days
        )
        before = when
    return ledger.advance(
        sport="Ride", load=0.0, days_since_previous=(last - before).days
    )


def simulate(
    athlete: Athlete,
    writer: Callable[[SeasonWeek, Athlete], list[dict]] = write_week,
    repair: bool = True,
    every_day: bool = True,
) -> list[Week]:
    """``every_day=False`` leaves ``by_day`` to the Monday, which is most of the time."""
    rows = _history(athlete)
    first = athlete.start - timedelta(weeks=len(athlete.history), days=1)
    seed = athlete.history[0] * EASY_LOAD / 7
    seen: dict[date, list[SeasonWeek]] = {}
    result = []
    for number in range(athlete.weeks):
        monday = athlete.start + timedelta(weeks=number)
        races = athlete.races
        if athlete.moved_races and number >= athlete.moved_races[0]:
            races = athlete.moved_races[1]

        def frame(today: date, races=races) -> list[SeasonWeek]:
            known = [r for r in rows if r.activity_date < today.isoformat()]
            return season_plan.season_weeks(
                today,
                races,
                known,
                weekly_hours=athlete.stated,
                athlete=LongSessionAthlete(
                    races=tuple(zip_longest(races, athlete.race_minutes[: len(races)]))
                ),
            )

        weeks = frame(monday)
        target = weeks[0]
        earlier = seen.get(monday, [])
        ahead = athlete.written_ahead
        # The first weeks of a run were not planned before it.
        written_for = earlier[-ahead] if 0 < ahead <= len(earlier) else target
        plan = writer(written_for, athlete)
        if repair:
            plan = widen_long_rides(plan, weeks, rows, athlete, monday)
        departures = season_plan.find_week_departures(plan, weeks[:1], monday)
        rides = []
        if number not in athlete.off_weeks:
            rides = [
                _row(
                    date.fromisoformat(d["date"]),
                    planned_minutes(d),
                    planned_minutes(d)
                    / 60
                    * (HARD_LOAD if d["workoutType"] in INTENSITY_TYPES else EASY_LOAD),
                )
                for d in plan
                if planned_minutes(d)
            ]
        rows.extend(rides)
        days = range(7) if every_day else range(1)
        by_day = tuple(frame(monday + timedelta(days=d))[0] for d in days)
        ledger = _ledger_on(rows, first, monday + timedelta(days=6), seed)
        result.append(
            Week(
                number=number + 1,
                target=target,
                long_ride=long_ride_length(target),
                planned_hours=sum(planned_minutes(d) for d in plan) / 60,
                ridden_hours=sum(r.duration_seconds for r in rides) / 3600,
                longest=max(planned_minutes(d) for d in plan),
                hard=sum(d["workoutType"] in INTENSITY_TYPES for d in plan),
                ctl=ledger.ctl("Ride"),
                atl=ledger.atl,
                departures=tuple(d.statement for d in departures),
                foreseen=(
                    earlier[-1] if earlier else None,
                    earlier[-2] if len(earlier) > 1 else None,
                ),
                by_day=by_day,
            )
        )
        for later in weeks[1:]:
            seen.setdefault(later.start, []).append(later)
    return result


STEADY = Athlete("(a) steady, 7 h a week before the start, no race")
AFTER_BREAK = Athlete(
    "(b) the same, with six weeks off before the start",
    history=(7.0,) * 8 + (0.0,) * 6,
)
RACE_DAY = START + timedelta(weeks=20, days=-1)
WITH_RACE = Athlete(
    "(c) the same as (a), with a race 20 weeks after the start",
    races=(RACE_DAY,),
    weeks=22,
)
ATHLETES = (STEADY, AFTER_BREAK, WITH_RACE)


def label(week: SeasonWeek) -> str:
    return season_plan.week_label(week).replace(" of 3", "")


def _span(hours: tuple[float, float] | None) -> str:
    return "none" if hours is None else f"{hours[0]:g}-{hours[1]:g}"


def table(weeks: list[Week]) -> str:
    lines = [
        "| wk | Monday | week | focus | target h | planned h | long-ride target | longest planned | hard allowed | CTL | ATL | TSB |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for w in weeks:
        low, high = w.target.hard_sessions
        lines.append(
            f"| {w.number} | {w.target.start} | {label(w.target)} | {w.target.focus} "
            f"| {_span(w.target.hours)} | {w.planned_hours:.1f} | {w.long_ride or '-'} "
            f"| {w.longest} | {low}-{high} | {w.ctl:.0f} | {w.atl:.0f} | {w.tsb:+.0f} |"
        )
    return "\n".join(lines)


def surprises(weeks: list[Week]) -> list[str]:
    """What a coach would not write on purpose, found by rule."""
    found = []
    for before, w in zip([None, *weeks], weeks):
        when = f"week {w.number} ({w.target.start})"
        if before is not None:
            if w.target.recovery and before.target.recovery:
                found.append(f"{when}: second recovery week in a row")
            if w.target.recovery and w.planned_hours >= before.planned_hours:
                found.append(f"{when}: recovery week not lighter than the week before")
        labels = [label(day) for day in w.by_day]
        if len(set(labels)) > 1:
            turn = next(i for i, text in enumerate(labels) if text != labels[0])
            found.append(
                f"{when}: is '{labels[0]}' on Monday and '{labels[turn]}' from "
                f"{(w.target.start + timedelta(days=turn)):%A}; hard sessions "
                f"{w.by_day[0].hard_sessions} -> {w.by_day[turn].hard_sessions}, "
                f"hours {_span(w.by_day[0].hours)} -> {_span(w.by_day[turn].hours)}"
            )
        for weeks_ahead, seen in enumerate(w.foreseen, start=1):
            if seen is not None and (seen.recovery, seen.phase) != (
                w.target.recovery,
                w.target.phase,
            ):
                found.append(
                    f"{when}: shown as '{label(seen)}' {weeks_ahead} week(s) before, is '{label(w.target)}'"
                )
        found.extend(f"{when}: {text}" for text in w.departures)
    return found


@dataclass(frozen=True)
class Variant:
    name: str
    athlete: Athlete
    repair: bool = True


def variants() -> list[Variant]:
    def like(
        name: str, base: Athlete = STEADY, repair: bool = True, **changes
    ) -> Variant:
        return Variant(name, replace(base, name=name, **changes), repair)

    return [
        like("(a) without the app's long-ride window", repair=False),
        like("(b) without the app's long-ride window", AFTER_BREAK, repair=False),
        like("(a) written one week ahead", written_ahead=1),
        like("(a) written two weeks ahead", written_ahead=2),
        like(
            "(a) written one week ahead, without the app's long-ride window",
            repair=False,
            written_ahead=1,
        ),
        like(
            "(a) written two weeks ahead, without the app's long-ride window",
            repair=False,
            written_ahead=2,
        ),
        like("(b) written two weeks ahead", AFTER_BREAK, written_ahead=2),
        like(
            "(a) at the top of the band, without the app's long-ride window",
            repair=False,
            position=1.0,
        ),
        like("(a) without stated hours", stated=None),
        like("(a) riding the top of the band", position=1.0),
        like("(a) riding the bottom of the band", position=0.0),
        like(
            "(a) load weeks at the bottom, recovery weeks at the top of their bands",
            repair=False,
            position=0.0,
            recovery_position=1.0,
        ),
        like("(a) recovery weeks planned at 7 h (#419)", recovery_hours=7.0),
        like("4 h stated, 3.5 h ridden", stated=4.0, history=(3.5,) * 14),
        like("12 h stated, 10 h ridden", stated=12.0, history=(10.0,) * 14),
        like("(a) with weeks 7 and 8 off", off_weeks=frozenset({6, 7})),
        like("(a) with weeks 7 to 9 off", off_weeks=frozenset({6, 7, 8})),
        like("(a) start 2027-12-06, 1 March on a Wednesday", start=date(2027, 12, 6)),
        like("(a) start 2025-12-08, 1 March on a Sunday", start=date(2025, 12, 8)),
        like("(a) start 2026-12-28", start=date(2026, 12, 28)),
        like(
            "(c) race moved four weeks later in week 8",
            WITH_RACE,
            moved_races=(7, (RACE_DAY + timedelta(weeks=4),)),
        ),
        like(
            "(c) race moved six weeks earlier in week 8",
            WITH_RACE,
            moved_races=(7, (RACE_DAY - timedelta(weeks=6),)),
        ),
    ]


def break_sweep() -> list[tuple[int, SeasonWeek]]:
    """The first week's target after 0 to 9 weeks off."""
    return [
        (
            off,
            season_plan.season_weeks(
                START,
                [],
                _history(Athlete("", history=(7.0,) * 10 + (0.0,) * off)),
                weekly_hours=8.0,
            )[0],
        )
        for off in range(10)
    ]


def compact(weeks: list[Week]) -> str:
    """One line a week, for the variants."""
    return "\n".join(
        f"  {w.target.start} {label(w.target):<24} target {_span(w.target.hours):<9} "
        f"planned {w.planned_hours:4.1f}  ridden {w.ridden_hours:4.1f}  long {w.longest:3d}  CTL {w.ctl:3.0f}"
        for w in weeks
    )


def main() -> None:
    for athlete in ATHLETES:
        weeks = simulate(athlete)
        print(f"\n## {athlete.name}\n\n{table(weeks)}\n")
        for line in surprises(weeks):
            print(f"- {line}")
    print("\n## First week after a break (8 h stated, 7 h ridden before)\n")
    for off, week in break_sweep():
        print(
            f"- {off} weeks off: {_span(week.hours)} h, hard {week.hard_sessions}, cold start {week.cold_start}"
        )
    for variant in variants():
        weeks = simulate(variant.athlete, repair=variant.repair)
        print(f"\n## {variant.name}\n\n{compact(weeks)}\n")
        for line in surprises(weeks):
            print(f"- {line}")


if __name__ == "__main__":
    main()
