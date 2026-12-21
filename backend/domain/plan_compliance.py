"""Compliance scoring for a completed activity against its planned session.

This is the rating the athlete sees on each dashboard activity card: one of
four calm levels, "As planned", "Close to plan", "Different from plan" and
"Very different" (ai-trainer-ops#391 U11). It used to be computed only in the
browser (``computeMatchScore``/``matchScoreLabel`` in ``DashboardPage.tsx``),
which left the coach unable to see the very badge it was being asked to
explain: the chat prompt carried ``plan match:auto_matched`` — a *linkage*
status — and the coach read that as a compliance verdict, answering "logged as
a successful match" about a ride the dashboard had flagged red. Asked why, it
then explained the only weak badge in its context, which belonged to a ride
five weeks earlier.

Scoring here, and persisting the result on the ride, makes one number the source
of truth for the card, the coach chat, and every other prompt built from
:func:`services.prompts.ride_metrics_context_section`. This is the per-activity
counterpart to :func:`services.prompts.training_status_section`, which fixed the
same confabulation for the weekly status badge (#499).

A ride without a planned session, or without the figures to compare with it,
gets no score and no label: it shows what was ridden and no rating (U11).
"""

from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass
from typing import Any, Protocol

from domain.duration_range import duration_range
from domain.ride_terrain import is_terrain_ride

# Recovery and rest days are graded on how easy the athlete kept it, never on
# how closely they hit the clock. The generic cycling ladder below has only the
# duration ratio to go on when the plan (as LLM-written plans routinely do)
# states its watts in prose instead of in ``targetPower`` — which scored a
# 76-minute spin at IF 0.50 against a planned 50-minute recovery ride 0/100 and
# badged it the weakest rating, when the athlete had done exactly what was asked.
LOAD_GRADED_WORKOUT_TYPES = frozenset({"rest", "recovery"})

# Intensity ladder for a planned recovery ride. Recovery is defined by how hard
# it was ridden, so intensity factor is the primary signal; a recovery ride
# carries real TSS by design and must not be punished for it.
RECOVERY_IF_EASY = 0.60
RECOVERY_IF_ACCEPTABLE = 0.68
RECOVERY_IF_BRISK = 0.78

# A recovery ride may run over — legs decide when they are flushed — but past
# some multiple of the planned time it stops being recovery. Overrunning caps
# the score rather than collapsing it.
RECOVERY_OVERRUN_RATIO = 1.5
RECOVERY_LONG_OVERRUN_RATIO = 2.5
RECOVERY_OVERRUN_CAP = 85
RECOVERY_LONG_OVERRUN_CAP = 55

# Load ladder for rest days and for days too unspecified to compare, in TSS.
# Here any load at all is the thing being measured.
REST_TSS_EASY = 30.0
REST_TSS_MODERATE = 65.0

# A heart-rate or pace interval session is scored like a power one (#133): the
# whole session's average sits below the interval target because of the
# warm-up and the recoveries, so an average within this share of the target's
# low end still counts as the session done, at 85 to 95. Heart rate moves in a
# narrow band, so its floor sits closer to the target than speed's does.
# Heuristics, like the 0.75 for watts.
HR_SESSION_FLOOR = 0.90
PACE_SESSION_FLOOR = 0.80

# How far past the nearest bound of a planned window a measured figure may sit
# and still count as on plan (ai-trainer-ops#390): 184 W NP against a 135-180 W
# range is 2 % over, and docking points for it is demotivating. Within this
# share the part scores full marks, and the explanation calls it "slightly
# over/under, within tolerance" and never makes it the tip. The verdict and
# the score both read this one constant, so they cannot disagree.
DEVIATION_TOLERANCE = 0.05

# Past the tolerance the deduction eases in instead of starting at full rate:
# it grows quadratically over the next ``DEVIATION_RAMP`` of deviation and
# linearly at the full slope after that, so the curve has no step and no kink
# (#390). The slopes are points per unit of deviation once fully ramped in;
# power is the stricter of the two, as it was before.
DEVIATION_RAMP = 0.05
POWER_DEDUCTION_SLOPE = 300.0
DURATION_DEDUCTION_SLOPE = 200.0

# The four rating levels (ai-trainer-ops#391 U11), in place of thirteen words
# across three ladders. Calm and non-judgmental, and the same for every kind of
# session; the frontend shows them in the interface language and the score
# only in expert mode.
AS_PLANNED = "As planned"
CLOSE_TO_PLAN = "Close to plan"
DIFFERENT_FROM_PLAN = "Different from plan"
VERY_DIFFERENT = "Very different"
MATCH_LEVELS = (AS_PLANNED, CLOSE_TO_PLAN, DIFFERENT_FROM_PLAN, VERY_DIFFERENT)

