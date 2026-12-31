"""One chat message when the plan was rebuilt for a race (ai-trainer-ops#442).

A race entered in the calendar rebuilds the plan by itself, and the chat only had
a line that so many days changed: not which race, nor what became of the week. So
a rebuild that follows a race added, moved, changed or removed says which race it
was and what changed most.

A fixed text, no model call: the race comes from the record of what the last plan
was built from (``plan_inputs``), the changes from the stored plan write. Written
where the plan is stored, so every way a race reaches the plan is covered: the
chat's offer, the calendar's editor, Settings, and the night when the day's
rebuilds were used up. The record is replaced in the same transaction, so the
same race is not told twice.

The changes themselves (``plan_lines``) and the message row (``post``) are shared
with the rebuild after an import (``history_review``, ai-trainer-ops#448).

Nothing is said when no session changed enough to mention: the chat's line about
the changed days stands then, as it does after any other rebuild.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain.activity_identity import SPORT_RUNNING, SPORT_WALKING
from domain.duration_range import duration_range
from domain.plan_day import INTENSITY_TYPES, planned_minutes, workout_type
from services import (
    dropped_sessions,
    illness_guard,
    plan_inputs,
    plan_priors,
    summary_pipeline,
)
from services.phase_announcement import day_and_month
from services.plan_pipeline import PlanCommitResult
from services.rest_days import WEEKDAYS_DE, WEEKDAYS_EN

# A session longer or shorter by less is not worth a line.
NOTABLE_MINUTES = 20
# The lines a short message holds, the largest changes first.
MAX_CHANGES = 4
# More races than this at once are not listed one by one.
MAX_RACES = 3
# Another kind of session weighs as much as an hour more or less.
_OTHER_KIND = 60

ADDED = "added"
MOVED = "moved"
CHANGED = "changed"
REMOVED = "removed"

# The race of the profile, entered in the setup or in Settings. The calendar's
# next race is copied there, and that copy is no race of its own.
_PROFILE = "profile"

_RACE = {
    "German": {
        ADDED: "{race} am {day} ist dazugekommen.",
        MOVED: "{race} ist jetzt am {day} statt am {old}.",
        CHANGED: "Die Angaben zu deinem Rennen{name} am {day} haben sich geändert.",
        REMOVED: "{race} am {day} ist gestrichen.",
        "many": "Deine Rennen haben sich geändert.",
        "rebuilt": "Ich habe deinen Plan daraufhin neu aufgebaut. "
        "Das ändert sich vor allem:",
        "rebuilt_only": "Ich habe deinen Plan daraufhin neu aufgebaut.",
    },
    "English": {
        ADDED: "{race} on {day} is new.",
        MOVED: "{race} is now on {day} instead of {old}.",
        CHANGED: "The details of your race{name} on {day} have changed.",
        REMOVED: "{race} on {day} is off.",
        "many": "Your races have changed.",
        "rebuilt": "I've rebuilt your plan to match. The main changes:",
        "rebuilt_only": "I've rebuilt your plan to match.",
    },
}

_KINDS = {
    "German": {
        "recovery": "Erholung",
        "endurance": "Ausdauer",
        "tempo": "Tempo",
        "sweet_spot": "Sweet Spot",
        "sweetspot": "Sweet Spot",
        "threshold": "Schwelle",
        "vo2max": "VO2max",
        "intervals": "Intervalle",
        "race": "Rennen",
        "strength": "Krafttraining",
        SPORT_RUNNING: "Laufen",
        SPORT_WALKING: "Gehen",
        "": "Training",
    },
    "English": {
        "recovery": "recovery",
        "endurance": "endurance",
        "tempo": "tempo",
        "sweet_spot": "sweet spot",
        "sweetspot": "sweet spot",
        "threshold": "threshold",
        "vo2max": "VO2max",
        "intervals": "intervals",
        "race": "race",
        "strength": "strength",
        SPORT_RUNNING: "running",
        SPORT_WALKING: "walking",
        "": "training",
    },
}


@dataclass(frozen=True)
class RaceChange:
    """What became of one race since the last plan was built."""

    what: str
    on: date
    name: str | None = None
    # The day a moved race was on before.
    was_on: date | None = None


def _races(inputs: dict) -> list[dict]:
    """The races of a record as ``{"id", "name", "input"}``."""
    races = inputs.get("races")
    if races is None:
        # A record from before the names were kept.
        races = [
            {"id": None, "name": None, "input": row}
            for row in inputs.get("raceEvents") or []
        ]
    on_profile = str(inputs.get("race") or "")[:10]
    if on_profile and all(race["input"][0] != on_profile for race in races):
        races = [*races, {"id": _PROFILE, "name": None, "input": [on_profile]}]
    return races


def _paired(old: list[dict], new: list[dict]) -> list[tuple[dict | None, dict | None]]:
    """Each race before with the same race now: by id, then by day, and a race
    without an id by its course."""
    old, pairs = list(old), []
    left = []
    for race in new:
        same = next((o for o in old if o["id"] and o["id"] == race["id"]), None)
        if same is None:
            left.append(race)
            continue
        old.remove(same)
        pairs.append((same, race))
    for same_race in (
        lambda o, n: o["input"][0] == n["input"][0],
        lambda o, n: (
            o["id"] is None and any(o["input"][1:]) and o["input"][1:] == n["input"][1:]
        ),
    ):
        for race in list(left):
            same = next((o for o in old if same_race(o, race)), None)
            if same is not None:
                old.remove(same)
                left.remove(race)
                pairs.append((same, race))
    return pairs + [(o, None) for o in old] + [(None, n) for n in left]


def race_changes(before: dict | None, now: dict) -> list[RaceChange]:
    """The races that came, went, moved or changed between two records, by day.

    Empty without a record before: that rebuild has a message of its own
    (``plan_generation.REBUILT_UNRECORDED``).
    """
    if "race" not in plan_inputs.reasons(before, now):
        return []
    found = []
    replaced = False
    for old, new in _paired(_races(before or {}), _races(now)):
        if new is None:
            on = date.fromisoformat(old["input"][0][:10])
            found.append((old["id"], RaceChange(REMOVED, on, old["name"])))
            continue
        on = date.fromisoformat(new["input"][0][:10])
        if old is None:
            replaced = replaced or new["id"] != _PROFILE
            found.append((new["id"], RaceChange(ADDED, on, new["name"])))
        elif old["input"][0] != new["input"][0]:
            was_on = date.fromisoformat(old["input"][0][:10])
            found.append((new["id"], RaceChange(MOVED, on, new["name"], was_on)))
        elif old["input"] != new["input"]:
            found.append((new["id"], RaceChange(CHANGED, on, new["name"])))
    # A race added in the calendar takes the profile's place. The athlete removed
    # nothing, so nothing is said to be off.
    return sorted(
        (
            change
            for race_id, change in found
            if not (replaced and race_id == _PROFILE and change.what == REMOVED)
        ),
        key=lambda change: change.on,
    )


def _kind(day: dict, language: str) -> str:
    names = _KINDS[language]
    name = names.get(workout_type(day), names[""])
    sport = schemas.day_sport(day)
    return (
        f"{name} ({names[sport]})" if sport in (SPORT_RUNNING, SPORT_WALKING) else name
    )


def _length(day: dict, german: bool) -> str:
    """The length as the day's card gives it, a window with both its ends."""
    low, high = duration_range(day)
    if not low or not high:
        return ""
    if low == high:
        return plan_priors.length(low)
    to = "bis" if german else "to"
    return f"{plan_priors.length(low)} {to} {plan_priors.length(high)}"


