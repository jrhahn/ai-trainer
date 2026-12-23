"""Re-derive ``RideMetric.duration_seconds`` from the source's ``moving_time``.

intervals.icu populates ``moving_time`` only a few minutes *after* upload, so an
early sync/analysis can store the wall-clock ``elapsed_time`` (incl. pauses)
instead. Because the ride is then considered "already imported" by id, it is
never corrected (#429 Bug A). Strava can drift for the same reason.

The same provider lists also carry each activity's distance and climbing, which
rides synced before ai-trainer-ops#65 never stored. The refresh fills them in
where they are missing, from the payload it already fetched, so a goal like
"4000 m in one ride" can be measured against the rides before it was set.

This module holds the source-aware correction used by two callers:

* the daily scheduler job (``duration_refresh_job``), which refreshes a recent
  window for every athlete and is the standing prevention for Bug A;
* the one-off backfill CLI (``scripts/backfill_activity_moving_time.py``), which
  runs it over the full history.

Matching:

* **Strava** — the activity *list* endpoint returns ``moving_time`` per summary,
  so a few paginated calls suffice. Rides match on the (precise) Strava id.
* **intervals.icu** — rides match on ``intervals_activity_id()`` compared **as
  float**, because stored intervals ids are float64-corrupted (#429 Bug B): a
  19-digit hash round-tripped through the frontend as a JS Number loses
  precision, so an exact int compare misses. ``float(a) == float(b)`` matches
  because both decimal renderings map to the same float64.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

import crud
import models
from config import settings
from services import metrics_service, ride_equipment
from services.activity_imports import reported_distance_km, reported_elevation_m
from services.intervals_service import fetch_recent_activities, intervals_activity_id
from services.scheduler import seconds_until_next_daily_run
from services.scheduler import ScheduledJob
from services.strava_service import STRAVA_OAUTH_BASE, ensure_fresh_strava_token

logger = logging.getLogger(__name__)

STRAVA_LIST_PER_PAGE = 200
# Widen the intervals fetch window slightly around the stored ride dates.
INTERVALS_WINDOW_PADDING = timedelta(days=2)
# ``(distance_km, elevation_gain_m)`` per activity, keyed by source and the id
# the matching below uses: the Strava id, or the intervals id as a float. The
# source is part of the key because ``123 == 123.0`` in Python, so a Strava id
# and an intervals id that happen to coincide would otherwise share an entry.
Measures = dict[tuple[str, object], tuple[float | None, float | None]]


def _record_measures(
    measures: Measures | None, source: str, key: object, activity: dict
) -> None:
    if measures is None:
        return
    measures[(source, key)] = (
        reported_distance_km(activity.get("distance")),
        reported_elevation_m(activity.get("total_elevation_gain")),
    )


# Hour of day (app timezone) to run the daily refresh. Offset from the 2am plan
# maintenance so the two heavy jobs do not overlap.
DURATION_REFRESH_HOUR = 4


@dataclass(slots=True)
class DurationRefreshResult:
    users: int = 0
    changed: int = 0
    recalculated: int = 0
    failed: int = 0


async def fetch_strava_moving_times(
    access_token: str,
    *,
    after: datetime | None = None,
    measures: Measures | None = None,
) -> dict[int, int]:
    """Return ``{strava_activity_id: moving_time_seconds}``.

    When ``after`` is given only activities started after it are fetched, which
    bounds the daily refresh to a recent window instead of the whole history.
    """
    moving_by_id: dict[int, int] = {}
    page = 1
    params_base: dict[str, int] = {"per_page": STRAVA_LIST_PER_PAGE}
    if after is not None:
        params_base["after"] = int(after.timestamp())
    async with httpx.AsyncClient(timeout=30.0) as client:
        while True:
            resp = await client.get(
                f"{STRAVA_OAUTH_BASE}/api/v3/athlete/activities",
                params={**params_base, "page": page},
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if not resp.is_success:
                raise RuntimeError(
                    f"Strava list error {resp.status_code} on page {page}"
                )
            batch = resp.json()
            if not isinstance(batch, list) or not batch:
                break
            for activity in batch:
                activity_id = activity.get("id")
                moving = activity.get("moving_time")
                if isinstance(activity_id, int) and isinstance(moving, int):
                    moving_by_id[activity_id] = moving
                if isinstance(activity_id, int):
                    _record_measures(measures, "strava", activity_id, activity)
            if len(batch) < STRAVA_LIST_PER_PAGE:
                break
            page += 1
            await asyncio.sleep(0.5)  # be polite to Strava's rate limiter
    return moving_by_id


async def fetch_intervals_moving_times(
    api_key: str,
    athlete_id: str,
    oldest: date,
    newest: date,
    measures: Measures | None = None,
    listed: list[dict] | None = None,
) -> dict[float, int]:
    """Return ``{float(intervals_activity_id): moving_time}`` over the range.

    The key is a float so it matches the float64-corrupted ids stored on
    RideMetric (#429 Bug B).
    """
    activities = await fetch_recent_activities(
        api_key, athlete_id, oldest=oldest, newest=newest
    )
    if listed is not None:
        listed.extend(activities)
    moving_by_key: dict[float, int] = {}
    for activity in activities:
        moving = activity.get("moving_time")
        raw_id = activity.get("id")
        if raw_id is None:
            continue
        key = float(intervals_activity_id(raw_id))
        if isinstance(moving, int) and moving > 0:
            moving_by_key[key] = moving
        _record_measures(measures, "intervals", key, activity)
    return moving_by_key


def _log_change(metric: models.RideMetric, old: int, new: int) -> None:
    logger.info(
        "  %s  %s: %ss -> %ss (%+ds)",
        metric.activity_date,
        metric.activity_name or metric.strava_activity_id,
        old,
        new,
        new - old,
    )


def _within_window(metric: models.RideMetric, since: date | None) -> bool:
    if since is None:
        return True
    if not metric.activity_date:
        return False
    # activity_date is an ISO ``YYYY-MM-DD`` string; lexical compare == date compare.
    return metric.activity_date[:10] >= since.isoformat()


async def corrected_durations(
    db: AsyncSession,
    user: models.User,
    *,
    since: date | None = None,
    measures: Measures | None = None,
    listed: list[dict] | None = None,
) -> list[tuple[models.RideMetric, int, int]]:
    """Return ``(metric, old, new)`` for every ride whose duration should change.

    ``since`` restricts the work to rides on/after that date (used by the daily
    refresh); ``None`` covers the whole history (used by the backfill CLI).
    ``listed`` collects the activities intervals.icu answered with.
    """
    metrics = await crud.get_all_ride_metrics_ordered(db, user.id)
    metrics = [m for m in metrics if _within_window(m, since)]
    strava_metrics = [m for m in metrics if (m.activity_source or "strava") == "strava"]
    intervals_metrics = [m for m in metrics if m.activity_source == "intervals"]

    changes: list[tuple[models.RideMetric, int, int]] = []

    if strava_metrics and user.strava_token is not None:
        access_token = await ensure_fresh_strava_token(user.strava_token, db)
        after = (
            datetime.combine(since, datetime.min.time(), tzinfo=timezone.utc)
            - INTERVALS_WINDOW_PADDING
            if since is not None
            else None
        )
        moving_by_id = await fetch_strava_moving_times(
            access_token, after=after, measures=measures
        )
        for metric in strava_metrics:
            moving = moving_by_id.get(metric.strava_activity_id)
            if moving and moving > 0 and moving != (metric.duration_seconds or 0):
                changes.append((metric, metric.duration_seconds or 0, moving))

    if intervals_metrics and user.intervals_token is not None:
        dates = [
            datetime.fromisoformat(m.activity_date).date()
            for m in intervals_metrics
            if m.activity_date
        ]
        if dates:
            moving_by_key = await fetch_intervals_moving_times(
                user.intervals_token.api_key,
                user.intervals_token.athlete_id,
                oldest=min(dates) - INTERVALS_WINDOW_PADDING,
                newest=max(dates) + INTERVALS_WINDOW_PADDING,
                measures=measures,
                listed=listed,
            )
            for metric in intervals_metrics:
                moving = moving_by_key.get(float(metric.strava_activity_id))
                if moving and moving > 0 and moving != (metric.duration_seconds or 0):
                    changes.append((metric, metric.duration_seconds or 0, moving))

    return changes


async def refresh_user_durations(
    db: AsyncSession,
    user: models.User,
    *,
    apply: bool,
    since: date | None = None,
) -> tuple[int, int]:
    """Correct one user's durations. Returns ``(changed, chain_recalculated)``."""
    if user.strava_token is None and user.intervals_token is None:
        return 0, 0

    measures: Measures = {}
    listed: list[dict] = []
    changes = await corrected_durations(
        db, user, since=since, measures=measures, listed=listed
    )
    for metric, old, new in changes:
        _log_change(metric, old, new)
        if apply:
            metric.duration_seconds = new
    filled = await fill_missing_measures(db, user, measures, since=since, apply=apply)
    if filled:
        logger.info("  user=%s: distance/elevation filled on %s rides", user.id, filled)
    if apply:
        # The same list names the bike and the power meter (ai-trainer-ops#403).
        await ride_equipment.store_listed(db, user.id, listed)

    recalculated = 0
    if changes and apply:
        try:
            recalculated, _ = await metrics_service.recalculate_metrics_for_user(
                db, user
            )
        except ValueError as exc:
            # No FTP available: durations are still fixed, chain left as-is.
            logger.warning("  chain not recalculated for %s: %s", user.id, exc)
        await db.commit()
    else:
        # Release any row lock / refreshed Strava token even on a dry run.
        await db.commit()

    return len(changes), recalculated


async def fill_missing_measures(
    db: AsyncSession,
    user: models.User,
    measures: Measures,
    *,
    since: date | None = None,
    apply: bool,
) -> int:
    """Fill distance and climbing on rides that have none (ai-trainer-ops#65).

    Only fills, never overwrites: a stored value came from the same provider at
    import. No chain recalculation, because neither figure enters the load model.
    """
    if not measures:
        return 0
    filled = 0
    metrics = await crud.get_all_ride_metrics_ordered(db, user.id)
    for metric in metrics:
        if not _within_window(metric, since):
            continue
        source = metric.activity_source or "strava"
        key = (
            (source, metric.strava_activity_id)
            if source == "strava"
            else (source, float(metric.strava_activity_id))
            if source == "intervals"
            else None
        )
        if key not in measures:
            continue
        distance, elevation = measures[key]
        changed = False
        if metric.distance_km is None and distance is not None:
            changed = True
            if apply:
                metric.distance_km = distance
        if metric.elevation_gain_m is None and elevation is not None:
            changed = True
            if apply:
                metric.elevation_gain_m = elevation
        filled += changed
    return filled


async def run_duration_refresh(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    lookback_days: int,
) -> DurationRefreshResult:
    """Refresh recent durations for every connected athlete (daily job)."""
    since = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).date()
    started = datetime.now(timezone.utc)
    result = DurationRefreshResult()

    # One session per athlete, the ids read first: a failure rolls back only
    # that athlete's session. With one session for all, the rollback expired
    # every athlete, the next attribute read raised in the async session, and
    # the job ended for everyone after the first failure (review of 2026-11-01,
    # ai-trainer-ops#338).
    async with session_factory() as db:
        user_ids = [
            row.id
            for row in await db.scalars(
                select(models.User).options(
                    selectinload(models.User.strava_token),
                    selectinload(models.User.intervals_token),
                )
            )
            if row.strava_token is not None or row.intervals_token is not None
        ]

    for user_id in user_ids:
        async with session_factory() as db:
            user = await db.scalar(
                select(models.User)
                .where(models.User.id == user_id)
                .options(
                    selectinload(models.User.strava_token),
                    selectinload(models.User.intervals_token),
                    selectinload(models.User.rider_assessment),
                )
            )
            if user is None:
                continue
            try:
                changed, recalculated = await refresh_user_durations(
                    db, user, apply=True, since=since
                )
            except Exception:
                result.failed += 1
                await db.rollback()
                logger.warning(
                    "Duration refresh failed user=%s", user_id, exc_info=True
                )
                continue
        if changed:
            result.users += 1
            result.changed += changed
            result.recalculated += recalculated

    duration_ms = round((datetime.now(timezone.utc) - started).total_seconds() * 1000)
    logger.info(
        "Duration refresh finished since=%s users_changed=%s rides_changed=%s "
        "chain_rows=%s failed=%s duration_ms=%s",
        since.isoformat(),
        result.users,
        result.changed,
        result.recalculated,
        result.failed,
        duration_ms,
    )
    return result


def duration_refresh_job(
    session_factory: async_sessionmaker[AsyncSession],
) -> ScheduledJob:
    async def _run() -> object:
        return await run_duration_refresh(
            session_factory,
            lookback_days=settings.duration_refresh_lookback_days,
        )

    return ScheduledJob(
        name="duration-refresh",
        run=_run,
        next_delay=lambda: seconds_until_next_daily_run(
            timezone_name=settings.app_timezone,
            hour=DURATION_REFRESH_HOUR,
        ),
    )