# The lowest score of each level. On the deviation curve (see
# :func:`deviation_score`) a ride within the 5 % tolerance on every part scores
# 100, and up to 10 % off it still scores 93 on power and 95 on duration, so
# both read "As planned". 15 % off (78 on power, 85 on duration) is "Close to
# plan", 20-30 % off (63/75 at 20 %, 33/55 at 30 %) is "Different from plan" on
# at least one part, and half the planned figure is "Very different". The other
# ladders fit the same cut: a recovery ride at IF up to 0.60 scores 100, up to
# 0.68 scores 85, up to 0.78 scores 55, harder 25 — one level each.
AS_PLANNED_MIN_SCORE = 90
CLOSE_TO_PLAN_MIN_SCORE = 70
DIFFERENT_FROM_PLAN_MIN_SCORE = 40

# Labels from before U11, still in stored overrides, each on its nearest level.
# The extra-ride labels mean a ride with no planned session: no rating at all.
LEGACY_LABEL_LEVELS: dict[str, str | None] = {
    "perfect": AS_PLANNED,
    "ok": AS_PLANNED,
    "done": AS_PLANNED,
    "solid": CLOSE_TO_PLAN,
    "close": CLOSE_TO_PLAN,
    "nearly on plan": CLOSE_TO_PLAN,
    "recovery": CLOSE_TO_PLAN,
    "off plan": DIFFERENT_FROM_PLAN,
    "partial": DIFFERENT_FROM_PLAN,
    "warning": DIFFERENT_FROM_PLAN,
    "short": DIFFERENT_FROM_PLAN,
    "needs work": VERY_DIFFERENT,
    "too much": VERY_DIFFERENT,
    "skipped": VERY_DIFFERENT,
    "mismatch": VERY_DIFFERENT,
    "additional": None,
}


# ``RideMetric.plan_match_status`` of a ride linked to no planned session.
UNMATCHED_STATUS = "unmatched"


def has_planned_session(ride: Any) -> bool:
    """Whether ``ride`` is linked to a planned session it can be rated against.

    No rating without one, computed or set by hand (ai-trainer-ops#391 U11).
    """
    return getattr(ride, "plan_match_status", None) != UNMATCHED_STATUS and isinstance(
        getattr(ride, "matched_plan_snapshot", None), dict
    )


def match_level(label: str | None) -> str | None:
    """``label`` as one of :data:`MATCH_LEVELS`, or None when it names none.

    Takes a level as it is, in any case, and a label from before U11 at its
    nearest level. Anything else, an unknown word included, is None: a rating
    that cannot be placed is not shown.
    """
    if not isinstance(label, str):
        return None
    key = label.strip().lower()
    for level in MATCH_LEVELS:
        if key == level.lower():
            return level
    return LEGACY_LABEL_LEVELS.get(key)


_PACE = re.compile(r"^\s*(\d{1,2}):([0-5]\d)\s*(?:/\s*km)?\s*$", re.IGNORECASE)


class RideLike(Protocol):
    """The ride fields scoring needs — satisfied by ``models.RideMetric``."""

    duration_seconds: int | None
    normalized_power_w: int | None
    avg_power_w: int | None
    intensity_factor: float | None
    tss: float | None
    # Read with getattr, so a ride object without them scores as before (#133).
    avg_heart_rate_bpm: int | None
    distance_km: float | None


def _text(day: dict, *keys: str) -> str:
    for key in keys:
        value = day.get(key)
        if value:
            return str(value).lower()
    return ""


def _target_power(day: dict) -> tuple[int, int] | None:
    """The planned power window as ``(low, high)``, or None when unset."""
    target = day.get("targetPower")
    if target is None:
        target = day.get("target_power")
    if not isinstance(target, dict):
        return None
    low, high = target.get("low"), target.get("high")
    try:
        low_i, high_i = int(low), int(high)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if low_i <= 0 or high_i <= 0:
        return None
    return (low_i, high_i) if low_i <= high_i else (high_i, low_i)


def _planned_minutes(day: dict) -> int | None:
    lo, hi = duration_range(day)
    return lo if lo is not None else None


def is_load_graded_plan(day: dict) -> bool:
    """Whether ``day`` is graded on how easy it stayed rather than on execution.

    Rest and recovery days, plus any day so unspecified that there is nothing to
    compare against.
    """
    if _text(day, "workoutType", "workout_type") in LOAD_GRADED_WORKOUT_TYPES:
        return True
    return _planned_minutes(day) is None and _target_power(day) is None


