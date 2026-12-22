"""Efficiency Factor: power per heartbeat across weeks (ai-trainer-ops#389).

The Efficiency Factor (EF) is normalized power divided by average heart rate
(Allen, Coggan and McGregor, *Training and Racing with a Power Meter*). On one
ride it says little: heat, fuelling, fatigue, caffeine and the heart-rate sensor
all move it. Across weeks, on rides that are alike, it is one of the few field
signals of aerobic fitness that needs no test: more power for the same
heartbeat is progress, less is a reason to be careful.

Everything therefore hinges on *comparable* rides. A ride counts only when it is

- a bike ride the power model describes (``power_model_applies``);
- at least :data:`EF_MIN_DURATION_S` long, so the heart rate has settled;
- steady: normalized power at most :data:`EF_MAX_VARIABILITY_INDEX` times the
  average power. Intervals and surges raise NP faster than heart rate follows;
- endurance intensity: an intensity factor between
  :data:`EF_MIN_INTENSITY_FACTOR` and :data:`EF_MAX_INTENSITY_FACTOR`. EF rises
  with intensity, so a recovery spin and a tempo hour are not compared;
- recorded with a clean heart-rate stream: at least :data:`EF_MIN_HR_COVERAGE`
  of the samples plausible, and at most :data:`EF_MAX_HR_SPIKE_SHARE` of the
  steps a jump no heart makes in a second (an optical sensor locking onto the
  cadence, a strap losing contact).

The stream quality is measured when the ride is analysed and stored with the
other per-ride signals (``RideMetric.perf_signals``); the streams themselves are
not kept, so a ride analysed before this existed carries no quality figures and
does not count until the background backfill has fetched its stream once more
(``services.ef_hr_quality_backfill``). The backfill stores its figures on
``RideMetric.hr_quality``, not on ``perf_signals``, which the performance-model
inference reads; :func:`stored_hr_quality` reads either, and
:func:`needs_hr_quality_backfill` says which rides it fetches. Nothing here
re-fetches anything.

The trend compares the median EF of the last :data:`EF_WINDOW_DAYS` days with
the median of the window before, and says nothing until each window holds
:data:`EF_MIN_RIDES_PER_WINDOW` comparable rides. Medians, because one hot day
or one strap glitch that slipped through should not move the answer.

Pure: no database, no clock. The trend is a signal for the coach to weigh, never
a rule: nothing blocks or changes training on EF alone.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import date, timedelta

from domain.activity_identity import power_model_applies

# -- Which rides are comparable ----------------------------------------------

# 45 minutes: long enough for the heart rate to settle after the first minutes,
# short enough that an ordinary weekday endurance ride counts.
EF_MIN_DURATION_S = 45 * 60
# Variability index (NP / average power). 1.00 is perfectly even; a steady ride
# on flat roads or a trainer sits at about 1.02-1.05. Above, the ride held
# surges, and NP overstates what the heart answered to.
EF_MAX_VARIABILITY_INDEX = 1.05
# Intensity factor (NP / FTP) of an endurance ride, Coggan's zones 1-2 with a
# little room at the top. EF rises with intensity, so only rides in one band
# are compared with each other.
EF_MIN_INTENSITY_FACTOR = 0.55
EF_MAX_INTENSITY_FACTOR = 0.80

# -- Whether the heart-rate stream can be trusted -----------------------------

# A heart rate outside this range during a ride is a sensor, not a heart.
HR_PLAUSIBLE_MIN_BPM = 40
HR_PLAUSIBLE_MAX_BPM = 220
# Share of samples that must be plausible: a strap that dropped out for a few
# minutes of an hour still counts, one that was off for a quarter does not.
EF_MIN_HR_COVERAGE = 0.95
# A step faster than this between two plausible samples is a spike: a heart
# rate does not jump 10 beats in one second at endurance intensity.
HR_SPIKE_BPM_PER_S = 10.0
# Share of steps that may be spikes before the stream is called noisy.
EF_MAX_HR_SPIKE_SHARE = 0.01

# An EF outside this range is a units or sensor error, not a rider.
EF_PLAUSIBLE_MIN = 0.5
EF_PLAUSIBLE_MAX = 4.0

# -- The trend ----------------------------------------------------------------

# Each window is four weeks: long enough to hold several endurance rides,
# short enough to show a change within a training block.
EF_WINDOW_DAYS = 28
# Comparable rides each window must hold before a trend is stated: three, so
# the median is not one ride. Two windows of three take four to eight weeks.
EF_MIN_RIDES_PER_WINDOW = 3
# The change in the median that counts as rising or falling. Day-to-day EF
# varies by a few percent on alike rides; a median moving 4 % is beyond that.
EF_TREND_CHANGE = 0.04
# How far back the expert chart reaches: 12 months (ai-trainer-ops#400). The
# trend above does not depend on it.
EF_CHART_DAYS = 365

RISING = "rising"
FALLING = "falling"
STEADY = "steady"
INSUFFICIENT = "insufficient"

# The keys the analysis stores on ``perf_signals``.
HR_COVERAGE_KEY = "hr_coverage"
HR_SPIKE_SHARE_KEY = "hr_spike_share"
HR_VALID_AVG_KEY = "hr_valid_avg"

# -- The backfill for rides analysed before the quality figures existed -------

# Set on ``hr_quality`` when the backfill fetched a ride's stream and could not
# measure it, so the ride is not fetched again on every run. The value says why.
# (The first backfill, ai-trainer-ops#389's follow-up, set it on
# ``perf_signals``; a ride marked there stays marked.)
HR_QUALITY_BACKFILL_KEY = "hr_quality_backfill"
# The stream came back without any series to measure.
BACKFILL_NO_STREAM = "no_stream"
# The stream came back without a heart-rate series lined up with the time.
BACKFILL_NO_HEART_RATE = "no_heart_rate"
# The provider failed transiently on every one of the allowed attempts.
BACKFILL_FAILED = "failed"
# Transient failures (an outage, a timeout) counted per ride and day, so one bad
# night does not mark a ride for good and a ride that always fails is not retried
# forever.
HR_QUALITY_BACKFILL_ATTEMPTS_KEY = "hr_quality_backfill_attempts"
HR_QUALITY_BACKFILL_MAX_ATTEMPTS = 3
# The day of the last counted attempt: at most one counts per day.
HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY = "hr_quality_backfill_last_attempt"
# Rows the EF endpoint and the backfill read at most. Both select by date, from
# :func:`chart_start` on; this only bounds the memory of an absurd history. It
# counts every activity, not only rides: more than five a day, every day of the
# 12 months, before it cuts anything (ai-trainer-ops#400).
EFFICIENCY_HISTORY_ROW_LIMIT = 2000


def chart_start(today: date) -> date:
    """The first day on the chart, which ends today: also where the reads start."""
    return today - timedelta(days=EF_CHART_DAYS - 1)


def hr_stream_quality(hr: list, time: list) -> dict | None:
    """How usable a heart-rate stream is, as the keys stored on ``perf_signals``.

    ``None`` when there is nothing to judge: no samples, or a heart-rate series
    that does not line up with the time series. The average is taken over the
    plausible samples only, so a dropout to zero does not lower it.
    """
    if not hr or len(hr) != len(time):
        return None
    plausible = [
        isinstance(bpm, (int, float))
        and HR_PLAUSIBLE_MIN_BPM <= bpm <= HR_PLAUSIBLE_MAX_BPM
        for bpm in hr
    ]
    valid = [float(bpm) for bpm, ok in zip(hr, plausible) if ok]
    if not valid:
        return {HR_COVERAGE_KEY: 0.0, HR_SPIKE_SHARE_KEY: 0.0}
    steps = 0
    spikes = 0
    previous: tuple[float, float] | None = None
    for bpm, t, ok in zip(hr, time, plausible):
        if not ok or not isinstance(t, (int, float)):
            continue
        if previous is not None:
            dt = t - previous[0]
            if dt > 0:
                steps += 1
                if abs(bpm - previous[1]) / dt > HR_SPIKE_BPM_PER_S:
                    spikes += 1
        previous = (float(t), float(bpm))
    return {
        HR_COVERAGE_KEY: round(len(valid) / len(hr), 4),
        HR_SPIKE_SHARE_KEY: round(spikes / steps, 4) if steps else 0.0,
        HR_VALID_AVG_KEY: round(sum(valid) / len(valid), 1),
    }


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def ride_date(row: object) -> date | None:
    raw = getattr(row, "activity_date", None)
    try:
        return date.fromisoformat(str(raw)[:10])
    except (TypeError, ValueError):
        return None


def _steady_endurance_np(row: object) -> float | None:
    """The ride's normalized power when everything but its heart rate fits.

    A bike ride the power model describes, long enough, steady and at endurance
    intensity (see the module); ``None`` otherwise.
    """
    if not power_model_applies(getattr(row, "sport_type", None)):
        return None
    duration = _number(getattr(row, "duration_seconds", None))
    if duration is None or duration < EF_MIN_DURATION_S:
        return None
    np_w = _number(getattr(row, "normalized_power_w", None))
    avg_w = _number(getattr(row, "avg_power_w", None))
    if not np_w or not avg_w or np_w <= 0 or avg_w <= 0:
        return None
    if np_w / avg_w > EF_MAX_VARIABILITY_INDEX:
        return None
    intensity = _number(getattr(row, "intensity_factor", None))
    if intensity is None or not (
        EF_MIN_INTENSITY_FACTOR <= intensity <= EF_MAX_INTENSITY_FACTOR
    ):
        return None
    return np_w


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def stored_hr_quality(row: object) -> dict | None:
    """The ride's heart-rate quality figures, wherever they were stored.

    A fresh analysis stores them on ``perf_signals``; the backfill on
    ``hr_quality``. The analysis's figures win when both are there: they are the
    later measurement of the same stream. ``None`` when neither holds any.
    """
    for blob in (
        _dict(getattr(row, "perf_signals", None)),
        _dict(getattr(row, "hr_quality", None)),
    ):
        if HR_COVERAGE_KEY in blob:
            return blob
    return None


def needs_hr_quality_backfill(row: object) -> bool:
    """Whether the backfill should fetch this ride's stream to measure its HR.

    Only a ride that would count once measured: everything but the heart rate
    fits (:func:`_steady_endurance_np`), neither place holds quality figures
    yet, and no earlier fetch marked it. Neither the stored average heart rate
    nor the stored signals are asked: older rides often lack both while the
    stream has a heart rate, so the stream decides.
    """
    if _steady_endurance_np(row) is None:
        return False
    if stored_hr_quality(row) is not None:
        return False
    return not any(
        HR_QUALITY_BACKFILL_KEY in _dict(getattr(row, name, None))
        for name in ("hr_quality", "perf_signals")
    )


def comparable_ride_ef(row: object) -> float | None:
    """The ride's EF when it is comparable (see the module), else ``None``."""
    np_w = _steady_endurance_np(row)
    if np_w is None:
        return None
    signals = stored_hr_quality(row)
    if signals is None:
        return None
    coverage = _number(signals.get(HR_COVERAGE_KEY))
    spikes = _number(signals.get(HR_SPIKE_SHARE_KEY))
    avg_hr = _number(signals.get(HR_VALID_AVG_KEY))
    if coverage is None or spikes is None or not avg_hr:
        return None
    if coverage < EF_MIN_HR_COVERAGE or spikes > EF_MAX_HR_SPIKE_SHARE:
        return None
    ef = np_w / avg_hr
    if not (EF_PLAUSIBLE_MIN <= ef <= EF_PLAUSIBLE_MAX):
        return None
    return round(ef, 3)