def _same_kind(old: dict, new: dict) -> bool:
    return workout_type(old) == workout_type(new) and (
        schemas.day_sport(old) == schemas.day_sport(new)
    )


def _eased_by_illness(day: dict) -> bool:
    """The day has the illness guard's words (ai-trainer-ops#446): the illness made
    it easier, whatever week it stands in."""
    return day.get("description") in illness_guard.GERMAN


def _sessions(changes: list[dict], side: str) -> list[dict]:
    # By the kind, not the length: a race day may stand without one.
    return [
        c[side]
        for c in changes
        if c.get(side) and workout_type(c[side]) not in ("", "rest", "off")
    ]


def _described(day: dict, language: str) -> str:
    length = _length(day, language == "German")
    return f"{_kind(day, language)}, {length}" if length else _kind(day, language)


@dataclass(frozen=True)
class _Line:
    """One change of one day: how much it weighs, what is said, and the session it
    names as replaced."""

    weight: int
    on: date
    text: str
    replaced: dict | None = None
    # Shorter or less hard: what a recovery week explains, unless an illness did it.
    easier: bool = False


def _day_lines(
    on: date, changes: list[dict], language: str, *, gone: bool
) -> list[_Line]:
    """What changed on one day; ``gone`` when its lost session is named elsewhere.

    By the day's sessions, not by their slots: a ride that moved up a slot because
    the strength before it went is the same ride.
    """
    german = language == "German"
    instead = "statt" if german else "instead of"
    old, new = _sessions(changes, "old_day"), _sessions(changes, "new_day")
    if old and not new:
        # The day is free only when no session on it stayed as it was.
        if gone or len(changes) > 1 or changes[0].get("new_day") is None:
            return []
        text = f"{'frei' if german else 'free'}, {instead} {_kind(old[0], language)}"
        return [_Line(_OTHER_KIND, on, text, old[0])]
    lines = []
    for session in list(new):
        before = next((o for o in old if _same_kind(o, session)), None)
        if before is None:
            continue
        old.remove(before)
        new.remove(session)
        minutes = abs(planned_minutes(session) - planned_minutes(before))
        lengths = planned_minutes(session) and planned_minutes(before)
        if lengths and minutes >= NOTABLE_MINUTES:
            text = (
                f"{_described(session, language)} {instead} {_length(before, german)}"
            )
            shorter = planned_minutes(session) < planned_minutes(before)
            easier = shorter and not _eased_by_illness(session)
            lines.append(_Line(minutes, on, text, easier=easier))
    for session in new:
        text = _described(session, language)
        replaced = old.pop(0) if old else None
        if replaced is not None:
            text += f", {instead} {_kind(replaced, language)}"
        else:
            text = f"{'neu' if german else 'new'}: {text}"
        weight = _OTHER_KIND + planned_minutes(session) // 10
        easier = (
            replaced is not None
            and not _eased_by_illness(session)
            and (
                workout_type(session) not in (*INTENSITY_TYPES, "race")
                if workout_type(replaced) in INTENSITY_TYPES
                else workout_type(session) == "recovery"
            )
        )
        lines.append(_Line(weight, on, text, replaced, easier))
    return lines