def is_rest_plan(day: dict) -> bool:
    """A planned rest day: riding on it is measured by the load taken on."""
    return _text(day, "workoutType", "workout_type") == "rest"


def is_recovery_plan(day: dict) -> bool:
    """A prescribed easy ride — as opposed to a rest day, which prescribes none."""
    return _text(day, "workoutType", "workout_type") == "recovery"


def _score_rest_day(tss: float | None) -> int | None:
    if tss is None:
        return None
    if tss <= REST_TSS_EASY:
        return 80
    if tss <= REST_TSS_MODERATE:
        return 55
    return 20


def _score_recovery_ride(
    intensity_factor: float | None, tss: float | None
) -> int | None:
    """Grade a planned recovery ride on how easy it was actually ridden."""
    if intensity_factor is None:
        # No intensity to judge: fall back to load, which at least separates a
        # spin from a session that turned into real training.
        return _score_rest_day(tss)
    if intensity_factor <= RECOVERY_IF_EASY:
        return 100
    if intensity_factor <= RECOVERY_IF_ACCEPTABLE:
        return 85
    if intensity_factor <= RECOVERY_IF_BRISK:
        return 55
    return 25


def _cap_for_recovery_overrun(score: int, ratio: float | None) -> int:
    if ratio is None:
        return score
    if ratio > RECOVERY_LONG_OVERRUN_RATIO:
        return min(score, RECOVERY_LONG_OVERRUN_CAP)
    if ratio > RECOVERY_OVERRUN_RATIO:
        return min(score, RECOVERY_OVERRUN_CAP)
    return score


def is_strength_plan(day: dict) -> bool:
    """Non-cycling sessions (strength, yoga, swim) with no power target."""
    workout_type = _text(day, "workoutType", "workout_type")
    return workout_type == "strength" and _target_power(day) is None


def is_interval_workout_plan(day: dict) -> bool:
    workout_type = _text(day, "workoutType", "workout_type")
    title = _text(day, "title")
    return workout_type == "intervals" or "interval" in title or "vo2" in title


def effective_planned_minutes(day: dict, actual_seconds: float) -> float:
    """The planned minutes to compare ``actual_seconds`` against (#368).

    An actual inside a prescribed window is on-target, so it scores against
    itself; outside the window it scores against the nearest bound.
    """
    lo, hi = duration_range(day)
    if lo is None or hi is None:
        return 0
    actual_minutes = actual_seconds / 60
    if actual_minutes < lo:
        return lo
    if actual_minutes > hi:
        return hi
    return actual_minutes


def deviation_score(deviation: float, slope: float) -> int:
    """0-100 for a relative ``deviation`` from the nearest bound of a target.

    Nothing is deducted within :data:`DEVIATION_TOLERANCE`. Past it the
    deduction is ``slope * e**2 / (2 * DEVIATION_RAMP)`` for the excess ``e``
    up to :data:`DEVIATION_RAMP`, then ``slope * (e - DEVIATION_RAMP / 2)``:
    value and slope are continuous at both joins. With the two slopes:

    ====================  =====  ========
    deviation             power  duration
    ====================  =====  ========
    0-5 %                 100    100
    7 %                   99     99
    10 %                  93     95
    15 %                  78     85
    20 %                  63     75
    30 %                  33     55
    50 %                  0      15
    ====================  =====  ========

    Rounded half up, as the browser's ``Math.round`` does, after snapping to
    six decimals so that 10 % over (92.4999… in floating point) reads 93 and
    not 92: the fallback scorer in ``frontend/src/utils/rideMatch.ts`` runs the
    same operations and lands on the same integer.
    """
    excess = deviation - DEVIATION_TOLERANCE
    if excess <= 0:
        return 100
    if excess < DEVIATION_RAMP:
        deduction = slope * excess * excess / (2 * DEVIATION_RAMP)
    else:
        deduction = slope * (excess - DEVIATION_RAMP / 2)
    snapped = math.floor((100 - deduction) * 1e6 + 0.5) / 1e6
    return max(0, math.floor(snapped + 0.5))


def score_duration_match(actual_seconds: float, planned_minutes: float) -> int:
    """Duration against ``planned_minutes``, already the nearest bound (#368)."""
    if not planned_minutes:
        return 0
    ratio = actual_seconds / 60 / planned_minutes
    return deviation_score(abs(1 - ratio), DURATION_DEDUCTION_SLOPE)


def score_target_power(actual_power: float, target: tuple[int, int]) -> int:
    low, high = target
    if low <= actual_power <= high:
        return 100
    edge = low if actual_power < low else high
    deviation = abs(actual_power - edge) / edge
    return deviation_score(deviation, POWER_DEDUCTION_SLOPE)


