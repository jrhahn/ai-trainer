"""A generated recovery week, and the two weeks before a race, keep to their target
(ai-trainer-ops#445, #452).

The season plan gives a recovery week its hours, and the writer of a new plan is
told, checked and asked once more (ai-trainer-ops#419). What it returned then was
stored, however long. So the code shortens what is still too long.

- No ride or run stays longer than the week's own limit for it.
- A week over its hours keeps no more hard sessions than a recovery week holds: the
  shortest stays, the others become easy endurance. Cut in hours alone, such a week
  was still mostly hard.
- Then the week comes down to its limit. The longest rides and runs give the most
  and none goes below 45 minutes; after them gym work and hard sessions too, and
  nothing below 30. A hard session keeps its steps whole and loses the easy time
  around them.
- Only if that is not enough does a hard session become an easy one, and last a
  session a rest day, and that only where it brings the week to its limit.

The week before race week and race week are held the same way, with their own words
(``TAPER``) and one difference: what comes down is the volume. A hard session of up
to 45 minutes stays as it is, a longer one gives only after every easy session has,
and none becomes easy or a rest day while the week holds no more than its number.

What is not this write's to change counts and stays: the caller closes the days
done, set or asked for by the athlete, and agreed on. A race is no training.

A shortened session says its new length. Where its words described more than the
length (parts that no longer fit, a distance, "the long ride"), they are replaced:
a sentence about two hours at a steady pace is wrong on a ride of one.

Pure: the caller says which days are closed and what the weeks may hold.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from math import sqrt

import schemas
from domain.activity_identity import SPORT_STRENGTH
from domain.duration_range import duration_range
from domain.plan_day import INTENSITY_TYPES, planned_minutes, workout_type
from services import (
    plan_constraints,
    rest_days,
    session_structure,
    training_day_moves,
)
from services.long_sessions import LongSession
from services.plan_priors import STATED_HOURS_SLACK_MINUTES, RecoveryWeekLoad

GRID_MINUTES = 5
# Heuristic: an easy ride is worth getting changed for from about this length on,
# and no session is worth planning below the second one.
EASY_FLOOR_MINUTES = 45
FLOOR_MINUTES = 30
# What a hard session needs around its steps, to warm up and to roll out.
AROUND_STEPS_MINUTES = 20

SHORTER_REASON = "Shorter, so the recovery week keeps to its hours."
EASY_REASON = "Easy instead of hard, because this is a recovery week."
REST_REASON = "Free, so the recovery week keeps to its hours."
PURPOSE = (
    "A recovery week holds less on purpose, so your body can absorb the training of "
    "the weeks before."
)
EASY_DESCRIPTION = (
    "Easy the whole time, at an effort you could talk through. Shorter on purpose: "
    "this is your recovery week."
)
EASY_INSTEAD_DESCRIPTION = (
    "Easy the whole time, at an effort you could talk through: a recovery week holds "
    "one hard session at most."
)
STRENGTH_DESCRIPTION = (
    "Fewer sets than usual, with the same clean form. Shorter on purpose: this is "
    "your recovery week."
)
# Fixed words, so the German is fixed too (``plan_translations.FIXED``).
GERMAN = {
    SHORTER_REASON: "Kürzer, damit die Erholungswoche ihren Umfang einhält.",
    EASY_REASON: "Locker statt hart, weil das eine Erholungswoche ist.",
    REST_REASON: "Frei, damit die Erholungswoche ihren Umfang einhält.",
    PURPOSE: (
        "Eine Erholungswoche hat absichtlich weniger Umfang, damit dein Körper das "
        "Training der Wochen davor verarbeiten kann."
    ),
    EASY_DESCRIPTION: (
        "Die ganze Zeit locker, so dass du dich unterhalten könntest. Absichtlich "
        "kürzer: Das ist deine Erholungswoche."
    ),
    EASY_INSTEAD_DESCRIPTION: (
        "Die ganze Zeit locker, so dass du dich unterhalten könntest: In einer "
        "Erholungswoche ist höchstens eine Einheit hart."
    ),
    STRENGTH_DESCRIPTION: (
        "Weniger Sätze als sonst, genauso sauber ausgeführt. Absichtlich kürzer: Das "
        "ist deine Erholungswoche."
    ),
}

TAPER_GERMAN = {
    "Shorter, so the weeks before your race stay light.": (
        "Kürzer, damit die Wochen vor deinem Rennen leicht bleiben."
    ),
    "Easy instead of hard, because your race is close.": (
        "Locker statt hart, weil dein Rennen kurz bevorsteht."
    ),
    "Free, so the weeks before your race stay light.": (
        "Frei, damit die Wochen vor deinem Rennen leicht bleiben."
    ),
    "In the last two weeks before a race the training gets less on purpose, so you "
    "start fresh. The short hard efforts stay.": (
        "In den letzten zwei Wochen vor einem Rennen wird das Training absichtlich "
        "weniger, damit du frisch an den Start gehst. Die kurzen harten Einheiten "
        "bleiben."
    ),
    "Easy the whole time, at an effort you could talk through. Shorter on purpose: "
    "your race is close.": (
        "Die ganze Zeit locker, so dass du dich unterhalten könntest. Absichtlich "
        "kürzer: Dein Rennen steht kurz bevor."
    ),
    "Easy the whole time, at an effort you could talk through: so close to the race "
    "two hard sessions a week are enough.": (
        "Die ganze Zeit locker, so dass du dich unterhalten könntest: So kurz vor dem "
        "Rennen reichen zwei harte Einheiten pro Woche."
    ),
    "Fewer sets than usual, with the same clean form. Shorter on purpose: your race "
    "is close.": (
        "Weniger Sätze als sonst, genauso sauber ausgeführt. Absichtlich kürzer: Dein "
        "Rennen steht kurz bevor."
    ),
}


@dataclass(frozen=True, slots=True)
class Words:
    """What a shortened week says about itself."""

    shorter: str
    easy: str
    rest: str
    purpose: str
    easy_description: str
    easy_instead: str
    strength: str


RECOVERY = Words(
    SHORTER_REASON,
    EASY_REASON,
    REST_REASON,
    PURPOSE,
    EASY_DESCRIPTION,
    EASY_INSTEAD_DESCRIPTION,
    STRENGTH_DESCRIPTION,
)
# In the order of the fields above.
TAPER = Words(*TAPER_GERMAN)
GERMAN |= TAPER_GERMAN
REST_REASONS = frozenset({RECOVERY.rest, TAPER.rest})

# --- The lengths a text states -------------------------------------------------

_WORDS = {
    "one": 60,
    "eine": 60,
    "two": 120,
    "zwei": 120,
    "three": 180,
    "drei": 180,
    "four": 240,
    "vier": 240,
    "five": 300,
    "fünf": 300,
}
_NUMBER = r"\d{1,3}(?:[.,]\d{1,2})?"
_HOURS = r"(?:h(?:ours?|rs?)?|std\.?|stunden?|stündig(?P<{0}>\w*))\b"
_MINUTES = r"(?:min(?:utes?|uten?|s)?|minütig(?P<{0}>\w*))\b"
_LENGTH = re.compile(
    r"(?<![\w.,:])(?:(?P<sets>\d{1,2})\s*[x×]\s*)?(?:"
    r"(?P<h>\d)\s*" + _HOURS.format("e1") + r"\s*(?P<hm>\d{2})(?:\s*min\w*)?\b"
    r"|(?P<low>" + _NUMBER + r")(?:\s*(?:[–-]|to|bis)\s*(?P<high>" + _NUMBER + r"))?"
    r"[\s-]*(?:(?P<hours>" + _HOURS.format("e2") + r")|" + _MINUTES.format("e3") + r")"
    r"|(?P<word>" + "|".join(_WORDS) + r")[\s-]*" + _HOURS.format("e4") + r")",
    re.IGNORECASE,
)
# "Under 2 hours" stays true of a shorter session.
_UPPER_BOUND = re.compile(
    r"\b(?:under|below|up\s+to|at\s+most|max(?:imum)?|unter|bis\s+zu|höchstens|"
    r"maximal)\s*$",
    re.IGNORECASE,
)
# What else says how long a session was meant to be.
_MEANT_LONG = re.compile(
    r"\blong(?:er|est)?\b|\blang(?:e[nrsm]?)?\b|\blängere?[nrsm]?\b"
    r"|\d\s*(?:km|kilomet(?:er|re)s?|miles?|meilen)\b(?!\s*/\s*h)",
    re.IGNORECASE,
)
_SETS = re.compile(r"\d\s*(?:[x×]\s*\d|sets?\b|s[aä]tze?n?\b)", re.IGNORECASE)


def _bounds(match: re.Match[str]) -> tuple[int, int]:
    """The minutes a match states, both ends of a range."""
    if match["word"]:
        return (_WORDS[match["word"].lower()],) * 2
    if match["h"]:
        return (int(match["h"]) * 60 + int(match["hm"]),) * 2
    unit = 60 if match["hours"] else 1
    low, high = (
        round(float(value.replace(",", ".")) * unit)
        for value in (match["low"], match["high"] or match["low"])
    )
    return low, high


def _restated(text: object, old: tuple[int, int], minutes: int) -> object:
    """``text`` with the session's old length said as ``minutes``. A repeat ("4 x 8
    min") is a part of the session and stays."""
    if not isinstance(text, str):
        return text

    def replace(match: re.Match[str]) -> str:
        low, high = _bounds(match)
        if match["sets"] or low > old[1] or high < old[0]:
            return match[0]
        ending = next(
            (match[name] for name in ("e1", "e2", "e3", "e4") if match[name]), None
        )
        return f"{minutes}-minütig{ending}" if ending else f"{minutes} min"

    return _LENGTH.sub(replace, text)


