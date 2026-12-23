"""Reduce a ride stored twice to one (ai-trainer-ops#404).

How the second row came about, and what proves that two rows are one ride, is in
:mod:`domain.duplicate_rides`. Both rows carry a load, so the ride counted twice
in fitness. New rides are found again on their way in
(``crud.upsert_ride_metric``); this job merges the pairs already stored.

**What is kept.** The row with the provider's own id. It takes over what the
athlete said on the other one, its plan match, and the plain facts it lacks
(:func:`merge_into`). No other table names a ride by its id.

**What is removed.** The row with the rounded number. All its columns are written
to the kept row's ``source_metadata`` first (:data:`duplicate_rides.MERGED_KEY`),
so the merge can be undone from the database, and a re-import keeps them.

**What follows, once.** The load chain, the badge of the kept ride, the fitness
values the last recalculation stored for the chart, and the performance model,
which holds the FTP estimate. No feedback is rewritten, the summary is not
cleared and no model is called: nobody asked for this.

A pair in doubt stays as it is and is counted in the log. The job reads only the
database, runs once a day, and finds nothing once the pairs are merged.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import crud
import models
from domain import duplicate_rides, plan_compliance
from domain import ride_purpose_question as purpose_question
from services import athlete_model_inference, metrics_service, power_correction
from services.ride_matching import MATCH_AMBIGUOUS, MATCH_AUTO, MATCH_MANUAL
from services.scheduler import ScheduledJob

logger = logging.getLogger(__name__)

FIRST_RUN_DELAY_S = 10 * 60
RUN_INTERVAL_S = 24 * 60 * 60

# The athlete's own attribution first, then the matcher's, then an open question.
_MATCH_RANK = {MATCH_MANUAL: 3, MATCH_AUTO: 2, MATCH_AMBIGUOUS: 1}
_MATCH_COLUMNS = (
    "plan_match_status",
    "matched_plan_date",
    "matched_plan_slot",
    "matched_plan_snapshot",
    "matched_at",
    "label_override",
    "label_override_auto",
)
# Taken over where the kept row has none. No power, load or stream figure: those
# belong together and to the correction the row stands under. The choice of a
# correction made on the ride is the athlete's word and is carried over; the kept
# row's figures then follow it (:func:`merge_duplicates_for_user`).
_FILLED_COLUMNS = (
    "activity_start_datetime",
    "avg_heart_rate_bpm",
    "distance_km",
    "elevation_gain_m",
    "coach_note",
    "feel_legs",
    "purpose_question_status",
    "coach_reviewed_at",
    "power_deviation_choice_pct",
    "equipment",
)
_PLACE_COLUMNS = ("start_lat", "start_lng")
_WEATHER_COLUMNS = (
    "weather_temperature_c",
    "weather_apparent_temperature_c",
    "weather_condition",
    "weather_code",
    "weather_wind_speed_kph",
    "weather_precipitation_mm",
    "weather_source",
)


@dataclass(slots=True)
class MergeResult:
    users: int = 0
    merged: int = 0
    in_doubt: int = 0
    failed: int = 0


def _as_stored(row: models.RideMetric) -> dict[str, Any]:
    """Every column of the row, as JSON can hold it."""
    return {
        column.key: value.isoformat() if isinstance(value, datetime) else value
        for column in sa_inspect(models.RideMetric).column_attrs
        if (value := getattr(row, column.key)) is not None
    }


def _fill_group(
    kept: models.RideMetric, copy: models.RideMetric, columns: tuple[str, ...]
) -> None:
    """Take a group of figures over whole, and only where the row has none of it."""
    if all(getattr(kept, column) is None for column in columns):
        for column in columns:
            setattr(kept, column, getattr(copy, column))


def _merge_match(kept: models.RideMetric, copy: models.RideMetric) -> None:
    if _MATCH_RANK.get(copy.plan_match_status, 0) > _MATCH_RANK.get(
        kept.plan_match_status, 0
    ):
        for column in _MATCH_COLUMNS:
            setattr(kept, column, getattr(copy, column))
        return
    # A rating given by hand is about the session the ride was matched to.
    same_session = (kept.matched_plan_date, kept.matched_plan_slot or 0) == (
        copy.matched_plan_date,
        copy.matched_plan_slot or 0,
    )
    by_hand = copy.label_override is not None and not copy.label_override_auto
    kept_by_hand = kept.label_override is not None and not kept.label_override_auto
    if (
        by_hand
        and not kept_by_hand
        and same_session
        and plan_compliance.has_planned_session(kept)
    ):
        kept.label_override = copy.label_override
        kept.label_override_auto = False


async def merge_into(
    db: AsyncSession, kept: models.RideMetric, copy: models.RideMetric
) -> None:
    """Carry over to ``kept`` what only ``copy`` holds, and remove ``copy``.

    Where the athlete said something on both, the kept row's word stands; two
    notes are both kept.
    """
    # Read again under a lock: what the athlete says on it until it is gone counts.
    await db.refresh(copy, with_for_update=True)
    metadata = dict(kept.source_metadata or {})
    kept.source_metadata = {
        **metadata,
        duplicate_rides.MERGED_KEY: [
            *metadata.get(duplicate_rides.MERGED_KEY, []),
            _as_stored(copy),
        ],
    }
    stated = purpose_question.ATHLETE_STATED_CONFIDENCE
    if (
        copy.classification_confidence == stated
        and kept.classification_confidence != stated
    ):
        await crud.answer_ride_purpose_question(
            db,
            kept.user_id,
            kept.strava_activity_id,
            copy.ride_purpose,
            external_activity_id=kept.external_activity_id,
        )
    if copy.user_note and copy.user_note != kept.user_note:
        kept.user_note = (
            f"{kept.user_note}\n{copy.user_note}" if kept.user_note else copy.user_note
        )
    for column in _FILLED_COLUMNS:
        _fill_group(kept, copy, (column,))
    _fill_group(kept, copy, _PLACE_COLUMNS)
    _fill_group(kept, copy, _WEATHER_COLUMNS)
    kept.moved_session_dismissed = (
        kept.moved_session_dismissed or copy.moved_session_dismissed
    )
    _merge_match(kept, copy)
    await db.delete(copy)


async def _refresh_chart(
    db: AsyncSession, user_id: str, rides: Iterable[models.RideMetric], since: str
) -> None:
    """Bring the chart's stored fitness values from ``since`` on up to the chain.

    A recalculation writes one snapshot per ride, on the ride's day. A day that
    has more of them than rides now loses the surplus.
    """
    by_day: dict[date, list[models.RideMetric]] = defaultdict(list)
    for ride in rides:
        if ride.activity_date >= since:
            by_day[date.fromisoformat(ride.activity_date[:10])].append(ride)
    snapshots: dict[date, list[models.AthleteMetricSnapshot]] = defaultdict(list)
    for snapshot in await crud.get_recalculated_metric_snapshots(db, user_id):
        snapshots[snapshot.recorded_at.date()].append(snapshot)
    for day, day_rides in by_day.items():
        stored = snapshots.get(day, [])
        for snapshot, ride in zip(stored, day_rides):
            snapshot.ctl = round(ride.ctl_after, 1)
            snapshot.atl = round(ride.atl_after, 1)
            snapshot.tsb = round(ride.tsb_after, 1)
            snapshot.ctl_by_sport = ride.ctl_by_sport
        for surplus in stored[len(day_rides) :]:
            # The 5-minute power the plausibility check reads is on one of them.
            if surplus.map_5min is None:
                await db.delete(surplus)


async def merge_duplicates_for_user(
    db: AsyncSession, user: models.User
) -> tuple[int, int]:
    """Merge the athlete's proven pairs. ``(merged, in doubt)``; the caller commits."""
    pairs, in_doubt = duplicate_rides.find_pairs(
        await crud.get_all_ride_metrics_ordered(db, user.id)
    )
    if not pairs:
        return 0, in_doubt

    since = min(kept.activity_date for kept, _copy in pairs)
    periods = await power_correction.load_periods(db, user.id)
    ftp = metrics_service.get_effective_ftp(user)
    for kept, copy in pairs:
        chosen_before = kept.power_deviation_choice_pct
        await merge_into(db, kept, copy)
        if kept.power_deviation_choice_pct != chosen_before:
            power_correction.reapply_to_row(kept, periods, ftp)
    await db.flush()

    rides = await crud.get_all_ride_metrics_ordered(db, user.id)
    metrics_service.replay_load_chain(rides)
    metrics_service.rescore_compliance_badges([kept for kept, _copy in pairs])
    await _refresh_chart(db, user.id, rides, since)
    await db.flush()

    # Best-effort, as after a power correction: the merge stands without it, and
    # the next learning step infers it anyway.
    try:
        async with db.begin_nested():
            await athlete_model_inference.refresh_performance_model(db, user)
    except Exception:
        logger.warning(
            "Could not refresh the performance model after merging rides",
            exc_info=True,
        )
    return len(pairs), in_doubt