def _interval_values(day: dict, key: str) -> list[Any]:
    return [
        interval[key]
        for interval in (day.get("intervals") or [])
        if isinstance(interval, dict) and interval.get(key) not in (None, "", 0)
    ]


def _interval_powers(day: dict) -> list[int]:
    powers = []
    for value in _interval_values(day, "power"):
        try:
            power = int(value)
        except (TypeError, ValueError):
            continue
        if power > 0:
            powers.append(power)
    return powers


def _interval_heart_rates(day: dict) -> list[int]:
    rates = []
    for value in _interval_values(day, "heartRate"):
        try:
            rate = int(value)
        except (TypeError, ValueError):
            continue
        if 30 <= rate <= 250:
            rates.append(rate)
    return rates


def parse_pace_seconds_per_km(value: Any) -> int | None:
    """``"4:30/km"`` or ``"4:30"`` as seconds per kilometre, else None."""
    if not isinstance(value, str):
        return None
    match = _PACE.match(value)
    if match is None:
        return None
    seconds = int(match.group(1)) * 60 + int(match.group(2))
    return seconds if seconds > 0 else None


def _interval_paces(day: dict) -> list[int]:
    paces = [
        parse_pace_seconds_per_km(value) for value in _interval_values(day, "pace")
    ]
    return [pace for pace in paces if pace is not None]


def interval_target_kind(day: dict) -> str | None:
    """What the planned intervals are prescribed in: "power", "heart rate", "pace".

    Power first, as the targets an athlete with a power meter rides by; a plan
    never mixes them in practice, and the first one present is the one scored.
    """
    if _target_power(day) is not None or _interval_powers(day):
        return "power"
    if _interval_heart_rates(day):
        return "heart rate"
    if _interval_paces(day):
        return "pace"
    return None


def _score_against_floor(
    actual: float, target: tuple[float, float], floor: float
) -> int:
    """The power ladder's shape for any "higher is harder" signal."""
    target_score = score_target_power(actual, target)  # type: ignore[arg-type]
    if target_score >= 90:
        return target_score
    target_low, target_high = target
    session_floor = target_low * floor
    if session_floor <= actual <= target_high and target_low > session_floor:
        progress = min(1.0, (actual - session_floor) / (target_low - session_floor))
        return max(target_score, round(85 + progress * 10))
    return target_score


def _actual_speed_m_s(ride: RideLike) -> float | None:
    distance_km = getattr(ride, "distance_km", None)
    duration_seconds = getattr(ride, "duration_seconds", None)
    if (
        not distance_km
        or not duration_seconds
        or distance_km <= 0
        or duration_seconds <= 0
    ):
        return None
    return distance_km * 1000 / duration_seconds


def score_structured_interval_effort(ride: RideLike, day: dict) -> int | None:
    """Score heart-rate or pace intervals against the session's average (#133).

    None when the intervals carry neither, or the ride lacks the signal to
    compare: a ride without a heart-rate strap cannot be judged on heart rate,
    and saying "no target to compare" is truer than a made-up middle score.
    """
    kind = interval_target_kind(day)
    if kind == "heart rate":
        avg_hr = getattr(ride, "avg_heart_rate_bpm", None)
        if not avg_hr:
            return None
        rates = _interval_heart_rates(day)
        return _score_against_floor(
            float(avg_hr), (min(rates), max(rates)), HR_SESSION_FLOOR
        )
    if kind == "pace":
        speed = _actual_speed_m_s(ride)
        if speed is None:
            return None
        # A pace is time per distance, so the slower pace is the lower speed.
        speeds = [1000 / pace for pace in _interval_paces(day)]
        return _score_against_floor(
            speed, (min(speeds), max(speeds)), PACE_SESSION_FLOOR
        )
    return None


def score_structured_interval_power(actual_power: float, day: dict) -> int | None:
    """Score interval power, crediting a session ridden just under target.

    An interval set held slightly below the prescribed watts is a completed
    session at a lower intensity, not a missed one, so it floors at 85 rather
    than falling off the linear deviation curve.
    """
    powers = _interval_powers(day)
    target = _target_power(day)
    if target is None and powers:
        target = (min(powers), max(powers))
    if target is None:
        return None

    target_score = score_target_power(actual_power, target)
    if target_score >= 90:
        return target_score

    target_low, target_high = target
    plausible_session_floor = target_low * 0.75
    if plausible_session_floor <= actual_power <= target_high:
        progress = min(
            1.0,
            (actual_power - plausible_session_floor)
            / (target_low - plausible_session_floor),
        )
        return max(target_score, round(85 + progress * 10))
    return target_score