def _parts(text: object, whole: int) -> int:
    """The minutes of the parts ``text`` names, beside the ``whole`` session."""
    if not isinstance(text, str):
        return 0
    total = 0
    for match in _LENGTH.finditer(text):
        _low, high = _bounds(match)
        sets = int(match["sets"] or 1)
        if (high == whole and sets == 1) or _UPPER_BOUND.search(text[: match.start()]):
            continue
        total += sets * high
    return total


# --- One session ----------------------------------------------------------------


def _is_strength(day: dict) -> bool:
    return workout_type(day) == "strength" or schemas.day_sport(day) == SPORT_STRENGTH


def _is_hard(day: dict) -> bool:
    """An intense session that is no race."""
    kind = workout_type(day)
    if kind == "race" or _is_strength(day):
        return False
    return kind in INTENSITY_TYPES or bool(day.get("intervals"))


def _steps_minutes(day: dict) -> int:
    seconds = 0
    for step in day.get("intervals") or []:
        if isinstance(step, dict):
            seconds += int(step.get("duration") or 0) + int(step.get("rest") or 0)
    return -(-seconds // 60)


def _floor(day: dict) -> int:
    """The shortest this session is made while it stays what it is."""
    minutes = planned_minutes(day)
    if not _is_hard(day):
        return min(minutes, FLOOR_MINUTES)
    steps = _steps_minutes(day)
    needed = max(
        FLOOR_MINUTES,
        steps + AROUND_STEPS_MINUTES if steps else 0,
        _parts(day.get("description"), minutes),
    )
    return min(minutes, needed)


def _fewer_sets(exercises: object, share: float) -> object:
    if not isinstance(exercises, list):
        return exercises
    return [
        {**item, "sets": max(1, int(int(item.get("sets") or 1) * share))}
        if isinstance(item, dict)
        else item
        for item in exercises
    ]


def shortened(day: dict, minutes: int, words: Words = RECOVERY) -> dict:
    """``day`` at ``minutes``, its words, focus points and lifts fitting them."""
    before = planned_minutes(day)
    old = duration_range(day)
    old = (min(old[0] or before, before), max(old[1] or before, before))
    strength, hard = _is_strength(day), _is_hard(day)

    def fits(text: object) -> bool:
        if not isinstance(text, str):
            return True
        if _parts(text, minutes) > minutes:
            return False
        if text == session_structure.EASY_LONG:
            # The fixed words of a long ride, with its eating in the first hour.
            return minutes >= session_structure.LONG_MINUTES
        return hard or strength or not _MEANT_LONG.search(text)

    result = plan_constraints.capped(day, minutes)
    title = _restated(day.get("title"), old, minutes)
    if not fits(title) and not strength:
        title = training_day_moves.EASY_TITLES.get(
            schemas.day_sport(day), training_day_moves.EASY_TITLE
        )
    description = _restated(day.get("description"), old, minutes)
    if strength and (not fits(description) or _SETS.search(str(description or ""))):
        description = words.strength
    elif not fits(description):
        description = words.easy_description
    result.update(title=title, description=description, workoutPurpose=words.purpose)
    points = day.get("keyFocusPoints")
    if isinstance(points, list):
        points = [_restated(point, old, minutes) for point in points]
        result["keyFocusPoints"] = [
            point
            for point in points
            if fits(point) and not (strength and _SETS.search(str(point)))
        ]
    if strength and day.get("strengthExercises"):
        result["strengthExercises"] = _fewer_sets(
            day["strengthExercises"], minutes / before
        )
    return result


def _as_easy(day: dict, minutes: int, description: str, purpose: str) -> dict:
    """A hard session as easy endurance of ``minutes``. The caller gives a ride the
    watts of its new class."""
    return {
        **training_day_moves.as_easy(plan_constraints.capped(day, minutes)),
        # Not "recovery", as beside a hard day: it takes the place of real training.
        "workoutType": "endurance",
        "description": description,
        "workoutPurpose": purpose,
    }


# --- The week -------------------------------------------------------------------


@dataclass
class _Week:
    """The sessions of one recovery week, or week before a race, that may change, by
    their place in the plan, and the length each is brought to."""

    load: RecoveryWeekLoad
    sessions: dict[int, dict]
    # The hard sessions the open days may hold.
    hard_sessions: int
    words: Words = RECOVERY
    lengths: dict[int, int] = field(init=False)
    # Hard sessions made easy, those of them that were one too many for the week,
    # and sessions given up.
    easy: set[int] = field(default_factory=set)
    surplus: set[int] = field(default_factory=set)
    rested: set[int] = field(default_factory=set)

    def __post_init__(self) -> None:
        self.lengths = {i: planned_minutes(day) for i, day in self.sessions.items()}

    def over(self) -> int:
        """The minutes the week still holds above its limit."""
        before = sum(planned_minutes(day) for day in self.sessions.values())
        saved = before - sum(self.lengths.values())
        return self.load.minutes - saved - self.load.limit

    def _hard(self, index: int) -> bool:
        return index not in self.easy and _is_hard(self.sessions[index])

    def _floor(self, index: int) -> int:
        if index in self.easy:
            return min(self.lengths[index], FLOOR_MINUTES)
        floor = _floor(self.sessions[index])
        if self._keeps_hard(index):
            # A short hard session is what a race week is for.
            return max(floor, min(self.lengths[index], EASY_FLOOR_MINUTES))
        return floor

    def _keeps_hard(self, index: int) -> bool:
        return self.words is TAPER and self._hard(index)

    def hold_hard_sessions(self) -> None:
        """The shortest stay hard, the earlier of two alike."""
        hard = sorted(
            (index for index in self.sessions if self._hard(index)),
            key=lambda i: (self.lengths[i], str(self.sessions[i].get("date"))),
        )
        self.surplus.update(hard[self.hard_sessions :])
        self.easy |= self.surplus

    def _step_down(self, index: int, floor: int) -> None:
        step = (self.lengths[index] - 1) // GRID_MINUTES * GRID_MINUTES
        self.lengths[index] = max(step, floor)

    def hold_long_sessions(self, targets: tuple[LongSession, ...]) -> None:
        limits = {target.sport: target.high for target in targets if target.at_most}
        for index, day in self.sessions.items():
            limit = limits.get(schemas.day_sport(day))
            if (
                limit is None
                or _is_strength(day)
                or self.lengths[index] <= limit + STATED_HOURS_SLACK_MINUTES
            ):
                continue
            floor = max(limit, self._floor(index))
            while self.lengths[index] > floor:
                self._step_down(index, floor)

    def _shorten_to(self, floors: dict[int, int]) -> None:
        while self.over() > 0:
            room = [i for i, floor in floors.items() if self.lengths[i] > floor]
            if not room:
                return
            # The longest first, and it stays the longest of the week: two rides
            # levelled to one length would be the same day twice.
            index = max(
                room,
                key=lambda i: self.lengths[i] / sqrt(planned_minutes(self.sessions[i])),
            )
            self._step_down(index, floors[index])

    def hold_total(self) -> None:
        slack = STATED_HOURS_SLACK_MINUTES
        if self.over() <= slack:
            return
        floors = {index: self._floor(index) for index in self.sessions}
        self._shorten_to(
            {
                index: max(floor, min(self.lengths[index], EASY_FLOOR_MINUTES))
                for index, floor in floors.items()
                if not _is_strength(self.sessions[index]) and not self._hard(index)
            }
        )
        self._shorten_to(
            {i: floor for i, floor in floors.items() if not self._keeps_hard(i)}
        )
        self._shorten_to(floors)
        for index in sorted(self.sessions, key=lambda i: -self.lengths[i]):
            if (
                self.over() > slack
                and self._hard(index)
                and not self._keeps_hard(index)
                and self.lengths[index] > FLOOR_MINUTES
            ):
                self.lengths[index] = FLOOR_MINUTES
                self.easy.add(index)
        # A rest day only where the week then keeps to its limit: beside a week the
        # athlete filled themselves it would cost training for nothing.
        spare = [index for index in self.sessions if not self._keeps_hard(index)]
        if self.over() > sum(self.lengths[index] for index in spare):
            return
        for index in sorted(spare, key=lambda i: -self.lengths[i]):
            if self.over() > slack:
                self.lengths[index] = 0
                self.rested.add(index)

    def changed(self) -> dict[int, tuple[dict, str]]:
        found = {}
        words = self.words
        for index, day in self.sessions.items():
            minutes = self.lengths[index]
            if index in self.rested:
                found[index] = (rest_days.rested(day, words.rest), words.rest)
            elif index in self.surplus:
                easy = _as_easy(day, minutes, words.easy_instead, words.purpose)
                found[index] = (easy, words.easy)
            elif index in self.easy:
                # The week's one hard session, with no room for it in the hours.
                easy = _as_easy(day, minutes, words.easy_description, words.purpose)
                found[index] = (easy, words.shorter)
            elif minutes != planned_minutes(day):
                found[index] = (shortened(day, minutes, words), words.shorter)
        return found


def within_limits(
    plan: list[dict],
    loads: Mapping[date, RecoveryWeekLoad],
    long_sessions: Mapping[date, tuple[LongSession, ...]],
    *,
    today: date,
    closed: Collection[str],
    hard_sessions: int,
    words: Words = RECOVERY,
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """``plan`` with its recovery weeks inside their limits; and why, per
    ``(date, slot)`` of the sessions changed.

    ``loads`` are the recovery weeks by their Monday
    (``plan_priors.recovery_week_loads``), ``long_sessions`` each week's limit
    for one ride or run. ``closed`` are the dates whose sessions stay.
    ``hard_sessions`` is the most such a week holds, the closed ones counted.
    ``words`` say which kind of week the loads are.
    """
    result = list(plan)
    reasons: dict[tuple[str, int], str] = {}
    for monday, load in loads.items():
        dates = {
            when.isoformat()
            for offset in range(7)
            if (when := monday + timedelta(days=offset)) >= today
        } - set(closed)
        sessions = {
            index: day
            for index, day in enumerate(plan)
            if str(day.get("date")) in dates
            and not day.get("completed")
            and not rest_days.is_rest(day)
            and workout_type(day) != "race"
        }
        whole = {(monday + timedelta(days=offset)).isoformat() for offset in range(7)}
        fixed = sum(
            _is_hard(day)
            for index, day in enumerate(plan)
            if index not in sessions
            and str(day.get("date")) in whole
            and not rest_days.is_rest(day)
        )
        week = _Week(load, sessions, max(hard_sessions - fixed, 0), words)
        if week.over() > STATED_HOURS_SLACK_MINUTES:
            week.hold_hard_sessions()
        week.hold_long_sessions(long_sessions.get(monday, ()))
        week.hold_total()
        for index, (day, reason) in week.changed().items():
            result[index] = day
            reasons[schemas.session_key(day)] = reason
    return result, reasons
