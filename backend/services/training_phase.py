"""Where the athlete is in their season, computed rather than left to the model (ai-trainer-ops#64).

The plan is a rolling 14-day window. Every regeneration starts from scratch and
has no record of which week of a block it is in, so two runs a week apart write
the same kind of fortnight. Without a race the prompt asked for "a balanced
general-fitness plan", and that is what every such athlete got, every fortnight,
all year. Nothing told the writer that October after the season is when most
riders take a few days completely off, or that load goes up for three weeks and
then comes down for one.

This module states those facts from data the app already has:

- **Phase.** From the next race (race calendar or profile race date), the most
  recent race, and the calendar month. The month is read for the athlete's
  hemisphere when their home location is known.
- **Load rhythm.** From actual weekly volume, not from what was planned: how many
  weeks have gone by since the last lighter one, and whether the coming week
  should be the lighter one. A week counts as lighter when its volume is at most
  ``LIGHT_WEEK_RATIO`` of the three weeks before it. ``season_plan`` turns this
  into load and recovery weeks by calendar week (ai-trainer-ops#98).
- **Focus.** Without a target event, the emphasis rotates every
  ``FOCUS_BLOCK_DAYS``, so consecutive blocks differ instead of repeating
  "balanced".

Volume is moving time, not TSS. Every activity has a duration; many have no
price (see ``training_monotony._load``), and a recovery week that only counts
priced rides would find recovery weeks in the gaps of unpriced ones.

The module is pure: rows in, a statement out. The athlete stays in charge. A
transition break is proposed, never imposed, and the section says so.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from services.plan_priors import RAMP_MIN_BASELINE_HOURS

TRANSITION = "transition"
BASE = "base"
BUILD = "build"
PEAK = "peak"
TAPER = "taper"
MAINTENANCE = "maintenance"
# An athlete whose goal is to stay healthy (ai-trainer-ops#182): no season to
# periodise, no load weeks and no autumn break, the same steady week all year.
HEALTH = "health"

# Days before a race at which each phase begins. Taper is the last ten days; the
# six weeks before that are race-specific; the fourteen weeks before the race are
# build. These are the amateur road table in ``knowledge/periodization.md``.
TAPER_DAYS = 10
PEAK_DAYS = 6 * 7
BUILD_DAYS = 14 * 7
# A race further out than this does not shape this fortnight. The season decides.
RACE_HORIZON_DAYS = 40 * 7

# After a race with nothing close behind it, a short transition.
POST_RACE_TRANSITION_DAYS = 10
# Unless the next race is this close, in which case recovery is part of the build.
POST_RACE_NEXT_RACE_GAP_DAYS = 6 * 7

# Months counted for the northern hemisphere and shifted by six for the southern.
AUTUMN_TRANSITION_MONTHS = frozenset({10, 11})
WINTER_BASE_MONTHS = frozenset({12, 1, 2})
# After winter base, with no race ahead: build in spring, threshold and sweet
# spot first, VO2max on top in its last month (#1381). Without this, March jumped
# from base straight into the maintenance rotation.
SPRING_BUILD_FOCUS = {
    3: "threshold and sweet spot",
    4: "threshold and sweet spot",
    5: "VO2max and short, hard efforts, with threshold held",
}
# How far back an autumn break is looked for. A run of empty days inside this
# window counts as the break already taken. Relative rather than a calendar date
# so the southern hemisphere needs no second table.
AUTUMN_BREAK_LOOKBACK_DAYS = 60
AUTUMN_BREAK_MIN_DAYS = 3

# Load rhythm.
WEEK_DAYS = 7
HISTORY_WEEKS = 8
# A recovery week holds up to 70 % of a load week, and half an hour more is still
# within its slack (ai-trainer-ops#452).
LIGHT_WEEK_RATIO = 0.8
LOADING_WEEKS_BEFORE_RECOVERY = 3

# The way back after a break (ai-trainer-ops#431). How much an athlete can take
# up again falls with the weeks off and comes back week by week. That endurance
# fades within two to four weeks and goes on fading for about twelve is well
# shown (Coyle et al. 1984, doi:10.1152/jappl.1984.57.6.1857; Mujika & Padilla
# 2000, doi:10.2165/00007256-200030020-00002). How many hours to start with is
# not: every number here is a heuristic.
#
# A week below this share of the earlier volume is a week off. A recovery week
# (half and more) is none.
OFF_WEEK_SHARE = 1 / 3
# Each week off takes this share of the earlier volume from the first week back,
# down to half of it, where five weeks and more start.
OFF_WEEK_LOSS = 0.1
RETURN_FLOOR = 0.5
# Each week trained on the way back adds a tenth, the season plan's own
# progression: after a long break that is about eight weeks.
RETURN_GROWTH = 0.1
# A week carries the way back on from this share of what it was worth; between
# that and a week off the way back waits.
RETURN_WEEK_SHARE = 0.6
# Close enough to the earlier volume to call the way back done.
RETURN_DONE = 0.98
# Weeks the earlier volume stays the level after that: until the time off and
# the lighter weeks have left the four-week average the targets grow from.
RETURN_SETTLES_WEEKS = 4
# The earlier volume: the mean of the last weeks trained, and the fewest that
# say anything.
BEFORE_WEEKS = 4
BEFORE_MIN_WEEKS = 2

# Focus rotation when there is no target event.
FOCUS_BLOCK_DAYS = 28
MAINTENANCE_FOCI = (
    "aerobic endurance and long, steady climbs",
    "threshold and sweet spot",
    "VO2max and short, hard efforts",
)

_PHASE_GUIDANCE = {
    TRANSITION: (
        "Offer a few days completely off (3-7), then two to three weeks of "
        "unstructured, easy riding or other sport. No intervals. This is a "
        "proposal: if the athlete says they do not want a break, or the coach "
        "memory says they declined one, plan base instead."
    ),
    BASE: (
        # Not "longer weekend rides": a Mon/Wed/Fri athlete has no weekend to
        # ride on (ai-trainer-ops#235).
        "Aerobic volume. Mostly zone 2, a long session at the week's target "
        "length, which grows step by step, strength work, at most one moderate "
        "tempo or sweet-spot session a week. No VO2max blocks."
    ),
    BUILD: (
        "Volume holds, intensity rises: two quality sessions a week (threshold, "
        "sweet spot, later VO2max), shaped toward what the target event demands."
    ),
    PEAK: (
        "The most race-like block, not a lighter one: efforts at the pace and on the "
        "terrain of the event, the long session towards its length, full recovery "
        "between the key sessions. The last week of the block is the season's largest; "
        "the volume comes down only after it."
    ),
    TAPER: (
        "Race week holds about half the usual volume, the week before it about 80 %. "
        "Keep short race-pace efforts, arrive fresh."
    ),
    MAINTENANCE: (
        "No target event. Hold fitness and keep it interesting; vary the "
        "emphasis by block rather than writing the same balanced fortnight."
    ),
    HEALTH: (
        "The athlete wants to stay fit and healthy, not to perform. The same "
        "steady week all year: moderate activity on most days, strength on two, "
        "no load cycles, no blocks and no intervals unless the athlete asks."
    ),
}


@dataclass(frozen=True)
class LoadRhythm:
    """Weekly volume, most recent last, and where the athlete is in the cycle."""

    weekly_hours: tuple[float, ...]
    loading_weeks: int | None
    recovery_due: bool


@dataclass(frozen=True)
class Comeback:
    """An athlete on the way back after a break (ai-trainer-ops#431)."""

    # Weeks off since the athlete was last at their earlier volume.
    weeks_off: int
    # Hours a week before the break.
    before_hours: float
    # The share of them this week is worth; 1 once back, for the few weeks the
    # break still pulls the average down.
    share: float
    # The last week before the break that was trained as usual.
    last_week: date | None = field(default=None, compare=False)

    def share_in(self, weeks: int) -> float:
        """The share ``weeks`` from now, with each week until then trained."""
        share = self.share * (1 + RETURN_GROWTH) ** weeks
        return 1.0 if share >= RETURN_DONE else share

    @property
    def hours(self) -> float:
        return self.share * self.before_hours


@dataclass(frozen=True)
class TrainingPhase:
    phase: str
    reason: str
    next_race: date | None
    rhythm: LoadRhythm
    focus: str | None = None
    comeback: Comeback | None = None


def _as_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def weeks_to_race(monday: date, race: date) -> int:
    """How many weeks after the week of ``monday`` race week is: 0 for race week.

    Race week is the one with the days before the race. For a race on a Monday,
    Tuesday or Wednesday those lie in the week before it, and the few days left in
    the race's own week count with them.
    """
    last = race - timedelta(days=3)
    return max((last - timedelta(days=last.weekday()) - monday).days // WEEK_DAYS, 0)


def _season_month(today: date, latitude: float | None) -> int:
    """The month as the northern hemisphere would call it."""
    if latitude is not None and latitude < 0:
        return (today.month + 5) % 12 + 1
    return today.month


def _activity_days(rows: Iterable[object]) -> dict[date, float]:
    """Hours of moving time per day."""
    hours: dict[date, float] = {}
    for row in rows or []:
        day = _as_date(getattr(row, "activity_date", None))
        seconds = getattr(row, "duration_seconds", None)
        if day is None:
            continue
        hours[day] = hours.get(day, 0.0) + (seconds or 0) / 3600
    return hours


def load_rhythm(rows: Iterable[object], today: date) -> LoadRhythm:
    """Weeks of loading since the last lighter week.

    Windows are rolling seven days ending yesterday. Today is incomplete, and an
    incomplete day would make every current week look light. ``loading_weeks`` is
    ``None`` when there is too little history to tell.
    """
    hours = _activity_days(rows)
    end = today - timedelta(days=1)
    weekly = []
    for back in range(HISTORY_WEEKS - 1, -1, -1):
        last = end - timedelta(days=back * WEEK_DAYS)
        weekly.append(
            round(
                sum(hours.get(last - timedelta(days=d), 0.0) for d in range(WEEK_DAYS)),
                1,
            )
        )
    if not hours or min(hours) > end - timedelta(days=4 * WEEK_DAYS - 1):
        return LoadRhythm(tuple(weekly), None, False)

    loading = 0
    for index in range(len(weekly) - 1, 2, -1):
        # A week off among the three says nothing about a load week: with it, the
        # recovery week after an illness did not count, and a second one followed.
        before = weekly[index - 3 : index]
        load = [week for week in before if week > OFF_WEEK_SHARE * max(before)]
        reference = sum(load) / len(load) if load else 0.0
        # A week with no training is the lightest week there is, whatever came
        # before it. Without this, an athlete coming back from three empty weeks
        # would have those weeks counted as loading.
        if weekly[index] == 0 or weekly[index] <= LIGHT_WEEK_RATIO * reference:
            break
        loading += 1
    return LoadRhythm(tuple(weekly), loading, loading >= LOADING_WEEKS_BEFORE_RECOVERY)


def comeback(rows: Iterable[object], today: date) -> Comeback | None:
    """Where an athlete is on the way back after a break, or ``None`` when they
    are not on one (ai-trainer-ops#431).

    Read from the calendar weeks before this one, every sport counted: who runs
    while the bike is broken has no break. A gap says that nothing is on record,
    not why, so the prompt says it that way. History that starts later is no gap,
    and an athlete with less than ``RAMP_MIN_BASELINE_HOURS`` a week before has no
    volume to come back to. ``HISTORY_WEEKS`` weeks in a row that carry nobody on,
    but hold that much, are no way back any more: they are the new usual.
    """
    hours = _activity_days(rows)
    this_monday = today - timedelta(days=today.weekday())
    if not hours:
        return None
    weekly: dict[date, float] = {}
    for day in hours:
        monday = day - timedelta(days=day.weekday())
        weekly[monday] = weekly.get(monday, 0.0) + hours[day]

    trained: list[float] = []
    last_week = None
    # ``settling``: weeks since the way back was done; None when on none.
    share, weeks_off, settling = 1.0, 0, None
    # The weeks in a row that did not carry the way back on.
    held: list[float] = []
    monday = min(weekly)
    while monday < this_monday:
        ridden = weekly.get(monday, 0.0)
        monday += timedelta(weeks=1)
        before = sum(trained) / len(trained) if trained else 0.0
        known = len(trained) >= BEFORE_MIN_WEEKS and before >= RAMP_MIN_BASELINE_HOURS
        if known and ridden < OFF_WEEK_SHARE * before:
            weeks_off = weeks_off + 1 if share < 1 else 1
            share, settling = max(RETURN_FLOOR, share - OFF_WEEK_LOSS), None
            held.append(ridden)
        elif share < 1:
            if ridden >= RETURN_WEEK_SHARE * share * before:
                share *= 1 + RETURN_GROWTH
                held = []
            else:
                held.append(ridden)
            if share >= RETURN_DONE:
                share, settling = 1.0, 0
        elif settling is not None and settling < RETURN_SETTLES_WEEKS - 1:
            settling += 1
        else:
            settling = None
            if ridden:
                trained = [*trained, ridden][-BEFORE_WEEKS:]
                last_week = monday - timedelta(weeks=1)
        lately = held[-HISTORY_WEEKS:]
        if len(lately) == HISTORY_WEEKS and all(lately):
            if sum(lately) / HISTORY_WEEKS >= RAMP_MIN_BASELINE_HOURS:
                trained, held = lately[-BEFORE_WEEKS:], []
                last_week = monday - timedelta(weeks=1)
                share, weeks_off = 1.0, 0
    if share == 1 and settling is None:
        return None
    return Comeback(weeks_off, round(sum(trained) / len(trained), 1), share, last_week)


def _autumn_break_taken(rows: Iterable[object], today: date) -> bool:
    """Whether a run of empty days has already happened this autumn."""
    active = set(_activity_days(rows))
    if not active:
        # Nothing synced says nothing about a break, and proposing one to an
        # athlete the app has never seen ride would be a guess.
        return True
    # Days before the first synced ride are missing history, not rest.
    start = max(today - timedelta(days=AUTUMN_BREAK_LOOKBACK_DAYS), min(active))
    run = 0
    current = start
    while current < today:
        run = 0 if current in active else run + 1
        if run >= AUTUMN_BREAK_MIN_DAYS:
            return True
        current += timedelta(days=1)
    return False


def _focus(today: date) -> str:
    # From the week's Monday, so a block changes between two calendar weeks
    # rather than inside one (ai-trainer-ops#98).
    monday = today - timedelta(days=today.weekday())
    return MAINTENANCE_FOCI[
        (monday.toordinal() // FOCUS_BLOCK_DAYS) % len(MAINTENANCE_FOCI)
    ]


INDOOR_SPORT_TYPES = frozenset({"virtualride", "indoorride"})
# How the indoor line opens; the chat prompt adds the indoor rule beside it
# (ai-trainer-ops#382).
INDOOR_LINE_PREFIX = "- Indoor: "


def indoor_rides_line(rows: Iterable[object], today: date) -> str:
    """How many of the last 8 weeks' rides were on a trainer, as a prompt line (#1382).

    Whether the athlete rides indoors at all decides whether a winter or a
    bad-weather session can go inside. By sport type only: a trainer ride
    recorded as a plain "Ride" is not counted.
    """
    since = today - timedelta(days=HISTORY_WEEKS * WEEK_DAYS)
    sports = [
        str(getattr(row, "sport_type", "") or "").lower().replace("_", "")
        for row in rows or []
        if (day := _as_date(getattr(row, "activity_date", None)))
        and since <= day < today
    ]
    rides = [s for s in sports if "ride" in s or s == "cycling"]
    if not rides:
        return ""
    indoor = sum(s in INDOOR_SPORT_TYPES for s in rides)
    return (
        f"{INDOOR_LINE_PREFIX}{indoor} of the {len(rides)} rides in the last 8 weeks were on a "
        "trainer (VirtualRide/IndoorRide)."
    )


def training_phase(
    today: date,
    race_dates: Iterable[object],
    rows: Iterable[object],
    *,
    latitude: float | None = None,
    health: bool = False,
) -> TrainingPhase:
    rows = list(rows or [])
    phase = _phase(today, race_dates, rows, latitude, health)
    return replace(phase, comeback=comeback(rows, today))


def _phase(
    today: date,
    race_dates: Iterable[object],
    rows: list[object],
    latitude: float | None,
    health: bool,
) -> TrainingPhase:
    """The phase on ``today``. It changes on Mondays only: counted to the day, a
    race on a Wednesday turned base into build in the middle of a written week
    (ai-trainer-ops#434). Two things go by the date itself, because the race
    does: a taper starts on its day, and the break on the day after the race.
    """
    monday = today - timedelta(days=today.weekday())
    races = sorted({d for d in (_as_date(r) for r in race_dates or []) if d})
    upcoming = [d for d in races if d >= today]
    past = [d for d in races if d < today]
    next_race = upcoming[0] if upcoming else None
    rhythm = load_rhythm(rows, today)

    if (
        past
        and (monday - past[-1]).days <= POST_RACE_TRANSITION_DAYS
        and (
            next_race is None
            or (next_race - monday).days > POST_RACE_NEXT_RACE_GAP_DAYS
        )
    ):
        days = (today - past[-1]).days
        return TrainingPhase(
            TRANSITION, f"the last race was {days} day(s) ago", next_race, rhythm
        )

    if next_race is not None and (next_race - monday).days <= RACE_HORIZON_DAYS:
        days = (next_race - today).days
        from_monday = (next_race - monday).days
        weeks = days // 7
        away = f"the next race is {next_race.isoformat()}, {days} day(s) / {weeks} week(s) away"
        if days <= TAPER_DAYS:
            return TrainingPhase(TAPER, away, next_race, rhythm)
        if from_monday <= PEAK_DAYS:
            return TrainingPhase(PEAK, away, next_race, rhythm)
        if from_monday <= BUILD_DAYS:
            return TrainingPhase(BUILD, away, next_race, rhythm)
        return TrainingPhase(BASE, away, next_race, rhythm)

    # A race ahead still shapes the weeks; without one, a health goal has no
    # season (ai-trainer-ops#182).
    if health:
        return TrainingPhase(
            HEALTH, "the athlete's goal is to stay healthy", next_race, rhythm
        )

    month = _season_month(monday, latitude)
    if month in AUTUMN_TRANSITION_MONTHS:
        if not _autumn_break_taken(rows, monday):
            return TrainingPhase(
                TRANSITION,
                "no race ahead, the season is over and no break has been taken yet this autumn",
                next_race,
                rhythm,
            )
        return TrainingPhase(
            BASE,
            "no race ahead and the autumn break is done, so base building starts",
            next_race,
            rhythm,
        )
    if month in WINTER_BASE_MONTHS:
        return TrainingPhase(
            BASE,
            "no race ahead and it is winter, the base-building season",
            next_race,
            rhythm,
        )
    if month in SPRING_BUILD_FOCUS:
        return TrainingPhase(
            BUILD,
            "no race ahead and winter base is done, so spring build raises the intensity",
            next_race,
            rhythm,
            focus=SPRING_BUILD_FOCUS[month],
        )
    return TrainingPhase(
        MAINTENANCE, "no race in the calendar", next_race, rhythm, focus=_focus(today)
    )


def _comeback_line(back: Comeback) -> str:
    """Why these weeks are lighter than before, for the writer to plan and say."""
    weeks = "1 week" if back.weeks_off == 1 else f"{back.weeks_off} weeks"
    return (
        f"- Load rhythm: on the way back after {weeks} with little or no training on "
        f"record. Before that it was about {back.before_hours:g} h a week; this week "
        f"is worth about {round(100 * back.share)} % of it, and each week trained adds "
        "about a tenth until the earlier volume is reached. Start with easy sessions, "
        "volume before intensity. The lighter start is on purpose: when you explain "
        "these weeks, say so and name the time off. If the athlete says they trained "
        "without recording it, or that they are ill or injured, that counts first."
    )


def training_phase_section(phase: TrainingPhase) -> str:
    """The phase as a prompt block every plan writer plans inside."""
    lines = [
        "Training phase (computed from the race calendar, the date and the last "
        "8 weeks of actual training; plan inside it rather than writing a generic fortnight):",
        f"- Phase: {phase.phase}, because {phase.reason}.",
        f"- What this phase asks for: {_PHASE_GUIDANCE[phase.phase]}",
    ]
    if phase.focus and phase.phase == MAINTENANCE:
        lines.append(
            f"- Focus of the current 4-week block: {phase.focus}. The next block "
            "rotates to a different emphasis."
        )
    elif phase.focus:
        lines.append(f"- Focus this month: {phase.focus}.")
    rhythm = phase.rhythm
    if (
        phase.comeback is not None
        and phase.comeback.share < 1
        and phase.phase not in (TRANSITION, TAPER)
    ):
        lines.append(_comeback_line(phase.comeback))
    elif not any(rhythm.weekly_hours):
        # A new account: the plan rests on four onboarding answers, and the
        # dashboard tells the athlete week one is moderate (ai-trainer-ops#89).
        # In every phase: "at most one harder session" holds a transition's
        # "no intervals" too, so the dashboard's promise never outruns the prompt.
        lines.append(
            f"- Load rhythm: no training on record in the last {HISTORY_WEEKS} weeks, "
            "so this plan rests on the athlete's own answers. Keep the first 7 days "
            "moderate: inside the stated weekly hours, mostly easy endurance, at most "
            "one harder session and nothing maximal. The first rides measure the "
            "athlete; they are not a test."
        )
    elif (
        phase.phase not in (TRANSITION, TAPER)
        and rhythm.loading_weeks is not None
        and rhythm.weekly_hours[-1] == 0
    ):
        # A week off (injury, illness, travel) is not the first week of a block.
        # "Load may rise" from zero would invite going straight back to the old
        # volume. Which week is a load or a recovery week is the season plan's
        # to say, per calendar week (ai-trainer-ops#98).
        recent = ", ".join(f"{h:g}" for h in rhythm.weekly_hours[-4:])
        lines.append(
            f"- Load rhythm: no training in the last 7 days (hours in the last 4 "
            f"weeks, oldest first: {recent}). Restart gently: short, easy "
            "sessions first, and return to the earlier volume over one to two "
            "weeks rather than at once."
        )
    return "\n".join(lines)
