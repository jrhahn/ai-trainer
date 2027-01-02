"""Pure-Python ride analysis algorithms.

These functions operate solely on numeric streams and have no dependency on
any LLM provider, HTTP client, or database.  They are extracted from
ai_service.py to keep algorithmic logic separate from prompt construction
and provider wiring.
"""

from __future__ import annotations

import datetime as _dt

import math
from dataclasses import dataclass, field

import schemas
from domain import (
    efficiency_factor,
    heart_rate_zones,
    power_targets,
    ride_structure,
    run_model,
)
from domain.activity_identity import (
    SPORT_CYCLING,
    SPORT_RUNNING,
    non_cycling_classification,
    power_model_applies,
    training_sport,
)
from domain.fitness_ledger import LoadLedger, days_between, ledger_sport
from domain.power_correction import STREAM_AVG_KEY, STREAM_NP_KEY
from domain.ride_summary import build_rule_based_summary
from domain.training_load import (
    LoadSignals,
    duration_training_load,
    session_load,
)

# ``apply_ctl_atl_decay`` lived here until #713, when the chain grew a CTL per
# sport and the primitive moved to ``domain.fitness_ledger`` next to the ledger
# that drives it. Two alembic revisions (20260815_000001, 20260818_000001) import
# it from *this* module to replay the chain they rewrote, and a migration that has
# already run against production is not a file to edit — so the name stays
# importable from here. The redundant alias is the explicit-re-export form.
from domain.fitness_ledger import apply_ctl_atl_decay as apply_ctl_atl_decay

# Fraction of max HR that corresponds to lactate threshold (LTHR).
# 87% is a well-established estimate for trained cyclists.
LTHR_RATIO = 0.87

# Power-duration windows used for FTP inference.  The factor converts a maximal
# mean power for that duration to an FTP-like estimate.
FTP_POWER_DURATION_FACTORS: tuple[tuple[float, float], ...] = (
    (10.0, 0.90),
    (12.0, 0.92),
    (20.0, 0.95),
    (30.0, 0.97),
    (40.0, 0.985),
    (60.0, 1.00),
)

# The hard physiological ceiling: the largest fraction of FTP a trained cyclist
# can hold for that duration.  Deliberately looser than the inverse of
# FTP_POWER_DURATION_FACTORS above — those convert a *maximal* effort into a
# best-guess FTP, while these only answer "is this pairing possible at all?".  A
# recorded effort above its ceiling does not mean the athlete is exceptional; it
# means the FTP it is being compared against is wrong.
FTP_SUSTAINABLE_CEILINGS: tuple[tuple[float, float], ...] = (
    # 5 min is MAP, not threshold, so this bound is wide: it only rules out an
    # FTP under ~59 % of maximal aerobic power, which no cyclist with aerobic
    # training sits at.  Strong-engine riders genuinely reach 0.60-0.65, so the
    # advisory FTP_MAP_RATIO_MIN above stays the place to flag a suspicious — as
    # opposed to impossible — pairing.
    (5.0, 1.70),
    (10.0, 1.18),
    (12.0, 1.15),
    (20.0, 1.10),
    (30.0, 1.05),
    (40.0, 1.02),
    (60.0, 1.00),
)

# Shorter efforts are useful for fitting a power-duration curve, but are too
# VO2-heavy to convert directly to FTP.
CRITICAL_POWER_DURATIONS: tuple[float, ...] = (5.0, 8.0, 12.0, 20.0, 30.0, 40.0)

# Duration whose maximal mean power stands in for MAP (maximal aerobic power,
# i.e. power at VO2max).  Best ~5-minute power is the conventional field proxy.
MAP_DURATION_MINUTES = 5.0

# FTP is a sustainable effort strictly below the aerobic ceiling: for trained
# cyclists it lands at roughly 72-85 % of MAP.  These bounds widen that band so
# only genuinely impossible pairings trip the check — a ratio outside them means
# one of the two numbers is wrong, not that the athlete is unusual.
FTP_MAP_RATIO_MIN = 0.65
FTP_MAP_RATIO_MAX = 0.90
FTP_ESTIMATE_DURATIONS: tuple[float, ...] = tuple(
    sorted(
        {minutes for minutes, _factor in FTP_POWER_DURATION_FACTORS}
        | set(CRITICAL_POWER_DURATIONS)
    )
)

# Power threshold that separates endurance from tempo zones (~76 % FTP).
# Below this level a sustained ride is aerobic/endurance; at or above it the
# effort is in the tempo/sweet-spot band.
TEMPO_THRESHOLD_PCT = 0.76
# Below this share of FTP a steady ride is recovery.
RECOVERY_THRESHOLD_PCT = 0.60

# Very short rides should not be treated as meaningful endurance work.  These
# thresholds keep warmups, commutes, short spins, and aborted workouts out of
# the normal endurance bucket.
VERY_SHORT_RIDE_SECS = 10 * 60
MIN_ENDURANCE_RIDE_SECS = 30 * 60
# Minimum duration for endurance rides to be classified with high confidence.
# Rides shorter than this are in the aerobic zone but too brief to confirm
# meaningful adaptation.
MIN_HIGH_CONFIDENCE_ENDURANCE_SECS = 45 * 60

# Rolling-average window used to smooth the power stream before interval
# detection.  Off-road / mountain-bike power is extremely spiky — power drops
# below the work threshold for a second or two constantly (coasting, technical
# sections) even inside a hard, sustained interval.  Thresholding the raw,
# instantaneous stream therefore shatters a single 4-min effort into many
# sub-block fragments that get discarded, so a genuine VO2max set reads as a
# steady "tempo" ride.  A short centred rolling mean removes that jitter while
# preserving the shape of efforts down to ~1 min; it is intentionally small so
# sub-minute sprints are not flattened away.
INTERVAL_SMOOTHING_SECS = 10.0

# Maps a single hard-effort bucket to the overall ride category used when every
# detected interval falls in the same bucket.  Shared by the stream-based
# classifier and the provider-interval fallback so both agree.
_INTERVAL_BUCKET_TO_CATEGORY = {
    "sprint": "interval_sprints",
    "vo2max": "interval_vo2max",
    "threshold": "interval_threshold",
    "sweetspot": "interval_sweetspot",
}

# Rough proxy used when no algorithmic FTP estimate is available: a cyclist's
# true FTP is typically ~75 % of their raw average power across all recent rides
# (accounting for the mix of easy and hard sessions that make up their history).
AVG_POWER_TO_FTP_RATIO = 0.75


def best_n_min_power(
    watts: list[float], time_stream: list[float], n_minutes: float
) -> tuple[float | None, int, int]:
    """Find the best average power over a contiguous n-minute window.

    Uses a sliding-window over the time stream (cumulative seconds from start).
    Returns (best_avg_power, start_index, end_index).  Both indices are
    inclusive.  Returns (None, 0, 0) when there is insufficient data.
    """
    target_secs = n_minutes * 60.0
    n = len(watts)
    if n == 0 or len(time_stream) != n:
        return None, 0, 0

    best_power = 0.0
    best_start = 0
    best_end = 0
    left = 0
    window_sum = 0.0

    for right in range(n):
        window_sum += watts[right]
        # Shrink the window from the left until it fits within the target duration
        while time_stream[right] - time_stream[left] > target_secs:
            window_sum -= watts[left]
            left += 1
        actual_dur = time_stream[right] - time_stream[left]
        # Only accept windows that cover at least 90% of the target duration.
        # Shorter windows (e.g. due to GPS gaps at the start or end of a ride)
        # would inflate the average power and produce an unreliable FTP estimate.
        if actual_dur >= target_secs * 0.9:
            count = right - left + 1
            if count > 0:
                avg = window_sum / count
                if avg > best_power:
                    best_power = avg
                    best_start = left
                    best_end = right

    return (best_power if best_power > 0 else None), best_start, best_end


def hr_corrected_ftp(
    interval_power: float,
    interval_hr: float,
    max_hr: int,
) -> int | None:
    """Estimate FTP by scaling interval power based on heart-rate headroom.

    Principle: at threshold, a cyclist should be at approximately LTHR
    (= 87% of max HR).  If the rider held `interval_power` W while their HR
    was `interval_hr`, we scale the power proportionally so it corresponds
    to the threshold HR.

    FTP_hr ≈ interval_power × (LTHR / interval_hr)

    This corrects for under- and over-pacing relative to threshold:
    - If interval HR < LTHR the rider had headroom → actual threshold is higher.
    - If interval HR > LTHR the rider was above threshold → scale down.
    We only apply the correction when the interval HR is between 70% and
    100% of max HR; outside that range the correction is unreliable.
    """
    if interval_hr <= 0 or max_hr <= 0:
        return None
    hr_fraction = interval_hr / max_hr
    if hr_fraction < 0.70 or hr_fraction > 1.0:
        return None
    lthr = max_hr * LTHR_RATIO
    corrected = interval_power * (lthr / interval_hr)
    return round(corrected)


def _segment_average(values: list[float], start: int, end: int) -> float | None:
    segment = values[start : end + 1]
    if not segment:
        return None
    return sum(segment) / len(segment)


def _duration_hr_is_hard_enough(
    avg_hr: float | None,
    max_hr: int | None,
    duration_minutes: float,
) -> bool:
    """Return whether HR supports treating a window as FTP evidence.

    HR is deliberately used as a gate, not as a multiplier.  Low-HR windows may
    still be good training, but they are weak evidence for threshold power.
    """
    if avg_hr is None or not max_hr or max_hr <= 0:
        return True
    hr_fraction = avg_hr / max_hr
    if duration_minutes < 20.0:
        return hr_fraction >= 0.84
    if duration_minutes < 40.0:
        return hr_fraction >= 0.82
    return hr_fraction >= 0.80


def _power_window_is_steady_enough(
    watts: list[float] | None,
    start: int,
    end: int,
) -> bool:
    if watts is None or len(watts) <= end:
        return True
    segment = watts[start : end + 1]
    if len(segment) < 2:
        return False
    mean_power = sum(segment) / len(segment)
    if mean_power <= 0:
        return False
    variance = sum((value - mean_power) ** 2 for value in segment) / len(segment)
    return (math.sqrt(variance) / mean_power) <= 0.20


def _best_power_points(
    watts: list[float],
    time_stream: list[float],
    durations_minutes: tuple[float, ...],
) -> dict[float, tuple[float, int, int]]:
    points: dict[float, tuple[float, int, int]] = {}
    for minutes in durations_minutes:
        best, start, end = best_n_min_power(watts, time_stream, minutes)
        if best is not None and best >= 50.0:
            points[minutes] = (best, start, end)
    return points


def _critical_power_from_points(points: dict[float, float]) -> int | None:
    """Fit CP from a maximal mean power curve using work = CP × time + W'."""
    if len(points) < 3:
        return None

    durations = sorted(points)
    if (durations[-1] - durations[0]) < 15.0:
        return None

    shortest_power = points[durations[0]]
    longest_power = points[durations[-1]]
    # A flat curve usually means the ride did not expose maximal short efforts,
    # so a CP fit would overstate threshold.
    if shortest_power < longest_power * 1.05:
        return None

    xs = [minutes * 60.0 for minutes in durations]
    ys = [points[minutes] * minutes * 60.0 for minutes in durations]
    mean_x = sum(xs) / len(xs)
    mean_y = sum(ys) / len(ys)
    den = sum((x - mean_x) ** 2 for x in xs)
    if den <= 0:
        return None
    cp = sum((xs[i] - mean_x) * (ys[i] - mean_y) for i in range(len(xs))) / den
    if cp <= 0:
        return None

    longest_estimate = longest_power * dict(FTP_POWER_DURATION_FACTORS).get(
        durations[-1], 0.95
    )
    lower_bound = longest_estimate * 0.90
    upper_bound = min(shortest_power * 0.95, longest_estimate * 1.08)
    if not (lower_bound <= cp <= upper_bound):
        return None
    return round(cp)


def _ftp_candidates_from_power_duration_points(
    points: dict[float, tuple[float, int, int]],
    watts: list[float] | None = None,
    hr_data: list[float] | None = None,
    max_heart_rate: int | None = None,
    require_hr_for_short_efforts: bool = True,
) -> list[int]:
    candidates: list[int] = []

    for minutes, factor in FTP_POWER_DURATION_FACTORS:
        point = points.get(minutes)
        if point is None:
            continue
        if (
            require_hr_for_short_efforts
            and minutes < 20.0
            and (hr_data is None or not max_heart_rate)
        ):
            continue
        power, start, end = point
        if not _power_window_is_steady_enough(watts, start, end):
            continue
        avg_hr = (
            _segment_average(hr_data, start, end)
            if hr_data is not None and len(hr_data) > end
            else None
        )
        if _duration_hr_is_hard_enough(avg_hr, max_heart_rate, minutes):
            candidates.append(round(power * factor))

    cp_points = {
        minutes: power
        for minutes, (power, start, end) in points.items()
        if minutes in CRITICAL_POWER_DURATIONS
        and _power_window_is_steady_enough(watts, start, end)
        and (
            not require_hr_for_short_efforts
            or minutes >= 20.0
            or (hr_data is not None and max_heart_rate is not None)
        )
        and _duration_hr_is_hard_enough(
            (
                _segment_average(hr_data, start, end)
                if hr_data is not None and len(hr_data) > end
                else None
            ),
            max_heart_rate,
            minutes,
        )
    }
    cp = _critical_power_from_points(cp_points)
    if cp is not None:
        candidates.append(cp)

    return candidates


