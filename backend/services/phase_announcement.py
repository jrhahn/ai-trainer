"""One chat message when the training enters a new phase (ai-trainer-ops#434).

In sixteen simulated weeks the plan went from base to build, and nobody told the
athlete: the sessions got harder without a word. So the coach says once per
change what the last weeks added up to, what comes now and why.

A fixed text, no model call. It is a handful of numbers and one sentence per
phase, and everything in it can be held to the data it came from: what was
trained comes from the stored activities, what comes now from the sessions the
plan holds for this week.

**When.** In the night to the Monday the phase takes effect, after the night's
own plan write (Tuesday or Wednesday when that run was missed). Not days before:
only then does the plan hold the first week as it will be trained, so only then
can the message say what is in it. A phase whose first week does not show it, a
recovery week at the start of the build say, is announced in the first week that
does. The phases change on Mondays (``training_phase``); a taper that starts on a
Thursday is announced on the Monday after.

**Once.** ``phase_changes`` holds one row per change and week. The first look at
an account only notes the phase it is in. Not announced, but noted: a change in
the first days of an account or on the way back after a break; one that goes
back, because a race was moved or deleted; and a phase announced in the last
weeks already. An open illness holds the message until it is over. A phase that
ends before any week showed it leaves no row and no message: the athlete never
trained in it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from domain.activity_identity import SPORT_CYCLING, SPORT_RUNNING, training_sport
from domain.duration_range import duration_range
from domain.plan_day import INTENSITY_TYPES, planned_minutes, workout_type
from schemas import day_sport
from services import plan_context, plan_priors, season_plan, summary_pipeline
from services.training_phase import (
    BASE,
    BUILD,
    HEALTH,
    MAINTENANCE,
    PEAK,
    TAPER,
    TRANSITION,
    WEEK_DAYS,
    _as_date,
)

# Monday, and two nights more in case the run did not happen.
LAST_WEEKDAY = 2
# The coach has just introduced the plan; its phase is no news.
NEW_ACCOUNT_DAYS = 14
# A phase comes round again after a whole race cycle. Sooner, it is the same one
# after a race was moved there and back.
SAME_PHASE_DAYS = 28
# The weeks looked back on: since the last change, inside these limits.
MIN_WEEKS_BACK = 4
MAX_WEEKS_BACK = 12
# More rows than the most active athlete stores in that time.
HISTORY_ROWS = 400
# A longest session is named as grown from this many minutes more.
GROWN_MINUTES = 15

_ORDER = {BASE: 0, BUILD: 1, PEAK: 2, TAPER: 3}


@dataclass(frozen=True)
class Session:
    """The longest session of some weeks: how long, when, which sport."""

    minutes: int
    on: date
    sport: str


@dataclass(frozen=True)
class Trained:
    """What the stored activities hold for the last ``weeks`` full weeks."""

    weeks: int
    hours: float
    last_week_hours: float
    longest: Session
    # The longest of the first of those weeks, when it was clearly shorter.
    from_minutes: int | None


@dataclass(frozen=True)
class Planned:
    """What the plan holds from this Monday to Sunday."""

    hours: float
    hard_days: tuple[date, ...]
    longest: Session | None


def _day_and_month(day: date, german: bool) -> str:
    if german:
        return f"{day.day}. {_MONTHS_DE[day.month - 1]}"
    return f"{day.day} {_MONTHS_EN[day.month - 1]}"


_MONTHS_DE = (
    "Januar Februar März April Mai Juni Juli August September Oktober November Dezember"
).split()
_MONTHS_EN = (
    "January February March April May June July August September October November "
    "December"
).split()
_DAYS_DE = "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag".split()
_DAYS_EN = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()


def trained(rows: list, monday: date, weeks: int) -> Trained | None:
    """The full weeks before ``monday``, or ``None`` with nothing in them."""
    start = monday - timedelta(weeks=weeks)
    sessions = []
    for row in rows:
        when = _as_date(getattr(row, "activity_date", None))
        minutes = (getattr(row, "duration_seconds", None) or 0) / 60
        if when is not None and start <= when < monday and minutes > 0:
            sport = training_sport(getattr(row, "sport_type", None))
            sessions.append(Session(round(minutes), when, sport))
    if not sessions:
        return None
    # The long session is a ride or a run; a day's hike is no measure of it.
    long = [s for s in sessions if s.sport in (SPORT_CYCLING, SPORT_RUNNING)]
    longest = max(long or sessions, key=lambda s: s.minutes)
    first = max(
        (
            s.minutes
            for s in sessions
            if s.sport == longest.sport and s.on < start + timedelta(days=WEEK_DAYS)
        ),
        default=0,
    )
    return Trained(
        weeks=weeks,
        hours=sum(s.minutes for s in sessions) / 60,
        last_week_hours=sum(
            s.minutes for s in sessions if s.on >= monday - timedelta(days=WEEK_DAYS)
        )
        / 60,
        longest=longest,
        from_minutes=first if 0 < first <= longest.minutes - GROWN_MINUTES else None,
    )


def planned(plan: list, monday: date) -> Planned | None:
    """This week as the plan holds it; ``None`` when days of it are missing."""
    days: dict[date, list[dict]] = {}
    for day in plan or []:
        when = _as_date(day.get("date")) if isinstance(day, dict) else None
        if when is not None and monday <= when < monday + timedelta(days=WEEK_DAYS):
            days.setdefault(when, []).append(day)
    if len(days) < WEEK_DAYS:
        return None
    sessions = [
        Session(duration_range(day)[1] or 0, when, day_sport(day))
        for when, listed in days.items()
        for day in listed
        if workout_type(day) not in ("", "rest", "off", "strength", "race")
    ]
    return Planned(
        hours=sum(planned_minutes(d) for listed in days.values() for d in listed) / 60,
        hard_days=tuple(
            when
            for when, listed in sorted(days.items())
            if any(
                workout_type(day) in INTENSITY_TYPES and workout_type(day) != "race"
                for day in listed
            )
        ),
        longest=max(
            (s for s in sessions if s.minutes), key=lambda s: s.minutes, default=None
        ),
    )


def shows_the_phase(
    week: season_plan.SeasonWeek, plan: Planned, before: Trained | None
) -> bool:
    """Whether the plan's week is what the message is about to say of the phase."""
    if week.recovery:
        return False
    low, high = week.hard_sessions
    if not low <= len(plan.hard_days) <= high:
        return False
    if week.phase == TAPER:
        return before is not None and plan.hours < before.last_week_hours
    return True