def _judged_intensity_factor(ride: RideLike, day: dict) -> float | None:
    """The intensity factor a recovery ride is judged on, or None on terrain.

    The intensity factor is the ride's watts over the FTP, and on an MTB or a
    gravel ride power swings with the ground: it judges no watts there
    (ai-trainer-ops#391 C3). Its load is what is left to grade by.
    """
    if is_terrain_ride(ride, day):
        return None
    return getattr(ride, "intensity_factor", None)


def _measured_power(ride: RideLike) -> tuple[float, str] | None:
    """The ride's power and which figure it is ("NP" or "average"), or None
    when it has none: a ride recorded without a power meter carries no figure,
    or a 0, and is not scored 0 on power for it (ai-trainer-ops#391 C3)."""
    for attr, metric in (("normalized_power_w", "NP"), ("avg_power_w", "average")):
        value = getattr(ride, attr, None)
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value > 0
        ):
            return float(value), metric
    return None


def _target_heart_rate(day: dict) -> tuple[int, int] | None:
    """The planned heart-rate window as ``(low, high)``, or None when unset."""
    target = day.get("targetHeartRate")
    if target is None:
        target = day.get("target_heart_rate")
    if not isinstance(target, dict):
        return None
    try:
        low, high = int(target.get("low")), int(target.get("high"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if low <= 0 or high <= 0:
        return None
    return (low, high) if low <= high else (high, low)


def _heart_rate_component(ride: RideLike, day: dict) -> ScoreComponent | None:
    """A terrain ride's heart rate against the session's heart-rate guide, on
    the same ladder as watts; None without a guide or a heart rate."""
    target = _target_heart_rate(day)
    actual = getattr(ride, "avg_heart_rate_bpm", None)
    if target is None or not isinstance(actual, (int, float)) or actual <= 0:
        return None
    return ScoreComponent(
        kind="heart rate",
        actual=float(actual),
        low=target[0],
        high=target[1],
        unit="bpm",
        score=score_target_power(float(actual), target),
        weight=1,
        verdict=deviation_verdict(float(actual), target[0], target[1]),
    )


def compute_match_score(ride: RideLike, day: dict | None) -> int | None:
    """0-100 compliance score, or None when there is too little to compare."""
    if not isinstance(day, dict):
        return None

    duration_seconds = getattr(ride, "duration_seconds", None)
    tss = getattr(ride, "tss", None)
    intensity_factor = _judged_intensity_factor(ride, day)
    planned_minutes = _planned_minutes(day)

    # Without the figures to compare there is no rating, not a made-up 90
    # (ai-trainer-ops#391 U11): no intensity or load on a recovery ride, no
    # load or time on a rest day, no time on a strength session, and a plan
    # that names neither a duration nor watts has nothing to compare with.
    if is_load_graded_plan(day):
        if is_recovery_plan(day):
            score = _score_recovery_ride(intensity_factor, tss)
            if score is None:
                return None
            ratio = (
                duration_seconds / 60 / planned_minutes
                if duration_seconds and planned_minutes
                else None
            )
            return _cap_for_recovery_overrun(score, ratio)
        if not is_rest_plan(day):
            return None
        score = _score_rest_day(tss)
        if score is not None:
            return score
        if duration_seconds and planned_minutes is not None:
            return score_duration_match(
                duration_seconds, effective_planned_minutes(day, duration_seconds)
            )
        return None

    if is_strength_plan(day):
        if not duration_seconds or planned_minutes is None:
            return None
        effective = effective_planned_minutes(day, duration_seconds)
        return min(100, round((duration_seconds / 60 / effective) * 100))

    components = _execution_components(ride, day)
    parts = [component.score for component in components]
    # For an interval session the watts held are the session; the clock is
    # supporting evidence.
    if is_interval_workout_plan(day) and len(parts) == 2:
        return round(parts[0] * 0.25 + parts[1] * 0.75)

    return round(sum(parts) / len(parts)) if parts else None


@dataclass(frozen=True)
class ScoreComponent:
    """One measured part of a compliance score, with the app's verdict on it.

    The badge's explanation, on the card and to the coach, is built from these
    rather than left to the model (ai-trainer-ops#390): asked why a ride read
    "Solid (85%)", the coach called 111 min against an 80-100 min window
    "right around" it and made a 2 % power overshoot the whole story.

    ``actual``, ``low`` and ``high`` are in ``unit``: minutes, watts, bpm,
    seconds per km (for a pace, ``low`` is the faster bound), the intensity
    factor, or TSS. ``metric`` names the power figure the score used ("NP" or
    "average"). ``weight`` is the part's share of the score; 0 marks a part
    that capped the score instead of being averaged into it. ``verdict`` is
    "within", "slightly over", "slightly under", "over", "under", or None when
    there is no range to judge against.
    """

    kind: str
    actual: float
    low: float | None
    high: float | None
    unit: str
    score: int
    weight: float
    verdict: str | None
    metric: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def deviation_verdict(
    actual: float,
    low: float | None,
    high: float | None,
    tolerance: float = DEVIATION_TOLERANCE,
) -> str:
    """Whether ``actual`` sits inside ``[low, high]``, just outside, or clearly so.

    Measured against the nearest bound, so 111 min against 80-100 min is 11 %
    over and 184 W against 135-180 W is 2 % over (ai-trainer-ops#390).
    """
    if low is not None and actual < low:
        return "slightly under" if (low - actual) / low <= tolerance else "under"
    if high is not None and actual > high:
        return "slightly over" if (actual - high) / high <= tolerance else "over"
    return "within"


def _pace_verdict(speed: float, speeds: tuple[float, float]) -> str:
    # Faster than the fastest pace is "over": harder than planned, like watts.
    return deviation_verdict(speed, speeds[0], speeds[1])


def _duration_component(
    duration_seconds: float, day: dict, score: int, weight: float
) -> ScoreComponent:
    lo, hi = duration_range(day)
    minutes = duration_seconds / 60
    return ScoreComponent(
        kind="duration",
        actual=round(minutes, 2),
        low=lo,
        high=hi,
        unit="min",
        score=score,
        weight=weight,
        verdict=deviation_verdict(minutes, lo, hi),
    )


def _effort_component(ride: RideLike, day: dict, kind: str) -> ScoreComponent | None:
    """The heart-rate or pace part of an interval session's score (#133)."""
    score = score_structured_interval_effort(ride, day)
    if score is None:
        return None
    if kind == "heart rate":
        rates = _interval_heart_rates(day)
        actual_hr = float(getattr(ride, "avg_heart_rate_bpm", 0) or 0)
        return ScoreComponent(
            kind="heart rate",
            actual=actual_hr,
            low=min(rates),
            high=max(rates),
            unit="bpm",
            score=score,
            weight=1,
            verdict=deviation_verdict(actual_hr, min(rates), max(rates)),
        )
    speed = _actual_speed_m_s(ride) or 0.0
    paces = _interval_paces(day)
    speeds = (1000 / max(paces), 1000 / min(paces))
    return ScoreComponent(
        kind="pace",
        actual=round(1000 / speed),
        low=min(paces),
        high=max(paces),
        unit="s/km",
        score=score,
        weight=1,
        verdict=_pace_verdict(speed, speeds),
    )


def _power_component(
    ride: RideLike, day: dict, interval_workout: bool
) -> ScoreComponent | None:
    measured = _measured_power(ride)
    if measured is None:
        return None
    actual_power, metric = measured
    target = _target_power(day)
    if interval_workout:
        powers = _interval_powers(day)
        if target is None and powers:
            target = (min(powers), max(powers))
        if target is None:
            # No interval watts to compare: the session's load stands in, as
            # in :func:`compute_match_score`.
            tss = getattr(ride, "tss", None)
            return ScoreComponent(
                kind="interval load",
                actual=round(float(tss), 1) if tss is not None else 0.0,
                low=None,
                high=None,
                unit="TSS",
                score=88 if (tss is not None and tss >= 70) else 70,
                weight=1,
                verdict=None,
            )
        score = score_structured_interval_power(actual_power, day) or 0
    elif target is None:
        return None
    else:
        score = score_target_power(actual_power, target)
    return ScoreComponent(
        kind="power",
        actual=float(actual_power),
        low=target[0],
        high=target[1],
        unit="W",
        score=score,
        weight=1,
        verdict=deviation_verdict(float(actual_power), target[0], target[1]),
        metric=metric,
    )


def _execution_components(ride: RideLike, day: dict) -> list[ScoreComponent]:
    """The parts the generic and interval ladders average into the score."""
    duration_seconds = getattr(ride, "duration_seconds", None)
    planned_minutes = _planned_minutes(day)
    interval_workout = is_interval_workout_plan(day)
    components: list[ScoreComponent] = []

    if duration_seconds is not None and planned_minutes is not None:
        planned = effective_planned_minutes(day, duration_seconds)
        duration_score = score_duration_match(duration_seconds, planned)
        if interval_workout and planned:
            ratio = duration_seconds / 60 / planned
            # An interval session that ran long still did the intervals — the
            # warm-up/cool-down around them is not a compliance failure.
            if 1 < ratio <= 2:
                duration_score = max(duration_score, 40)
        components.append(_duration_component(duration_seconds, day, duration_score, 1))

    effort_kind = interval_target_kind(day) if interval_workout else None
    if is_terrain_ride(ride, day) and effort_kind not in ("heart rate", "pace"):
        # On terrain power swings with the ground: no watts are judged, and
        # the session's heart-rate guide stands in where it has one
        # (ai-trainer-ops#391 C3).
        heart_rate = _heart_rate_component(ride, day)
        if heart_rate is not None:
            components.append(heart_rate)
    elif effort_kind in ("heart rate", "pace"):
        # Heart-rate or pace intervals are scored on that signal, never on watts
        # the plan did not ask for. Without it, the clock is all there is (#133).
        effort = _effort_component(ride, day, effort_kind)
        if effort is not None:
            components.append(effort)
    else:
        power = _power_component(ride, day, interval_workout)
        if power is not None:
            components.append(power)

    if interval_workout and len(components) == 2:
        duration_part, effort_part = components
        components = [
            _with_weight(duration_part, 0.25),
            _with_weight(effort_part, 0.75),
        ]
    else:
        components = [_with_weight(c, 1 / len(components)) for c in components]
    return components


def _with_weight(component: ScoreComponent, weight: float) -> ScoreComponent:
    return ScoreComponent(**{**component.as_dict(), "weight": weight})


def score_components(ride: RideLike, day: dict | None) -> list[ScoreComponent]:
    """What :func:`compute_match_score` measured, part by part (#390).

    Empty when there is nothing to compare. For the generic and interval
    ladders the parts are exactly the ones the score is averaged from; for rest,
    recovery and strength days they are the one figure the score was read off,
    plus, for a recovery ride that ran far over, the duration that capped it.
    """
    if not isinstance(day, dict):
        return []
    duration_seconds = getattr(ride, "duration_seconds", None)
    tss = getattr(ride, "tss", None)
    intensity_factor = _judged_intensity_factor(ride, day)
    planned_minutes = _planned_minutes(day)

    if is_load_graded_plan(day):
        if is_recovery_plan(day):
            components: list[ScoreComponent] = []
            if intensity_factor is not None:
                components.append(
                    ScoreComponent(
                        kind="intensity",
                        actual=round(float(intensity_factor), 2),
                        low=None,
                        high=RECOVERY_IF_EASY,
                        unit="IF",
                        score=_score_recovery_ride(intensity_factor, tss) or 0,
                        weight=1,
                        verdict=deviation_verdict(
                            float(intensity_factor), None, RECOVERY_IF_EASY
                        ),
                    )
                )
            elif tss is not None:
                components.append(_load_component(float(tss)))
            if components and duration_seconds and planned_minutes:
                ratio = duration_seconds / 60 / planned_minutes
                capped = _cap_for_recovery_overrun(components[0].score, ratio)
                if capped < components[0].score:
                    components.append(
                        _duration_component(duration_seconds, day, capped, 0)
                    )
            return components
        if not is_rest_plan(day):
            return []
        if tss is not None:
            return [_load_component(float(tss))]
        if duration_seconds and planned_minutes is not None:
            score = score_duration_match(
                duration_seconds, effective_planned_minutes(day, duration_seconds)
            )
            return [_duration_component(duration_seconds, day, score, 1)]
        return []

    if is_strength_plan(day):
        if not duration_seconds or planned_minutes is None:
            return []
        effective = effective_planned_minutes(day, duration_seconds)
        score = min(100, round((duration_seconds / 60 / effective) * 100))
        return [_duration_component(duration_seconds, day, score, 1)]

    return _execution_components(ride, day)


def _load_component(tss: float) -> ScoreComponent:
    return ScoreComponent(
        kind="load",
        actual=round(tss, 1),
        low=None,
        high=REST_TSS_EASY,
        unit="TSS",
        score=_score_rest_day(tss) or 0,
        weight=1,
        verdict=deviation_verdict(tss, None, REST_TSS_EASY),
    )


def _fmt(value: float) -> str:
    return f"{value:g}" if isinstance(value, float) else str(value)


def _pace_text(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}/km"


def describe_component(component: ScoreComponent) -> str:
    """One part of the score, with its verdict, as a terse prompt phrase.

    The verdict is the app's, so the coach repeats it instead of judging the
    numbers itself (#390).
    """
    unit = component.unit
    if component.kind == "duration":
        actual = f"{round(component.actual)} min"
    elif component.kind == "pace":
        actual = _pace_text(component.actual)
    elif unit == "IF":
        actual = f"IF {component.actual:.2f}"
    else:
        actual = f"{_fmt(round(component.actual))} {unit}"
    name = {
        "duration": "duration",
        "power": "NP" if component.metric == "NP" else "average power",
        "heart rate": "average heart rate",
        "pace": "average pace",
        "intensity": "intensity",
        "load": "load",
        "interval load": "load (no interval target to compare)",
    }.get(component.kind, component.kind)
    text = f"{name} {actual}"
    low, high = component.low, component.high
    if low is not None or high is not None:
        if component.kind == "pace":
            span = f"{_pace_text(low or 0)}–{_pace_text(high or 0)}"
        elif unit == "IF":
            span = f"up to {high:.2f}" if low is None else f"{low:.2f}–{high:.2f}"
        elif low is None:
            span = f"up to {_fmt(high)} {unit}"
        elif low == high:
            span = f"{_fmt(low)} {unit}"
        else:
            span = f"{_fmt(low)}–{_fmt(high)} {unit}"
        text += f" vs {span} planned"
    if component.verdict:
        verdict = component.verdict
        if component.kind == "pace":
            verdict = verdict.replace("over", "faster").replace("under", "slower")
        if verdict.startswith("slightly"):
            verdict += (
                f" (within the {round(DEVIATION_TOLERANCE * 100)}% tolerance, "
                "not a fault)"
            )
        elif verdict in ("over", "under") and component.kind == "duration":
            bound = high if verdict == "over" else low
            if bound is not None:
                verdict += f" by {abs(round(component.actual - bound))} min"
        text += f": {verdict}"
    if component.weight == 0:
        return f"{text}, capped the score at {component.score}"
    return f"{text}, {component.score}/100"


def match_score_label(score: int | None) -> str | None:
    """The rating level for ``score``, or None when there is no score.

    One cut for every kind of session (ai-trainer-ops#391 U11). Callers apply
    any stored ``label_override`` themselves — an explicit coach or matcher
    label outranks anything computed here.
    """
    if score is None:
        return None
    if score >= AS_PLANNED_MIN_SCORE:
        return AS_PLANNED
    if score >= CLOSE_TO_PLAN_MIN_SCORE:
        return CLOSE_TO_PLAN
    if score >= DIFFERENT_FROM_PLAN_MIN_SCORE:
        return DIFFERENT_FROM_PLAN
    return VERY_DIFFERENT


def score_and_label(ride: RideLike, day: dict | None) -> tuple[int | None, str | None]:
    """The persisted pair: compliance score and the badge text derived from it.

    A ride the matcher left unmatched gets neither, even when it keeps the
    day's snapshot for context: it rode no planned session, so there is
    nothing to rate it against (ai-trainer-ops#391 U11).
    """
    if getattr(ride, "plan_match_status", None) == UNMATCHED_STATUS:
        return None, None
    score = compute_match_score(ride, day)
    return score, match_score_label(score)


def grading_basis(day: dict | Any | None, ride: Any = None) -> str:
    """What the score for ``day`` was actually measured from, in a few words.

    The coach must be able to say *why* the badge reads the way it does without
    reverse-engineering it from the numbers — that guesswork is what produced
    the fabricated explanations this module exists to prevent. Kept terse: this
    rides along on every activity line in every prompt.
    """
    if not isinstance(day, dict):
        return "plan adherence"
    if is_recovery_plan(day):
        return "how easy it was ridden vs a planned recovery ride"
    if is_load_graded_plan(day):
        return "training load taken on a planned rest day"
    if is_strength_plan(day):
        return "how much of the planned session was completed"
    interval_kind = interval_target_kind(day) if is_interval_workout_plan(day) else None
    if is_terrain_ride(ride, day) and interval_kind not in ("heart rate", "pace"):
        if _target_heart_rate(day) is not None:
            return "duration and heart rate vs plan; no watts judged on terrain"
        return "duration vs plan; no watts judged on terrain"
    if is_interval_workout_plan(day):
        kind = interval_kind
        if kind in ("heart rate", "pace"):
            # Without the signal there is no interval target to compare, and the
            # coach must not explain the badge from one (#133).
            if ride is not None and score_structured_interval_effort(ride, day) is None:
                return f"duration only: the intervals are set in {kind}, and this session has no {kind} to compare"
            return f"interval {kind}, plus duration"
        return "interval power, plus duration"
    if _target_power(day) is not None:
        return "duration and power vs plan"
    return "duration vs plan"


def describe_badge(
    score: int | None, label: str | None, day: dict | Any | None, ride: Any = None
) -> str | None:
    """The badge and its basis, as one compact phrase for a prompt line."""
    if label is None:
        return None
    if score is None:
        return f'"{label}"'
    described = f'"{label}" (score {score}/100 on {grading_basis(day, ride)}'
    components = score_components(ride, day) if ride is not None else []
    if components:
        described += "; " + "; ".join(describe_component(c) for c in components)
    return described + ")"