def check_ftp_against_map(ftp: int | None, map_5min: int | None) -> str | None:
    """Return a warning when an FTP is implausible against the athlete's MAP.

    ``map_5min`` is the best 5-minute mean power, used as the MAP proxy.  FTP
    sits below that aerobic ceiling by definition, so a ratio at or above
    ``FTP_MAP_RATIO_MAX`` means one of the two numbers is wrong — most often a
    mistyped FTP.  A ratio under ``FTP_MAP_RATIO_MIN`` is not impossible, but in
    practice means a stale FTP or a 5-minute window contaminated by a sprint.

    The warning is advisory: the athlete owns their FTP and nothing here
    overrides it.  Returns ``None`` when the pair is plausible or either value
    is missing.
    """
    if not ftp or not map_5min or ftp <= 0 or map_5min <= 0:
        return None

    ratio = ftp / map_5min
    if ratio >= FTP_MAP_RATIO_MAX:
        return (
            f"FTP of {ftp} W is {ratio:.0%} of your best 5-minute power "
            f"({map_5min} W). FTP is a sustainable effort below maximal aerobic "
            f"power — normally 72-85 % of it — so this FTP looks too high. "
            f"Training zones and TSS derived from it will be overstated."
        )
    if ratio < FTP_MAP_RATIO_MIN:
        return (
            f"FTP of {ftp} W is only {ratio:.0%} of your best 5-minute power "
            f"({map_5min} W). That gap is unusually large — your FTP may be out "
            f"of date, or that 5-minute effort may not have been a steady one."
        )
    return None


@dataclass(frozen=True)
class FtpCurveConflict:
    """An FTP estimate contradicted by the athlete's own power-duration curve.

    ``minimum_consistent_ftp`` is the smallest FTP under which every recorded
    effort becomes physiologically possible again — a floor, not a new estimate:
    it is derived by dividing each effort by its ceiling, which is why correcting
    to it can never set FTP equal to the raw interval power.
    """

    minimum_consistent_ftp: int
    conflicts: list[str] = field(default_factory=list)


def check_ftp_against_power_curve(
    ftp: int | None,
    power_curve: dict | None,
) -> FtpCurveConflict | None:
    """Return the conflict when an FTP is impossible against recorded efforts.

    ``power_curve`` maps a duration in minutes (int, float or str key, as stored
    on ``RideMetric.perf_signals``) to the best mean power held for it. For every
    duration with a known ceiling this computes ``power / ftp`` and compares it
    against :data:`FTP_SUSTAINABLE_CEILINGS`.

    The typical trip is an FTP inferred from a *rolling* 20-minute window in an
    interval session, where the window straddles work and recovery: the resulting
    FTP implies the athlete held ~130 % of threshold for 12 minutes, which no
    trained cyclist does as ordinary training (#604).

    Returns ``None`` when the FTP is consistent with the curve, or either input
    is missing.
    """
    if not ftp or ftp <= 0 or not power_curve:
        return None

    conflicts = [
        f"{round(watts)} W held for {minutes:g} min is {watts / ftp:.0%} of an "
        f"FTP of {ftp} W — above the ~{ceiling:.0%} that is sustainable for that "
        f"duration"
        for minutes, ceiling in FTP_SUSTAINABLE_CEILINGS
        if (watts := _curve_power(power_curve, minutes)) and watts / ftp > ceiling
    ]
    floor = minimum_consistent_ftp(power_curve)
    if not conflicts or floor is None:
        return None
    return FtpCurveConflict(minimum_consistent_ftp=floor, conflicts=conflicts)


def minimum_consistent_ftp(power_curve: dict | None) -> int | None:
    """Lowest FTP under which every recorded effort stays physiologically possible.

    A hard floor read straight off the athlete's own power-duration curve: below
    it, rides they have actually completed would have been impossible. It is not
    an FTP estimate — it makes no claim that any effort was maximal — which is
    what makes it safe to use both as a correction target and as the lower bound
    of a reported estimate range. Returns ``None`` for an empty curve.
    """
    if not power_curve:
        return None
    floors = [
        watts / ceiling
        for minutes, ceiling in FTP_SUSTAINABLE_CEILINGS
        if (watts := _curve_power(power_curve, minutes))
    ]
    return round(max(floors)) if floors else None


def _curve_power(power_curve: dict, minutes: float) -> float | None:
    """Read one duration off a power curve tolerating int/float/str keys."""
    for key in (minutes, int(minutes), str(int(minutes)), str(minutes)):
        watts = power_curve.get(key)
        if isinstance(watts, (int, float)) and watts > 0:
            return float(watts)
    return None


def compute_hr_zones(max_hr: int) -> dict:
    """Compute 5 standard HR training zones based on percentage of max HR."""
    return heart_rate_zones.fixed_zones(max_hr).as_dict()


def _smooth_power(
    watts: list[float], time_stream: list[float], window_secs: float
) -> list[float]:
    """Return a centred time-windowed rolling mean of ``watts``.

    For each sample the mean covers all samples whose timestamp lies within
    ``± window_secs / 2`` of it, so the result tracks sustained effort while
    ignoring one- or two-second spikes and dips.  ``time_stream`` is assumed
    monotonic non-decreasing (Strava/intervals streams are).  A non-positive
    window returns the input unchanged so callers can disable smoothing.
    """
    n = len(watts)
    if window_secs <= 0 or n == 0:
        return watts

    half = window_secs / 2.0
    out: list[float] = [0.0] * n
    lo = 0
    hi = 0
    acc = 0.0
    for i in range(n):
        t = time_stream[i]
        while hi < n and time_stream[hi] <= t + half:
            acc += watts[hi]
            hi += 1
        while time_stream[lo] < t - half:
            acc -= watts[lo]
            lo += 1
        out[i] = acc / (hi - lo)
    return out


def detect_intervals(
    watts: list[float],
    time_stream: list[float],
    ftp: float,
    work_threshold_pct: float = 0.85,
    min_interval_secs: float = 30.0,
    recovery_gap_secs: float = 30.0,
    smoothing_secs: float = INTERVAL_SMOOTHING_SECS,
) -> list[dict]:
    """Detect interval blocks in a power stream relative to FTP.

    An interval is a contiguous block where average power exceeds
    ``work_threshold_pct × ftp``.  Short recoveries (< ``recovery_gap_secs``)
    between high-power blocks are merged into the preceding interval so noisy
    one-second dips do not split a single effort into many fragments.

    The on/off decision runs against a short rolling mean of the power stream
    (``smoothing_secs``) rather than the raw, instantaneous values, so spiky
    off-road power does not fragment a sustained effort into discarded blocks.
    Reported ``avg_power``/``peak_power`` are still measured from the
    raw stream inside the detected boundaries.

    Returns a list of dicts, each with:
        ``start_idx``, ``end_idx``, ``duration_secs``,
        ``avg_power``, ``peak_power``.
    """
    if not watts or not time_stream or len(watts) != len(time_stream) or ftp <= 0:
        return []

    threshold = ftp * work_threshold_pct
    n = len(watts)
    signal = _smooth_power(watts, time_stream, smoothing_secs)

    # --- Phase 1: build raw on/off blocks ---
    blocks: list[tuple[int, int]] = []  # (start, end) inclusive
    in_block = False
    block_start = 0

    for i in range(n):
        above = signal[i] >= threshold
        if above and not in_block:
            in_block = True
            block_start = i
        elif not above and in_block:
            blocks.append((block_start, i - 1))
            in_block = False
    if in_block:
        blocks.append((block_start, n - 1))

    # --- Phase 2: merge blocks separated by a short recovery gap ---
    merged: list[tuple[int, int]] = []
    for block in blocks:
        if (
            merged
            and (time_stream[block[0]] - time_stream[merged[-1][1]])
            <= recovery_gap_secs
        ):
            merged[-1] = (merged[-1][0], block[1])
        else:
            merged.append(block)

    # --- Phase 3: filter out blocks shorter than the minimum duration ---
    result: list[dict] = []
    for start, end in merged:
        dur = time_stream[end] - time_stream[start]
        if dur < min_interval_secs:
            continue
        seg_watts = watts[start : end + 1]
        result.append(
            {
                "start_idx": start,
                "end_idx": end,
                "start_secs": time_stream[start],
                "duration_secs": round(dur),
                "avg_power": round(sum(seg_watts) / len(seg_watts)),
                "peak_power": round(max(seg_watts)),
            }
        )
    return result


def compute_hr_drift(hr_segment: list[float]) -> float | None:
    """Return the linear-regression slope (bpm per sample) of HR over a segment.

    A positive slope indicates cardiac drift (HR rising while effort is
    sustained).  Returns ``None`` when the segment is too short (<= 2 points).
    """
    n = len(hr_segment)
    if n <= 2:
        return None
    xs = list(range(n))
    mean_x = (n - 1) / 2.0
    mean_y = sum(hr_segment) / n
    num = sum((xs[i] - mean_x) * (hr_segment[i] - mean_y) for i in range(n))
    den = sum((xs[i] - mean_x) ** 2 for i in range(n))
    return num / den if den != 0 else 0.0


# Gaps larger than this between consecutive time samples mean the ride was
# paused/stopped (auto-pause or stopped recording), not normal sampling. Such
# gaps are excluded so the duration reflects moving time rather than wall-clock
# time including long breaks (#427).
_PAUSE_GAP_SECONDS = 60.0


def _stream_duration_seconds(time_stream: list[float]) -> float:
    """Estimate ride *moving* duration from a Strava-style time stream.

    Strava's time stream counts elapsed seconds from the start, so a long stop
    appears as a large gap between two consecutive samples (auto-pause or
    stopped recording). Gaps above ``_PAUSE_GAP_SECONDS`` are excluded so the
    result reflects moving time, not wall-clock time including breaks (#427).
    A ride with no such gaps yields the same value as before.
    """
    if not time_stream:
        return 0.0
    if len(time_stream) == 1:
        return 1.0

    if time_stream[-1] - time_stream[0] < 0:
        return 0.0

    moving = 0.0
    for prev, cur in zip(time_stream, time_stream[1:]):
        dt = cur - prev
        if 0 < dt <= _PAUSE_GAP_SECONDS:
            moving += dt

    sample_spacing = moving / max(1, len(time_stream) - 1)
    if sample_spacing <= 0:
        sample_spacing = 1.0
    return moving + sample_spacing


# Short efforts are looked for a second time without bridging the pauses between
# them: 30 seconds on, 30 off is one long block to :func:`detect_intervals`.
SHORT_EFFORT_MIN_SECS = 15.0
SHORT_EFFORT_GAP_SECS = 10.0


def detect_work_intervals(
    watts: list[float], time_stream: list[float], ftp: float
) -> list[dict]:
    """The hard blocks of a stream that were the session's work.

    A bridge or a ramp on a steady ride is a hard block too, and no interval:
    :func:`domain.ride_structure.work_blocks` tells them apart (ai-trainer-ops#464).
    """
    blocks = detect_intervals(watts, time_stream, ftp)
    if not blocks:
        return []
    return [
        dict(block)
        for block in ride_structure.work_blocks(
            blocks,
            short_blocks=detect_intervals(
                watts,
                time_stream,
                ftp,
                min_interval_secs=SHORT_EFFORT_MIN_SECS,
                recovery_gap_secs=SHORT_EFFORT_GAP_SECS,
            ),
            moving_secs=_stream_duration_seconds(time_stream),
            ftp=ftp,
        )
    ]


def _purpose_of_work(work: list[dict], ftp: float) -> str:
    """The category of a ride whose hard blocks were work (not empty)."""
    kinds = {
        ride_structure.effort_kind(block["avg_power"], block["duration_secs"], ftp)
        for block in work
    }
    if len(kinds) > 1:
        return "mixed"
    return _INTERVAL_BUCKET_TO_CATEGORY.get(next(iter(kinds)) or "", "mixed")


def steady_ride_purpose(power_w: float, duration_secs: float, ftp: float) -> str:
    """The category of a ride without intervals, from its normalized power.

    Normalized, not average: outdoors an athlete coasts, so the average of an
    endurance ride sits in the recovery band (ai-trainer-ops#464).
    """
    if duration_secs < VERY_SHORT_RIDE_SECS or ftp <= 0:
        return "unknown"
    pct = power_w / ftp
    if duration_secs < MIN_ENDURANCE_RIDE_SECS:
        return "short_hard_effort" if pct >= TEMPO_THRESHOLD_PCT else "short_easy_spin"
    if pct < RECOVERY_THRESHOLD_PCT:
        return "recovery"
    return "endurance" if pct < TEMPO_THRESHOLD_PCT else "tempo"