@dataclass(frozen=True)
class EfPoint:
    on: date
    ef: float


@dataclass(frozen=True)
class EfTrend:
    """The EF of comparable rides and how the last window compares."""

    points: list[EfPoint] = field(default_factory=list)
    recent_median: float | None = None
    previous_median: float | None = None
    recent_rides: int = 0
    previous_rides: int = 0
    # recent / previous - 1, when both windows hold enough rides.
    change: float | None = None
    direction: str = INSUFFICIENT


def efficiency_trend(rows: list, today: date) -> EfTrend:
    """The comparable rides of the last :data:`EF_CHART_DAYS` and the trend.

    The recent window ends today and reaches back :data:`EF_WINDOW_DAYS` days;
    the previous one is the :data:`EF_WINDOW_DAYS` days before it. A ride dated
    after ``today`` is ignored.
    """
    first_day = chart_start(today)
    recent_start = today - timedelta(days=EF_WINDOW_DAYS - 1)
    previous_start = recent_start - timedelta(days=EF_WINDOW_DAYS)
    points: list[EfPoint] = []
    recent: list[float] = []
    previous: list[float] = []
    for row in rows or ():
        on = ride_date(row)
        if on is None or on > today:
            continue
        ef = comparable_ride_ef(row)
        if ef is None:
            continue
        if on >= first_day:
            points.append(EfPoint(on, ef))
        if on >= recent_start:
            recent.append(ef)
        elif on >= previous_start:
            previous.append(ef)
    points.sort(key=lambda point: point.on)
    recent_median = round(statistics.median(recent), 3) if recent else None
    previous_median = round(statistics.median(previous), 3) if previous else None
    if len(recent) < EF_MIN_RIDES_PER_WINDOW or len(previous) < EF_MIN_RIDES_PER_WINDOW:
        return EfTrend(
            points, recent_median, previous_median, len(recent), len(previous)
        )
    # Rounded before it is compared, so a change of exactly 4 % is one.
    change = round(recent_median / previous_median - 1, 4)
    if change >= EF_TREND_CHANGE:
        direction = RISING
    elif change <= -EF_TREND_CHANGE:
        direction = FALLING
    else:
        direction = STEADY
    return EfTrend(
        points,
        recent_median,
        previous_median,
        len(recent),
        len(previous),
        change,
        direction,
    )


def trend_statement(trend: EfTrend) -> str:
    """The two medians and the change, in one line for the coach."""
    return (
        f"Median EF {trend.previous_median:.2f} on {trend.previous_rides} comparable "
        f"rides in the {EF_WINDOW_DAYS} days before, {trend.recent_median:.2f} on "
        f"{trend.recent_rides} in the last {EF_WINDOW_DAYS} days "
        f"({trend.change * 100:+.0f} %)."
    )