_RECOVERY_WEEK = {"German": " (Erholungswoche)", "English": " (recovery week)"}
_TAPER_WEEK = {
    "German": " (weniger Training vor dem Rennen)",
    "English": " (less training before the race)",
}


def plan_lines(
    commit: PlanCommitResult,
    today: date,
    language: str,
    *,
    recovery_weeks: frozenset[date] = frozenset(),
    taper_weeks: frozenset[date] = frozenset(),
) -> tuple[list[str], list[tuple[date, str]]]:
    """The largest changes ahead, by day, and the sessions gone for good.

    ``recovery_weeks`` are the Mondays of the season plan's recovery weeks: an
    easier day in one says so, a reason the code knows (ai-trainer-ops#448).
    ``taper_weeks`` are those of the two weeks before a race (ai-trainer-ops#452).
    """
    # A day only one of the two plans reaches was not changed for the race.
    old_days = [
        str(c["date"]) for c in commit.applied_changes if c.get("old_day") is not None
    ]
    if not old_days or not commit.plan:
        return [], []
    end = min(max(old_days), max(str(day.get("date")) for day in commit.plan))
    ahead = [
        c for c in commit.applied_changes if today.isoformat() <= str(c["date"]) <= end
    ]
    race_days = {
        str(c["date"])
        for c in ahead
        if any(workout_type(day) == "race" for day in _sessions([c], "new_day"))
    }
    # The race itself takes the day: what stood there has its replacement.
    gone = [
        (when, kind)
        for when, kind in dropped_sessions.dropped(ahead, today)
        if when.isoformat() not in race_days
    ]
    gone_days = {when for when, _kind_gone in gone}
    by_day: dict[date, list[dict]] = {}
    for change in ahead:
        by_day.setdefault(date.fromisoformat(str(change["date"])), []).append(change)
    lines = [
        line
        for when, changes in by_day.items()
        for line in _day_lines(when, changes, language, gone=when in gone_days)
    ]
    shown = sorted(lines, key=lambda line: (-line.weight, line.on))[:MAX_CHANGES]
    shown.sort(key=lambda line: line.on)
    german = language == "German"
    names = WEEKDAYS_DE if german else WEEKDAYS_EN

    def day(when: date) -> str:
        # As the sentence about the sessions gone for good gives it.
        return f"{when.day}.{when.month}." if german else day_and_month(when, german)

    def reason(line: _Line) -> str:
        monday = line.on - timedelta(days=line.on.weekday())
        if not line.easier:
            return ""
        if monday in recovery_weeks:
            return _RECOVERY_WEEK[language]
        return _TAPER_WEEK[language] if monday in taper_weeks else ""

    # "Endurance, instead of intervals" has said already that the intervals went.
    said = {
        (line.on, kind)
        for line in shown
        for kind in dropped_sessions.kinds(line.replaced)
    }
    return (
        [
            f"- {names[line.on.weekday()]}, {day(line.on)}: {line.text}{reason(line)}"
            for line in shown
        ],
        [item for item in gone if item not in said],
    )