def classify_ride_purpose(
    watts: list[float],
    time_stream: list[float],
    ftp: float,
    normalized_power_w: float | None = None,
) -> str:
    """Classify the overall purpose/category of a ride.

    Categories (aligned with problem statement):
    - ``unknown``             : insufficient stream data or FTP
    - ``short_easy_spin``     : short low/medium-intensity ride, not enough aerobic duration
    - ``short_hard_effort``   : short high-intensity ride without clear interval structure
    - ``recovery``            : normalized power < 60 % FTP
    - ``endurance``           : normalized power 60–75 % FTP, no intervals
    - ``tempo``               : normalized power from 76 % FTP, no intervals
    - ``interval_sweetspot``  : intervals lasting 10–20 min at 88–95 % FTP
    - ``interval_threshold``  : intervals up to 12 min at 95–105 % FTP
    - ``interval_vo2max``     : intervals up to 5 min at 105–130 % FTP
    - ``interval_sprints``    : intervals < 2 min at > 130 % FTP
    - ``mixed``               : multiple distinct interval types

    What counts as an interval, and not as a rise on the way, is
    :mod:`domain.ride_structure`'s rule. ``normalized_power_w`` is the provider's
    figure, which wins over the stream's: a thinned-out stream reads too low (#466).
    """
    return _classify_stream(watts, time_stream, ftp, normalized_power_w)[0]


def _classify_stream(
    watts: list[float],
    time_stream: list[float],
    ftp: float,
    normalized_power_w: float | None = None,
) -> tuple[str, list[dict]]:
    """A ride's category from its power stream, and the intervals it rests on."""
    if not watts or not time_stream or len(watts) != len(time_stream) or ftp <= 0:
        return "unknown", []
    work = detect_work_intervals(watts, time_stream, ftp)
    if work:
        return _purpose_of_work(work, ftp), work
    # A stream too short for a normalized power has an average all the same.
    power = (
        normalized_power_w
        or _normalized_power(watts, time_stream)
        or sum(watts) / len(watts)
    )
    return steady_ride_purpose(power, _stream_duration_seconds(time_stream), ftp), []


def classify_from_provider_intervals(
    provider_intervals: list[dict],
    ftp: float,
    min_interval_secs: float = 30.0,
) -> tuple[str, list[dict]]:
    """Classify a ride from a provider's own structured interval/lap data.

    A fallback for when the raw power stream is missing or unusable — common for
    intervals.icu rides, whose per-second stream can be absent even though the
    provider computes clean per-interval averages server-side (the very numbers
    the athlete sees in their interval breakdown).  Without this a genuine
    interval session with no usable stream is mislabelled ``unknown``.

    Each item in ``provider_intervals`` should carry ``duration_secs`` and
    ``avg_power`` (watts); an optional ``type`` of ``"WORK"``/``"RECOVERY"`` is
    honoured when present so recovery valleys are not counted as efforts.

    Returns ``(ride_purpose, work_intervals)`` where ``work_intervals`` use the
    same dict shape as :func:`detect_intervals`.  ``ride_purpose`` is
    ``"unknown"`` when the laps hold no work: one hard lap on an easy ride is a
    rise, as it is in a stream.
    """
    if not provider_intervals or ftp <= 0:
        return "unknown", []

    blocks: list[dict] = []
    # The laps follow each other, so each starts where the ones before it end.
    elapsed = 0.0
    for iv in provider_intervals:
        try:
            duration = float(iv.get("duration_secs") or 0)
            avg = float(iv.get("avg_power") or 0)
        except (TypeError, ValueError):
            continue
        start = elapsed
        elapsed += duration
        if avg < ftp * ride_structure.BLOCK_FLOOR_PCT:
            continue
        if str(iv.get("type") or "").upper() == "RECOVERY":
            continue
        peak = iv.get("peak_power")
        blocks.append(
            {
                "start_secs": round(start),
                "duration_secs": round(duration),
                "avg_power": round(avg),
                "peak_power": round(float(peak)) if peak else round(avg),
            }
        )

    work = [
        dict(block)
        for block in ride_structure.work_blocks(
            [b for b in blocks if b["duration_secs"] >= min_interval_secs],
            short_blocks=[
                b for b in blocks if b["duration_secs"] >= SHORT_EFFORT_MIN_SECS
            ],
            moving_secs=elapsed,
            ftp=ftp,
        )
    ]
    if not work:
        return "unknown", []
    return _purpose_of_work(work, ftp), work


@dataclass(frozen=True, slots=True)
class RideType:
    """What a ride was, how sure that is, and the intervals it rests on."""

    purpose: str
    confidence: str
    reason: str
    intervals: list[dict]
    # Read from the power stream itself, not from laps or the ride's summary.
    from_stream: bool


def classify_bike_ride(
    *,
    watts: list[float],
    time_stream: list[float],
    ftp: float,
    duration_secs: float,
    provider_intervals: list[dict] | None = None,
    normalized_power_w: float | None = None,
) -> RideType:
    """The type of a bike ride, from the best there is to read it from.

    The power stream; without a usable one the provider's laps; and without work
    in those the provider's normalized power (ai-trainer-ops#464). That figure
    alone cannot rule intervals out, so it never makes a type certain. A ride
    with none of the three stays ``unknown``, and the athlete is asked.
    """
    purpose, work = _classify_stream(watts, time_stream, ftp, normalized_power_w)
    if purpose != "unknown":
        confidence, reason = classify_ride_confidence_and_reason(
            purpose, duration_secs, work
        )
        return RideType(purpose, confidence, reason, work, from_stream=True)
    purpose, work = classify_from_provider_intervals(provider_intervals or [], ftp)
    steady = purpose == "unknown" and bool(normalized_power_w)
    if steady:
        purpose = steady_ride_purpose(
            float(normalized_power_w or 0), duration_secs, ftp
        )
    confidence, reason = classify_ride_confidence_and_reason(
        purpose, duration_secs, work
    )
    if steady and confidence == "high":
        confidence, reason = "medium", _SUMMARY_ONLY_REASON
    return RideType(purpose, confidence, reason, work, from_stream=False)


_SUMMARY_ONLY_REASON = (
    "Judged by normalized power alone; no second-by-second power was available."
)


def classify_ride_confidence_and_reason(
    ride_category: str,
    duration_seconds: float,
    intervals: list[dict],
) -> tuple[str, str]:
    """Return (confidence, reason) for a ride classification.

    confidence: ``'high'``, ``'medium'``, or ``'low'``.
    reason: one short machine-readable sentence explaining the confidence level.

    Rules:
    - ``unknown`` / short rides → ``low``: not enough data or duration.
    - ``recovery`` / ``endurance`` → ``high`` when duration ≥ MIN_ENDURANCE_RIDE_SECS,
      ``medium`` otherwise.
    - ``tempo`` → ``medium``: no interval structure to confirm intent.
    - Structured interval categories → ``high`` with ≥ 2 intervals, ``medium`` with 1.
    - ``mixed`` → ``medium``: ambiguous multi-type session.
    """
    if ride_category == "unknown":
        return "low", "Insufficient stream data to classify ride reliably."
    if ride_category == "short_easy_spin":
        return "low", "Ride too short for a reliable aerobic classification."
    if ride_category == "short_hard_effort":
        return (
            "low",
            "Short high-intensity effort; may be a warmup or incomplete session.",
        )
    if ride_category == "recovery":
        if duration_seconds >= MIN_ENDURANCE_RIDE_SECS:
            return (
                "high",
                "Power below the recovery threshold for sufficient duration.",
            )
        return (
            "medium",
            "Low average power suggests recovery, but ride duration is limited.",
        )
    if ride_category == "endurance":
        if duration_seconds >= MIN_HIGH_CONFIDENCE_ENDURANCE_SECS:
            return "high", "Sustained aerobic effort across adequate ride duration."
        return "medium", "Average power in aerobic zone, but ride duration is short."
    if ride_category == "tempo":
        return (
            "medium",
            "Power in the tempo band with no interval structure.",
        )
    if ride_category in (
        "interval_sweetspot",
        "interval_threshold",
        "interval_vo2max",
        "interval_sprints",
    ):
        interval_label = ride_category.split("_", 1)[1]
        if len(intervals) >= 2:
            return "high", f"Structured {interval_label} intervals detected."
        return (
            "medium",
            f"Single {interval_label} effort detected; may not be a structured session.",
        )
    if ride_category == "mixed":
        return (
            "medium",
            "Multiple interval types detected; overall training intent is ambiguous.",
        )
    # Fallback for any unknown future categories
    return "medium", "Classification based on available power data."


_PLANNED_INTENSITY_BY_WORKOUT_TYPE = {
    "rest": 0.0,
    "recovery": 0.50,
    "endurance": 0.68,
    "tempo": 0.80,
    "intervals": 0.90,
    "strength": 0.65,
    "race": 0.95,
}


def planned_day_load(day: dict, ftp: float) -> float:
    """What one *planned* session is expected to cost, as TSS(-equivalent).

    One estimator for both the whole-plan simulation and the seeded projection;
    they carried a copy each, which is two places for the same rule to drift
    (#712).

    A planned session in a sport the cycling power model does not describe is
    priced from its duration and its sport, not from a fraction of the athlete's
    FTP. The %FTP table below is the only thing a plan day used to offer, so a
    planned gym hour was priced as 65 % of FTP on the bike and a planned run as
    68 % — numbers about the wrong sport that nonetheless went straight into
    CTL. Now that a plan day states its sport (#710), it can be asked.

    Returns ``0.0`` rather than ``None`` for a rest day or a day with no
    duration: those are genuine zeros — nothing was planned — unlike the absent
    load that #579 is about.

    The figure is **unrounded**. The two projections used to disagree about this:
    one fed its EWMA the value rounded to 1 dp, the other the full value, so a
    shared estimator cannot reproduce both. Rounding belongs where the number is
    shown, not where it is computed, so callers round for display and accumulate
    the full value.

    ``ftp`` must be positive for a cycling day — the final division is by it.
    Zero is handled (the %FTP fallback collapses to 0 and returns early), but a
    negative FTP is not, and both callers are expected to keep their ``ftp <= 0``
    guard rather than rely on this one.
    """
    workout_type = str(day.get("workoutType") or day.get("workout_type") or "").lower()
    if workout_type == "rest":
        return 0.0

    duration_min = day.get("durationMinutes") or day.get("duration_minutes") or 0
    try:
        duration_s = float(duration_min) * 60.0
    except (TypeError, ValueError):
        return 0.0
    if duration_s <= 0:
        return 0.0

    sport = schemas.day_sport(day)
    if not power_model_applies(sport):
        return (
            duration_training_load(duration_seconds=duration_s, sport_type=sport) or 0.0
        )

    # Cycling: the planned watt target when there is one, else the workout
    # type's assumed fraction of FTP. Unchanged from the day this shipped.
    target_power = day.get("targetPower")
    np_approx: float | None = None
    if target_power and isinstance(target_power, dict):
        low = target_power.get("low") or 0
        high = target_power.get("high") or 0
        if low > 0 and high > 0:
            np_approx = (low + high) / 2.0
        elif high > 0:
            np_approx = float(high)
        elif low > 0:
            np_approx = float(low)

    if np_approx is None or np_approx <= 0:
        np_approx = ftp * _PLANNED_INTENSITY_BY_WORKOUT_TYPE.get(workout_type, 0.65)

    if np_approx <= 0:
        return 0.0

    intensity_factor = np_approx / ftp
    return (duration_s * np_approx * intensity_factor) / (ftp * 3600.0) * 100.0


def _ledger_through_plan(
    ledger: LoadLedger, plan_days: list[dict], ftp: float
) -> tuple[LoadLedger, list[float]]:
    """The ledger after the planned days, and each entry's unrounded load.

    One entry is one day's step, except a further session on the date before it:
    no day has passed between the two (ai-trainer-ops#408).
    """
    loads: list[float] = []
    previous_date: str | None = None
    for day in plan_days:
        load = planned_day_load(day, ftp)
        loads.append(load)
        day_date = day.get("date") or None
        same_day = day_date is not None and day_date == previous_date
        ledger = ledger.advance(
            sport=schemas.day_sport(day),
            load=load,
            days_since_previous=0 if same_day else 1,
        )
        previous_date = day_date
    return ledger, loads


