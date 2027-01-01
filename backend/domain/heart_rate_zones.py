"""The athlete's heart-rate zones, from their own rides where those allow it
(ai-trainer-ops#449).

Zones were fixed shares of the maximum heart rate. For an athlete whose easy
rides sat at 141-149 bpm they asked for 110-129 bpm beside 130-180 W: a session
nobody could ride as written. And each writer worked out its own shares, so one
plan asked for an endurance ride under 130 bpm and the next day under 148.

So there is one source, :func:`for_user`, read by every prompt, by the plan gate
and by the screen. It gives one of two things:

- zones **from rides**: the heart rate the athlete has at the watts of each power
  zone, so the bpm and the watts of a session describe the same effort;
- zones from **fixed shares of the maximum heart rate**, marked as rough, with
  the reason the rides could not be used.

Which rides count. The comparable rides of the Efficiency Factor
(:func:`domain.efficiency_factor.comparable_ride`): road rides of 45 minutes or
more, with a measured normalized power, even enough, at endurance intensity and
with a clean heart-rate stream, at true power where a power meter was corrected.
The length covers the lag of the heart rate behind the effort at the start, the
evenness covers coasting and surges. Two more are left out here, because they
move a heart rate by more than a zone is wide: rides in the heat
(:data:`HOT_C`) and rides whose heart rate drifted away from the power
(:data:`MAX_DRIFT`).

From rides to zones. The rides all sit in the endurance zone, so that is where
they measure: their median watts and median heart rate are one solid point. From
it a straight line leads to the maximum heart rate at the power where it is
reached (:data:`POWER_AT_MAX_HR`), as heart rate and power rise together in a
straight line between easy and nearly all-out. A line fitted to the rides
themselves would be worse: their watts lie close together, so its slope is
mostly noise. The upper zones are therefore worked out, not measured, and the
coach is told so. Without a stated maximum only the two lowest zones are given.

Steady from ride to ride. Medians over :data:`WINDOW_DAYS`, and a new point
replaces the stored one only when it moves the heart rate by
:data:`MIN_MOVE_BPM` or more. What is stored is the point, never the zones: a
new FTP or maximum heart rate moves the zones at once, everywhere.

Pure: no database, no clock.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta

from domain import efficiency_factor as ef
from domain import power_targets

# -- Which rides count, and how many -----------------------------------------

# Twelve weeks: long enough for a few endurance rides a fortnight, short enough
# that the heart rate still belongs to today's fitness.
WINDOW_DAYS = 84
# As many as the Efficiency Factor needs for its two windows.
MIN_RIDES = 2 * ef.EF_MIN_RIDES_PER_WINDOW
# First to last: six rides in one week may all be one heat wave or one cold.
MIN_SPAN_DAYS = 14
# Zones once taken from rides stay until fewer than this are left in the window,
# so they do not come and go around the minimum.
KEEP_RIDES = 3
# From here on heat raises the heart rate at the same power.
HOT_C = 28.0
# How far the heart rate per watt may rise from the first half to the second.
# 5 % is the usual mark of a well-paced endurance ride; above 8 % the average
# says more about fatigue or thirst than about the effort.
MAX_DRIFT = 0.08

# -- Whether they agree ------------------------------------------------------

# The median distance (bpm) of the rides from the line through their middle.
MAX_SCATTER_BPM = 5.0
# The same once zones come from rides: a little wider, so they do not flip.
KEEP_SCATTER_BPM = 7.0
# Less than this is not worth moving every target for.
MIN_MOVE_BPM = 3.0
# A recorded heart rate this far above the stated maximum says the maximum is
# wrong. Asked of two rides: one may be a sensor.
ABOVE_MAX_BPM = 5

# -- The line ----------------------------------------------------------------

# The heart rate reaches its maximum at maximal aerobic power, and a threshold
# is about 75 % of that (``domain.limiter_detection``), as a share of FTP.
POWER_AT_MAX_HR = 1 / 0.75
# The heart rate at threshold as a share of the maximum: the app's own figure
# (``domain.training_load``, ``services.analysis``), for an athlete who gave no
# maximum, and the range a rider's own line may put it in. Outside it the FTP,
# the maximum or the strap is wrong.
TYPICAL_THRESHOLD_SHARE = 0.87
THRESHOLD_SHARE_RANGE = (0.80, 0.93)
# The maximum a line without a stated one may lead to.
PLAUSIBLE_MAX_BPM = (120, 220)
# How far from the endurance zone, as shares of the present FTP, the rides'
# middle may lie. Further off, the FTP has moved since or is wrong.
POINT_RANGE = (0.45, 0.90)
# The lowest target must be this far above the resting heart rate.
ABOVE_RESTING_BPM = 10

# -- The fixed shares --------------------------------------------------------

FIXED_SHARES = (0.60, 0.70, 0.80, 0.90)
# Each session class as shares of the maximum: its zone of the table above.
# Recovery gets a floor, and sweet spot lies across two zones, as with watts.
FIXED_CLASS_SHARES: dict[str, tuple[float, float]] = {
    "recovery": (0.50, 0.60),
    "endurance": (0.60, 0.70),
    "tempo": (0.70, 0.80),
    "sweet_spot": (0.75, 0.85),
    "threshold": (0.80, 0.90),
    "vo2max": (0.90, 1.00),
}

RIDES = "rides"
MAX_HR = "max_hr"

# Why the rides were not used.
FEW_RIDES = "few_rides"
SCATTER = "scatter"
ABOVE_MAX = "above_max"
IMPLAUSIBLE = "implausible"

# The keys of ``User.heart_rate_line``.
_WATTS, _BPM, _COUNT, _REASON, _SEEN_MAX = "watts", "bpm", "rides", "reason", "seenMax"
# The day a medication that blunts the heart rate was noted, and the first day
# whose rides count again after it.
_OFF_SINCE, _RIDES_FROM = "offSince", "ridesFrom"
# Whether the athlete gave heart rates of their own in the chat, and whether what
# they wrote before this was kept has been read for it.
_OWN, _OWN_READ = "ownStated", "ownRead"
_KEPT = (_OFF_SINCE, _RIDES_FROM, _OWN, _OWN_READ)


def _stored(line: object) -> dict:
    return dict(line) if isinstance(line, Mapping) else {}


@dataclass(frozen=True)
class HeartRateZones:
    """Zones that hold for rides, and what each session class is ridden at."""

    source: str
    # Where zone 1 ends, zone 2 ends and so on: four edges, or two where only
    # the lowest zones are known.
    edges: tuple[int, ...]
    top: int | None
    targets: dict[str, tuple[int, int]] = field(default_factory=dict)
    rides: int = 0
    # Why the rides were not used; ``None`` when they were.
    reason: str | None = None

    @property
    def rough(self) -> bool:
        return self.source == MAX_HR

    def as_dict(self) -> dict[str, dict[str, int]]:
        """``{"zone1": {"low": 0, "high": …}, …}``, each zone beginning where
        the one below it ends."""
        bounds = [0, *self.edges, *([self.top] if self.top is not None else [])]
        return {
            f"zone{i}": {"low": low, "high": high}
            for i, (low, high) in enumerate(zip(bounds, bounds[1:]), 1)
        }


def fixed_zones(
    max_hr: int, *, reason: str | None = None, rides: int = 0
) -> HeartRateZones:
    """Zones as fixed shares of the maximum heart rate."""
    return HeartRateZones(
        source=MAX_HR,
        edges=tuple(round(max_hr * share) for share in FIXED_SHARES),
        top=max_hr,
        targets={
            session: (round(max_hr * low), round(max_hr * high))
            for session, (low, high) in FIXED_CLASS_SHARES.items()
        },
        rides=rides,
        reason=reason,
    )


def _typical_share(intensity: float) -> float:
    """The heart rate at ``intensity`` (share of FTP) as a share of the maximum,
    for a typical rider."""
    per_intensity = (1 - TYPICAL_THRESHOLD_SHARE) / (POWER_AT_MAX_HR - 1)
    return 1 - per_intensity * (POWER_AT_MAX_HR - intensity)


def _zones_from_line(
    watts: float,
    bpm: float,
    *,
    ftp: float,
    max_hr: int | None,
    resting_hr: int | None,
    rides: int,
) -> HeartRateZones | None:
    """Zones on the line from the rides' middle to the maximum heart rate, or
    ``None`` where the figures cannot all be right."""
    middle = watts / ftp
    if not POINT_RANGE[0] <= middle <= POINT_RANGE[1]:
        return None
    top = max_hr or bpm / _typical_share(middle)
    if not PLAUSIBLE_MAX_BPM[0] <= top <= PLAUSIBLE_MAX_BPM[1]:
        return None
    slope = (top - bpm) / (POWER_AT_MAX_HR - middle)

    def at(intensity: float) -> float:
        return bpm + slope * (intensity - middle)

    low, high = THRESHOLD_SHARE_RANGE
    if not low <= at(1.0) / top <= high:
        return None
    targets = {
        session: (round(at(lower)), round(at(upper)))
        for session, (lower, upper) in power_targets.SESSION_CLASS_FRACTIONS.items()
    }
    if resting_hr and targets["recovery"][0] < resting_hr + ABOVE_RESTING_BPM:
        return None
    edges = tuple(
        round(at(share)) for share in power_targets.POWER_ZONE_BOUNDARY_FRACTIONS[:4]
    )
    if max_hr is None:
        # Nothing of the rider's own stands behind the upper end of the line.
        return HeartRateZones(
            RIDES,
            edges[:2],
            None,
            {session: targets[session] for session in ("recovery", "endurance")},
            rides,
        )
    return HeartRateZones(RIDES, edges, max_hr, targets, rides)


def zones(
    line: object,
    *,
    max_hr: int | None,
    ftp: float | None,
    resting_hr: int | None = None,
) -> HeartRateZones | None:
    """The zones that hold now: from the stored ``line`` where it fits the
    athlete's FTP and heart rates, else fixed shares of the maximum, else
    ``None`` without a maximum."""
    stored = _stored(line)
    rides = int(stored.get(_COUNT) or 0)
    reason = stored.get(_REASON) or FEW_RIDES
    seen = stored.get(_SEEN_MAX)
    if max_hr and seen and seen > max_hr + ABOVE_MAX_BPM:
        reason = ABOVE_MAX
    elif stored.get(_WATTS) and ftp and ftp > 0:
        own = _zones_from_line(
            stored[_WATTS],
            stored[_BPM],
            ftp=ftp,
            max_hr=max_hr,
            resting_hr=resting_hr,
            rides=rides,
        )
        if own is not None:
            return own
        reason = IMPLAUSIBLE
    return fixed_zones(max_hr, reason=reason, rides=rides) if max_hr else None


def for_user(user: object, *, max_hr: int | None = None) -> HeartRateZones | None:
    """The zones of this athlete, the one place everything reads them from.
    ``None`` while a medication blunts the heart rate (ai-trainer-ops#184).
    ``max_hr`` is a maximum stated with a request and not stored yet."""
    if getattr(user, "heart_rate_targets_off", False):
        return None
    return zones(
        getattr(user, "heart_rate_line", None),
        max_hr=max_hr or getattr(user, "max_heart_rate", None),
        ftp=getattr(user, "current_ftp", None),
        resting_hr=getattr(user, "resting_heart_rate", None),
    )


# -- Reading the rides -------------------------------------------------------


def _signal(row: object, key: str) -> float | None:
    blob = getattr(row, "perf_signals", None)
    value = blob.get(key) if isinstance(blob, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _hot(row: object) -> bool:
    return any(
        isinstance(value := getattr(row, name, None), (int, float)) and value >= HOT_C
        for name in ("weather_temperature_c", "weather_apparent_temperature_c")
    )


def _drifted(row: object) -> bool:
    """Whether the heart rate rose by more than :data:`MAX_DRIFT` against the
    power from the first half to the second. Not known for every ride: an older
    one is then judged by the other filters alone."""
    first_hr, second_hr, first_w, second_w = (
        _signal(row, key)
        for key in (
            "first_half_hr",
            "second_half_hr",
            "first_half_power",
            "second_half_power",
        )
    )
    if not first_hr or not second_hr or not first_w or not second_w:
        return False
    return (second_hr / second_w) / (first_hr / first_w) - 1 > MAX_DRIFT


def _seen_max(rows: list) -> int | None:
    """The highest heart rate that two bike rides with a clean stream reached."""
    peaks = sorted(
        peak
        for row in rows
        if ef.power_model_applies(getattr(row, "sport_type", None))
        and ef.clean_average_heart_rate(row) is not None
        and (peak := _signal(row, "max_hr")) is not None
        and peak <= ef.HR_PLAUSIBLE_MAX_BPM
    )
    return round(peaks[-2]) if len(peaks) >= 2 else None


def measured_line(
    rows: list,
    today: date,
    *,
    ftp: float | None,
    previous: object = None,
) -> dict:
    """What the athlete's rides say today, as stored on ``User.heart_rate_line``:
    the point (``watts``, ``bpm``) the zones are drawn through, or the ``reason``
    there is none. ``previous`` is what is stored now."""
    before = _stored(previous)
    line: dict = {k: before[k] for k in _KEPT if k in before}
    start = (today - timedelta(days=WINDOW_DAYS - 1)).isoformat()
    first_day = max(start, str(before.get(_RIDES_FROM) or ""))
    recent = [
        row
        for row in rows or ()
        if (on := ef.ride_date(row)) is not None
        and first_day <= on.isoformat() <= today.isoformat()
    ]
    if (seen := _seen_max(recent)) is not None:
        line[_SEEN_MAX] = seen
    counted = [
        (ef.ride_date(row), *ride)
        for row in recent
        if (ride := ef.comparable_ride(row)) is not None
        and not _hot(row)
        and not _drifted(row)
    ]
    line[_COUNT] = len(counted)
    held = bool(before.get(_WATTS))
    days = [on for on, _watts, _bpm in counted]
    if not ftp or len(counted) < (KEEP_RIDES if held else MIN_RIDES):
        return {**line, _REASON: FEW_RIDES}
    if not held and (max(days) - min(days)).days < MIN_SPAN_DAYS:
        return {**line, _REASON: FEW_RIDES}

    watts = statistics.median(w for _on, w, _bpm in counted)
    bpm = statistics.median(b for _on, _watts, b in counted)

    def expected(at_watts: float, from_watts: float, from_bpm: float) -> float:
        return (
            from_bpm * _typical_share(at_watts / ftp) / _typical_share(from_watts / ftp)
        )

    scatter = statistics.median(
        abs(b - expected(w, watts, bpm)) for _on, w, b in counted
    )
    if scatter > (KEEP_SCATTER_BPM if held else MAX_SCATTER_BPM):
        return {**line, _REASON: SCATTER}
    if held and (
        len(counted) < MIN_RIDES
        or abs(bpm - expected(watts, before[_WATTS], before[_BPM])) < MIN_MOVE_BPM
    ):
        return {**line, _WATTS: before[_WATTS], _BPM: before[_BPM]}
    return {**line, _WATTS: round(watts), _BPM: round(bpm, 1)}


def medication_noted(line: object, today: date) -> dict:
    """``line`` with the day a medication that blunts the heart rate was noted."""
    stored = _stored(line)
    return {_OFF_SINCE: today.isoformat(), **stored}


def medication_over(line: object, today: date, *, taken_back: bool = False) -> dict:
    """``line`` once heart rate counts again: only rides from now on, as the ones
    before were ridden with a blunted heart rate. ``taken_back`` on the day it
    was noted is a misreading put right, and the rides still count."""
    stored = _stored(line)
    since = stored.pop(_OFF_SINCE, None)
    if taken_back and since == today.isoformat():
        return stored
    return {
        **{k: stored[k] for k in (_OWN, _OWN_READ) if k in stored},
        _RIDES_FROM: today.isoformat(),
        _REASON: FEW_RIDES,
    }


# -- Heart rates the athlete gave themselves ---------------------------------

# Not after "max." and the like ("max. Puls 135" is one statement), nor after a
# single letter: "z. B.", "d. h.", "i.e.".
_SENTENCES = re.compile(
    r"(?<=[.!?])(?<!\b\w\.)(?<!\b(?:ca|dr)\.)(?<!\b(?:max|bzw|ggf|usw)\.)"
    r"(?<!\b(?:evtl|inkl)\.)\s+|\n+",
    re.IGNORECASE,
)
# These are only searched for, so a word that may begin or end in anything
# ("Trainingspuls", "Schwellenpuls") is given by its fixed part alone: "\w*" on both
# sides of it says nothing more, and leaves a repeated part many ways to match.
_BEATS = re.compile(
    r"puls(?:e|es|en|zonen?|limit|grenze|obergrenze|bereiche?)?\b"
    r"|\b(?:bpm|hf|lthr"
    r"|herzfrequenz\w*|herzschl\w+|schl(?:ä|ae)gen?|heart[\s-]*rate|hr|beats)\b",
    re.IGNORECASE,
)
# A number that can be a heart rate: 80 to 209, and no watts ("150-180 W"), distance
# or time.
_FIGURE = re.compile(
    r"(?<![\d.,])(?:[89]\d|1\d\d|20\d)(?!\d)"
    r"(?!(?:\s*(?:–|-|to|bis)\s*\d+)?\s*(?:w|watts?|km|min\w*)\b)",
    re.IGNORECASE,
)
_DOCTOR = re.compile(
    r"(?:arzt|ärzte|ärztin|aerztin)\b|mediziner"
    r"|\b(?:kardio(?:log\w*)?|sportmedizin\w*|physio\w*|therapeut\w*|reha|klinik|krankenhaus"
    r"|(?:belastungs[\s-]*)?ekg|doctors?|doc|gp|physician|cardiolog\w*|therapist"
    r"|rehab|clinic|hospital)\b",
    re.IGNORECASE,
)
_MEASURED = re.compile(
    r"\b(?:laktat\w*|leistungsdiagnos\w*|spiro\w*|lactate|lab(?:or)?[\s-]*test\w*"
    r"|ramp[\s-]*test\w*|stufentest\w*|cpet)\b",
    re.IGNORECASE,
)
# A maximum goes on the profile.
_MAXIMUM = re.compile(
    r"\b(?:maximalpuls|maxpuls|hfmax|max\w*\.?\s*(?:hr|heart[\s-]*rate|herzfrequenz))\b",
    re.IGNORECASE,
)
_MINE = re.compile(r"\b(?:my|mein\w*|ich|i)\b", re.IGNORECASE)
_ZONE = re.compile(
    r"schwelle|zonen\b"
    r"|\b(?:z(?:one)?\s*[1-5]|ga\s*[12]|grundlage\w*|threshold|lthr"
    r"|lt[12]|aerobic|zones?)\b",
    re.IGNORECASE,
)
_LIMIT = re.compile(
    r"limit|grenze\b"
    r"|\b(?:soll\w*|darf|dürfen|möchte|will|want|should|must|have\s+to|need\s+to|keep"
    r"|stay|halte|bleibe?n?|erlaubt|allowed|supposed)\b",
    re.IGNORECASE,
)
_BOUND = re.compile(
    r"limit|grenze\b"
    r"|\b(?:über\w*|ueber\w*|unter|höchstens|maximal|max|höher|mehr|nur|zwischen"
    r"|trainingspuls|above|over|below|under|exceed|between|higher|more\s+than|up\s+to"
    r"|capp?(?:ed)?|zu\s+hoch|too\s+high"
    r"|bis\s+(?:\w+\s+){0,2}\d{2,3})\b",
    re.IGNORECASE,
)
# What a doctor said, or what the athlete may do: a statement also in a sentence
# that ends by asking something ("..., does the plan fit?"). Not "Soll ich ...?".
_ICH_DARF = re.compile(r"\bich\s+(?:darf|soll)\b", re.IGNORECASE)
_ONLY = re.compile(r"\b(?:nur|nicht|maximal|höchstens|unter)\b", re.IGNORECASE)
_NOT_ALLOWED = re.compile(
    r"\bi(?:'m|’m|\s+am)\s+(?:not|only)\s+(?:allowed|supposed)\b",
    re.IGNORECASE,
)
_SAID = re.compile(
    r"\b(?:sag\w*|mein(?:t|te)|hat|haben|will|laut|told|says?|said|wants?|has|gave)\b",
    re.IGNORECASE,
)
# "The plan says under 129, I can't ride that": about the app's figure.
_THE_APPS = re.compile(
    r"\b(?:plan\w*|einheit\w*|sessions?|workouts?|coach|app|du|dein\w*|you|your"
    r"|schaffe?|can'?t|cannot|impossible|unmöglich)\b",
    re.IGNORECASE,
)
_KANN = re.compile(r"\b(?:kann|geht|klappt)\b", re.IGNORECASE)
_NICHT = re.compile(r"\bnicht\b", re.IGNORECASE)
_THE_PLAN_SAYS = re.compile(
    r"\b(?:laut|according\s+to)\b[^.!?]{0,20}\b(?:plan\w*|coach|app|dir|you)\b"
    r"|\b(?:plan\w*|einheit\w*|sessions?|workouts?|coach|app|du|you)\s+"
    r"(?:sag\w*|says?|said|steht|gib\w*|will|wants?)\b",
    re.IGNORECASE,
)


def _followed_by(first: re.Pattern, then: re.Pattern, text: str) -> bool:
    """Whether ``then`` comes somewhere after ``first``: two searches in a row, as
    one pattern would read on to the end again from every ``first``."""
    start = first.search(text)
    return bool(start and then.search(text, start.end()))


def _told(sentence: str) -> bool:
    return bool(
        _followed_by(_ICH_DARF, _ONLY, sentence) or _NOT_ALLOWED.search(sentence)
    )


def _about_the_apps(sentence: str) -> bool:
    return bool(_THE_APPS.search(sentence)) or any(
        _followed_by(_KANN, _NICHT, part) for part in re.split(r"[.!?]", sentence)
    )


def gives_own_heart_rate(message: str) -> bool:
    """Whether the athlete gives a heart rate to train by: a doctor's limit, a
    tested or stated zone or threshold, or a limit they want kept.

    A maximum heart rate is not one: it goes on the profile. Nor is a question,
    or a complaint that the plan's own figure cannot be ridden. In doubt it is one:
    the athlete sees that the app holds back and can undo it, while a doctor's
    limit that is missed would be written over.
    """
    for sentence in _SENTENCES.split(message or ""):
        if not (_BEATS.search(sentence) and _FIGURE.search(sentence)):
            continue
        asks = sentence.rstrip().endswith("?")
        bound = _BOUND.search(sentence)
        if bound and _DOCTOR.search(sentence):
            if not asks or _SAID.search(sentence):
                return True
        if bound and _told(sentence) and not _THE_PLAN_SAYS.search(sentence):
            return True
        if asks or _about_the_apps(sentence):
            continue
        if _MINE.search(sentence) and _ZONE.search(sentence):
            return True
        if _MEASURED.search(sentence) and not _MAXIMUM.search(sentence):
            return True
        if bound and _LIMIT.search(sentence):
            return True
    return False


def own_read(line: object) -> bool:
    """Whether the athlete's earlier messages were read for figures of their own."""
    return bool(_stored(line).get(_OWN_READ))


def own_stated(line: object) -> bool:
    return bool(_stored(line).get(_OWN))


def with_own_stated(line: object, stated: bool) -> dict:
    return {**_stored(line), _OWN: stated, _OWN_READ: True}


def sets_targets(user: object) -> bool:
    """Whether the app sets the heart rate of a session from the zones. Not for an
    athlete with figures of their own, a doctor's limit above all: the writers
    know those from the chat, and the app must not write over them."""
    return not own_stated(getattr(user, "heart_rate_line", None))


# -- A plan day's heart rate -------------------------------------------------

_UNIT = r"(?:bpm|beats\s+per\s+minute|Schl(?:ä|ae)gen?(?:\s+pro\s+Minute|/min)?)\b"
_BPM_RANGE = re.compile(
    rf"(?<![\d.,])\d{{2,3}}(?P<sep>\s*(?:–|-|—|to|bis|and|und)\s*)\d{{2,3}}"
    rf"(?P<unit>\s*{_UNIT})",
    re.IGNORECASE,
)
# "under 148 bpm", "höchstens 130 bpm", "nicht über 130 Schläge".
_BPM_CAP = re.compile(
    r"(?P<lead>\b(?:under|below|unter|unterhalb(?:\s+von)?|höchstens|maximal|max\.?"
    r"|at\s+most|up\s+to|bis\s+zu|(?:not|nicht|never|nie)\s+(?:above|over|über)"
    rf"|(?:exceed|überschreit\w*))\s+)\d{{2,3}}(?P<unit>\s*{_UNIT})",
    re.IGNORECASE,
)
# "(60–70% of your max HR)" beside a figure that no longer is that share.
_BRACKET = re.compile(r"\([^()]*\)")
_OF_MAX = re.compile(r"\b(?:max|(?:HFmax|HRmax)\b)", re.IGNORECASE)


def _without_share_of_max(text: str) -> str:
    kept, done = [], 0
    for bracket in _BRACKET.finditer(text):
        words = bracket.group(0)
        percent = words.find("%")
        if percent >= 0 and _OF_MAX.search(words, percent):
            kept.append(text[done : bracket.start()].rstrip())
            done = bracket.end()
    return "".join(kept) + text[done:]


def _words(text: str, low: int, high: int, *, rough: bool) -> str:
    """``text`` with the session's heart rate set to ``low``–``high``: its one
    range, and every ceiling. A sentence about a part of the ride keeps its own,
    and so do two ranges or more."""

    def whole_ride(match: re.Match) -> bool:
        return not power_targets.names_part_of_ride(text, match.start(), match.end())

    def ceiling(match: re.Match) -> str:
        if not whole_ride(match):
            return match.group(0)
        return f"{match['lead']}{high}{match['unit']}"

    def span(match: re.Match) -> str:
        if not whole_ride(match):
            return match.group(0)
        return f"{low}{match['sep']}{high}{match['unit']}"

    fixed = _BPM_CAP.sub(ceiling, text)
    if len(_BPM_RANGE.findall(text)) == 1:
        text = fixed
        fixed = _BPM_RANGE.sub(span, text)
    return fixed if rough else _without_share_of_max(fixed)


def with_class_heart_rate(day: dict, own: HeartRateZones | None) -> dict:
    """``day``, a ride, with the heart rate its class has in the athlete's zones.

    Like the watts (:func:`domain.power_targets.with_class_target`): the writer
    picks the class, the code sets the figure, in the target and in the words
    that quote it. Only where the writer gave one: a ride steered by watts or by
    feel gets none added. An interval session of a harder class is left alone,
    its day target is not what the blocks are ridden at.
    """
    if own is None or not isinstance(day, dict):
        return day
    session = power_targets.session_class(day.get("workoutType"))
    target = own.targets.get(session or "")
    if target is None:
        return day
    if session not in power_targets.STEADY_CLASSES and day.get("intervals"):
        return day
    low, high = target
    changed = power_targets.rewritten_words(
        day, lambda text: _words(text, low, high, rough=own.rough)
    )
    if day.get("targetHeartRate"):
        changed["targetHeartRate"] = {"low": low, "high": high}
    return (
        {**day, **changed} if any(day.get(k) != v for k, v in changed.items()) else day
    )


# -- What the coach is told --------------------------------------------------

_WHY_ROUGH = {
    FEW_RIDES: "there are too few steady rides with power and a clean heart rate yet",
    SCATTER: "the rides contradict each other: at the same watts the heart rate was "
    "far apart",
    ABOVE_MAX: "two rides or more went clearly above the stated maximum heart rate, "
    "so ask the athlete to check it",
    IMPLAUSIBLE: "the rides' heart rates do not fit the FTP and the stated maximum, "
    "so ask the athlete which of the two may be off",
}


def zones_line(own: HeartRateZones) -> str:
    """``"zone 1 below 139, zone 2 139–152, … bpm"``."""
    parts = [
        f"zone {i} below {zone['high']}"
        if zone["low"] == 0
        else f"zone {i} {zone['low']}–{zone['high']}"
        for i, zone in enumerate(own.as_dict().values(), 1)
    ]
    return f"{', '.join(parts)} bpm"


def basis(own: HeartRateZones) -> str:
    """Where the zones come from, in one sentence for a prompt."""
    if own.rough:
        why = _WHY_ROUGH.get(own.reason or "")
        return (
            "ROUGH: fixed shares of the maximum heart rate, not measured on this "
            "athlete" + (f"; {why}" if why else "")
        )
    upper = (
        "; the upper zones are worked out towards the maximum heart rate, not measured"
        if own.top is not None
        else "; the athlete gave no maximum heart rate, so there are no upper zones"
    )
    return (
        f"from {own.rides} of the athlete's own steady rides with power and heart "
        f"rate{upper}"
    )


def for_prompt(user: object) -> dict | None:
    """The athlete's zones as the profile in a prompt shows them."""
    own = for_user(user)
    if own is None:
        return None
    first = (
        ""
        if sets_targets(user)
        else "; the athlete gave heart rates of their own in the chat, which come "
        "first: the app sets none"
    )
    return {
        "zones": zones_line(own),
        "sessionTargets": "; ".join(
            f"{session} {low}–{high} bpm"
            for session, (low, high) in own.targets.items()
        ),
        "basis": basis(own) + first,
        "rough": own.rough,
    }
