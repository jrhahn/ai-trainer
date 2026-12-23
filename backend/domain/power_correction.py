"""A power meter that read wrong for a while, corrected (ai-trainer-ops#399).

A power meter can read off for weeks: a bad calibration, a weak battery, a new
crank. Every figure made from its watts inherits the error: average power, NP,
the intensity factor, the load and the fitness built from it, the power-duration
envelope the FTP estimate reads, and the Efficiency Factor.

The athlete states the error as a period, a kind of ride and a deviation: "on
the mountain bike, until this date, the meter showed 18 % too much". Then

    true = measured / (1 + deviation / 100)

so 18 % too much turns a measured 300 W into 254 W, not into 300 × 0.82 = 246 W.
A meter that read too little has a negative deviation.

One ride can be told apart from its period (ai-trainer-ops#403): the athlete's
own deviation for it, or that it is not to be corrected. That choice wins over
every period; :data:`NOT_CORRECTED` is the deviation that says "as measured".

The measured figures stay stored beside the corrected ones, which take their
place in the row, so whatever reads a ride reads the corrected watts without
knowing a correction exists. Changing or deleting the period derives the row
again from what was measured.

Pure rules only: which ride a period covers, what a corrected figure is, and
how the stored one-line summary reads afterwards. The services apply them.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from domain.activity_identity import is_bike_ride, is_mountain_bike_ride

RIDE_KIND_MOUNTAIN_BIKE = "mountain_bike"
# Every other bike: road, gravel, indoor trainer, commuter.
RIDE_KIND_OTHER_BIKE = "other_bike"
RIDE_KINDS = (RIDE_KIND_MOUNTAIN_BIKE, RIDE_KIND_OTHER_BIKE)

# A meter that read half of the truth or less, or more than double it, is broken
# rather than miscalibrated: there is nothing worth keeping in those watts.
MIN_DEVIATION_PCT = -50.0  # exclusive
MAX_DEVIATION_PCT = 100.0

# The athlete's choice on one ride that it counts as measured: the meter was off
# by nothing. No period or own deviation can be 0, so it means only this.
NOT_CORRECTED = 0.0

# A session the athlete typed in by hand: they wrote the numbers, no meter did.
LOGGED_SOURCE = "logged"

# The power keys the analysis stores on ``RideMetric.perf_signals``. Every other
# key there (heart rate, duration, the stream-quality marks) stays as it is.
POWER_CURVE_KEY = "power_curve"
HALF_POWER_KEYS = ("first_half_power", "second_half_power")
# NP and average power computed from the ride's own stream, for the Efficiency
# Factor. One decimal, so their ratio is not a product of rounding.
STREAM_NP_KEY = "stream_np_w"
STREAM_AVG_KEY = "stream_avg_power_w"
STREAM_POWER_KEYS = (STREAM_NP_KEY, STREAM_AVG_KEY)

# The keys of the raw block stored on ``RideMetric.power_correction``.
RAW_AVG = "avg_power_w"
RAW_NP = "normalized_power_w"
RAW_PROVIDER_TSS = "provider_tss"
RAW_SUMMARY = "summary"


def correction_divisor(deviation_pct: float | None) -> float:
    """What a measured watt is divided by: ``1 + deviation / 100``; 1 for none."""
    if deviation_pct is None:
        return 1.0
    return 1.0 + float(deviation_pct) / 100.0


def true_power(measured: float, deviation_pct: float | None) -> float:
    """The power the athlete actually rode at, from what the meter showed."""
    return float(measured) / correction_divisor(deviation_pct)


def true_watts(measured: float | None, deviation_pct: float | None) -> int | None:
    """:func:`true_power` rounded to whole watts, as the rows store them."""
    if measured is None:
        return None
    return round(true_power(measured, deviation_pct))


def deviation_is_valid(deviation_pct: float) -> bool:
    """Whether a deviation is one a miscalibrated meter can have, and not zero."""
    return (
        MIN_DEVIATION_PCT < float(deviation_pct) <= MAX_DEVIATION_PCT
        and float(deviation_pct) != 0.0
    )


def ride_kind(sport_type: str | None) -> str | None:
    """The kind of ride a correction can name, or ``None`` for anything else."""
    if is_mountain_bike_ride(sport_type):
        return RIDE_KIND_MOUNTAIN_BIKE
    if is_bike_ride(sport_type):
        return RIDE_KIND_OTHER_BIKE
    return None


@dataclass(frozen=True)
class CorrectionPeriod:
    """One period the athlete entered. Both ends are inclusive; an open start
    means "from the first ride"."""

    ride_kind: str
    start_date: date | None
    end_date: date
    deviation_pct: float

    def covers(self, kind: str, on: date) -> bool:
        return (
            kind == self.ride_kind
            and (self.start_date is None or self.start_date <= on)
            and on <= self.end_date
        )


def periods_overlap(a: CorrectionPeriod, b: CorrectionPeriod) -> bool:
    """Whether one ride could fall under both. Two deviations for the same ride
    would leave which one counts to the order they were stored in."""
    if a.ride_kind != b.ride_kind:
        return False
    a_start = a.start_date or date.min
    b_start = b.start_date or date.min
    return a_start <= b.end_date and b_start <= a.end_date


def _activity_day(activity_date: str | None) -> date | None:
    try:
        return date.fromisoformat(str(activity_date or "")[:10])
    except ValueError:
        return None


def is_metered_bike_ride(sport_type: str | None, activity_source: str | None) -> bool:
    """Whether a correction can apply at all: a bike ride a device recorded."""
    return activity_source != LOGGED_SOURCE and ride_kind(sport_type) is not None


def deviation_for(
    periods: Iterable[CorrectionPeriod],
    *,
    sport_type: str | None,
    activity_date: str | None,
    activity_source: str | None = None,
    ride_choice: float | None = None,
) -> float | None:
    """The deviation that applies to this ride, or ``None`` when none does.

    ``ride_choice`` is what the athlete chose on the ride itself: a deviation,
    or :data:`NOT_CORRECTED`. It wins over the periods; ``None`` is no choice.
    """
    if not is_metered_bike_ride(sport_type, activity_source):
        return None
    if ride_choice is not None:
        return None if ride_choice == NOT_CORRECTED else float(ride_choice)
    kind = ride_kind(sport_type)
    on = _activity_day(activity_date)
    if on is None:
        return None
    for period in periods:
        if period.covers(kind, on):
            return float(period.deviation_pct)
    return None


# ---------------------------------------------------------------------------
# A ride on its way in: the inputs the ingest prices
# ---------------------------------------------------------------------------


def _watts_stream(ride: Mapping[str, Any]) -> list:
    streams = ride.get("streams") or {}
    watts = streams.get("watts") if isinstance(streams, Mapping) else None
    data = watts.get("data") if isinstance(watts, Mapping) else None
    return data if isinstance(data, list) else []


def ride_input_has_power(ride: Mapping[str, Any]) -> bool:
    """Whether a ride on its way in carries any watts to correct."""
    return bool(_watts_stream(ride)) or any(
        ride.get(key) is not None for key in ("_summary_avg_power_w", "_summary_np_w")
    )


def corrected_ride_input(ride: Mapping[str, Any], deviation_pct: float) -> dict:
    """The keys of a ride input to replace so it is priced at true power.

    The watts stream, the provider's average and NP, its per-interval averages
    and its load. The provider's load for a ride with power is a power load, so
    it scales with the square of the watts, as TSS does. Returns new objects:
    the stream a caller fetched is not changed under it.
    """
    divisor = correction_divisor(deviation_pct)
    updates: dict[str, Any] = {}
    watts = _watts_stream(ride)
    if watts:
        streams = dict(ride.get("streams") or {})
        streams["watts"] = {
            **streams["watts"],
            "data": [w / divisor if isinstance(w, (int, float)) else w for w in watts],
        }
        updates["streams"] = streams
    for key in ("_summary_avg_power_w", "_summary_np_w"):
        if ride.get(key) is not None:
            updates[key] = float(ride[key]) / divisor
    if ride.get("_summary_tss") is not None:
        updates["_summary_tss"] = float(ride["_summary_tss"]) / divisor**2
    intervals = ride.get("_provider_intervals")
    if isinstance(intervals, list) and intervals:
        updates["_provider_intervals"] = [
            {**iv, "avg_power": float(iv["avg_power"]) / divisor}
            if isinstance(iv, Mapping) and isinstance(iv.get("avg_power"), (int, float))
            else iv
            for iv in intervals
        ]
    return updates


# ---------------------------------------------------------------------------
# A stored ride: the measured figures and the corrected ones
# ---------------------------------------------------------------------------


def raw_power_figures(
    metric: Mapping[str, Any], *, provider_tss_source: str = "provider"
) -> dict:
    """What the meter measured, from a ride's figures before any correction.

    ``metric`` is a priced ride (the dict the analysis returns) or a stored row
    read into one. The load is kept only when the provider computed it: our own
    power load is derived again from the corrected NP and the ride's FTP.
    """
    signals = metric.get("perf_signals")
    signals = signals if isinstance(signals, Mapping) else {}
    raw: dict[str, Any] = {
        RAW_AVG: metric.get("avg_power_w"),
        RAW_NP: metric.get("normalized_power_w"),
        RAW_PROVIDER_TSS: (
            metric.get("tss")
            if metric.get("tss_source") == provider_tss_source
            else None
        ),
        RAW_SUMMARY: metric.get("summary"),
    }
    curve = signals.get(POWER_CURVE_KEY)
    if isinstance(curve, Mapping):
        raw[POWER_CURVE_KEY] = dict(curve)
    for key in (*HALF_POWER_KEYS, *STREAM_POWER_KEYS):
        if signals.get(key) is not None:
            raw[key] = signals[key]
    return raw


def raw_has_power(raw: Mapping[str, Any]) -> bool:
    return raw.get(RAW_AVG) is not None or raw.get(RAW_NP) is not None


def corrected_signals(
    current: Mapping[str, Any] | None,
    raw: Mapping[str, Any],
    deviation_pct: float | None,
) -> dict | None:
    """``perf_signals`` with its power keys derived from the measured ones.

    Keys that are not power are kept as they stand now, so a heart-rate mark a
    backfill added after the ride was stored survives.
    """
    if current is None and not any(
        key in raw for key in (POWER_CURVE_KEY, *HALF_POWER_KEYS, *STREAM_POWER_KEYS)
    ):
        return None
    signals = dict(current or {})
    curve = raw.get(POWER_CURVE_KEY)
    if isinstance(curve, Mapping):
        signals[POWER_CURVE_KEY] = {
            duration: true_watts(watts, deviation_pct)
            for duration, watts in curve.items()
            if isinstance(watts, (int, float))
        }
    for key in HALF_POWER_KEYS:
        if raw.get(key) is not None:
            signals[key] = true_watts(raw[key], deviation_pct)
    for key in STREAM_POWER_KEYS:
        if raw.get(key) is not None:
            signals[key] = round(true_power(raw[key], deviation_pct), 1)
    return signals


def corrected_provider_tss(
    raw_tss: float | None, deviation_pct: float | None
) -> float | None:
    """A provider's power load at true power: it scales with the watts squared."""
    if raw_tss is None:
        return None
    return round(float(raw_tss) / correction_divisor(deviation_pct) ** 2, 1)


_INTERVALS_IN_SUMMARY = re.compile(r"(\d+)×(\d+) min @ (\d+) W")


def summary_intervals(
    raw_summary: str | None, deviation_pct: float | None
) -> list[dict]:
    """The interval block of a stored summary, at true power.

    The summary is the only place a stored ride keeps its intervals ("3×10 min
    @ 275 W"); the stream is gone. Read back as equal intervals, the summary
    builder writes the same line with the corrected watts.
    """
    match = _INTERVALS_IN_SUMMARY.search(raw_summary or "")
    if match is None:
        return []
    reps, minutes, watts = (int(group) for group in match.groups())
    if reps <= 0:
        return []
    return [
        {
            "duration_secs": minutes * 60,
            "avg_power": true_power(watts, deviation_pct),
        }
    ] * reps