def compute_training_load(plan_days: list[dict], ftp: float) -> dict:
    """Compute CTL, ATL, and TSB training load metrics from plan days.

    Uses an approximation of TSS per day from ``durationMinutes`` and
    ``targetPower`` when stream data is not available:

        TSS ≈ (duration_s × NP × IF) / (FTP × 3600) × 100

    where NP is approximated as ``targetPower`` mid-point (or a fraction of
    FTP based on workout type) and IF = NP / FTP.

    CTL — 42-day exponential weighted average of daily TSS (fitness).
    ATL — 7-day exponential weighted average of daily TSS (fatigue).
    TSB — CTL − ATL (form/freshness).

    ``ctl`` is the **cycling** rung of the projected ledger and ``atl`` the
    aggregate across every planned sport (#713), for the same reason the chain
    over real rides splits them: a planned run is real fatigue to budget for but
    it is not projected cycling fitness. ``ctl_by_sport`` carries the rest.
    Callers are cycling-plan decisions — race readiness, the plan-derived
    fallback the coach is handed — so the headline ``ctl``/``tsb`` stay cycling
    rather than changing sport with whatever the plan happens to contain.

    Returns ``{"ctl": float, "atl": float, "tsb": float, "daily_tss": list[float],
    "ctl_by_sport": dict[str, float]}``.
    """
    if ftp <= 0:
        return {
            "ctl": 0.0,
            "atl": 0.0,
            "tsb": 0.0,
            "daily_tss": [],
            "ctl_by_sport": {},
        }

    # --- Estimate TSS per day and book it to that day's sport ---
    # One shared estimator with project_training_load_from_seed (#712). It
    # returns the unrounded cost; the EWMA accumulates that and only the
    # reported series is rounded.
    ledger, planned = _ledger_through_plan(LoadLedger(), plan_days, ftp)

    return {
        "ctl": round(ledger.ctl(SPORT_CYCLING), 1),
        "atl": round(ledger.atl, 1),
        "tsb": round(ledger.tsb(SPORT_CYCLING), 1),
        "daily_tss": [round(tss, 1) for tss in planned],
        "ctl_by_sport": ledger.as_dict(digits=1),
    }


def compute_readiness_score(
    ctl: float,
    atl: float,
    tsb: float,
    days_until_race: int,
) -> dict:
    """Compute a 0–100 race readiness score from training-load metrics.

    The score blends two components:

    **Form score (65 %)** — based on TSB (Training Stress Balance = CTL − ATL).
    The optimal TSB window for racing is roughly +5 to +15: the athlete has
    shed acute fatigue while preserving their fitness base.

    =====================  ===========
    TSB range              Form score
    =====================  ===========
    ≤ −30 (severe fatigue)       0
    −30 → 0 (tired)        0 → 50 (linear)
    0 → +10 (building)    50 → 100 (linear)
    +10 → +25 (tapering)  100 → 85 (slight drop)
    > +25 (over-tapered)  ≥ 85 → 0 (declining)
    =====================  ===========

    **Fitness score (35 %)** — based on CTL (Chronic Training Load).
    CTL is the 42-day exponential smoothing of daily TSS.  A CTL of 100
    represents strong fitness for a trained cyclist; values are capped at 100.

    Returns a dict with ``score``, ``form_score``, ``fitness_score``,
    ``ctl``, ``atl``, ``tsb``, and ``days_until_race``.
    """
    # --- Form score (TSB-based) ---
    if tsb <= -30.0:
        form_score = 0.0
    elif tsb < 0.0:
        form_score = (tsb + 30.0) / 30.0 * 50.0
    elif tsb <= 10.0:
        form_score = 50.0 + tsb / 10.0 * 50.0
    elif tsb <= 25.0:
        form_score = 100.0 - (tsb - 10.0) / 15.0 * 15.0
    else:
        form_score = max(0.0, 85.0 - (tsb - 25.0) * 2.0)
    form_score = max(0.0, min(100.0, form_score))

    # --- Fitness score (CTL-based, capped at 100) ---
    fitness_score = max(0.0, min(100.0, ctl))

    # --- Weighted combination ---
    score = 0.65 * form_score + 0.35 * fitness_score
    score = max(0.0, min(100.0, score))

    return {
        "score": round(score, 1),
        "form_score": round(form_score, 1),
        "fitness_score": round(fitness_score, 1),
        "ctl": round(ctl, 1),
        "atl": round(atl, 1),
        "tsb": round(tsb, 1),
        "days_until_race": days_until_race,
    }


# --- Knowledge-source categories for recommendation reasoning (issue #377) ---
# Every reasoning bullet is tagged with where its knowledge comes from so the
# athlete can tell a personal observation apart from established sports science
# and from the coach's own read of the numbers.
SOURCE_PERSONAL_OBSERVATION = "personal_observation"
"""A habit/tendency the coach has observed about *this* athlete."""
SOURCE_SCIENTIFIC_EVIDENCE = "scientific_evidence"
"""General sports-science findings that apply to any athlete."""
SOURCE_COACH_INFERENCE = "coach_inference"
"""The coach's interpretation of the athlete's current metrics."""

_SCIENTIFIC_EVIDENCE_PREFIX = "Research: "


def reasoning_item(source: str, text: str) -> dict:
    """Build a source-tagged reasoning bullet ``{"source": ..., "text": ...}``."""
    return {"source": source, "text": text}


def _classify_reasoning(text: str) -> dict:
    """Tag a raw reasoning string with its knowledge source.

    Bullets prefixed with ``Research:`` state general sports science and are
    tagged :data:`SOURCE_SCIENTIFIC_EVIDENCE` (the prefix is stripped, since the
    source label now conveys it). Everything else is the coach reading the
    athlete's current numbers — :data:`SOURCE_COACH_INFERENCE`.
    """
    if text.startswith(_SCIENTIFIC_EVIDENCE_PREFIX):
        return reasoning_item(
            SOURCE_SCIENTIFIC_EVIDENCE, text[len(_SCIENTIFIC_EVIDENCE_PREFIX) :]
        )
    return reasoning_item(SOURCE_COACH_INFERENCE, text)


_OBSERVATION_THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "recovery": (
        "recover",
        "rest",
        "fatigue",
        "tired",
        "overtrain",
        "burnout",
        "sleep",
        "sick",
        "illness",
        "injur",
        "sore",
    ),
    "freshness": ("fresh", "overreach", "impatient", "eager", "too hard", "goes hard"),
    "intensity": (
        "interval",
        "intensity",
        "vo2",
        "threshold",
        "hard session",
        "avoid hard",
        "hate hard",
    ),
    "race": ("race", "taper", "nervous", "anxi", "peak", "event", "compet", "pacing"),
    "fitness": (
        "consist",
        "skip",
        "miss",
        "motivat",
        "volume",
        "endurance",
        "long ride",
        "base",
        "lazy",
        "commit",
    ),
}


def keyword_observation_assignments(
    recs: list[dict], observations: list[str]
) -> dict[int, list[str]]:
    """Route each observation to a recommendation index by keyword/theme matching.

    Deterministic, no LLM call. Each observation (a persisted athlete-memory
    fact — a habit, tendency or flaw) is assigned to the recommendation whose
    theme its text best matches. Observations that match no active theme fall
    back to the primary recommendation (index 0) rather than being dropped.

    Returns ``{recommendation_index: [observation, ...]}`` preserving order.
    """
    assignments: dict[int, list[str]] = {}
    if not recs or not observations:
        return assignments

    theme_to_index: dict[str, int] = {}
    for index, rec in enumerate(recs):
        theme_to_index.setdefault(rec.get("theme", ""), index)

    seen: set[str] = set()
    for observation in observations:
        text = observation.casefold()
        if text in seen:
            continue
        seen.add(text)
        target = 0
        for theme, keywords in _OBSERVATION_THEME_KEYWORDS.items():
            if theme in theme_to_index and any(k in text for k in keywords):
                target = theme_to_index[theme]
                break
        assignments.setdefault(target, []).append(observation)
    return assignments


def attach_observation_assignments(
    recs: list[dict], assignments: dict[int, list[str]]
) -> None:
    """Prepend routed observations as personal-observation reasoning bullets.

    Personal observations lead the reasoning, ahead of the coach-inference and
    scientific-evidence bullets, and are tagged
    :data:`SOURCE_PERSONAL_OBSERVATION`. ``assignments`` maps a recommendation
    index to the observation strings destined for it (see
    :func:`keyword_observation_assignments`).
    """
    for index, observations in assignments.items():
        if not (0 <= index < len(recs)) or not observations:
            continue
        bullets = [
            reasoning_item(SOURCE_PERSONAL_OBSERVATION, obs) for obs in observations
        ]
        recs[index]["reasoning"] = bullets + recs[index]["reasoning"]


def finalize_recommendations(recs: list[dict]) -> list[dict]:
    """Drop internal theme tagging, leaving the public recommendation shape."""
    for rec in recs:
        rec.pop("theme", None)
    return recs


def build_readiness_recommendations(
    ctl: float,
    atl: float,
    tsb: float,
    score: float,
    days_until_race: int,
) -> list[dict]:
    """Build the base readiness recommendations, before personal observations.

    Recommendations are derived from the athlete's current CTL (fitness), ATL
    (fatigue), TSB (form), overall score, and the time left until race day.
    Every recommendation is transparent about *why* it was made: each carries
    ``reasoning`` bullets pairing the coach's read of the athlete's **current
    metrics** (:data:`SOURCE_COACH_INFERENCE`) with the **scientific rationale**
    behind the tip (:data:`SOURCE_SCIENTIFIC_EVIDENCE`). Personal observations
    are woven in later by :func:`attach_observation_assignments`.

    Returns a list of ``{"recommendation": str, "reasoning": list[dict],
    "theme": str}`` dicts, where each reasoning bullet is a source-tagged
    ``{"source": str, "text": str}`` item. ``theme`` is an internal routing tag
    for matching personal observations; call :func:`finalize_recommendations`
    to strip it.
    """
    recs: list[dict] = []

    def add(recommendation: str, theme: str, reasoning: list[str]) -> None:
        recs.append(
            {"recommendation": recommendation, "reasoning": reasoning, "theme": theme}
        )

    # --- TSB / form feedback ---
    if tsb < -20:
        add(
            "You are heavily fatigued — prioritise 2–3 easy recovery rides this week.",
            "recovery",
            [
                f"Your Training Stress Balance (TSB) is {tsb:.1f}, well below the −20 fatigue threshold.",
                "Deeply negative form means acute fatigue is outpacing your fitness base.",
                "Research: adaptation happens during recovery, not during the overload itself — riding easy lets you absorb the load.",
            ],
        )
    elif tsb < -10:
        add(
            "Fatigue is elevated — include at least one full rest day before intensity work.",
            "recovery",
            [
                f"TSB is {tsb:.1f}, in the elevated-fatigue band (−20 to −10).",
                "Training hard while under-recovered raises injury and illness risk without adding fitness.",
                "Research: a rest day restores glycogen and neuromuscular readiness so the next hard session lands cleanly.",
            ],
        )
    elif tsb < 0:
        add(
            "Slight fatigue: balance training stress with adequate sleep and nutrition.",
            "recovery",
            [
                f"TSB is {tsb:.1f} — mildly negative, so you are carrying a little fatigue.",
                "This is a normal, productive training zone as long as recovery keeps pace.",
                "Research: sleep and fuelling are the primary levers that convert training stress into adaptation.",
            ],
        )
    elif tsb <= 10:
        add(
            "Form is neutral — good time for quality interval sessions to build fitness.",
            "intensity",
            [
                f"TSB is {tsb:.1f}, in the neutral 0–10 range.",
                "You are fresh enough to hit target power but not so tapered that you would waste the freshness.",
                "Research: high-quality intervals performed in a rested state drive the biggest VO2max and threshold gains.",
            ],
        )
    elif tsb <= 20:
        add(
            "Form is optimal for racing. Maintain with short openers; avoid heavy loads.",
            "race",
            [
                f"TSB is {tsb:.1f}, inside the +5 to +15 peak-form window (extended to +20 here).",
                "This is the freshness sweet spot where power and fatigue resistance peak together.",
                "Research: short opener efforts keep the legs sharp without eroding the form you have built.",
            ],
        )
    else:
        add(
            "You are very fresh — consider adding some intensity to avoid detraining.",
            "freshness",
            [
                f"TSB is {tsb:.1f}, above +20 — you are carrying very little fatigue.",
                "Excess freshness usually means training load has dropped too far and fitness may start to fade.",
                "Research: detraining begins within ~1–2 weeks of reduced load, so a stimulus preserves fitness.",
            ],
        )

    # --- CTL / fitness feedback ---
    if ctl < 30:
        add(
            "Build your fitness base with consistent 45–90 min rides 3–4 times per week.",
            "fitness",
            [
                f"Your Chronic Training Load (CTL) is {ctl:.1f}, indicating a low fitness base.",
                "Consistency matters more than intensity at this stage.",
                "Research: aerobic base built from frequent steady rides raises mitochondrial density and fat oxidation.",
            ],
        )
    elif ctl < 60:
        add(
            "Add one longer endurance ride per week (2–3 h) to raise your fitness base.",
            "fitness",
            [
                f"CTL is {ctl:.1f} — a developing base with room to grow.",
                "A weekly long ride is the most efficient way to lift chronic load without overreaching.",
                "Research: extended endurance rides expand plasma volume and capillary density, raising sustainable CTL.",
            ],
        )
    elif ctl < 80:
        add(
            "Fitness is solid — focus on quality over quantity; one hard session per week.",
            "fitness",
            [
                f"CTL is {ctl:.1f}, a solid fitness base.",
                "Further gains now come from sharpening intensity rather than piling on volume.",
                "Research: with a mature base, polarised training (mostly easy plus targeted hard efforts) yields the best returns.",
            ],
        )
    else:
        add(
            "High fitness level — protect your CTL with consistent training and avoid gaps.",
            "fitness",
            [
                f"CTL is {ctl:.1f}, a high fitness level.",
                "The priority shifts from building to defending the fitness you have.",
                "Research: CTL decays roughly twice as fast as it builds, so training gaps are costly at this level.",
            ],
        )

    # --- Race-specific advice ---
    if days_until_race > 0:
        if days_until_race > 21:
            add(
                f"{days_until_race} days to race: now is the time to accumulate training load.",
                "race",
                [
                    f"There are {days_until_race} days until race day — outside the taper window.",
                    "Fitness built now still has time to be absorbed before you peak.",
                    "Research: meaningful CTL gains take 4+ weeks, so this is the window to add load.",
                ],
            )
        elif days_until_race > 10:
            add(
                f"{days_until_race} days to race: begin tapering — reduce volume by ~20 % while keeping intensity.",
                "race",
                [
                    f"Race day is {days_until_race} days out, the start of the taper window.",
                    "Cutting volume while keeping intensity sheds fatigue without losing fitness.",
                    "Research: taper meta-analyses show a ~20–50 % volume reduction over 1–3 weeks maximises performance.",
                ],
            )
        elif days_until_race > 3:
            add(
                f"{days_until_race} days to race: taper fully — short, sharp sessions only; prioritise sleep.",
                "race",
                [
                    f"Only {days_until_race} days remain — deep in the taper.",
                    "Short race-pace efforts maintain sharpness while fatigue continues to clear.",
                    "Research: TSB rises most in the final week of a taper, which is what lifts race-day form.",
                ],
            )
        else:
            plural = "s" if days_until_race != 1 else ""
            add(
                f"{days_until_race} day{plural} to race: rest up, eat well, and visualise your race plan.",
                "race",
                [
                    f"Race day is {days_until_race} day{plural} away.",
                    "There is no fitness left to gain — the goal now is to arrive fresh and fuelled.",
                    "Research: full glycogen stores and quality sleep in the final days are strong predictors of race performance.",
                ],
            )
    elif days_until_race == 0:
        add(
            "Race day! Warm up well and trust your training.",
            "race",
            [
                "The race is today.",
                "A structured warm-up primes your cardiovascular and neuromuscular systems for a fast start.",
                "Research: your fitness is fixed now — execution and pacing determine the outcome.",
            ],
        )

    # --- Overall score nudge ---
    if score < 40:
        add(
            "Target score ≥ 65 for race day: build fitness now and taper the last 7–10 days.",
            "fitness",
            [
                f"Your readiness score is {score:.0f}, below the 40 mark.",
                "Both fitness and form need work to reach a race-ready state.",
                "Research: a well-timed taper on top of a solid base is what pushes readiness into the target range.",
            ],
        )
    elif score < 65:
        add(
            "You are on track — keep consistent training and manage fatigue leading up to race day.",
            "fitness",
            [
                f"Your readiness score is {score:.0f}, in the on-track 40–65 band.",
                "Steady progress with controlled fatigue will carry you toward race readiness.",
                "Research: consistency plus fatigue management is the most reliable route to peaking on time.",
            ],
        )

    # Tag each raw bullet with its knowledge source (issue #377).
    for rec in recs:
        rec["reasoning"] = [_classify_reasoning(text) for text in rec["reasoning"]]

    return recs