def _race_line(change: RaceChange, language: str, today: date) -> str:
    german = language == "German"

    def day(when: date) -> str:
        text = day_and_month(when, german)
        return text if when.year == today.year else f"{text} {when.year}"

    name = " ".join((change.name or "").split())
    if name:
        name = f" „{name}“" if german else f" “{name}”"
    race = f"{'Dein Rennen' if german else 'Your race'}{name}"
    return _RACE[language][change.what].format(
        race=race,
        name=name,
        day=day(change.on),
        old=day(change.was_on) if change.was_on else "",
    )


def message(
    races: list[RaceChange], commit: PlanCommitResult, today: date, language: str | None
) -> str | None:
    """The whole text, German or English; ``None`` with nothing notable to say."""
    if not races:
        return None
    language = "German" if language == "German" else "English"
    lines, gone = plan_lines(commit, today, language)
    if not lines and not gone:
        return None
    texts = _RACE[language]
    said = (
        " ".join(_race_line(race, language, today) for race in races)
        if len(races) <= MAX_RACES
        else texts["many"]
    )
    text = f"{said} {texts['rebuilt' if lines else 'rebuilt_only']}"
    if lines:
        text += "\n\n" + "\n".join(lines)
    return dropped_sessions.with_the_dropped(text, gone, language, plan=commit.plan)


async def tell(
    db: AsyncSession,
    user: models.User,
    commit: PlanCommitResult,
    *,
    before: dict | None,
    now: dict,
    today: date,
) -> schemas.ChatMessageSchema | None:
    """Write the message about ``commit`` into the chat, and return it.

    ``before`` is what the last plan was built from and ``now`` what this one was.
    """
    races = race_changes(before, now)
    if not races or commit.batch_id is None:
        return None
    language = (
        await summary_pipeline.athlete_language_of(db, user.id)
        or user.interface_language
    )
    text = message(races, commit, today, language)
    if text is None:
        return None
    return await post(db, user, commit, text, source="generate")


async def post(
    db: AsyncSession,
    user: models.User,
    commit: PlanCommitResult,
    text: str,
    *,
    source: str,
) -> schemas.ChatMessageSchema:
    """``text`` as the coach's message about ``commit``. The run is recorded as
    told, so the chat does not show its line about the changed days as well."""
    if commit.batch_id is not None:
        await crud.create_plan_change_summary(
            db, user.id, batch_id=commit.batch_id, source=source, summary=text
        )
    row = await crud.create_chat_message(
        db,
        user.id,
        role="assistant",
        content=text,
        timestamp=datetime.now(timezone.utc).isoformat(),
        plan_update_count=len({c["date"] for c in commit.applied_changes}),
    )
    return schemas.ChatMessageSchema(
        id=row.id,
        role=row.role,
        content=row.content,
        timestamp=row.timestamp,
        plan_update_count=row.plan_update_count,
    )
