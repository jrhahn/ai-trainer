"""Measure the streams of rides stored without the figures the EF needs.

The Efficiency Factor (:mod:`domain.efficiency_factor`, ai-trainer-ops#389)
counts a ride only when it carries the heart-rate coverage and spike share. The
analysis measures them from the stream, and streams are not kept, so every ride
analysed before #389 carries none and the expert EF chart stays empty for an
athlete with a history. Nor does the row say what the stream's own normalized
and average power were: its headline figures are the provider's.

This job fetches those rides' streams from intervals.icu once more, the same
way the activity sync does, and measures them with the measurement the analysis
uses (:func:`domain.efficiency_factor.hr_stream_quality`,
:func:`services.analysis.stream_power_figures`). The figures go on
``RideMetric.hr_quality``, never on ``perf_signals``: the performance-model
inference reads any non-empty ``perf_signals`` as a ride with a power envelope,
and many of these rides were analysed without one. It is bounded so it never
competes with the normal sync:

- only rides that could count, and rides up to a wider variability index whose
  figures show where that limit should be
  (:func:`domain.efficiency_factor.needs_hr_quality_backfill`), on the chart's
  window (:data:`~domain.efficiency_factor.EF_CHART_DAYS`), among the rows the
  EF endpoint reads;
- at most :data:`RIDES_PER_USER` rides per athlete per run, one run every
  :data:`RUN_INTERVAL_S`, with :data:`PAUSE_BETWEEN_FETCHES_S` between any two
  requests;
- any other transient failure (5xx, timeout) ends the run too, since an outage
  would fail every further request; it counts against the ride at most once a
  day;
- a 429 ends the run and pauses the job, doubling the pause on each 429 in a
  row (:data:`RATE_LIMIT_BACKOFF_S` up to :data:`RATE_LIMIT_BACKOFF_MAX_S`);
- a ride whose stream holds nothing to measure, or that failed transiently
  :data:`~domain.efficiency_factor.HR_QUALITY_BACKFILL_MAX_ATTEMPTS` times, is
  marked on ``hr_quality`` and never fetched again. The client raises every
  transient status, so the empty stream it returns for any other non-success
  (a 404, say) is an answer that would come back the same on every retry.

No model call anywhere: it measures, it does not judge.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import crud
import models
from domain import efficiency_factor as ef
from services.analysis import stream_avg_hr, stream_power_figures
from services.dates import app_today
from services.intervals_service import (
    IntervalsDataUnavailable,
    fetch_activity_streams,
    sanitize_intervals_streams,
)
from services.scheduler import ScheduledJob

logger = logging.getLogger(__name__)

# Rides fetched per athlete per run. Ten an hour clears the steady endurance
# rides of a typical 12-month history within a day.
RIDES_PER_USER = 10
# Seconds between any two stream requests of a run, across athletes.
PAUSE_BETWEEN_FETCHES_S = 3.0
# One run an hour; the first one ten minutes after the process starts, so a
# deploy does not add provider requests to its own start-up.
RUN_INTERVAL_S = 60 * 60
FIRST_RUN_DELAY_S = 10 * 60
# After a 429 the job pauses this long, doubled for each 429 in a row.
RATE_LIMIT_BACKOFF_S = 60 * 60
RATE_LIMIT_BACKOFF_MAX_S = 24 * 60 * 60

MEASURED = "measured"
DEFERRED = "deferred"

Pace = Callable[[], Awaitable[None]]


class RateLimited(Exception):
    """intervals.icu answered 429: the run stops here."""


class ProviderUnavailable(Exception):
    """intervals.icu failed transiently (5xx, timeout): the run stops here.

    An outage would fail every further request too, so they are not spent.
    """


@dataclass(slots=True)
class BackfillResult:
    users: int = 0
    measured: int = 0
    marked: int = 0
    failed: int = 0
    rate_limited: bool = False
    provider_unavailable: bool = False
    skipped_for_backoff: bool = False


class _Backoff:
    """When the job may next ask intervals.icu, after a 429.

    In the process, like the scheduler itself: one backend replica.
    """

    def __init__(self) -> None:
        self.until: datetime | None = None
        self.streak = 0

    def active(self, now: datetime) -> bool:
        return self.until is not None and now < self.until

    def hit(self, now: datetime) -> None:
        seconds = min(RATE_LIMIT_BACKOFF_S * 2**self.streak, RATE_LIMIT_BACKOFF_MAX_S)
        self.streak += 1
        self.until = now + timedelta(seconds=seconds)

    def clear(self) -> None:
        self.until = None
        self.streak = 0


BACKOFF = _Backoff()


def _pacer(pause_s: float, sleep: Callable[[float], Awaitable[None]]) -> Pace:
    """Sleep ``pause_s`` before every request but the first of a run."""
    first = True

    async def pace() -> None:
        nonlocal first
        if not first:
            await sleep(pause_s)
        first = False

    return pace


def backfill_candidates(rows: list, today: date, limit: int) -> list:
    """The rides to fetch, newest first: intervals.icu rides on the chart's window
    worth measuring and whose id the provider has not retired."""
    first_day = ef.chart_start(today)
    picked = []
    for row in rows:
        if len(picked) >= limit:
            break
        on = ef.ride_date(row)
        if on is None or on < first_day or on > today:
            continue
        if row.activity_source != "intervals" or not row.external_activity_id:
            continue
        if row.provider_unfetchable_at is not None:
            continue
        if ef.needs_hr_quality_backfill(row):
            picked.append(row)
    return picked


def _series(streams: dict, key: str) -> list:
    return (streams.get(key) or {}).get("data") or []


def apply_stream_quality(row: models.RideMetric, streams: dict) -> str:
    """Measure the fetched stream onto the ride; return what happened.

    The figures come from the analysis's own measurement of the heart-rate and
    time series, so a backfilled ride carries what it would carry had it been
    analysed today, and NP and average power from its power series. The power is
    stored as the meter measured it: a power-meter correction is applied where it
    is read (:func:`domain.efficiency_factor.stream_power`). A stream with a heart
    rate but no usable power is marked for that, one without a heart rate marks
    the ride instead. The stored
    average heart rate is filled where it is empty, the way the analysis fills
    it. ``perf_signals`` is never touched.
    """
    record = dict(row.hr_quality or {})
    hr = _series(streams, "heartrate")
    time = _series(streams, "time")
    quality = ef.hr_stream_quality(hr, time) if hr and time else None
    if quality is not None:
        outcome = MEASURED
    elif not streams:
        outcome = ef.BACKFILL_NO_STREAM
    else:
        outcome = ef.BACKFILL_NO_HEART_RATE
    if quality is not None:
        power = stream_power_figures(_series(streams, "watts"), time)
        record = {
            **quality,
            **(power or {ef.STREAM_POWER_BACKFILL_KEY: ef.BACKFILL_NO_POWER}),
        }
        # Empty the way the analysis reads it: a stored 0 is no heart rate.
        if not row.avg_heart_rate_bpm:
            avg = stream_avg_hr(streams)
            if avg:
                row.avg_heart_rate_bpm = round(avg)
    else:
        record.pop(ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY, None)
        record.pop(ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY, None)
        record[ef.HR_QUALITY_BACKFILL_KEY] = outcome
    # A new dict, not an edit in place: the JSON column only sees assignment.
    row.hr_quality = record
    return outcome


def record_transient_failure(row: models.RideMetric, today: date) -> str:
    """Count a transient failure; mark the ride once it has used its attempts.

    At most one attempt counts per day, so an outage of a few hours costs a ride
    one attempt, not all of them: a ride is given up only after failing on
    :data:`~domain.efficiency_factor.HR_QUALITY_BACKFILL_MAX_ATTEMPTS` days.
    """
    record = dict(row.hr_quality or {})
    if record.get(ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY) == today.isoformat():
        return DEFERRED
    raw = record.get(ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY)
    attempts = (raw if isinstance(raw, int) else 0) + 1
    if attempts >= ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS:
        record.pop(ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY, None)
        record.pop(ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY, None)
        record[ef.HR_QUALITY_BACKFILL_KEY] = ef.BACKFILL_FAILED
        outcome = ef.BACKFILL_FAILED
    else:
        record[ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY] = attempts
        record[ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY] = today.isoformat()
        outcome = DEFERRED
    row.hr_quality = record
    return outcome


async def backfill_user(
    db: AsyncSession,
    user: models.User,
    *,
    pace: Pace,
    today: date,
    limit: int = RIDES_PER_USER,
    result: BackfillResult | None = None,
) -> BackfillResult:
    """Fetch and measure up to ``limit`` of one athlete's rides.

    Counts into ``result`` when given, so the rides done before a raise are
    still counted by the caller.

    Commits after every ride, so a later failure cannot undo a mark. Raises
    :class:`RateLimited` on a 429 and :class:`ProviderUnavailable` on any other
    transient failure, after counting it on the ride; an auth error from the
    provider propagates and ends this athlete's turn.
    """
    result = result if result is not None else BackfillResult()
    token = user.intervals_token
    if token is None:
        return result
    rows = await crud.get_ride_metrics_history(
        db,
        user.id,
        limit=ef.EFFICIENCY_HISTORY_ROW_LIMIT,
        since=ef.chart_start(today),
    )
    for row in backfill_candidates(rows, today, limit):
        await pace()
        try:
            raw = await fetch_activity_streams(token.api_key, row.external_activity_id)
        except IntervalsDataUnavailable as exc:
            if exc.status_code == 429:
                raise RateLimited(str(exc)) from exc
            await db.refresh(row, attribute_names=["perf_signals", "hr_quality"])
            if ef.needs_hr_quality_backfill(row):
                record_transient_failure(row, today)
                await db.commit()
            raise ProviderUnavailable(str(exc)) from exc
        # The fetch took a while: read the row again, so a re-analysis that
        # landed meanwhile is neither overwritten nor measured twice.
        await db.refresh(
            row, attribute_names=["perf_signals", "hr_quality", "avg_heart_rate_bpm"]
        )
        if not ef.needs_hr_quality_backfill(row):
            continue
        outcome = apply_stream_quality(row, sanitize_intervals_streams(raw))
        await db.commit()
        if outcome == MEASURED:
            result.measured += 1
        else:
            result.marked += 1
    return result


def _tally(total: BackfillResult, user: BackfillResult) -> None:
    total.measured += user.measured
    total.marked += user.marked


async def run_ef_hr_quality_backfill(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rides_per_user: int = RIDES_PER_USER,
    pause_s: float = PAUSE_BETWEEN_FETCHES_S,
) -> BackfillResult:
    """One run over every athlete with an intervals.icu connection that syncs."""
    current = now or datetime.now(timezone.utc)
    result = BackfillResult()
    if BACKOFF.active(current):
        result.skipped_for_backoff = True
        logger.info(
            "EF HR-quality backfill paused after a 429 until=%s",
            BACKOFF.until.isoformat() if BACKOFF.until else None,
        )
        return result

    async with session_factory() as db:
        user_ids = [
            user.id
            for user in await crud.get_users_with_activity_sources(db)
            if user.intervals_token is not None and user.intervals_auto_sync_enabled
        ]

    pace = _pacer(pause_s, sleep)
    for user_id in user_ids:
        # One session per athlete: a failure rolls back that athlete only.
        async with session_factory() as db:
            user = await crud.get_user_by_id(db, user_id)
            if user is None:
                continue
            user_result = BackfillResult()
            try:
                await backfill_user(
                    db,
                    user,
                    pace=pace,
                    today=app_today(current, user.timezone_name),
                    limit=rides_per_user,
                    result=user_result,
                )
            except RateLimited:
                await db.rollback()
                _tally(result, user_result)
                BACKOFF.hit(current)
                result.rate_limited = True
                logger.warning(
                    "EF HR-quality backfill rate-limited by intervals.icu; "
                    "paused until=%s",
                    BACKOFF.until.isoformat() if BACKOFF.until else None,
                )
                break
            except ProviderUnavailable:
                _tally(result, user_result)
                result.provider_unavailable = True
                logger.warning(
                    "EF HR-quality backfill stopped: intervals.icu unavailable",
                    exc_info=True,
                )
                break
            except Exception:
                await db.rollback()
                result.failed += 1
                _tally(result, user_result)
                logger.warning(
                    "EF HR-quality backfill failed user=%s", user_id, exc_info=True
                )
                continue
        result.users += 1
        _tally(result, user_result)

    # Only a run that met neither a 429 nor an outage ends the pause, so a
    # provider that alternates between the two keeps the doubling.
    if not result.rate_limited and not result.provider_unavailable:
        BACKOFF.clear()
    logger.info(
        "EF HR-quality backfill finished users=%s measured=%s marked=%s "
        "failed=%s rate_limited=%s provider_unavailable=%s",
        result.users,
        result.measured,
        result.marked,
        result.failed,
        result.rate_limited,
        result.provider_unavailable,
    )
    return result


def ef_hr_quality_backfill_job(
    session_factory: async_sessionmaker[AsyncSession],
) -> ScheduledJob:
    """The hourly job; its first run comes :data:`FIRST_RUN_DELAY_S` after start."""
    started = False

    def next_delay() -> float:
        nonlocal started
        if not started:
            started = True
            return FIRST_RUN_DELAY_S
        return RUN_INTERVAL_S

    async def _run() -> object:
        return await run_ef_hr_quality_backfill(session_factory)

    return ScheduledJob(name="ef-hr-quality-backfill", run=_run, next_delay=next_delay)