def compute_readiness_recommendations(
    ctl: float,
    atl: float,
    tsb: float,
    score: float,
    days_until_race: int,
    observations: list[str] | None = None,
) -> list[dict]:
    """Build readiness recommendations and weave in personal observations.

    Convenience wrapper around :func:`build_readiness_recommendations` that uses
    deterministic keyword matching (:func:`keyword_observation_assignments`) to
    route ``observations`` — free-text athlete-memory facts — to the most
    relevant recommendation. For LLM-based matching, compose the building blocks
    directly (see ``routers/ai.py``). Returns a list of
    ``{"recommendation": str, "reasoning": list[dict]}`` dicts, where each
    reasoning bullet is a source-tagged ``{"source": str, "text": str}`` item.
    """
    recs = build_readiness_recommendations(ctl, atl, tsb, score, days_until_race)
    if observations:
        assignments = keyword_observation_assignments(recs, observations)
        attach_observation_assignments(recs, assignments)
    return finalize_recommendations(recs)


def _project_training_load(
    plan_days: list[dict],
    ftp: float,
    target_date_str: str,
) -> dict:
    """Forward-project CTL/ATL/TSB to a specific target date.

    Uses only plan days whose ``date`` field is on or before ``target_date_str``
    so we get the projected load at that point in the plan.

    Returns the same shape as :func:`compute_training_load`.
    """
    days_up_to_target = [
        day for day in plan_days if day.get("date", "") <= target_date_str
    ]
    return compute_training_load(days_up_to_target, ftp)


def project_training_load_from_seed(
    future_plan_days: list[dict],
    ftp: float,
    seed_ctl: float = 0.0,
    seed_atl: float = 0.0,
    *,
    seed_ledger: LoadLedger | None = None,
) -> dict:
    """Forward-project CTL/ATL/TSB starting from real (seeded) CTL/ATL values.

    Unlike :func:`_project_training_load` which simulates the entire plan from
    zero, this function starts from *seed_ctl* / *seed_atl* — i.e. the actual
    CTL and ATL measured from real Strava rides — and then applies the future
    plan days on top of that.

    This produces a more accurate race-day projection because the starting
    point reflects what the athlete has actually done rather than what the plan
    assumed.

    ``seed_ctl`` is read as *cycling* CTL. Prefer ``seed_ledger``, which carries
    every sport's rung, so that a plan containing both rides and runs projects
    each sport's fitness from where that sport actually is (#713). The two forms
    are mutually exclusive: passing both states the same thing twice, and the
    point of the ledger is that there is one answer.

    Returns the same shape as :func:`compute_training_load`, with ``ctl``/``tsb``
    cycling and ``atl`` the aggregate.
    """
    if seed_ledger is not None and (seed_ctl or seed_atl):
        raise ValueError("pass either seed_ledger or seed_ctl/seed_atl, not both")

    seed = (
        seed_ledger
        if seed_ledger is not None
        else LoadLedger.seeded(cycling_ctl=seed_ctl, atl=seed_atl)
    )

    if ftp <= 0:
        return {
            "ctl": seed.ctl(SPORT_CYCLING),
            "atl": seed.atl,
            "tsb": seed.tsb(SPORT_CYCLING),
            "daily_tss": [],
            "ctl_by_sport": seed.as_dict(digits=1),
        }

    # One shared estimator with compute_training_load, so the two projections
    # cannot disagree about what a planned day costs (#712), and one shared
    # ledger so they cannot disagree about which sport it costs it to (#713).
    # The full value drives the EWMA; only the reported series is rounded.
    ledger, planned = _ledger_through_plan(seed, future_plan_days, ftp)

    return {
        "ctl": round(ledger.ctl(SPORT_CYCLING), 1),
        "atl": round(ledger.atl, 1),
        "tsb": round(ledger.tsb(SPORT_CYCLING), 1),
        "daily_tss": [round(tss, 1) for tss in planned],
        "ctl_by_sport": ledger.as_dict(digits=1),
    }


def _normalized_power(watts: list[float], time_stream: list[float]) -> float | None:
    """Compute Normalized Power (NP) from a power stream.

    Uses the standard algorithm: compute a 30-second rolling average, raise
    each value to the 4th power, average those values, then take the 4th root.
    Returns ``None`` when there is insufficient data (< 30 seconds of riding).
    """
    if len(watts) < 2 or not time_stream or len(watts) != len(time_stream):
        return None
    total_time = time_stream[-1] - time_stream[0]
    if total_time < 30:
        return None

    rolling_avgs: list[float] = []
    left = 0
    window_sum = 0.0

    for right in range(len(watts)):
        window_sum += watts[right]
        while time_stream[right] - time_stream[left] > 30.0:
            window_sum -= watts[left]
            left += 1
        count = right - left + 1
        rolling_avgs.append(window_sum / count)

    if not rolling_avgs:
        return None
    mean_fourth = sum(v**4 for v in rolling_avgs) / len(rolling_avgs)
    return mean_fourth**0.25


def stream_power_figures(watts: list[float], time_stream: list[float]) -> dict | None:
    """NP and average power of a stream, as the keys the Efficiency Factor reads.

    ``None`` when the stream carries no usable power: no watts, watts out of
    step with the time, or less than 30 seconds.
    """
    np_value = _normalized_power(watts, time_stream)
    if not np_value:
        return None
    return {
        STREAM_NP_KEY: round(np_value, 1),
        STREAM_AVG_KEY: round(sum(watts) / len(watts), 1),
    }


# Standard (Coggan) 7-zone power model, as fractions of FTP: the one table
# for time-in-zone accounting, the zone-boundary block handed to the coach
# (#468) and the watts a planned session is set to (ai-trainer-ops#391 C1).
_POWER_ZONE_BOUNDARY_FRACTIONS = list(power_targets.POWER_ZONE_BOUNDARY_FRACTIONS)
_POWER_ZONE_NAMES = list(power_targets.POWER_ZONE_NAMES)


def power_zone_boundaries(ftp: float) -> list[dict]:
    """Return the 7 standard power zones as absolute watt ranges for *ftp*.

    Each entry: ``{"zone": "Z2", "name": "Endurance", "low_w": 175,
    "high_w": 240}``. ``low_w`` is ``None`` for Z1 (open below) and ``high_w``
    is ``None`` for Z7 (open above). Boundaries are the fractions
    :func:`_time_in_power_zones` counts by (#468), rounded to 5 W like the
    targets a planned session is set to (``domain.power_targets``), so the
    zones the coach quotes and the plan's watts are the same numbers
    (ai-trainer-ops#391 C1). Returns ``[]`` for a non-positive FTP.
    """
    if ftp <= 0:
        return []
    fractions = _POWER_ZONE_BOUNDARY_FRACTIONS
    edges_w = [power_targets.round_watts(frac * ftp) for frac in fractions]
    zones: list[dict] = []
    for i, name in enumerate(_POWER_ZONE_NAMES):
        low_w = edges_w[i - 1] if i > 0 else None
        high_w = edges_w[i] if i < len(edges_w) else None
        zones.append(
            {"zone": f"Z{i + 1}", "name": name, "low_w": low_w, "high_w": high_w}
        )
    return zones


def _time_in_power_zones(
    watts: list[float], time_stream: list[float], ftp: float
) -> dict:
    """Compute time spent (in seconds) in each of the 7 standard power training zones.

    Zone boundaries (as % FTP):
    - Z1: < 55 %  (Active Recovery)
    - Z2: 55–75 % (Endurance)
    - Z3: 75–90 % (Tempo)
    - Z4: 90–105 % (Threshold)
    - Z5: 105–120 % (VO2max)
    - Z6: 120–150 % (Anaerobic Capacity)
    - Z7: > 150 %  (Neuromuscular Power)
    """
    zones: dict[str, float] = {f"z{i}_secs": 0.0 for i in range(1, 8)}
    if not watts or not time_stream or len(watts) != len(time_stream) or ftp <= 0:
        return {k: round(v) for k, v in zones.items()}

    boundaries = _POWER_ZONE_BOUNDARY_FRACTIONS

    for i in range(len(watts)):
        pct = watts[i] / ftp
        dt = (time_stream[i + 1] - time_stream[i]) if i < len(watts) - 1 else 1.0
        if pct < boundaries[0]:
            zones["z1_secs"] += dt
        elif pct < boundaries[1]:
            zones["z2_secs"] += dt
        elif pct < boundaries[2]:
            zones["z3_secs"] += dt
        elif pct < boundaries[3]:
            zones["z4_secs"] += dt
        elif pct < boundaries[4]:
            zones["z5_secs"] += dt
        elif pct < boundaries[5]:
            zones["z6_secs"] += dt
        else:
            zones["z7_secs"] += dt

    return {k: round(v) for k, v in zones.items()}


def _detect_intensity_spikes(
    watts: list[float],
    time_stream: list[float],
    target_power: float,
    spike_threshold_pct: float = 10.0,
    window_secs: float = 900.0,
) -> list[dict]:
    """Detect non-overlapping windows where average power exceeded ``target_power``
    by more than ``spike_threshold_pct`` percent.

    Returns a list of dicts with ``start_min``, ``end_min``,
    ``avg_power_w``, and ``pct_over_target``.
    """
    if not watts or not time_stream or target_power <= 0:
        return []
    if len(watts) != len(time_stream):
        return []

    spikes: list[dict] = []
    window_start_idx = 0

    while window_start_idx < len(watts):
        window_end_time = time_stream[window_start_idx] + window_secs
        window_end_idx = window_start_idx
        while (
            window_end_idx < len(watts)
            and time_stream[window_end_idx] < window_end_time
        ):
            window_end_idx += 1

        if window_end_idx <= window_start_idx:
            break

        seg = watts[window_start_idx:window_end_idx]
        avg = sum(seg) / len(seg)
        pct_over = (avg - target_power) / target_power * 100.0
        if pct_over > spike_threshold_pct:
            start_min = round(
                (time_stream[window_start_idx] - time_stream[0]) / 60.0, 1
            )
            end_min = round(
                (time_stream[window_end_idx - 1] - time_stream[0]) / 60.0, 1
            )
            spikes.append(
                {
                    "start_min": start_min,
                    "end_min": end_min,
                    "avg_power_w": round(avg),
                    "pct_over_target": round(pct_over, 1),
                }
            )

        if window_end_idx >= len(watts):
            break
        window_start_idx = window_end_idx

    return spikes


