"""A session's watts come from its class and the profile FTP (ai-trainer-ops#391 C1).

The plan writer chose the watts of each session itself, and they drifted: the
app's endurance zone is 55–75 % of FTP, 165–225 W at an FTP of 300 W, while the
chat coach said 175–215 W and the nightly writer turned to 135–180 W from one
day on, without a word. Rides in the middle of the app's own zone 2 were then
scored below "Perfect" and told off.

So the model picks the *class* of a session, its ``workoutType``, and the code
sets the watts: one zone table, as fractions of the profile FTP, rounded to
:data:`TARGET_STEP_W`. The same table cuts the zones the coach and the ride
analysis are shown (``services.analysis.power_zone_boundaries``), so the plan,
the score and the coach quote the same numbers.

Pure: no I/O, no model, and nothing from the backend but this package.
"""

from __future__ import annotations

import re

# Standard (Coggan) 7-zone power model, as fractions of FTP. The six internal
# boundaries separate Z1..Z7 (#468).
POWER_ZONE_BOUNDARY_FRACTIONS = (0.55, 0.75, 0.90, 1.05, 1.20, 1.50)
POWER_ZONE_NAMES = (
    "Active Recovery",
    "Endurance",
    "Tempo",
    "Threshold",
    "VO2max",
    "Anaerobic Capacity",
    "Neuromuscular Power",
)

# Watts are set and shown to the nearest 5 W: 156.75 W is 155 W. A target to
# the watt promises a precision no power meter and no athlete rides to.
TARGET_STEP_W = 5

_Z = POWER_ZONE_BOUNDARY_FRACTIONS

# Each session class the plan uses and the share of FTP it is ridden at. Every
# range but two is a zone of the table above. Recovery is zone 1, which is open
# below, so it gets a floor of 40 %; sweet spot is the usual 88–94 %, the top of
# tempo into threshold. Endurance is 55–75 % (the owner's decision of
# 2026-12-20).
SESSION_CLASS_FRACTIONS: dict[str, tuple[float, float]] = {
    "recovery": (0.40, _Z[0]),
    "endurance": (_Z[0], _Z[1]),
    "tempo": (_Z[1], _Z[2]),
    "sweet_spot": (0.88, 0.94),
    "threshold": (_Z[2], _Z[3]),
    "vo2max": (_Z[3], _Z[4]),
}

# What the writers call these classes, in English and German. Read after
# lowercasing and with spaces, hyphens and underscores dropped, so "Zone 2",
# "zone-2" and "zone_2" are one word.
_SYNONYMS: dict[str, str] = {
    **dict.fromkeys(
        (
            "endurance",
            "enduranceride",
            "z2",
            "zone2",
            "base",
            "aerobic",
            "aerobicbase",
            "grundlage",
            "grundlagenausdauer",
            "ga",
            "ga1",
        ),
        "endurance",
    ),
    **dict.fromkeys(
        (
            "recovery",
            "recoveryride",
            "activerecovery",
            "z1",
            "zone1",
            "regeneration",
            "reko",
            "kompensation",
        ),
        "recovery",
    ),
    **dict.fromkeys(("tempo", "z3", "zone3"), "tempo"),
    **dict.fromkeys(("sweetspot",), "sweet_spot"),
    **dict.fromkeys(("threshold", "z4", "zone4", "schwelle", "ftp"), "threshold"),
    **dict.fromkeys(("vo2max", "vo2", "z5", "zone5"), "vo2max"),
}
_SEPARATORS = re.compile(r"[\s_\-]+")

# Classes ridden steadily: their day target is the session. An interval session
# of a harder class carries its watts in its intervals, and its day target is
# left to them.
STEADY_CLASSES = frozenset({"recovery", "endurance"})


def session_class(workout_type: object) -> str | None:
    """The class a ``workoutType`` names, or None for one with no watts of its
    own: rest, strength, intervals, a race, or a word the table does not know."""
    if not isinstance(workout_type, str):
        return None
    return _SYNONYMS.get(_SEPARATORS.sub("", workout_type.strip().lower()))


def round_watts(watts: float) -> int:
    """``watts`` to the nearest :data:`TARGET_STEP_W`, halves up."""
    return int(watts / TARGET_STEP_W + 0.5) * TARGET_STEP_W


def class_target(session: str | None, ftp: float | None) -> dict | None:
    """``{"low": …, "high": …}`` in watts for a class at ``ftp``, or None
    without a class or a usable FTP."""
    fractions = SESSION_CLASS_FRACTIONS.get(session or "")
    if fractions is None or not ftp or ftp <= 0:
        return None
    low, high = fractions
    return {"low": round_watts(low * ftp), "high": round_watts(high * ftp)}


# The day's fields the athlete reads as prose.
_TEXT_FIELDS = ("title", "description", "coachFeedback", "workoutPurpose")


def _range_pattern(low: int, high: int) -> re.Pattern:
    return re.compile(
        rf"(?<!\d){low}(?P<sep>\s*(?:–|-|—|to|bis)\s*){high}(?P<unit>\s*(?:W|watts?)\b)",
        re.IGNORECASE,
    )


