"""Read the number a checkable prediction is about, for a given day
(ai-trainer-ops#383).

Each metric comes from what the app already computes and stores, never from a
model:

- **CTL per sport**: the fitness ledger on the newest session on or before the
  day, decayed through the rest days up to it, exactly as the chain would.
- **Estimated FTP, threshold pace, critical speed**: the Athlete Performance
  Model as it was snapshotted on or before the day. A snapshot older than
  :data:`SNAPSHOT_MAX_AGE_DAYS` is not that day's estimate, so it does not count.
- **Weekly hours**: the recorded sessions in the seven days ending on the day.

``None`` means the app has no value for that day. The check then calls the
prediction unverifiable rather than guess.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import schemas
from domain import prediction_claims
from domain.fitness_ledger import ALPHA_CTL, ledger_from_metric

SNAPSHOT_MAX_AGE_DAYS = 14

_SNAPSHOT_METRICS = (
    prediction_claims.METRIC_FTP,
    prediction_claims.METRIC_THRESHOLD_PACE,
    prediction_claims.METRIC_CRITICAL_SPEED,
)


def _day_end(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), time.min, tzinfo=timezone.utc)


def _estimate(attributes: object, metric: str) -> float | None:
    if not isinstance(attributes, dict):
        return None
    attribute = attributes.get(metric)
    if not isinstance(attribute, dict):
        return None
    estimate = attribute.get("estimate")
    if isinstance(estimate, bool) or not isinstance(estimate, (int, float)):
        return None
    return float(estimate) if estimate > 0 else None


async def _ctl(db: AsyncSession, user_id: str, sport: str, day: date) -> float | None:
    row = await crud.get_latest_ride_metric_on_or_before(db, user_id, day)
    if row is None:
        return None
    try:
        last = date.fromisoformat(str(row.activity_date)[:10])
    except ValueError:
        return None
    ledger = ledger_from_metric(row)
    resting_days = max(0, (day - last).days)
    return ledger.ctl(sport) * (1.0 - ALPHA_CTL) ** resting_days


async def _weekly_hours(db: AsyncSession, user_id: str, day: date) -> float:
    rows = await crud.get_ride_metrics_between(
        db, user_id, day - timedelta(days=6), day
    )
    return sum(row.duration_seconds or 0 for row in rows) / 3600


async def _snapshot_estimate(
    db: AsyncSession, user_id: str, metric: str, day: date
) -> float | None:
    end = _day_end(day)
    snapshot = await crud.get_latest_performance_snapshot_between(
        db,
        user_id,
        start=end - timedelta(days=SNAPSHOT_MAX_AGE_DAYS),
        end=end,
    )
    if snapshot is None:
        return None
    return _estimate(snapshot.attributes, metric)


async def metric_value(
    db: AsyncSession,
    user_id: str,
    metric: str,
    sport: str | None,
    day: date,
) -> float | None:
    """The value of ``metric`` (for ``sport``) at the end of ``day``, or None."""
    if metric == prediction_claims.METRIC_CTL:
        if sport is None:
            return None
        value = await _ctl(db, user_id, sport, day)
    elif metric == prediction_claims.METRIC_WEEKLY_HOURS:
        value = await _weekly_hours(db, user_id, day)
    elif metric in _SNAPSHOT_METRICS:
        value = await _snapshot_estimate(db, user_id, metric, day)
    else:
        return None
    return None if value is None else prediction_claims.rounded(metric, value)


async def current_values(
    db: AsyncSession, user_id: str, today: date
) -> dict[str, float]:
    """Every metric the app can compute for the athlete today, keyed as
    :func:`schemas.metric_key` keys them (``ctl:cycling``, ``ftp``, …).

    What the model is shown when it proposes predictions, and the only metrics
    a proposal may be about: a claim about a number the app does not have for
    this athlete could never be checked. A CTL that is zero is left out, since
    it belongs to a sport the athlete does not do.
    """
    values: dict[str, float] = {}
    for sport in prediction_claims.CTL_SPORTS:
        value = await metric_value(
            db, user_id, prediction_claims.METRIC_CTL, sport, today
        )
        if value:
            values[schemas.metric_key(prediction_claims.METRIC_CTL, sport)] = value
    for metric in _SNAPSHOT_METRICS:
        value = await metric_value(db, user_id, metric, None, today)
        if value is not None:
            values[metric] = value
    values[prediction_claims.METRIC_WEEKLY_HOURS] = (
        await metric_value(
            db, user_id, prediction_claims.METRIC_WEEKLY_HOURS, None, today
        )
        or 0.0
    )
    return values