def _hr_comparison(planned: dict, hr_data: list[float], sample_count: int) -> dict:
    """Actual HR, its drift, and the delta from the planned HR target.

    The sport-independent half of :func:`compare_planned_vs_actual`: heart rate
    means the same thing on a bike, on the road and in the gym. ``sample_count``
    is the stream the HR series has to line up with — the power stream when there
    is one, the time stream otherwise — because a mismatched length means the
    samples do not correspond and nothing can be read from them.
    """
    if not hr_data or len(hr_data) != sample_count:
        return {}
    result: dict = {}
    avg_hr = sum(hr_data) / len(hr_data)
    result["avg_hr_bpm"] = round(avg_hr)

    drift = compute_hr_drift(hr_data)
    if drift is not None:
        result["hr_drift_bpm"] = round(drift * len(hr_data), 1)

    target_hr = planned.get("targetHeartRate")
    if target_hr and isinstance(target_hr, dict):
        hr_low = target_hr.get("low") or 0
        hr_high = target_hr.get("high") or 0
        if hr_low > 0 and hr_high > 0:
            result["target_hr_low"] = hr_low
            result["target_hr_high"] = hr_high
            hr_mid = (hr_low + hr_high) / 2.0
            result["avg_hr_delta_pct"] = round((avg_hr - hr_mid) / hr_mid * 100.0, 1)
    return result


def compare_planned_vs_actual(
    planned: dict,
    streams: dict,
    ftp: float | None = None,
    sport_type: str | None = None,
) -> dict:
    """Compare planned workout targets against actual Strava stream data.

    Args:
        planned: A training-day dict with ``targetPower``, ``targetHeartRate``,
            ``durationMinutes``, and ``workoutType`` keys (camelCase).
        streams: The raw Strava streams dict keyed by type (``watts``,
            ``heartrate``, ``time``).
        ftp: The athlete's current FTP in watts (used for time-in-zone
            and zone-relative delta calculations).  When ``None`` the
            time-in-zones field is omitted.
        sport_type: The activity's sport, when known.  A sport the cycling
            power model does not describe gets the HR half of this comparison
            and none of the power half (#711).  Omitting it means "unknown",
            which keeps the power model and every existing caller unchanged.

    Returns:
        A dict with the following keys (all optional — only present when the
        relevant stream data is available):

        ``avg_power_w``
            Actual average power from the stream.
        ``normalized_power_w``
            NP calculated from the 30-second rolling average.
        ``target_power_low`` / ``target_power_high``
            Planned power targets from the day schema.
        ``avg_power_delta_pct``
            Percentage deviation of actual avg power from the target midpoint
            (positive = over target, negative = under).
        ``normalized_power_delta_pct``
            Same but using NP instead of avg power.
        ``time_in_zones``
            Dict of ``z1_secs`` … ``z7_secs`` — time spent in each power zone.
        ``avg_hr_bpm``
            Actual average HR from the stream.
        ``target_hr_low`` / ``target_hr_high``
            Planned HR targets from the day schema.
        ``avg_hr_delta_pct``
            Percentage deviation of actual avg HR from the target HR midpoint.
        ``hr_drift_bpm``
            Total HR drift (linear regression slope × n samples) across the
            session.  Positive = HR rising while effort is sustained (cardiac
            drift).
        ``intensity_spikes``
            List of 15-min windows where avg power exceeded the target midpoint
            by more than 10 %.  Each entry has ``start_min``, ``end_min``,
            ``avg_power_w``, ``pct_over_target``.
    """
    watts: list[float] = streams.get("watts", {}).get("data", [])
    hr_data: list[float] = streams.get("heartrate", {}).get("data", [])
    time_data: list[float] = streams.get("time", {}).get("data", [])

    # For a sport the cycling power model does not describe, drop the power half
    # and report what still means something: heart rate against the planned HR
    # target (#711). Everything below this line compares watts to a target that
    # is in watts, which for a run is a comparison between two different
    # quantities — and the athlete was told they went 18 % over target.
    if not power_model_applies(sport_type):
        if not time_data:
            return {}
        return _hr_comparison(planned, hr_data, len(time_data))

    if not watts or not time_data:
        return {}

    result: dict = {}

    # --- Average power ---
    avg_power = sum(watts) / len(watts)
    result["avg_power_w"] = round(avg_power)

    # --- Normalized Power ---
    np_value = _normalized_power(watts, time_data)
    if np_value is not None:
        result["normalized_power_w"] = round(np_value)

    # --- Target power delta ---
    target_power = planned.get("targetPower")
    target_mid: float | None = None
    if target_power and isinstance(target_power, dict):
        low = target_power.get("low") or 0
        high = target_power.get("high") or 0
        if low > 0 and high > 0:
            result["target_power_low"] = low
            result["target_power_high"] = high
            target_mid = (low + high) / 2.0
            result["avg_power_delta_pct"] = round(
                (avg_power - target_mid) / target_mid * 100.0, 1
            )
            np_for_delta = np_value if np_value is not None else avg_power
            result["normalized_power_delta_pct"] = round(
                (np_for_delta - target_mid) / target_mid * 100.0, 1
            )

    # --- Time in power zones ---
    if ftp and ftp > 0:
        result["time_in_zones"] = _time_in_power_zones(watts, time_data, ftp)

    # --- HR metrics ---
    result.update(_hr_comparison(planned, hr_data, len(watts)))

    # --- Intensity spikes ---
    if target_mid is not None:
        spikes = _detect_intensity_spikes(watts, time_data, target_mid)
        if spikes:
            result["intensity_spikes"] = spikes

    return result


def build_ride_analysis(
    streams: dict,
    ftp: float,
    sport_type: str | None = None,
    normalized_power_w: float | None = None,
) -> dict:
    """Compute a structured analysis of a single ride from its stream data.

    Returns a dict suitable for embedding into the AI prompt.

    ``sport_type`` gates the power analysis (#711). Omitting it means "sport
    unknown", which keeps the power model — so no existing caller changes
    behaviour — but any caller that knows the sport should pass it: the interval
    classifier and the %FTP annotations below are cycling statements, and for a
    footpod run they described the athlete's cycling threshold instead.

    ``normalized_power_w`` is the ride's stored figure, so that a steady ride gets
    the category here that it was stored with.
    """
    watts: list[float] = streams.get("watts", {}).get("data", [])
    hr_data: list[float] = streams.get("heartrate", {}).get("data", [])
    time_data: list[float] = streams.get("time", {}).get("data", [])

    if not time_data:
        return {}

    duration_seconds = round(_stream_duration_seconds(time_data))

    non_cycling = (
        None
        if power_model_applies(sport_type)
        else non_cycling_classification(sport_type)
    )
    if non_cycling is not None:
        category, confidence, reason = non_cycling
        # The sport is stated, so the classification is not a guess — what is
        # unknown about a gym session is its intensity, not its identity (#578).
        return {
            "ride_category": category,
            "classification_confidence": confidence,
            "classification_reason": reason,
            "duration_seconds": duration_seconds,
            "intervals_detected": [],
        }

    if not watts or len(watts) != len(time_data):
        no_intervals: list[dict] = []
        confidence, reason = classify_ride_confidence_and_reason(
            "unknown", duration_seconds, no_intervals
        )
        return {
            "ride_category": "unknown",
            "classification_confidence": confidence,
            "classification_reason": reason,
            "duration_seconds": duration_seconds,
            "intervals_detected": no_intervals,
        }

    # Only the blocks that were work: a rise listed here reads as an interval.
    ride_category, intervals = _classify_stream(
        watts, time_data, ftp, normalized_power_w
    )

    # Annotate each interval with HR data and drift
    annotated: list[dict] = []
    for iv in intervals:
        s, e = iv["start_idx"], iv["end_idx"]
        annotated_iv = {
            "duration_secs": iv["duration_secs"],
            "avg_power_w": iv["avg_power"],
            "peak_power_w": iv["peak_power"],
            "power_pct_ftp": round(iv["avg_power"] / ftp * 100),
        }
        if hr_data and len(hr_data) == len(watts):
            hr_seg = hr_data[s : e + 1]
            avg_hr = sum(hr_seg) / len(hr_seg)
            annotated_iv["avg_hr_bpm"] = round(avg_hr)
            drift = compute_hr_drift(hr_seg)
            if drift is not None:
                # Normalise drift to total HR rise across the segment
                total_drift_bpm = drift * len(hr_seg)
                annotated_iv["hr_drift_bpm"] = round(total_drift_bpm, 1)
                annotated_iv["hr_drift_status"] = (
                    "stable" if abs(total_drift_bpm) < 5 else "drifting"
                )
        annotated.append(annotated_iv)

    confidence, reason = classify_ride_confidence_and_reason(
        ride_category, duration_seconds, annotated
    )

    return {
        "ride_category": ride_category,
        "classification_confidence": confidence,
        "classification_reason": reason,
        "duration_seconds": duration_seconds,
        "avg_power_w": round(sum(watts) / len(watts)),
        "intervals_detected": annotated,
    }


def compute_ftp_from_streams(
    streams_by_id: dict[str, dict],
    max_heart_rate: int | None = None,
    sport_by_id: dict[str, str | None] | None = None,
) -> tuple[int | None, int | None]:
    """Estimate FTP and threshold HR from activity stream data.

    Uses demonstrated power-duration evidence and returns the best FTP-like
    estimate.  HR, when available, is only used to reject low-intensity windows;
    it is not used to scale power into FTP.

    ``sport_by_id`` maps each activity id to its sport; activities in a sport the
    cycling power model does not describe are skipped entirely, so an estimate
    over a mixed history is the estimate over its cycling subset (#711). An id
    the map does not mention counts as unknown and is kept, which is what leaves
    every caller that passes nothing behaving as before.

    Returns ``(computed_ftp, computed_threshold_hr)``.  Both are ``None`` when
    insufficient data is available.
    """
    ftp_candidates: list[int] = []
    threshold_hrs: list[int] = []
    envelope_points: dict[float, tuple[float, int, int]] = {}

    sport_by_id = sport_by_id or {}

    for _act_id, streams in streams_by_id.items():
        # A footpod run's watts are watts, and they are not this athlete's
        # cycling threshold (#711). Left in, they joined the same
        # power–duration envelope as the rides and argued about FTP.
        if not power_model_applies(sport_by_id.get(_act_id)):
            continue

        watts_data: list[float] = streams.get("watts", {}).get("data", [])
        hr_data: list[float] = streams.get("heartrate", {}).get("data", [])
        time_data: list[float] = streams.get("time", {}).get("data", [])

        if not watts_data or not time_data:
            continue

        points = _best_power_points(
            watts_data,
            time_data,
            FTP_ESTIMATE_DURATIONS,
        )
        usable_hr = hr_data if hr_data and len(hr_data) == len(time_data) else None
        ftp_candidates.extend(
            _ftp_candidates_from_power_duration_points(
                points,
                watts_data,
                usable_hr,
                max_heart_rate,
            )
        )
        for minutes, point in points.items():
            if minutes < 20.0 and (usable_hr is None or not max_heart_rate):
                continue
            power, start, end = point
            if not _power_window_is_steady_enough(watts_data, start, end):
                continue
            avg_hr = (
                _segment_average(usable_hr, start, end)
                if usable_hr is not None and len(usable_hr) > end
                else None
            )
            if not _duration_hr_is_hard_enough(avg_hr, max_heart_rate, minutes):
                continue
            current = envelope_points.get(minutes)
            if current is None or power > current[0]:
                envelope_points[minutes] = point

        best20 = points.get(20.0)
        if best20 is not None and usable_hr:
            _, start20, end20 = best20
            avg_hr = _segment_average(usable_hr, start20, end20)
            if avg_hr is not None and _duration_hr_is_hard_enough(
                avg_hr, max_heart_rate, 20.0
            ):
                threshold_hrs.append(round(avg_hr))

    ftp_candidates.extend(
        _ftp_candidates_from_power_duration_points(
            envelope_points,
            require_hr_for_short_efforts=False,
        )
    )
    computed_ftp = max(ftp_candidates) if ftp_candidates else None
    computed_threshold_hr = (
        round(sum(threshold_hrs) / len(threshold_hrs)) if threshold_hrs else None
    )
    return computed_ftp, computed_threshold_hr


# Durations (minutes) captured in the per-ride power-duration envelope. Spans
# anaerobic (1 min) through MAP/VO2max (3-6 min) to threshold/endurance (20-60
# min) so the cross-workout inference engine (#476) can read every system.
# Every duration in FTP_POWER_DURATION_FACTORS is included, so FTP inference can
# read the whole threshold band rather than the 20-min point alone (#604) — the
# classic 3 × 12 min set lives at 12, and a rolling 20-min window over it is
# diluted by the recoveries between the intervals.
PERF_SIGNAL_DURATIONS_MIN: tuple[float, ...] = (1, 3, 4, 5, 8, 10, 12, 20, 30, 40, 60)