async def run_duplicate_ride_repair(
    session_factory: async_sessionmaker[AsyncSession],
) -> MergeResult:
    """One run over every athlete with a ride under a rounded number."""
    result = MergeResult()
    async with session_factory() as db:
        user_ids = await crud.get_user_ids_with_rounded_activity_ids(db)

    for user_id in user_ids:
        # A transaction per athlete: one that fails leaves that athlete's rides
        # as they were, and the others' merges stand.
        try:
            async with session_factory() as db:
                user = await crud.get_user_by_id(db, user_id)
                if user is None:
                    continue
                merged, in_doubt = await merge_duplicates_for_user(db, user)
                await db.commit()
        except Exception:
            result.failed += 1
            logger.warning(
                "Duplicate ride repair failed user=%s", user_id, exc_info=True
            )
            continue
        result.users += 1
        result.merged += merged
        result.in_doubt += in_doubt

    if result.merged or result.in_doubt or result.failed:
        logger.info(
            "Duplicate ride repair finished users=%s merged=%s in_doubt=%s failed=%s",
            result.users,
            result.merged,
            result.in_doubt,
            result.failed,
        )
    return result


def duplicate_ride_repair_job(
    session_factory: async_sessionmaker[AsyncSession],
) -> ScheduledJob:
    """The daily job; its first run comes :data:`FIRST_RUN_DELAY_S` after start."""
    started = False

    def next_delay() -> float:
        nonlocal started
        if not started:
            started = True
            return FIRST_RUN_DELAY_S
        return RUN_INTERVAL_S

    async def _run() -> object:
        return await run_duplicate_ride_repair(session_factory)

    return ScheduledJob(name="duplicate-ride-repair", run=_run, next_delay=next_delay)