def _hours(value: float, german: bool) -> str:
    text = f"{value:.1f}".removesuffix(".0")
    return text.replace(".", ",") if german else text


def _sport_noun(sport: str, german: bool) -> str:
    if german:
        return {SPORT_CYCLING: "Fahrt", SPORT_RUNNING: "Lauf"}.get(sport, "Einheit")
    return {SPORT_CYCLING: "ride", SPORT_RUNNING: "run"}.get(sport, "session")


def _look_back(before: Trained, german: bool) -> str:
    total = round(before.hours)
    average = _hours(before.hours / before.weeks, german)
    length = plan_priors.length(before.longest.minutes)
    on = _day_and_month(before.longest.on, german)
    noun = _sport_noun(before.longest.sport, german)
    if german:
        yours = "Dein längster Lauf" if noun == "Lauf" else f"Deine längste {noun}"
        text = (
            f"In den letzten {before.weeks} Wochen hast du {total} Stunden trainiert, "
            f"im Schnitt {average} pro Woche. {yours} dauerte {length}, am {on}"
        )
        if before.from_minutes:
            text += (
                f"; in der ersten dieser Wochen waren es höchstens "
                f"{plan_priors.length(before.from_minutes)}"
            )
        return f"{text}."
    text = (
        f"In the last {before.weeks} weeks you trained {total} hours, {average} a week "
        f"on average. Your longest {noun} took {length}, on {on}"
    )
    if before.from_minutes:
        text += (
            f"; in the first of those weeks it was {plan_priors.length(before.from_minutes)} "
            "at most"
        )
    return f"{text}."