def stream_avg_hr(streams: dict) -> float | None:
    """Average heart rate from the stream, for the load ladder's HR rung.

    Read from the time stream rather than from ``perf_signals``, for two
    reasons. The ladder used to look for ``perf_signals["avg_hr_bpm"]`` while
    the writer stored ``avg_hr``, so the HR rung had never once fired from
    stream data. And ``perf_signals`` requires a power stream — it is ``None``
    without one, and ``None`` for every non-cycling activity since #711 — which
    is exactly the set of sessions whose load *has* to come from heart rate.

    ``None`` when the HR series does not line up with the time series: a length
    mismatch means the samples do not correspond, and an average over them is a
    number about nothing.

    Reads defensively because this one runs for *every* imported activity, so a
    malformed stream here fails the whole metrics chain rather than one analysis
    block: a key present with a ``None`` value would break attribute access, and
    a ``None`` sample would break the sum. The sibling readers in this module
    share the first exposure through the same ``.get(k, {})`` idiom; left alone
    here because changing eight call sites belongs in its own change.
    """
    hr_data = (streams.get("heartrate") or {}).get("data") or []
    time_data = (streams.get("time") or {}).get("data") or []
    if len(hr_data) != len(time_data):
        return None
    samples = [s for s in hr_data if isinstance(s, (int, float))]
    if not samples:
        return None
    return sum(samples) / len(samples)


# A strap that recorded less than this share of a session says too little about the
# rest of it to price it (ai-trainer-ops#466).
MIN_HR_COVERAGE_FOR_LOAD = 0.5


def _heart_rate_for_load(streams: dict, avg_hr_bpm: float | None) -> float | None:
    """The average heart rate the load may be priced from, or ``None``.

    The reported average, unless the stream shows that the sensor was off for most
    of the session: then there is none.
    """
    quality = efficiency_factor.hr_stream_quality(
        (streams.get("heartrate") or {}).get("data") or [],
        (streams.get("time") or {}).get("data") or [],
    )
    if (
        quality is not None
        and quality[efficiency_factor.HR_COVERAGE_KEY] < MIN_HR_COVERAGE_FOR_LOAD
    ):
        return None
    return avg_hr_bpm


