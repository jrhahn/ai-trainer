"""Give rides stored as plain "cycling" their real type and average power back.

A ride the browser's activity list brought in (``GET /intervals/activities``,
then ``/ai/analyse-activities``) lost two things on the way: its type, which
became "cycling" whatever the bike was, and its average power, which held the
normalized power (ai-trainer-ops#401, #402). New rides keep both. This job asks
intervals.icu's activity list for the stored ones, once.

**Which rides.** A row does not say which door it came through. Taken are rides
from intervals.icu stored as exactly "cycling", without stream signals and
without intervals.icu's own load (:func:`needs_repair`): this door fetches no
stream and passes no load on, the sync and the import do both, and intervals.icu
itself names no activity "cycling". What else could look like that is a ride the
sync stored while intervals.icu gave it no type, no power stream and no load; it
gets its own type from its own provider, so nothing is lost. A session the
athlete typed in and a file they uploaded have another source.

**What is written.** The provider's type, when it is a bike's: anything else
would move the ride's load to another sport. The provider's average, only where
the measured average equals the measured NP. A power-meter correction is then
decided again from the new type through the path a changed correction takes
(:func:`services.power_correction.apply_power_corrections`), once for all of a
run's rides, so load, fitness and the FTP estimate follow. It runs ``quiet``:
nobody asked for this, so no feedback is rewritten and no model is called.

**Strava rides** (ai-trainer-ops#405). The same door took their type. Strava is
not asked: a server may keep its direct connection switched off
(``STRAVA_ENABLED``), and most athletes have none. The stored row holds no other
word of Strava's than the name, so only a name Strava made up itself counts, and
only one that says the type
(:func:`domain.activity_identity.sport_type_in_strava_default_name`). Every other
ride stays "cycling", is marked :data:`NO_TYPE_IN_NAME` and counted in the log.
The average power is left alone. Rows stored before 2026-06-11 carried no source
and were all labelled Strava, uploaded .fit files among them; those are named
"FIT …", so their name never matches.

**Strength sessions among them** (ai-trainer-ops#407). Until May 2026 the
activity list read the type from a field its schema did not have, and stored every
activity as "cycling", whatever the sport. One that Strava named "… Weight
Training" becomes a "WeightTraining", and everything the row says because it was a
ride is written as the ingest writes it for a strength session
(:func:`_make_strength_session`). One with power figures is no strength session,
whatever its name, and stays.

**Bounds.** One list request covers :data:`WINDOW_DAYS` days, at most
:data:`WINDOWS_PER_USER` per athlete per run, one run every
:data:`RUN_INTERVAL_S`, paced and backing off on a 429 as
:mod:`services.backfill_pacing` says. A repaired ride is no longer "cycling". A
ride the provider gives no bike type for is marked at once; one it does not
list, or that a failing request or write kept from being repaired, on the
:data:`MAX_ATTEMPTS` th day. The mark is on ``source_metadata``.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import crud
import models
from domain import power_correction as pc
from domain.activity_identity import (
    is_bike_ride,
    non_cycling_classification,
    sport_type_in_strava_default_name,
)
from domain.ride_summary import build_rule_based_summary
from domain.training_load import (
    LOAD_SOURCE_DURATION,
    LOAD_SOURCE_POWER,
    LOAD_SOURCE_PROVIDER,
    duration_training_load,
)
from services import metrics_service, power_correction, ride_equipment, ride_matching
from services.backfill_pacing import Backoff, Pace, pacer
from services.dates import app_today
from services.intervals_service import (
    IntervalsAPIError,
    IntervalsAuthError,
    fetch_recent_activities,
    intervals_activity_id,
    reported_average_power,
    reported_sport_type,
)
from services.scheduler import ScheduledJob

logger = logging.getLogger(__name__)

# What the lost type became.
LOST_TYPE = "cycling"

# Days one list request covers, and requests per athlete per run: a year a run.
WINDOW_DAYS = 92
WINDOWS_PER_USER = 4
# The provider lists by its own day; a ride near midnight may sit a day off.
WINDOW_PADDING = timedelta(days=1)
PAUSE_BETWEEN_FETCHES_S = 3.0
RUN_INTERVAL_S = 60 * 60
# After the EF backfill's first run, so the two do not ask at the same moment.
FIRST_RUN_DELAY_S = 20 * 60

# On ``source_metadata``: why the ride was given up, and the days it was tried.
REPAIR_KEY = "type_repair"
ATTEMPTS_KEY = "type_repair_attempts"
LAST_ATTEMPT_KEY = "type_repair_last_attempt"
MAX_ATTEMPTS = 3
NO_BIKE_TYPE = "no_bike_type"
GAVE_UP = "gave_up"
# Says which names were looked for, so a row is looked at once per set of names.
# When ``sport_type_in_strava_default_name`` learns a new one, this gets a new value
# and the old one joins the marks below.
NO_TYPE_IN_NAME = "no_type_in_name_2"
# Read for the mountain bike only (ai-trainer-ops#405): looked at once more.
_OUTDATED_NAME_MARKS = frozenset({"no_type_in_name"})

BACKOFF = Backoff()


@dataclass(slots=True)
class RepairResult:
    users: int = 0
    repaired: int = 0
    marked: int = 0
    failed: int = 0
    rate_limited: bool = False
    provider_unavailable: bool = False
    skipped_for_backoff: bool = False
    # Strava rides, by their name (:func:`_repair_strava_rides`).
    strava_repaired: int = 0
    strava_left: int = 0
    strava_failed: int = 0


@dataclass(slots=True)
class _Listing:
    """What intervals.icu listed for one athlete in one run."""

    activities: list[dict[str, Any]] = field(default_factory=list)
    # The windows asked about, answered or not: the rides in them were tried.
    asked: list[tuple[date, date]] = field(default_factory=list)


def _day(row: object) -> date | None:
    try:
        return date.fromisoformat(str(getattr(row, "activity_date", ""))[:10])
    except ValueError:
        return None


def needs_repair(row: models.RideMetric) -> bool:
    """Whether the ride lost its type at the activity list (see the module)."""
    return (
        row.activity_source == "intervals"
        and row.sport_type == LOST_TYPE
        and not row.perf_signals
        and row.tss_source != LOAD_SOURCE_PROVIDER
        and REPAIR_KEY not in (row.source_metadata or {})
        and _day(row) is not None
    )


def windows_for(days: list[date], limit: int) -> list[tuple[date, date]]:
    """The spans to list, newest first, that cover ``days``; at most ``limit``."""
    windows: list[tuple[date, date]] = []
    for day in sorted(set(days), reverse=True):
        if windows and day >= windows[-1][0]:
            continue
        if len(windows) >= limit:
            break
        windows.append((day - timedelta(days=WINDOW_DAYS - 1), day))
    return windows


def _find(row: models.RideMetric, activities: list[dict]) -> dict | None:
    """The listed activity this row is, by its id.

    Older rows carry an id that lost precision in the browser; compared as a
    float the numeric one still matches (#429, ``services.duration_refresh``).
    """
    for activity in activities:
        raw_id = activity.get("id")
        if raw_id is None:
            continue
        if str(raw_id) == row.external_activity_id or float(
            intervals_activity_id(raw_id)
        ) == float(row.strava_activity_id):
            return activity
    return None


def _mark(row: models.RideMetric, reason: str) -> None:
    metadata = dict(row.source_metadata or {})
    metadata.pop(ATTEMPTS_KEY, None)
    metadata.pop(LAST_ATTEMPT_KEY, None)
    # A new dict, not an edit in place: the JSON column only sees assignment.
    row.source_metadata = {**metadata, REPAIR_KEY: reason}


def count_attempt(row: models.RideMetric, today: date) -> bool:
    """Count a day on which the ride could not be repaired; True once it is given up.

    At most one a day, so an outage of a few hours costs one attempt.
    """
    metadata = dict(row.source_metadata or {})
    if metadata.get(LAST_ATTEMPT_KEY) == today.isoformat():
        return False
    raw = metadata.get(ATTEMPTS_KEY)
    attempts = (raw if isinstance(raw, int) else 0) + 1
    if attempts >= MAX_ATTEMPTS:
        _mark(row, GAVE_UP)
        return True
    row.source_metadata = {
        **metadata,
        ATTEMPTS_KEY: attempts,
        LAST_ATTEMPT_KEY: today.isoformat(),
    }
    return False


def _repair_average(row: models.RideMetric, average: int | None) -> None:
    """Replace an average that is a copy of the NP, as the meter measured both.

    On a corrected ride the measured figures are in the correction's raw block:
    the average goes in there, and the column gets it at true power.
    """
    if not average or average <= 0:
        return
    stored = row.power_correction if isinstance(row.power_correction, dict) else None
    raw = stored.get("raw") if stored is not None else None
    if stored is None or not isinstance(raw, dict):
        if row.avg_power_w is not None and row.avg_power_w == row.normalized_power_w:
            row.avg_power_w = average
        return
    if raw.get(pc.RAW_AVG) is None or raw[pc.RAW_AVG] != raw.get(pc.RAW_NP):
        return
    row.power_correction = {**stored, "raw": {**raw, pc.RAW_AVG: average}}
    row.avg_power_w = pc.true_watts(average, stored.get("deviation_pct"))


def repair_row(row: models.RideMetric, activity: dict) -> bool:
    """Write the listed type and average onto the ride; mark it without a bike type."""
    sport_type = reported_sport_type(activity)
    if not is_bike_ride(sport_type) or sport_type == LOST_TYPE:
        _mark(row, NO_BIKE_TYPE)
        return False
    _repair_average(row, reported_average_power(activity))
    _set_type(row, sport_type)
    return True


def _set_type(row: models.RideMetric, sport_type: str) -> None:
    row.sport_type = sport_type
    metadata = dict(row.source_metadata or {})
    metadata.pop(ATTEMPTS_KEY, None)
    metadata.pop(LAST_ATTEMPT_KEY, None)
    metadata.pop(REPAIR_KEY, None)
    row.source_metadata = metadata or None


async def _candidates(db: AsyncSession, user_id: str) -> list[models.RideMetric]:
    return [
        row
        for row in await crud.get_rides_typed_cycling(db, user_id, "intervals")
        if needs_repair(row)
    ]


async def _list_windows(
    token: models.IntervalsToken,
    windows: list[tuple[date, date]],
    pace: Pace,
    now: datetime,
    result: RepairResult,
) -> _Listing:
    """The activities of ``windows``; stops at the first failure and says which."""
    listing = _Listing()
    for oldest, newest in windows:
        await pace()
        try:
            activities = await fetch_recent_activities(
                token.api_key,
                token.athlete_id,
                oldest=oldest - WINDOW_PADDING,
                newest=newest + WINDOW_PADDING,
            )
        except IntervalsAPIError as exc:
            if exc.status_code == 429:
                # Not the ride's doing: no attempt is counted.
                BACKOFF.hit(now)
                result.rate_limited = True
            else:
                listing.asked.append((oldest, newest))
                result.provider_unavailable = True
            logger.warning("Ride type repair stopped by intervals.icu: %s", exc)
            break
        except IntervalsAuthError:
            # The athlete's to fix, and it says nothing about the rides: no
            # attempt is counted, so they are repaired once the key works again.
            # Until then it costs the one request an hour the sync costs too.
            raise
        except Exception:
            # An answer nobody can read is about this athlete's rides only.
            listing.asked.append((oldest, newest))
            logger.warning("Ride type repair could not read the list", exc_info=True)
            break
        listing.activities.extend(activities)
        listing.asked.append((oldest, newest))
    return listing


async def _apply(
    db: AsyncSession,
    user: models.User,
    listing: _Listing,
    today: date,
) -> tuple[int, int]:
    """Repair the listed rides and derive what follows, once. ``(repaired, marked)``."""
    repaired: list[models.RideMetric] = []
    marked = 0
    for row in await _candidates(db, user.id):
        day = _day(row)
        activity = _find(row, listing.activities)
        if activity is not None:
            if repair_row(row, activity):
                repaired.append(row)
            else:
                marked += 1
        elif any(oldest <= day <= newest for oldest, newest in listing.asked):
            marked += count_attempt(row, today)
    await _derive(db, user, repaired)
    await ride_equipment.store_listed(db, user.id, listing.activities)
    return len(repaired), marked


async def _derive(
    db: AsyncSession, user: models.User, repaired: list[models.RideMetric]
) -> None:
    """What follows new types, once for all of them and without a word to anyone."""
    if not repaired:
        return
    await db.flush()
    corrected = await power_correction.apply_power_corrections(db, user, quiet=True)
    off_the_bike = [row for row in repaired if not is_bike_ride(row.sport_type)]
    if off_the_bike:
        # Their load counts for another sport now, corrected rides or not.
        rides = await crud.get_all_ride_metrics_ordered(db, user.id)
        if not corrected:
            metrics_service.replay_load_chain(rides)
        await metrics_service.refresh_fitness_chart(
            db, user.id, rides, min(row.activity_date for row in off_the_bike)
        )
        await ride_matching.rematch_after_sport_change(db, user.id, off_the_bike)
    # A ride off the road is scored without its watts.
    metrics_service.rescore_compliance_badges(repaired)


def _has_power(row: models.RideMetric) -> bool:
    # ``perf_signals`` of a bike ride exist only where there was a power stream.
    return bool(
        row.avg_power_w is not None
        or row.normalized_power_w is not None
        or row.perf_signals
        or row.power_correction
        or row.tss_source == LOAD_SOURCE_POWER
    )


async def _make_strength_session(row: models.RideMetric, sport_type: str) -> None:
    """Write what follows the type on the row itself, as the ingest would.

    Only a load assumed from the duration depends on the sport; one from heart
    rate, effort or the provider stays. What the athlete said it was stays too,
    and so do all notes. The load chain and the plan match are :func:`_derive`'s.
    """
    _set_type(row, sport_type)
    if row.tss_source == LOAD_SOURCE_DURATION:
        row.tss = duration_training_load(
            duration_seconds=row.duration_seconds, sport_type=sport_type
        )
    purpose, confidence, reason = non_cycling_classification(sport_type)
    await crud.update_ride_metric_classification(
        row,
        ride_purpose=purpose,
        classification_confidence=confidence,
        classification_reason=reason,
    )
    row.summary = build_rule_based_summary(
        row.ride_purpose,
        float(row.duration_seconds or 0),
        None,
        row.tss,
        [],
        tss_source=row.tss_source,
    )


async def _strava_candidates(
    db: AsyncSession, user_id: str, today: date
) -> list[models.RideMetric]:
    """The rides whose name is still to be read; one that failed today waits."""
    return [
        row
        for row in await crud.get_rides_typed_cycling(db, user_id, "strava")
        if (row.source_metadata or {}).get(REPAIR_KEY) in {None, *_OUTDATED_NAME_MARKS}
        and (row.source_metadata or {}).get(LAST_ATTEMPT_KEY) != today.isoformat()
    ]


async def _name_strava_rides(
    db: AsyncSession, user: models.User, today: date
) -> tuple[int, int]:
    """Give one athlete's rides the type their name states. ``(repaired, left)``."""
    repaired: list[models.RideMetric] = []
    left = 0
    for row in await _strava_candidates(db, user.id, today):
        sport_type = sport_type_in_strava_default_name(row.activity_name)
        if sport_type is not None and is_bike_ride(sport_type):
            _set_type(row, sport_type)
            repaired.append(row)
        elif sport_type is not None and not _has_power(row):
            await _make_strength_session(row, sport_type)
            repaired.append(row)
        else:
            _mark(row, NO_TYPE_IN_NAME)
            left += 1
    await _derive(db, user, repaired)
    return len(repaired), left


async def _repair_strava_user(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: str,
    now: datetime,
    result: RepairResult,
) -> None:
    async with session_factory() as db:
        user = await crud.get_user_by_id(db, user_id)
        if user is None:
            return
        today = app_today(now, user.timezone_name)
    try:
        async with session_factory() as db:
            user = await crud.get_user_by_id(db, user_id)
            if user is None:
                return
            repaired, left = await _name_strava_rides(db, user, today)
            await db.commit()
    except Exception:
        # As in :func:`_repair_user`: tried on three days, then given up.
        async with session_factory() as db:
            for row in await _strava_candidates(db, user_id, today):
                result.strava_left += count_attempt(row, today)
            await db.commit()
        raise
    result.strava_repaired += repaired
    result.strava_left += left


async def _repair_strava_rides(
    session_factory: async_sessionmaker[AsyncSession],
    now: datetime,
    result: RepairResult,
) -> None:
    """Read the type off the names of the stored Strava rides (see the module)."""
    async with session_factory() as db:
        user_ids = await crud.get_user_ids_with_rides_typed_cycling(db, "strava")
    for user_id in user_ids:
        try:
            await _repair_strava_user(session_factory, user_id, now, result)
        except Exception:
            result.strava_failed += 1
            logger.warning(
                "Ride type repair by name failed user=%s", user_id, exc_info=True
            )
    if result.strava_repaired or result.strava_left or result.strava_failed:
        logger.info(
            "Ride type repair by name finished repaired=%s left=%s failed=%s",
            result.strava_repaired,
            result.strava_left,
            result.strava_failed,
        )


async def _repair_user(
    session_factory: async_sessionmaker[AsyncSession],
    user_id: str,
    *,
    pace: Pace,
    now: datetime,
    result: RepairResult,
) -> None:
    # Listed outside any transaction, and the rides read again after it: a
    # request takes seconds, and the athlete may change a correction meanwhile.
    async with session_factory() as db:
        user = await crud.get_user_by_id(db, user_id)
        if user is None or user.intervals_token is None:
            return
        token = user.intervals_token
        today = app_today(now, user.timezone_name)
        # A ride already tried today waits for tomorrow.
        days = [
            _day(row)
            for row in await _candidates(db, user_id)
            if (row.source_metadata or {}).get(LAST_ATTEMPT_KEY) != today.isoformat()
        ]
    windows = windows_for(days, WINDOWS_PER_USER)
    if not windows:
        return
    listing = await _list_windows(token, windows, pace, now, result)
    if not listing.asked:
        return
    try:
        async with session_factory() as db:
            user = await crud.get_user_by_id(db, user_id)
            if user is None:
                return
            repaired, marked = await _apply(db, user, listing, today)
            await db.commit()
    except Exception:
        # Counted in a transaction of its own, so rides that cannot be written
        # are given up too instead of being asked about every hour.
        async with session_factory() as db:
            for row in await _candidates(db, user_id):
                if any(lo <= _day(row) <= hi for lo, hi in listing.asked):
                    result.marked += count_attempt(row, today)
            await db.commit()
        raise
    result.repaired += repaired
    result.marked += marked


async def run_ride_type_repair(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    pause_s: float = PAUSE_BETWEEN_FETCHES_S,
) -> RepairResult:
    """One run: the Strava rides by their name, then intervals.icu's by its list.

    The list is asked for every athlete with a connection that syncs. The names
    are in the database, so neither a connection nor a backoff matters to them.
    """
    current = now or datetime.now(timezone.utc)
    result = RepairResult()
    await _repair_strava_rides(session_factory, current, result)
    if BACKOFF.active(current):
        result.skipped_for_backoff = True
        return result

    async with session_factory() as db:
        user_ids = [
            user.id
            for user in await crud.get_users_with_activity_sources(db)
            if user.intervals_token is not None and user.intervals_auto_sync_enabled
        ]

    pace = pacer(pause_s, sleep)
    for user_id in user_ids:
        try:
            await _repair_user(
                session_factory, user_id, pace=pace, now=current, result=result
            )
        except Exception:
            result.failed += 1
            logger.warning("Ride type repair failed user=%s", user_id, exc_info=True)
            continue
        result.users += 1
        if result.rate_limited or result.provider_unavailable:
            # It would fail every further request too. An outage that is one
            # athlete's alone holds the others up for this run only: that
            # athlete's rides were tried and are not asked about again today.
            break

    if not result.rate_limited and not result.provider_unavailable:
        BACKOFF.clear()
    if result.repaired or result.marked or result.failed:
        logger.info(
            "Ride type repair finished users=%s repaired=%s marked=%s failed=%s",
            result.users,
            result.repaired,
            result.marked,
            result.failed,
        )
    return result


def ride_type_repair_job(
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
        return await run_ride_type_repair(session_factory)

    return ScheduledJob(name="ride-type-repair", run=_run, next_delay=next_delay)