def _what_comes(
    week: season_plan.SeasonWeek, grows: bool, hard: bool, german: bool
) -> str:
    race = _day_and_month(week.next_race, german) if week.next_race else None
    if german:
        texts = {
            BASE: "Jetzt ist Grundlagenzeit: viel ruhiges Training, wenig hartes. "
            "Darauf bauen die harten Einheiten später auf."
            + (" Die lange Einheit wächst dabei Schritt für Schritt." if grows else ""),
            BUILD: "Jetzt beginnt der Aufbau: Zum ruhigen Training kommen jede Woche harte "
            "Einheiten dazu, außer in den Erholungswochen. Sie heben das Tempo an, das du lange "
            "halten kannst.",
            PEAK: f"Dein Rennen am {race} rückt näher. Jetzt zählen Einheiten, die dem "
            "Rennen ähneln, mehr als zusätzliche Stunden.",
            TAPER: f"Am {race} ist dein Rennen. Bis dahin trainierst du weniger"
            + (", aber nicht nur locker" if hard else "")
            + ". Fitter wirst du in diesen Tagen nicht "
            "mehr, aber ausgeruhter, und das zählt am Start.",
            TRANSITION: "Jetzt kommt eine lockere Zeit ohne harte Einheiten. Körper "
            "und Kopf erholen sich, bevor der nächste Aufbau beginnt.",
            MAINTENANCE: "Jetzt geht es darum, das Erreichte zu halten: ruhiges "
            "Training, dazu ein Schwerpunkt, der alle vier Wochen wechselt.",
        }
    else:
        texts = {
            BASE: "Now it is time for the base: a lot of easy training, little hard "
            "work. The hard sessions build on it later."
            + (" The long session grows step by step." if grows else ""),
            BUILD: "Now the build begins: hard sessions join the easy training "
            "every week, except in recovery weeks. They raise the pace you can hold for long.",
            PEAK: f"Your race on {race} is getting close. Sessions that resemble the "
            "race now count for more than extra hours.",
            TAPER: f"Your race is on {race}. Until then you train less"
            + (", though not only easy" if hard else "")
            + ". You won't get fitter in these days, but you will get fresher, and "
            "that counts at the start.",
            TRANSITION: "Now comes an easy time without hard sessions. Body and mind "
            "recover before the next build-up begins.",
            MAINTENANCE: "Now it is about keeping what you have: easy training, and a "
            "focus that changes every four weeks.",
        }
    return texts[week.phase]


def _this_week(week, plan: Planned, before: Trained | None, german: bool) -> str:
    """What the plan holds this week, in its own numbers."""
    parts = []
    if plan.hard_days:
        names = _DAYS_DE if german else _DAYS_EN
        days = [names[day.weekday()] for day in plan.hard_days]
        joined = (" und " if german else " and ").join(
            [", ".join(days[:-1]), days[-1]] if len(days) > 1 else days
        )
        one = len(days) == 1
        if german:
            parts.append(
                f"{'eine harte Einheit' if one else f'{len(days)} harte Einheiten'} "
                f"({joined})"
            )
        else:
            parts.append(
                f"{'one hard session' if one else f'{len(days)} hard sessions'} "
                f"({joined})"
            )
    if plan.longest is not None and week.phase not in (TAPER, TRANSITION):
        noun = _sport_noun(plan.longest.sport, german)
        length = plan_priors.length(plan.longest.minutes)
        day = (_DAYS_DE if german else _DAYS_EN)[plan.longest.on.weekday()]
        if german:
            article = "als längster" if noun == "Lauf" else "als längste"
            parts.append(f"{article} {noun} bis zu {length} am {day}")
        else:
            parts.append(f"a longest {noun} of up to {length} on {day}")
    if week.phase == TAPER and before is not None:
        now, last = _hours(plan.hours, german), _hours(before.last_week_hours, german)
        parts.append(
            f"insgesamt {now} Stunden nach {last} in der letzten Woche"
            if german
            else f"{now} hours in all, after {last} last week"
        )
    if not parts:
        return ""
    listed = "; ".join(parts)
    return f"Diese Woche im Plan: {listed}." if german else f"This week: {listed}."