def compute_ride_performance_signals(
    streams: dict,
    duration_seconds: int | None = None,
) -> dict | None:
    """Derive compact per-ride physiological signals from a stream.

    Returns a small JSON-serialisable dict persisted on ``RideMetric.perf_signals``
    so the cross-workout inference engine (#476) can aggregate across many rides
    without re-fetching streams. Returns ``None`` when there is no usable power
    stream (nothing physiological can be inferred).

    The blob holds:

    - ``power_curve``: best average power (W) over each standard duration present
      in the ride — the power-duration envelope points feeding FTP/MAP/anaerobic.
    - ``duration_s``: ride moving duration from the time stream.
    - ``avg_hr`` / ``max_hr`` / ``hr_drift_slope``: HR response and whole-ride
      cardiac drift (bpm per sample, via :func:`compute_hr_drift`).
    - ``first_half_power`` / ``second_half_power`` and the HR equivalents: split at
      the time midpoint, so the engine can score fatigue resistance and aerobic
      decoupling (little degradation -> durable).
    - ``hr_coverage`` / ``hr_spike_share`` / ``hr_valid_avg``: how clean the HR
      stream is, and its average over plausible samples, for the Efficiency
      Factor trend (:mod:`domain.efficiency_factor`, ai-trainer-ops#389).
    - ``stream_np_w`` / ``stream_avg_power_w``: NP and average power of this
      stream, which the same trend prefers to the provider's headline figures.
    """
    watts: list[float] = streams.get("watts", {}).get("data", []) or []
    time_data: list[float] = streams.get("time", {}).get("data", []) or []
    hr_data: list[float] = streams.get("heartrate", {}).get("data", []) or []

    if not watts or not time_data or len(watts) != len(time_data):
        return None

    total_secs = time_data[-1] - time_data[0] if len(time_data) > 1 else 0.0
    if total_secs <= 0:
        return None

    signals: dict = {"duration_s": round(total_secs)}

    power_curve: dict[str, int] = {}
    for minutes in PERF_SIGNAL_DURATIONS_MIN:
        # Only probe durations the ride is long enough to actually contain.
        if total_secs < minutes * 60 * 0.9:
            continue
        best, _, _ = best_n_min_power(watts, time_data, minutes)
        if best is not None:
            power_curve[str(int(minutes))] = round(best)
    signals["power_curve"] = power_curve
    signals.update(stream_power_figures(watts, time_data) or {})

    usable_hr = hr_data if hr_data and len(hr_data) == len(watts) else None
    if usable_hr:
        signals["avg_hr"] = round(sum(usable_hr) / len(usable_hr))
        signals["max_hr"] = round(max(usable_hr))
        drift = compute_hr_drift(usable_hr)
        if drift is not None:
            signals["hr_drift_slope"] = round(drift, 5)
        # How clean the heart-rate stream is, so the Efficiency Factor trend can
        # keep to rides whose heart rate it can trust (ai-trainer-ops#389). The
        # stream is not kept, so this is the only time it can be measured.
        quality = efficiency_factor.hr_stream_quality(usable_hr, time_data)
        if quality is not None:
            signals.update(quality)

    # Split at the time midpoint (robust to uneven sampling) for fatigue resistance.
    mid_time = time_data[0] + total_secs / 2.0
    split = next((i for i, t in enumerate(time_data) if t >= mid_time), len(watts) // 2)
    if 0 < split < len(watts):
        first_p = _segment_average(watts, 0, split - 1)
        second_p = _segment_average(watts, split, len(watts) - 1)
        if first_p is not None:
            signals["first_half_power"] = round(first_p)
        if second_p is not None:
            signals["second_half_power"] = round(second_p)
        if usable_hr:
            first_hr = _segment_average(usable_hr, 0, split - 1)
            second_hr = _segment_average(usable_hr, split, len(usable_hr) - 1)
            if first_hr is not None:
                signals["first_half_hr"] = round(first_hr)
            if second_hr is not None:
                signals["second_half_hr"] = round(second_hr)

    return signals


# ---------------------------------------------------------------------------
# Ride-metrics chain computation
# ---------------------------------------------------------------------------


def estimate_ftp_over_time(
    rides: list[dict],
    max_heart_rate: int | None = None,
    smoothing_days: int = 21,
) -> list[dict]:
    """Estimate FTP over time from a rolling power-duration envelope.

    Each ride contributes best-power points for standard durations.  FTP is
    estimated from the strongest recent power-duration curve, using direct
    duration factors and an optional critical-power fit.  HR, when present, is
    only used to reject low-intensity windows; it is never used to scale power.

    For each date, ``raw_ftp`` is the estimate from that ride alone and ``ftp``
    is recomputed from the best power-duration points across all rides in the
    preceding ``smoothing_days`` days.  This behaves like a rolling capability
    envelope: strong rides establish recent ability, while easy rides usually
    contribute no FTP evidence instead of dragging the estimate down.

    Args:
        rides: List of dicts each containing:

            - ``activity_date`` (str, ISO date YYYY-MM-DD)
            - ``streams`` (dict of Strava stream objects with ``watts``,
              ``heartrate``, and ``time`` keys)
            - ``sport_type`` (str, optional) — a sport the cycling power model
              does not describe is skipped, so the estimate over a mixed
              history is the estimate over its cycling subset (#711). Absent
              means unknown, which is kept.

        max_heart_rate: Athlete's max heart rate in bpm.  Used only to filter
            low-intensity HR windows; power-only estimates require longer
            sustained efforts when not provided.
        smoothing_days: Size of the sliding window (days) used to take the
            recent power-duration envelope.  Default 21 (3 weeks) — long
            enough to smooth noise while still tracking gradual FTP changes.

    Returns:
        List of ``{"date": str, "ftp": int, "raw_ftp": int, "map_5min": int |
        None}`` dicts ordered by date.  ``map_5min`` is the best 5-minute mean
        power across the same smoothing window, used downstream as a maximal
        aerobic power proxy to sanity-check FTP.  Returns an empty list when no
        valid FTP estimates can be produced.
    """

    ride_points: list[
        tuple[str, dict[float, tuple[float, int, int]], list[float], list[float] | None]
    ] = []
    raw_estimates: list[tuple[str, int]] = []
    # Collected independently of the FTP candidates below: a hard 5-minute
    # effort is meaningful MAP evidence even in a ride that yields no usable
    # threshold estimate.
    map_points: list[tuple[str, float]] = []

    for ride in rides:
        activity_date = ride.get("activity_date", "")
        if not activity_date:
            continue

        # Only sports the cycling power model describes contribute to the
        # power–duration envelope (#711). A run's watts are a different
        # quantity, and a hard footpod effort would raise the estimate of a
        # threshold it says nothing about.
        if not power_model_applies(ride.get("sport_type")):
            continue

        streams = ride.get("streams", {})
        watts: list[float] = streams.get("watts", {}).get("data", [])
        hr_data: list[float] = streams.get("heartrate", {}).get("data", [])
        time_data: list[float] = streams.get("time", {}).get("data", [])

        if not watts or not time_data or len(watts) != len(time_data):
            continue

        points = _best_power_points(watts, time_data, FTP_ESTIMATE_DURATIONS)
        map_point = points.get(MAP_DURATION_MINUTES)
        if map_point is not None:
            map_points.append((activity_date, map_point[0]))

        usable_hr = hr_data if hr_data and len(hr_data) == len(watts) else None
        candidates = _ftp_candidates_from_power_duration_points(
            points,
            watts,
            usable_hr,
            max_heart_rate,
        )
        best_ftp_for_ride = max(candidates) if candidates else None

        if best_ftp_for_ride is not None:
            ride_points.append((activity_date, points, watts, usable_hr))
            raw_estimates.append((activity_date, best_ftp_for_ride))

    if not raw_estimates:
        return []

    # Sort raw estimates by date ascending.
    raw_estimates.sort(key=lambda x: x[0])
    ride_points.sort(key=lambda x: x[0])

    window = _dt.timedelta(days=max(1, smoothing_days))

    result: list[dict] = []
    for date_str, raw_ftp in raw_estimates:
        try:
            end_date = _dt.date.fromisoformat(date_str)
        except ValueError:
            end_date = None

        if end_date is None:
            result.append(
                {
                    "date": date_str,
                    "ftp": raw_ftp,
                    "raw_ftp": raw_ftp,
                    "map_5min": None,
                }
            )
            continue

        start_date = end_date - window
        envelope_points: dict[float, tuple[float, int, int]] = {}
        for d_str, points, point_watts, _hr in ride_points:
            if not _in_window(d_str, start_date, end_date):
                continue
            for minutes, point in points.items():
                if minutes < 20.0 and (_hr is None or not max_heart_rate):
                    continue
                power, point_start, point_end = point
                if not _power_window_is_steady_enough(
                    point_watts, point_start, point_end
                ):
                    continue
                avg_hr = (
                    _segment_average(_hr, point_start, point_end)
                    if _hr is not None and len(_hr) > point_end
                    else None
                )
                if not _duration_hr_is_hard_enough(avg_hr, max_heart_rate, minutes):
                    continue
                current = envelope_points.get(minutes)
                if current is None or power > current[0]:
                    envelope_points[minutes] = point

        envelope_candidates = _ftp_candidates_from_power_duration_points(
            envelope_points,
            require_hr_for_short_efforts=False,
        )
        smoothed_ftp = max(envelope_candidates) if envelope_candidates else raw_ftp

        window_map = [
            power
            for d_str, power in map_points
            if _in_window(d_str, start_date, end_date)
        ]
        result.append(
            {
                "date": date_str,
                "ftp": smoothed_ftp,
                "raw_ftp": raw_ftp,
                "map_5min": round(max(window_map)) if window_map else None,
            }
        )

    return result


def _in_window(date_str: str, start: object, end: object) -> bool:
    """Return True when ``date_str`` falls in the closed interval [start, end]."""

    try:
        d = _dt.date.fromisoformat(date_str)
    except ValueError:
        return False
    return start <= d <= end  # type: ignore[operator]


def compute_ride_tss(
    duration_seconds: float, normalized_power: float, ftp: float
) -> float | None:
    """Compute Training Stress Score for a single ride.

    TSS = (duration_s × NP²) / (FTP² × 3600) × 100

    Returns ``None`` when any input is ≤ 0.
    """
    if duration_seconds <= 0 or normalized_power <= 0 or ftp <= 0:
        return None
    intensity_factor = normalized_power / ftp
    tss = (
        (duration_seconds * normalized_power * intensity_factor)
        / (ftp * 3600.0)
        * 100.0
    )
    return round(tss, 1)


def build_ride_metrics_chain(
    rides: list[dict],
    ftp: float,
    initial_ctl: float = 0.0,
    initial_atl: float = 0.0,
    *,
    initial_ledger: LoadLedger | None = None,
    initial_date: str | None = None,
    max_heart_rate: int | None = None,
    resting_heart_rate: int | None = None,
    threshold_pace_seconds_per_km: float | None = None,
) -> list[dict]:
    """Compute per-ride metrics and the rolling CTL/ATL/TSB chain.

    Args:
        rides: List of ride dicts, each containing:
            - ``strava_activity_id`` (int legacy dashboard key)
            - ``activity_source`` (str, optional)
            - ``external_activity_id`` (str, optional)
            - ``activity_date`` (str, ISO date YYYY-MM-DD)
            - ``sport_type`` (str)
            - ``duration_seconds`` (int)
            - ``streams`` (dict of Strava stream objects keyed by type)
            - ``_reported_effort`` (optional) the athlete's session-RPE on this
              app's 1-5 scale, from their own workout log. Feeds the sRPE rung
              of the ladder (#714), which sits below heart rate and above the
              flat per-hour assumption.
        ftp: Current FTP in watts. Used for all rides (single snapshot).
        initial_ctl: Starting *cycling* CTL (0.0 for full historical rebuild).
            The pre-#713 single-sport seed; prefer ``initial_ledger``.
        initial_atl: Starting ATL value (0.0 for full historical rebuild).
        initial_ledger: The per-sport ledger to continue from (#713) — what an
            incremental import should pass, since the newest stored row's
            ``ctl_after`` is only the sport that happened to be logged last.
            Mutually exclusive with the two scalars above: passing both says
            two different things about the same state, so it raises rather than
            picking one.
        initial_date: The date of the session the seed ledger stands after. The
            days between it and the first ride here are days without training,
            and the ledger decays through them. Without it the first ride was
            chained as if it came the day after the seed: four quiet days after
            a hiking week left the athlete's ATL at 53 instead of 36
            (ai-trainer-ops#342).
        max_heart_rate: The athlete's maximum HR, when known. Without it the
            load ladder cannot use heart rate and drops to the duration rung.
        resting_heart_rate: The athlete's resting HR, when known. Optional —
            it only sharpens the hrTSS estimate (see ``domain.training_load``).
        threshold_pace_seconds_per_km: The athlete's running threshold pace, when
            known — their own if they set one, otherwise the Critical Speed fit
            over their run history if it was confident enough (see
            ``metrics_service.get_effective_threshold_pace``). Its absence is
            what keeps a run on the heart-rate rung: rTSS against a threshold
            pace nobody established would be a worse number wearing a better
            label (#716).

    Returns:
        List of metric dicts (same order as input) ready for DB upsert.
        Each dict matches the ``RideMetric`` columns (excluding id/user_id/created_at).
    """

    if initial_ledger is not None and (initial_ctl or initial_atl):
        raise ValueError(
            "pass either initial_ledger or initial_ctl/initial_atl, not both"
        )

    if not rides:
        return []

    # Sort by date ascending to build the chain correctly
    sorted_rides = sorted(rides, key=lambda r: r["activity_date"])

    ledger = (
        initial_ledger
        if initial_ledger is not None
        else LoadLedger.seeded(cycling_ctl=initial_ctl, atl=initial_atl)
    )
    prev_date_str: str | None = initial_date
    result: list[dict] = []
    threshold_speed = run_model.speed_from_pace_seconds(threshold_pace_seconds_per_km)

    for ride in sorted_rides:
        streams = ride.get("streams", {})
        watts: list[float] = streams.get("watts", {}).get("data", [])
        time_data: list[float] = streams.get("time", {}).get("data", [])

        # What sport was this, and does the cycling power model describe it?
        # Asked once, up front, because every power-derived field below is
        # calibrated against cycling FTP (#711). A Stryd run reports watts, so
        # "has a power stream" was never the same question as "is a bike ride" —
        # and treating the two as one gave a run an intensity factor against the
        # athlete's cycling threshold.
        non_cycling = non_cycling_classification(ride.get("sport_type"))
        power_applies = power_model_applies(ride.get("sport_type"))

        # Compact per-ride physiological signals for the cross-workout inference
        # engine (#476). Best-effort: never let signal extraction break the chain.
        # Power-model sports only: these points are the power–duration envelope
        # FTP inference and the FTP-vs-curve check are read from, so one run in
        # the window would argue about a cycling threshold.
        # A run gets the running envelope instead (#716), in the same column and
        # marked with its sport: pace–duration points, grade-adjusted distance
        # and the two halves of the run. Separate branch rather than a widened
        # one, because the two blobs answer to different models and the keys the
        # cycling engine reads must not appear in a run's.
        perf_signals = None
        try:
            if power_applies:
                perf_signals = compute_ride_performance_signals(
                    streams, ride.get("duration_seconds")
                )
            elif training_sport(ride.get("sport_type")) == SPORT_RUNNING:
                perf_signals = run_model.run_performance_signals(
                    streams, ride.get("duration_seconds")
                )
        except Exception:  # pragma: no cover - defensive
            perf_signals = None

        # --- Per-ride metrics ---
        avg_power: int | None = None
        np_value: int | None = None
        intensity_factor: float | None = None
        tss: float | None = None
        ride_purpose: str | None = None
        intervals: list[dict] = []

        if power_applies and watts and time_data and len(watts) == len(time_data):
            avg_power = round(sum(watts) / len(watts))
            np_raw = _normalized_power(watts, time_data)
            if np_raw is not None:
                np_value = round(np_raw)
                if ftp > 0:
                    intensity_factor = round(np_raw / ftp, 3)
                    tss = compute_ride_tss(ride["duration_seconds"], np_raw, ftp)
        usable_stream = bool(watts) and len(watts) == len(time_data)
        if non_cycling is not None and not (power_applies and usable_stream):
            # A gym session, a hike or a yoga class is not an unsure
            # classification, it is a different sport that power cannot
            # describe (#578). Taken whether or not a stream exists: a run
            # recorded with a footpod has watts, and running them through the
            # cycling classifier produced a confident reading of a quantity the
            # athlete's FTP says nothing about (#711).
            ride_purpose, classification_confidence, classification_reason = non_cycling
        else:
            ride_type = classify_bike_ride(
                watts=watts if power_applies else [],
                time_stream=time_data,
                ftp=ftp,
                duration_secs=ride.get("duration_seconds") or 0,
                provider_intervals=(
                    ride.get("_provider_intervals") if power_applies else None
                ),
                normalized_power_w=ride.get("_summary_np_w") if power_applies else None,
            )
            ride_purpose = ride_type.purpose
            classification_confidence = ride_type.confidence
            classification_reason = ride_type.reason
            intervals = ride_type.intervals

        # --- Prefer the provider's own headline figures over stream recompute ---
        # Providers (intervals.icu / Strava) compute avg/NP from full-resolution
        # data. The stream we ingest can be downsampled or gap-stripped, which both
        # inflates the sample-count mean and collapses NP onto avg (#466: avg == NP,
        # ~20 W above Strava). Trust the provider figure when present; the stream
        # computation above remains the fallback (and still drives ride_purpose and
        # interval detection, which need shape rather than a single headline number).
        # The two watt figures are gated on the sport for the same reason the
        # stream recompute is: the provider reports watts for a footpod run too,
        # and provider-ness is not what makes a number comparable to a cycling
        # FTP (#711).
        #
        # The provider's *load* is not gated: intervals.icu's figure for a run is
        # its own run load, not a cycling TSS. ``session_load`` decides when it
        # counts; a ride with power is priced from its watts (ai-trainer-ops#466).
        summary_avg = ride.get("_summary_avg_power_w") if power_applies else None
        summary_np = ride.get("_summary_np_w") if power_applies else None
        summary_tss = ride.get("_summary_tss")
        if summary_avg is not None:
            avg_power = int(round(summary_avg))
        if summary_np is not None:
            np_value = int(round(summary_np))
            if ftp > 0:
                intensity_factor = round(np_value / ftp, 3)
                tss = compute_ride_tss(
                    ride.get("duration_seconds") or 0, float(np_value), ftp
                )

        # --- What load did this session carry, and where does the number come from? ---
        # Everything above this point is power. When power said nothing, ``tss``
        # used to stay NULL and enter the chain below as 0.0 — which is not a
        # gap, it is the claim that the athlete rested, and it made an hour of
        # strength training *raise* TSB (#579). The ladder falls back to heart
        # rate and then to time on task, and records which rung answered so a
        # derived load can never be mistaken for a measured one.
        # ``_reported_effort`` is the athlete's own session-RPE for this session,
        # carried in by the caller from their workout log (#714). The sRPE rung
        # has existed since #712 and had no production feeder: nothing passed
        # this, so a gym session with no heart-rate monitor was priced from a flat
        # per-hour assumption about every gym session anybody has ever done,
        # while the athlete had already told the app how hard it was.
        # Built as a ``LoadSignals`` rather than through the keyword wrapper
        # because this is the call site #712 predicted would have to grow with
        # every sport: the pace rung needs two more fields than the wrapper
        # carries, and the next sport will need others again.
        avg_hr_bpm = ride.get("_summary_avg_hr_bpm") or stream_avg_hr(streams)
        load = session_load(
            LoadSignals(
                sport_type=ride.get("sport_type"),
                duration_seconds=ride.get("duration_seconds"),
                provider_load=summary_tss,
                power_tss=tss,
                power_recorded=avg_power is not None or np_value is not None,
                gap_speed_m_s=run_model.mean_gap_speed(perf_signals),
                threshold_speed_m_s=threshold_speed,
                avg_hr_bpm=_heart_rate_for_load(streams, avg_hr_bpm),
                max_heart_rate=max_heart_rate,
                resting_heart_rate=resting_heart_rate,
                perceived_effort=ride.get("_reported_effort"),
            )
        )
        tss = load.tss if load is not None else None
        tss_source = load.source if load is not None else None

        # --- CTL/ATL decay and update ---
        # The load lands on this session's *own sport's* CTL and on the one
        # aggregate ATL (#713). Fitness is sport-specific, fatigue is not, so a
        # run raises the fatigue a cyclist feels without claiming it made them a
        # better cyclist. ``ctl_after`` therefore states this sport's fitness,
        # ``atl_after`` the athlete's; ``ctl_by_sport`` carries the whole ledger
        # so a reader that needs another sport's rung is not left guessing.
        activity_date_str = ride["activity_date"]
        ride_sport = ledger_sport(ride.get("sport_type"))
        ride_tss = tss if tss is not None else 0.0
        ledger = ledger.advance(
            sport=ride_sport,
            load=ride_tss,
            days_since_previous=days_between(prev_date_str, activity_date_str),
        )
        ctl = ledger.ctl(ride_sport)
        atl = ledger.atl
        # The athlete's form, not this session's sport's: see LoadLedger.form.
        tsb = ledger.form()
        prev_date_str = activity_date_str

        # --- Rule-based summary ---
        duration_s = ride.get("duration_seconds") or 0
        summary = build_rule_based_summary(
            ride_purpose or ride.get("sport_type", "ride"),
            duration_s,
            float(np_value) if np_value else None,
            tss,
            intervals,
            tss_source=tss_source,
        )

        result.append(
            {
                "strava_activity_id": ride["strava_activity_id"],
                "activity_source": ride.get("activity_source", "strava"),
                "external_activity_id": ride.get("external_activity_id")
                or str(ride["strava_activity_id"]),
                "source_metadata": ride.get("source_metadata"),
                "activity_name": ride.get("activity_name"),
                "activity_start_datetime": ride.get("activity_start_datetime"),
                "activity_date": activity_date_str,
                "sport_type": ride.get("sport_type", "cycling"),
                "duration_seconds": ride.get("duration_seconds"),
                "distance_km": ride.get("distance_km"),
                "elevation_gain_m": ride.get("elevation_gain_m"),
                "start_lat": ride.get("start_lat"),
                "start_lng": ride.get("start_lng"),
                "weather_temperature_c": ride.get("weather_temperature_c"),
                "weather_apparent_temperature_c": ride.get(
                    "weather_apparent_temperature_c"
                ),
                "weather_condition": ride.get("weather_condition"),
                "weather_code": ride.get("weather_code"),
                "weather_wind_speed_kph": ride.get("weather_wind_speed_kph"),
                "weather_precipitation_mm": ride.get("weather_precipitation_mm"),
                "weather_source": ride.get("weather_source"),
                "avg_power_w": avg_power,
                "avg_heart_rate_bpm": round(avg_hr_bpm) if avg_hr_bpm else None,
                "normalized_power_w": np_value,
                "intensity_factor": intensity_factor,
                "tss": tss,
                "tss_source": tss_source,
                "ftp_used": round(ftp) if ftp > 0 else None,
                "ctl_after": round(ctl, 2),
                "atl_after": round(atl, 2),
                "tsb_after": round(tsb, 2),
                "ctl_by_sport": ledger.as_dict(),
                "ride_purpose": ride_purpose,
                "classification_confidence": classification_confidence,
                "classification_reason": classification_reason,
                "perf_signals": perf_signals,
                "summary": summary,
            }
        )

    return result