def _with_range(text: str, old: dict, new: dict) -> str:
    return _range_pattern(old["low"], old["high"]).sub(
        lambda m: f"{new['low']}{m['sep']}{new['high']}{m['unit']}", text
    )


def _target(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    low, high = value.get("low"), value.get("high")
    if isinstance(low, bool) or isinstance(high, bool):
        return None
    if not isinstance(low, (int, float)) or not isinstance(high, (int, float)):
        return None
    return {"low": int(low), "high": int(high)}


# A watt range in a day's words, with the word that leads into it: "at
# 165–225 W", "(165-225 W)", "bei 165 bis 225 Watt". Struck from a terrain
# ride's words, which would otherwise quote the cap its target no longer has
# (review of PR #1451).
_WATT_RANGE_IN_WORDS = re.compile(
    r"\s*\(\s*\d{2,4}\s*(?:–|-|—|to|bis)\s*\d{2,4}\s*(?:W|watts?)\b[^)]*\)"
    r"|,?\s*(?:\b(?:at|around|bei|mit|um)\s+|@\s*)?\d{2,4}\s*(?:–|-|—|to|bis)\s*"
    r"\d{2,4}\s*(?:W|watts?)\b",
    re.IGNORECASE,
)


def _without_watt_ranges(text: str) -> str:
    stripped = _WATT_RANGE_IN_WORDS.sub("", text)
    return stripped if text[:1].isspace() else stripped.lstrip()


def without_watts(day: dict) -> dict:
    """``day`` with no watt target and no interval watts: a terrain ride
    (ai-trainer-ops#391 C3), where power swings with the ground and a cap is
    no guide. A watt range its words quote is struck; its heart-rate target
    and the rest of its words stay; a synonym of a class is written as the
    class."""
    if not isinstance(day, dict):
        return day
    changed = {k: v for k, v in day.items() if k not in ("targetPower", "target_power")}
    for key in _TEXT_FIELDS:
        text = day.get(key)
        if isinstance(text, str):
            changed[key] = _without_watt_ranges(text)
    points = day.get("keyFocusPoints")
    if isinstance(points, list):
        changed["keyFocusPoints"] = [
            _without_watt_ranges(p) if isinstance(p, str) else p for p in points
        ]
    session = session_class(day.get("workoutType"))
    if session is not None and day.get("workoutType") != session:
        changed["workoutType"] = session
    intervals = day.get("intervals")
    if isinstance(intervals, list):
        changed["intervals"] = [
            {k: v for k, v in interval.items() if k != "power"}
            if isinstance(interval, dict)
            else interval
            for interval in intervals
        ]
    return changed if changed != day else day


def with_class_target(
    day: dict, ftp: float | None, *, ride: bool, terrain: bool = False
) -> dict:
    """``day`` with the watts its class sets at ``ftp``.

    ``ride`` says whether the day is a ride: a run, a walk or a gym session has
    no watts to set, and neither has a day without an FTP; those, and a day
    whose ``workoutType`` names no class, are returned as they are. A synonym
    ("Grundlage", "GA1", "Z2", "base") is written as the class it names. A
    target the writer set that differs is replaced, and where the day's words
    quote that range ("135–180 W") they quote the new one. A day that had no
    target and whose words quote one range had its target there: that range
    becomes the class's (ai-trainer-ops#398). An interval session
    of a harder class keeps its target: the intervals carry its watts.

    A ``terrain`` ride (MTB, gravel: ``domain.ride_terrain``) gets no watts at
    all, whatever its class (ai-trainer-ops#391 C3): :func:`without_watts`.
    """
    if not isinstance(day, dict) or not ride:
        return day
    if terrain:
        return without_watts(day)
    raw = day.get("workoutType")
    session = session_class(raw)
    target = class_target(session, ftp)
    if session is None or target is None:
        return day
    changed: dict = {}
    if raw != session:
        changed["workoutType"] = session
    if session in STEADY_CLASSES or not day.get("intervals"):
        old = _target(day.get("targetPower"))
        if old != target:
            changed["targetPower"] = dict(target)
            if old is not None:
                changed.update(
                    rewritten_words(day, lambda t: _with_range(t, old, target))
                )
            else:
                # No target to look for: the words' one range was the target
                # (ai-trainer-ops#398).
                changed.update(_words_quoting(day, target))
    return {**day, **changed} if changed else day


def rewritten_words(day: dict, rewrite) -> dict:
    """The day's prose fields ``rewrite`` changes, with their new text."""
    changed: dict = {}
    for key in _TEXT_FIELDS:
        text = day.get(key)
        if isinstance(text, str):
            fixed = rewrite(text)
            if fixed != text:
                changed[key] = fixed
    points = day.get("keyFocusPoints")
    if isinstance(points, list):
        fixed_points = [rewrite(p) if isinstance(p, str) else p for p in points]
        if fixed_points != points:
            changed["keyFocusPoints"] = fixed_points
    return changed


# Any watt range in a day's words: "135–180 W", "135 bis 180 Watt", "135 to 180 W".
# Not a decimal's tail ("1.135–180 W") and not a ratio ("2–3 W/kg").
_ANY_WATT_RANGE = re.compile(
    r"(?<![\d.,])(?P<low>\d{2,4})(?P<sep>\s*(?:–|-|—|to|bis)\s*)(?P<high>\d{2,4})"
    r"(?P<unit>\s*(?:W|watts?)\b)(?!\s*/)",
    re.IGNORECASE,
)

# Words that make a range a part of the ride, not the ride: "the last 10
# minutes at 200–250 W", "Sprints mit 400 bis 450 W", "warm-up at 120–150 W".
# Such a sentence keeps its range (review of PR #1461).
_PART_OF_THE_RIDE = re.compile(
    r"\b(?:warm[\s-]?up|cool[\s-]?down|last|final|first|finish|sprints?|surges?"
    r"|efforts?|climbs?|hills?|intervals?|pick[\s-]?ups?|accelerations?|blocks?"
    r"|einfahren|ausfahren|aufwärm\w*|ausroll\w*|letzte[nmrs]?|erste[nmrs]?"
    r"|schluss|ende|antritte?|anstieg\w*|berg\w*|intervall\w*|steigerung\w*"
    r"|belastung\w*|bl[oö]ck\w*)\b",
    re.IGNORECASE,
)
_SENTENCE_END = re.compile(r"[.;!?\n]")


def _sentence_around(text: str, start: int, end: int) -> str:
    """The sentence of ``text`` that holds ``text[start:end]``. A full stop
    between digits ("1.5 h") does not end it."""
    begin = 0
    for m in _SENTENCE_END.finditer(text, 0, start):
        if not _decimal_point(text, m.start()):
            begin = m.end()
    stop = len(text)
    for m in _SENTENCE_END.finditer(text, end):
        if not _decimal_point(text, m.start()):
            stop = m.start()
            break
    return text[begin:stop]


def names_part_of_ride(text: str, start: int, end: int) -> bool:
    """Whether the sentence holding ``text[start:end]`` is about a part of the
    ride (a warm-up, a climb, the last minutes), not the ride."""
    return bool(_PART_OF_THE_RIDE.search(_sentence_around(text, start, end)))


def _decimal_point(text: str, at: int) -> bool:
    return (
        text[at] == "."
        and 0 < at < len(text) - 1
        and text[at - 1].isdigit()
        and text[at + 1].isdigit()
    )


def _effort_watts(day: dict) -> list[int]:
    intervals = day.get("intervals")
    if not isinstance(intervals, list):
        return []
    return [
        interval["power"]
        for interval in intervals
        if isinstance(interval, dict)
        and isinstance(interval.get("power"), (int, float))
        and not isinstance(interval.get("power"), bool)
    ]


def _words_quoting(day: dict, target: dict) -> dict:
    """The prose fields of ``day`` whose one watt range becomes ``target``
    (ai-trainer-ops#398).

    A field that quotes exactly one range quotes the session's target: the
    writer put its watts in the words alone, or in the words and a
    ``targetPower`` that has since been set from the class. Two ranges or more
    in one field (the ride and its efforts, say) are left as written. So is
    one range in a sentence that names a part of the ride (a warm-up, the last
    minutes, sprints, a climb), and one range above ``target`` that holds an
    interval's watts: each describes an effort, not the session.
    """
    efforts = _effort_watts(day)

    def rewrite(text: str) -> str:
        found = list(_ANY_WATT_RANGE.finditer(text))
        if len(found) != 1:
            return text
        m = found[0]
        low, high = sorted((int(m["low"]), int(m["high"])))
        if (low, high) == (target["low"], target["high"]):
            return text
        if low > target["high"] and any(low <= w <= high for w in efforts):
            return text
        if names_part_of_ride(text, m.start(), m.end()):
            return text
        return (
            f"{text[: m.start()]}{target['low']}{m['sep']}{target['high']}"
            f"{m['unit']}{text[m.end() :]}"
        )

    return rewritten_words(day, rewrite)


def with_words_at_target(day: dict) -> dict:
    """``day`` with a prose field's one watt range set to the day's own
    ``targetPower``, for a session ridden steadily: of a steady class, or of
    any class without intervals (the same days :func:`with_class_target` sets
    the target of). An interval session keeps its words; a day of no class or
    with no usable target is returned as it is (ai-trainer-ops#398)."""
    if not isinstance(day, dict):
        return day
    session = session_class(day.get("workoutType"))
    if session is None or session not in SESSION_CLASS_FRACTIONS:
        return day
    if session not in STEADY_CLASSES and day.get("intervals"):
        return day
    target = _target(day.get("targetPower"))
    if target is None:
        return day
    changed = _words_quoting(day, target)
    return {**day, **changed} if changed else day


def class_targets_line(ftp: float | None) -> str:
    """Each class's watts at ``ftp`` as one line, or "" without an FTP."""
    if not ftp or ftp <= 0:
        return ""
    parts = []
    for session, (low, high) in SESSION_CLASS_FRACTIONS.items():
        parts.append(
            f"{session} {round_watts(low * ftp)}–{round_watts(high * ftp)} W "
            f"({round(low * 100)}–{round(high * 100)} %)"
        )
    return "; ".join(parts)