def message(
    weeks: list[season_plan.SeasonWeek],
    plan: Planned,
    before: Trained | None,
    language: str | None,
) -> str:
    """The whole text, German or English."""
    german = language == "German"
    week = weeks[0]
    lengths = [
        target.minutes
        for ahead in weeks
        if ahead.phase == week.phase
        for target in ahead.long_sessions[:1]
        if not target.at_most
    ]
    grows = bool(lengths) and lengths[-1] > lengths[0]
    closing = (
        "Wenn dir das gerade nicht passt, schreib es mir hier."
        if german
        else "If that doesn't suit you right now, tell me here."
    )
    parts = [
        _look_back(before, german) if before is not None else "",
        _what_comes(week, grows, bool(plan.hard_days), german),
        _this_week(week, plan, before, german),
        closing,
    ]
    return "\n\n".join(part for part in parts if part)


def _goes_back(last: models.PhaseChange, phase: str, today: date) -> bool:
    """A step back in the season with no race ridden since: the calendar was
    changed, not the training."""
    if last.phase not in _ORDER or phase not in _ORDER:
        return False
    raced = last.race_date is not None and last.race_date < today.isoformat()
    return _ORDER[phase] < _ORDER[last.phase] and not raced


async def announce(db: AsyncSession, user: models.User, today: date) -> bool:
    """Say that a new phase has begun, at most once per change. Whether it did."""
    changes = await crud.get_phase_changes(db, user.id)
    last = changes[-1] if changes else None
    if last is not None and today.weekday() > LAST_WEEKDAY:
        return False
    rows = await plan_context.athlete_activity_history(db, user.id, limit=HISTORY_ROWS)
    weeks = await plan_context.season_weeks_for_user(db, user.id, today, rows)
    if not weeks:
        return False
    week = weeks[0]
    monday = week.start
    if last is not None and (
        week.phase == last.phase or last.week_start >= monday.isoformat()
    ):
        return False

    async def note(announced: bool) -> bool:
        return await crud.add_phase_change(
            db,
            user.id,
            week_start=monday.isoformat(),
            phase=week.phase,
            race_date=week.next_race.isoformat() if week.next_race else None,
            announced=announced,
        )

    if (
        last is None
        or HEALTH in (week.phase, last.phase)
        or week.cold_start
        or week.return_share is not None
        or _is_new(user, today)
        or _goes_back(last, week.phase, today)
        or any(
            change.announced
            and change.phase == week.phase
            and change.week_start
            > (monday - timedelta(days=SAME_PHASE_DAYS)).isoformat()
            for change in changes
        )
    ):
        await note(announced=False)
        return False

    states = await crud.list_relevant_states(db, user.id, today)
    if today in plan_priors.covered_by_states(states, today):
        return False
    row = await crud.get_training_plan(db, user.id)
    plan = planned(row.plan if row is not None else [], monday)
    since = (monday - date.fromisoformat(last.week_start)).days // WEEK_DAYS
    before = trained(rows, monday, max(MIN_WEEKS_BACK, min(MAX_WEEKS_BACK, since)))
    if plan is None or not shows_the_phase(week, plan, before):
        return False
    if not await note(announced=True):
        return False
    language = (
        await summary_pipeline.athlete_language_of(db, user.id)
        or user.interface_language
    )
    await crud.create_chat_message(
        db,
        user.id,
        role="assistant",
        content=message(weeks, plan, before, language),
        timestamp=datetime.now(timezone.utc).isoformat(),
    )
    return True


def _is_new(user: models.User, today: date) -> bool:
    created = user.created_at
    return created is not None and (today - created.date()).days < NEW_ACCOUNT_DAYS
