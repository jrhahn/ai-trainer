"""A planned session says what to do (ai-trainer-ops#451).

The plan writer once left the description out of ten days in one answer, and
every field of a plan day has a default, so the plan was stored with nothing to
read. It also writes hard sessions like "65 minutes with threshold intervals at
225–265 W": no count, no length, nothing to ride by.

So a writer's answer is checked for both. The writer is asked once more
(:func:`rewrite_request`); what is still missing gets fixed words and blocks by
the session's type and length (:func:`completed`). The words are fixed, so their
German is too (``plan_translations.FIXED``).

Only words a session clearly lacks are missing. Blocks can stand in ``intervals``,
in the description or in the title; a tempo ride at one effort from start to end is
its own block. A race, gym work, a walk and a ride off the road, which is guided by
feel, need none.

Pure: no I/O, no model.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

import schemas
from domain import power_targets, ride_terrain
from domain.activity_identity import SPORT_CYCLING, SPORT_RUNNING, SPORT_STRENGTH
from domain.duration_range import duration_range
from domain.plan_day import INTENSITY_TYPES, planned_minutes, workout_type

NO_WORDS = "no description"
NO_BLOCKS = "no blocks"

# --- Whether the words name the blocks -------------------------------------------

# "3x10 min", "5 x 4", "6 × 1000 m"; not "2 x 500 ml".
_SETS = re.compile(r"(?<!\d)\d{1,2}\s?[x×]\s?\d{1,4}(?!\d)(?!\s?ml\b)", re.IGNORECASE)
_NUMBER_WORDS = (
    "one|two|three|four|five|six|eight|ten|twelve|fifteen|twenty|thirty|forty|"
    "eine|zwei|drei|vier|fünf|sechs|acht|zehn|zwölf|fünfzehn|zwanzig|dreißig|vierzig"
)
_LENGTH = re.compile(
    rf"(?<![\w.,])(?:(?P<low>\d{{1,3}})(?:\s?(?:–|-|to|bis)\s?\d{{1,3}})?"
    rf"|(?:{_NUMBER_WORDS}))"
    r"[\s-]?(?:(?P<hours>h|hours?|stunden?)|(?P<km>km|kilomet(?:er|re)s?)"
    r"|min|mins|minutes?|minuten?|minütige[nrsm]?|s|secs?|seconds?|sekunden?)\b"
    r"(?P<at>(?:\stotal)?\s(?:at|bei)\s\d)?",
    re.IGNORECASE,
)
_CLAUSE_END = re.compile(
    r"[.;,:()\n]|\b(?:then|and|with|before|after|dann|danach|und|mit|vor|nach)\b",
    re.IGNORECASE,
)
# What makes a length no block of work: the easy parts, the breaks, a timing.
_NOT_WORK = re.compile(
    r"\b(?:warm\w*|cool\w*|eas(?:y|ily)|recover\w*|rest|breaks?|between|spin\w*|total"
    r"|endurance|zone [12]|z[12]|every|"
    r"einfahren|einrollen|ausfahren|ausrollen|aufwärmen|auslaufen|einlaufen|locker\w*"
    r"|pausen?|zwischen|dazwischen|gesamt|insgesamt|alle)\b",
    re.IGNORECASE,
)


def _names_blocks(text: object, day: Mapping) -> bool:
    """Whether ``text`` names a block of work: a repeat, or a length that is
    neither the whole session's nor an easy part's."""
    if not isinstance(text, str):
        return False
    if _SETS.search(text):
        return True
    whole = duration_range(day)[0] or planned_minutes(day)
    for clause in _CLAUSE_END.split(text):
        easy = _NOT_WORK.search(clause)
        for match in _LENGTH.finditer(clause):
            if match["km"]:
                # A distance is a session's length on a ride; a run is set by it.
                if not easy and schemas.day_sport(day) == SPORT_RUNNING:
                    return True
                continue
            if match["hours"] and not match["low"]:
                continue  # "one hour with ...": the session, not a part of it.
            minutes = int(match["low"] or 0) * (60 if match["hours"] else 1)
            if minutes >= whole:
                # "75 minutes at 190–225 W": the whole ride is the block, at an
                # effort that can be held that long.
                if match["at"] and workout_type(day) == "tempo":
                    return True
            elif not easy:
                return True
    return False


def _has_steps(day: Mapping) -> bool:
    steps = day.get("intervals")
    return isinstance(steps, list) and any(
        isinstance(step, Mapping) and step.get("duration") for step in steps
    )


# --- The blocks a hard session gets ----------------------------------------------


@dataclass(frozen=True)
class Blocks:
    """``count`` times ``work`` minutes, ``rest`` minutes easy in between."""

    count: int
    work: int
    rest: int

    @property
    def minutes(self) -> int:
        return self.count * self.work + (self.count - 1) * self.rest


# Per type, from the shortest session to the longest: heuristic, the usual blocks
# of each type, each session at the low end of what its length could hold.
_BLOCKS: dict[str, tuple[Blocks, ...]] = {
    "tempo": (Blocks(1, 10, 0), Blocks(2, 10, 5), Blocks(2, 15, 5), Blocks(3, 15, 5)),
    "sweet_spot": (
        Blocks(2, 5, 3),
        Blocks(2, 8, 4),
        Blocks(3, 10, 5),
        Blocks(3, 12, 5),
    ),
    "threshold": (Blocks(2, 4, 2), Blocks(2, 8, 4), Blocks(3, 8, 4), Blocks(3, 10, 5)),
    "vo2max": (Blocks(3, 2, 2), Blocks(4, 3, 3), Blocks(5, 3, 3)),
}
# "Intervals" says no intensity: the harder of the sustainable ones.
_KIND = {"intervals": "threshold", "sweetspot": "sweet_spot"}
# Easy time around the blocks, to warm up and to roll out; less in a session too short
# for the smallest blocks and this.
_AROUND_MINUTES = 30
# Below this a session holds no blocks worth naming.
MIN_BLOCK_SESSION_MINUTES = 30


def blocks_for(kind: str, minutes: int) -> Blocks:
    """The largest blocks of ``kind`` that fit a session of ``minutes``."""
    table = _BLOCKS[_KIND.get(kind, kind)]
    fitting = [b for b in table if b.minutes + _AROUND_MINUTES <= minutes]
    return fitting[-1] if fitting else table[0]


_EFFORT = {
    "tempo": (
        "at a brisk effort at which you can still speak in short sentences",
        "zügig, so dass du noch in kurzen Sätzen sprechen kannst",
    ),
    "sweet_spot": (
        "just below your threshold: hard, but under control",
        "knapp unter deiner Schwelle: hart, aber kontrolliert",
    ),
    "threshold": (
        "about as hard as you could hold for an hour",
        "etwa so hart, wie du es eine Stunde lang durchhalten könntest",
    ),
    "vo2max": (
        "very hard, so that you can only say single words",
        "sehr hart, so dass du nur noch einzelne Wörter sagen kannst",
    ),
}


def _blocks_words(kind: str, blocks: Blocks) -> tuple[str, str]:
    """What to do, in English and in German."""
    english, german = _EFFORT[kind]
    if blocks.count == 1:
        return (
            f"Warm up easily for at least 10 minutes. Then do {blocks.work} minutes in "
            f"one go, {english}. Take the rest of the session easy.",
            f"Wärm dich mindestens 10 Minuten locker auf. Dann {blocks.work} Minuten am "
            f"Stück, {german}. Den Rest der Einheit locker.",
        )
    return (
        f"Warm up easily for at least 10 minutes. Then do {blocks.count} x {blocks.work} "
        f"minutes, {english}. Take {blocks.rest} minutes easy between them, and the rest "
        "of the session easy.",
        f"Wärm dich mindestens 10 Minuten locker auf. Dann {blocks.count} x "
        f"{blocks.work} Minuten, {german}. Dazwischen jeweils {blocks.rest} Minuten "
        "locker, und den Rest der Einheit auch.",
    )


# --- The words of a session without any -------------------------------------------

LONG_MINUTES = 120

STEPS = "Warm up easily, do the blocks listed below, and take the rest easy."
RECOVERY = (
    "Very easy the whole time, easier than feels necessary. You should feel fresher "
    "afterwards than before."
)
EASY = "Easy and even the whole time, at an effort you could talk through."
EASY_LONG = (
    "Easy and even the whole time, at an effort you could talk through. Start eating "
    "and drinking in the first hour, and keep doing so."
)
HARD_SHORT = "Warm up easily, then a few short, brisk efforts with easy breaks between."
OFFROAD = (
    "Ride by feel: brisk where the ground asks for it, easy in between. Start and end "
    "easy."
)
STRENGTH = (
    "Strength work with clean form. End each set while you could still do two or three "
    "more repetitions."
)
RACE = (
    "Race day. Start more slowly than you feel like, eat and drink from early on, and "
    "keep something for the last part."
)

GERMAN = {
    STEPS: (
        "Wärm dich locker auf, mach die unten aufgeführten Blöcke und den Rest locker."
    ),
    RECOVERY: (
        "Die ganze Zeit sehr locker, lockerer als dir nötig vorkommt. Danach solltest du "
        "dich frischer fühlen als davor."
    ),
    EASY: (
        "Die ganze Zeit locker und gleichmäßig, so dass du dich unterhalten könntest."
    ),
    EASY_LONG: (
        "Die ganze Zeit locker und gleichmäßig, so dass du dich unterhalten könntest. "
        "Iss und trink schon in der ersten Stunde und dann regelmäßig weiter."
    ),
    HARD_SHORT: (
        "Wärm dich locker auf, dann ein paar kurze, zügige Belastungen mit lockeren "
        "Pausen dazwischen."
    ),
    OFFROAD: (
        "Fahr nach Gefühl: zügig, wo das Gelände es verlangt, dazwischen locker. Anfang "
        "und Ende locker."
    ),
    STRENGTH: (
        "Krafttraining mit sauberer Ausführung. Beende jeden Satz, solange du noch zwei "
        "oder drei Wiederholungen schaffen würdest."
    ),
    RACE: (
        "Renntag. Fang langsamer an, als dir zumute ist, iss und trink von Anfang an und "
        "heb dir etwas für den letzten Teil auf."
    ),
    **dict(
        _blocks_words(kind, blocks)
        for kind, table in _BLOCKS.items()
        for blocks in table
    ),
}


# --- One day ----------------------------------------------------------------------


def _is_strength(day: Mapping) -> bool:
    return workout_type(day) == "strength" or schemas.day_sport(day) == SPORT_STRENGTH


def _takes_blocks(day: Mapping) -> bool:
    """A hard ride or run long enough for blocks, on ground that allows them."""
    kind = workout_type(day)
    return (
        kind in INTENSITY_TYPES
        and kind != "race"
        and schemas.day_sport(day) in (SPORT_CYCLING, SPORT_RUNNING)
        and not ride_terrain.is_terrain_day(day)
        and planned_minutes(day) >= MIN_BLOCK_SESSION_MINUTES
    )


def missing(day: Mapping) -> str | None:
    """What ``day`` lacks to be done as planned: :data:`NO_WORDS`,
    :data:`NO_BLOCKS`, or None."""
    if not planned_minutes(day):
        return None
    if _takes_blocks(day) and not (
        _has_steps(day)
        or _names_blocks(day.get("description"), day)
        or _names_blocks(day.get("title"), day)
    ):
        return NO_BLOCKS
    return None if str(day.get("description") or "").strip() else NO_WORDS


def _words(day: Mapping) -> str:
    kind = workout_type(day)
    if _is_strength(day):
        return STRENGTH
    if kind == "race":
        return RACE
    if _has_steps(day):
        return STEPS
    if kind in INTENSITY_TYPES:
        return OFFROAD if ride_terrain.is_terrain_day(day) else HARD_SHORT
    if kind == "recovery":
        return RECOVERY
    return EASY_LONG if planned_minutes(day) >= LONG_MINUTES else EASY


def _middle(target: object) -> int | None:
    if not isinstance(target, Mapping):
        return None
    try:
        return round((int(target["low"]) + int(target["high"])) / 2)
    except (KeyError, TypeError, ValueError):
        return None


def _with_blocks(day: Mapping, ftp: float | None) -> dict:
    kind = _KIND.get(workout_type(day), workout_type(day))
    blocks = blocks_for(kind, planned_minutes(day))
    step: dict = {"duration": blocks.work * 60}
    changed: dict = {"description": _blocks_words(kind, blocks)[0]}
    target = power_targets.class_target(kind, ftp)
    if target and schemas.day_sport(day) == SPORT_CYCLING:
        changed["targetPower"] = target
        step["power"] = power_targets.round_watts(_middle(target) or 0)
    elif heart_rate := _middle(day.get("targetHeartRate")):
        step["heartRate"] = heart_rate
    changed["intervals"] = [
        {**step, "rest": blocks.rest * 60 if n < blocks.count else 0}
        for n in range(1, blocks.count + 1)
    ]
    # A cue that names a length was written for blocks nobody can know now.
    if isinstance(points := day.get("keyFocusPoints"), list):
        changed["keyFocusPoints"] = [
            point
            for point in points
            if not (
                isinstance(point, str)
                and (_SETS.search(point) or _LENGTH.search(point))
            )
        ]
    return {**day, **changed}


def completed(day: dict, ftp: float | None) -> dict:
    """``day`` with fixed words, and blocks where it needs them, for what it lacks."""
    lacks = missing(day)
    if lacks is None:
        return day
    if lacks == NO_BLOCKS:
        return _with_blocks(day, ftp)
    return {**day, "description": _words(day)}


def rewrite_request(days: list[dict]) -> str:
    """What the writer is asked for the ``days`` that lack something, or ""."""
    lines = []
    for day in days:
        lacks = missing(day)
        if lacks == NO_BLOCKS:
            lines.append(
                f"{day.get('date')} ({workout_type(day)}): the description names no "
                "blocks to do"
            )
        elif lacks:
            lines.append(f"{day.get('date')} ({workout_type(day)}): no description")
    if not lines:
        return ""
    return (
        "\n\nAutomatic check: these sessions cannot be done as written. "
        + "; ".join(lines)
        + '. Every session needs a "description" of 2-4 sentences. A hard one names its '
        "blocks there (how many, how long, how long the easy time between), and lists "
        'them in "intervals". Return your whole answer again, in the same JSON form.'
    )
