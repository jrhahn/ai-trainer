"""Predictions the code can check (ai-trainer-ops#383).

A coach prediction used to be a sentence ("the athlete will be fully recovered
tomorrow"), and a second model call later decided whether it came true. A hit
rate the coach grades itself earns no trust. So a new prediction is a claim
about a number the app already computes:

    <metric> [of <sport>] is <at least | at most> <target> on <due date>

The model may propose one; :mod:`schemas` validates it; and on the due date
:mod:`services.prediction_checks` reads the metric and this module decides. The
model never sees the verdict.

The rules here are pure: which metrics exist, their bounds, how a comparison
decides, and from how many checked predictions a hit rate means anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from domain.activity_identity import SPORT_CYCLING, SPORT_RUNNING, SPORT_WALKING

# The metrics a prediction may be about. Each is one the app computes on its
# own, without a model: the per-sport CTL of the fitness ledger, the estimates
# of the Athlete Performance Model, and the hours in the athlete's log.
METRIC_CTL = "ctl"
METRIC_FTP = "ftp"
METRIC_THRESHOLD_PACE = "threshold_pace"
METRIC_CRITICAL_SPEED = "critical_speed"
METRIC_WEEKLY_HOURS = "weekly_hours"

COMPARISON_AT_LEAST = "at_least"
COMPARISON_AT_MOST = "at_most"
COMPARISONS: tuple[str, ...] = (COMPARISON_AT_LEAST, COMPARISON_AT_MOST)

# The sports a CTL claim may name. Strength keeps a CTL rung, but nobody
# predicts gym fitness by it (see ``domain.fitness_ledger.FORMLESS_SPORTS``).
CTL_SPORTS: tuple[str, ...] = (SPORT_CYCLING, SPORT_RUNNING, SPORT_WALKING)


@dataclass(frozen=True, slots=True)
class MetricSpec:
    """What a metric is called, its unit and the range a target may take."""

    label: str
    unit: str
    minimum: float
    maximum: float
    digits: int


METRICS: dict[str, MetricSpec] = {
    METRIC_CTL: MetricSpec("CTL", "", 0.0, 250.0, 1),
    METRIC_FTP: MetricSpec("estimated FTP", "W", 50.0, 600.0, 0),
    # Seconds per km: a lower number is a faster pace.
    METRIC_THRESHOLD_PACE: MetricSpec("threshold pace", "s/km", 150.0, 900.0, 0),
    METRIC_CRITICAL_SPEED: MetricSpec("critical speed", "m/s", 1.0, 7.0, 2),
    METRIC_WEEKLY_HOURS: MetricSpec("weekly training hours", "h", 0.0, 40.0, 1),
}

# A prediction is due no sooner than a week out (sooner says little the athlete
# could not see for themselves) and no later than eight weeks out (later and the
# record takes a season to fill).
MIN_HORIZON_DAYS = 7
MAX_HORIZON_DAYS = 56
# Checked this many days after the due date, so rides synced a day late still
# count towards the week they were ridden in.
CHECK_DELAY_DAYS = 2
# From how many checked predictions a hit rate is shown. Below it, one hit or
# miss moves the rate by five points or more, which reads as a record and is not.
MIN_CHECKED_FOR_HIT_RATE = 20


def needs_sport(metric: str) -> bool:
    """Whether a claim about ``metric`` has to name a sport."""
    return metric == METRIC_CTL


def holds(comparison: str, actual: float, target: float) -> bool:
    """Whether ``actual`` meets a claim of ``comparison`` ``target``.

    Literal on the numbers: "threshold pace at most 270 s/km" is a claim to be
    at 4:30/km or faster, because a pace is seconds and fewer is faster.
    """
    if comparison == COMPARISON_AT_LEAST:
        return actual >= target
    if comparison == COMPARISON_AT_MOST:
        return actual <= target
    raise ValueError(f"unknown comparison: {comparison!r}")


def rounded(metric: str, value: float) -> float:
    """``value`` to the precision the metric is stated in."""
    return round(float(value), METRICS[metric].digits)


def _amount(metric: str, value: float) -> str:
    spec = METRICS[metric]
    number = f"{rounded(metric, value):.{spec.digits}f}"
    return f"{number} {spec.unit}" if spec.unit else number


def _subject(metric: str, sport: str | None) -> str:
    label = METRICS[metric].label
    if metric == METRIC_CTL and sport:
        return f"{sport.capitalize()} {label}"
    return label[0].upper() + label[1:]


def claim_text(
    metric: str, sport: str | None, comparison: str, target: float, due: date
) -> str:
    """The claim in one English line, also the key a repeat is found by."""
    words = "at least" if comparison == COMPARISON_AT_LEAST else "at most"
    when = "in the 7 days ending" if metric == METRIC_WEEKLY_HOURS else "on"
    return (
        f"{_subject(metric, sport)} {words} {_amount(metric, target)} "
        f"{when} {due.isoformat()}"
    )


def outcome_text(
    metric: str, sport: str | None, actual: float | None, due: date
) -> str:
    """What the check found, in one English line."""
    if actual is None:
        return f"No {METRICS[metric].label} could be computed for {due.isoformat()}"
    return f"{_subject(metric, sport)} was {_amount(metric, actual)}"


def hit_rate(checked: int, hits: int) -> float | None:
    """The share of checked predictions that came true, once there are enough."""
    if checked < MIN_CHECKED_FOR_HIT_RATE:
        return None
    return hits / checked
