"""Backend-owned activity sync and plan adaptation."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import crud
import models
from config import settings
from domain.activity_identity import power_model_applies
from domain.ride_summary import build_rule_based_summary
from services import (
    metrics_service,
    power_correction,
    ride_equipment,
    ride_ingest,
    rides_pipeline,
)
from services.analysis import RideType, classify_bike_ride
from services.activity_imports import (
    ImportedActivity,
    find_existing_import,
    reported_distance_km,
    reported_elevation_m,
    to_ride_inputs,
)
from services.dates import app_today
from services.intervals_service import (
    IntervalsActivityNotFound,
    IntervalsAuthError,
    IntervalsDataUnavailable,
    fetch_activity_detail as fetch_intervals_activity_detail,
    fetch_activity_streams as fetch_intervals_activity_streams,
    fetch_recent_activities as fetch_recent_intervals_activities,
    intervals_activity_id,
    map_activity_to_imported_activity,
    normalize_provider_intervals,
    sanitize_intervals_streams,
)
from services.token_accounting import flush_deferred_usage, track_llm_usage
from services.scheduler import ScheduledJob
from services.strava_service import (
    STRAVA_OAUTH_BASE,
    StravaStreamUnavailable,
    ensure_fresh_strava_token,
    fetch_activity_streams_strict as fetch_strava_activity_streams,
    sanitize_streams,
)
from services.weather_service import (
    enrich_activity_weather,
    home_coordinates_for_user,
)

logger = logging.getLogger(__name__)

INTERVALS_CURSOR_TOLERANCE = 2048


@dataclass(slots=True)
class SourceSyncResult:
    source: str
    checked: int = 0
    imported: int = 0
    skipped: int = 0
    adapted: int = 0
    failed: int = 0
    reclassified: int = 0


@dataclass(slots=True)
class ActivitySyncResult:
    users: int = 0
    source_checks: int = 0
    imported: int = 0
    skipped: int = 0
    adapted: int = 0
    failed: int = 0
    reclassified: int = 0

    def add(self, source: SourceSyncResult) -> None:
        self.source_checks += source.checked
        self.imported += source.imported
        self.skipped += source.skipped
        self.adapted += source.adapted
        self.failed += source.failed
        self.reclassified += source.reclassified


def _intervals_cursor_matches(activity_id: int, cursor: int) -> bool:
    return (
        activity_id == cursor or abs(activity_id - cursor) <= INTERVALS_CURSOR_TOLERANCE
    )


def _safe_intervals_cursor(
    outcomes: list[tuple[int, bool]], current_cursor: int
) -> int:
    """Return the furthest cursor position that does not skip a failed import.

    ``outcomes`` lists ``(activity_id, handled_ok)`` for the new activities in
    newest-first order (the order intervals.icu returns them).  Intervals ids
    are content hashes, not monotonic counters, so the cursor can only move by
    list position, not by id magnitude.

    Starting from the oldest new activity (the one adjacent to the current
    cursor) and moving toward the newest, the cursor advances across an
    unbroken run of successfully-handled activities and stops at the first
    failure — so that activity, and everything newer than it, is retried on
    the next sync instead of being silently skipped (regression guard, #322).
    """
    new_cursor = current_cursor
    for activity_id, handled_ok in reversed(outcomes):
        if not handled_ok:
            break
        new_cursor = activity_id
    return new_cursor


async def fetch_recent_strava_activities(
    access_token: str, per_page: int = 10
) -> list[dict]:
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{STRAVA_OAUTH_BASE}/api/v3/athlete/activities",
            params={"per_page": per_page},
            headers={"Authorization": f"Bearer {access_token}"},
        )
    if not resp.is_success:
        raise RuntimeError(f"Strava list error {resp.status_code}")
    data = resp.json()
    return data if isinstance(data, list) else []


def _strava_activity_to_imported_activity(
    activity: dict, streams: dict, weather: dict
) -> ImportedActivity | None:
    activity_id = activity.get("id")
    if not isinstance(activity_id, int):
        return None
    start_date: str = activity.get("start_date", "")
    start_date_local: str = activity.get("start_date_local", "")
    activity_date_source = start_date_local or start_date
    activity_date = activity_date_source[:10] if activity_date_source else ""
    if not activity_date:
        return None
    return ImportedActivity(
        source="strava",
        external_activity_id=str(activity_id),
        name=activity.get("name") if isinstance(activity.get("name"), str) else None,
        start_datetime=start_date_local or start_date or None,
        activity_date=activity_date,
        sport_type=activity.get("sport_type") or activity.get("type") or "cycling",
        duration_seconds=int(
            activity.get("moving_time") or activity.get("elapsed_time") or 0
        ),
        distance_km=reported_distance_km(activity.get("distance")),
        elevation_gain_m=reported_elevation_m(activity.get("total_elevation_gain")),
        streams=streams,
        start_lat=(
            float(activity["start_latlng"][0])
            if isinstance(activity.get("start_latlng"), list)
            and len(activity["start_latlng"]) >= 2
            and isinstance(activity["start_latlng"][0], (int, float))
            else None
        ),
        start_lng=(
            float(activity["start_latlng"][1])
            if isinstance(activity.get("start_latlng"), list)
            and len(activity["start_latlng"]) >= 2
            and isinstance(activity["start_latlng"][1], (int, float))
            else None
        ),
        weather=weather,
        metadata={"strava_activity_id": activity_id},
    )


async def fetch_whole_intervals_activity(
    api_key: str, activity: dict
) -> ImportedActivity | None:
    """One listed intervals.icu activity with its detail, laps and streams.

    The one way a single new ride is fetched, for the sync and for the analysis the
    browser asks for (ai-trainer-ops#464). Raises what the two requests raise;
    ``None`` when the activity carries no id or date.
    """
    activity_id = activity.get("id")
    detail = await fetch_intervals_activity_detail(api_key, activity_id)
    streams = sanitize_intervals_streams(
        await fetch_intervals_activity_streams(api_key, activity_id)
    )
    return map_activity_to_imported_activity(activity, detail, streams)


def _asks_for_a_pause(exc: IntervalsDataUnavailable) -> bool:
    """Whether the next ride would fail too: no answer at all, or a rate limit."""
    return exc.status_code in (None, 429)


# What the analysis fetches while the browser waits: a new ride or two after a
# training day. A longer list is the first analysis of a history, which the
# import fetches whole; the rest of it is typed by the check below.
ANALYSIS_FETCH_LIMIT = 3
ANALYSIS_FETCH_BUDGET_S = 8.0


async def fetch_new_rides_for_analysis(
    api_key: str, external_ids: list[str]
) -> dict[str, ImportedActivity]:
    """The newest few rides whole, by id, within a fixed time.

    Never raises and never waits longer than the budget: a ride that is not in the
    answer is stored from its summary, as all of them were, and the sync's check
    reads its type from the stream later (ai-trainer-ops#464).
    """
    fetched: dict[str, ImportedActivity] = {}
    try:
        async with asyncio.timeout(ANALYSIS_FETCH_BUDGET_S):
            for external_id in external_ids[:ANALYSIS_FETCH_LIMIT]:
                try:
                    ride = await fetch_whole_intervals_activity(
                        api_key, {"id": external_id}
                    )
                except IntervalsActivityNotFound:
                    continue
                except IntervalsDataUnavailable as exc:
                    if _asks_for_a_pause(exc):
                        raise
                    continue
                if ride is not None:
                    fetched[external_id] = ride
    except TimeoutError:
        logger.warning("Intervals.icu was too slow for the analysis of a new ride")
    except (IntervalsDataUnavailable, IntervalsAuthError) as exc:
        logger.warning("Intervals.icu gave no stream for a new ride: %s", exc)
    except Exception:  # noqa: BLE001 - the ride is stored without it
        logger.warning("Could not fetch a new ride's stream", exc_info=True)
    return fetched


async def _persist_and_adapt(
    db: AsyncSession,
    user: models.User,
    activities: list[ImportedActivity],
) -> tuple[int, int]:
    """Store the synced activities and run every step a new ride takes (#248)."""
    result = await ride_ingest.ingest_rides(
        db,
        user,
        to_ride_inputs(activities),
        ftp=_resolve_user_ftp(user),
        policy=ride_ingest.SYNC,
    )
    return result.stored, result.adapted


async def sync_strava_for_user(db: AsyncSession, user: models.User) -> SourceSyncResult:
    result = SourceSyncResult(source="strava", checked=1)
    if user.strava_token is None or not user.strava_auto_sync_enabled:
        result.skipped = 1
        return result

    access_token = await ensure_fresh_strava_token(user.strava_token, db)
    activities = await fetch_recent_strava_activities(access_token)
    valid_ids = [
        activity.get("id")
        for activity in activities
        if isinstance(activity.get("id"), int)
    ]
    if not valid_ids:
        return result

    latest_seen = max(valid_ids)
    if user.last_strava_activity_id is None:
        user.last_strava_activity_id = latest_seen
        result.skipped = len(valid_ids)
        logger.info(
            "Strava activity sync initialized cursor user=%s cursor=%s",
            user.id,
            latest_seen,
        )
        return result

    new_activities = [
        activity
        for activity in activities
        if isinstance(activity.get("id"), int)
        and activity["id"] > int(user.last_strava_activity_id)
    ]
    imported_ids: list[int] = []
    imported_activities: list[ImportedActivity] = []
    retry_barrier: int | None = None  # smallest id we must not advance past (#325)
    # Resolved once for the batch: indoor rides have no GPS, so their conditions
    # come from the athlete's training location (#495).
    home_coordinates = await home_coordinates_for_user(db, user.id)
    for activity in new_activities:
        activity_id = int(activity["id"])
        try:
            raw_streams = await fetch_strava_activity_streams(access_token, activity_id)
        except StravaStreamUnavailable:
            # Transient Strava failure: don't import degraded (stream-less) data
            # and don't advance the cursor past this activity, so it is retried
            # on a later tick instead of being silently lost.
            logger.warning(
                "Strava streams unavailable (transient) user=%s activity=%s; "
                "leaving for retry",
                user.id,
                activity_id,
            )
            result.skipped += 1
            retry_barrier = (
                activity_id
                if retry_barrier is None
                else min(retry_barrier, activity_id)
            )
            continue
        streams = sanitize_streams(raw_streams)
        weather = await enrich_activity_weather(
            activity, streams=streams, fallback_coordinates=home_coordinates
        )
        imported = _strava_activity_to_imported_activity(activity, streams, weather)
        if imported is None:
            result.skipped += 1
            continue
        if await find_existing_import(db, user.id, imported) is not None:
            result.skipped += 1
            continue
        imported_activities.append(imported)
        imported_ids.append(activity_id)

    imported, adapted = await _persist_and_adapt(db, user, imported_activities)
    result.imported = imported
    result.adapted = adapted
    # Advance the cursor, but never to or past an activity still awaiting retry.
    advanceable = (
        [i for i in imported_ids if i < retry_barrier]
        if retry_barrier is not None
        else imported_ids
    )
    if advanceable:
        max_imported_id = max(advanceable)
        if max_imported_id > int(user.last_strava_activity_id or 0):
            user.last_strava_activity_id = max_imported_id
    logger.info(
        "Strava activity sync user=%s fetched=%s new=%s imported=%s skipped=%s adapted=%s",
        user.id,
        len(activities),
        len(new_activities),
        result.imported,
        result.skipped,
        result.adapted,
    )
    return result


# Bounds for the check of stored rides' types: two requests a ride, a few rides a
# tick, so it never fans out into a large re-fetch of the history (#482). The
# window is the six months an import brings in.
INTERVALS_RECLASSIFY_WINDOW_DAYS = 185
INTERVALS_RECLASSIFY_LIMIT = 10
# A stream can arrive at intervals.icu after its ride; until then, ask again.
LATE_STREAM_DAYS = 2


def _resolve_user_ftp(user: models.User) -> float:
    ftp = float(user.current_ftp or 0)
    if (
        ftp <= 0
        and user.rider_assessment is not None
        and user.rider_assessment.estimated_ftp
    ):
        ftp = float(user.rider_assessment.estimated_ftp)
    return ftp


@dataclass(slots=True)
class _CheckedRide:
    """What intervals.icu answered for one stored ride; ``None`` for no such id."""

    ride_id: str
    detail: dict | None
    streams: dict


async def _fetch_rides_to_check(
    api_key: str, rows: list[models.RideMetric]
) -> list[_CheckedRide]:
    answers: list[_CheckedRide] = []
    for row in rows:
        try:
            detail = await fetch_intervals_activity_detail(
                api_key, row.external_activity_id
            )
            streams = sanitize_intervals_streams(
                await fetch_intervals_activity_streams(
                    api_key, row.external_activity_id
                )
            )
        except IntervalsActivityNotFound:
            answers.append(_CheckedRide(row.id, None, {}))
        except IntervalsDataUnavailable as exc:
            # Transient: a later tick asks again.
            if _asks_for_a_pause(exc):
                break
        except IntervalsAuthError:
            # The sync's own request reports the refused key.
            break
        else:
            answers.append(_CheckedRide(row.id, detail, streams))
    return answers


def _retype_from_provider(
    row: models.RideMetric, answer: _CheckedRide, user_ftp: float
) -> RideType | None:
    """The stored ride's type as today's rules read it, or ``None`` without evidence.

    At the FTP the ride was priced at, and at true power where a correction covers
    it (ai-trainer-ops#399): the provider's figures are as measured.
    """
    measured = {
        "streams": answer.streams,
        "_provider_intervals": normalize_provider_intervals(answer.detail or {}),
    }
    true_power = {
        **measured,
        **power_correction.ride_input_at_true_power(measured, row.power_correction),
    }
    streams = true_power["streams"]
    ride_type = classify_bike_ride(
        watts=(streams.get("watts") or {}).get("data") or [],
        time_stream=(streams.get("time") or {}).get("data") or [],
        ftp=float(row.ftp_used or user_ftp),
        duration_secs=row.duration_seconds or 0,
        provider_intervals=true_power["_provider_intervals"],
        normalized_power_w=row.normalized_power_w,
    )
    if ride_type.purpose == "unknown":
        return None
    had_no_type = row.ride_purpose in (None, "unknown")
    if not (ride_type.from_stream or ride_type.intervals or had_no_type):
        # Normalized power alone says nothing against a type read from more.
        return None
    return ride_type


async def _reclassify_unknown_intervals_rides(
    db: AsyncSession, user: models.User
) -> int:
    """Read the type of stored intervals.icu rides again where it may be wrong.

    Taken are the rides of the last six months that no stream was classified for
    by today's rules (:data:`ride_ingest.TYPE_RULES`): a ride stored from its
    summary, one left ``unknown``, and the ones whose bridges and ramps the rules
    before ai-trainer-ops#464 took for intervals. Each is asked for once, newest
    first, and marked.

    Only the type, its reason and the one-line summary are written, never power,
    load or anything the athlete said (:func:`crud.update_ride_metric_classification`,
    #482).

    Returns the number of rides whose type changed.
    """
    token = user.intervals_token
    if token is None:
        return 0
    ftp = _resolve_user_ftp(user)
    if ftp <= 0:
        return 0

    today = app_today()
    since = (today - timedelta(days=INTERVALS_RECLASSIFY_WINDOW_DAYS)).isoformat()
    # In a savepoint of its own (#281): the caller only logs a failure here,
    # and a failed statement would otherwise leave the sync's session
    # unusable for the rest of the tick. The commit for retired ids stays
    # outside it: a commit inside a savepoint ends the outer transaction.
    async with db.begin_nested():
        candidates = [
            row
            for row in await crud.get_unclassified_intervals_ride_metrics(
                db, user.id, since_date=since
            )
            if power_model_applies(row.sport_type)
            and not ride_ingest.type_is_checked(row)
        ][:INTERVALS_RECLASSIFY_LIMIT]
        # All asked before anything is written, so no row stays locked meanwhile.
        answers = await _fetch_rides_to_check(token.api_key, candidates)

        changed: list[str] = []
        retired = 0
        for answer in answers:
            # Read again: the athlete may have named the ride in the meantime.
            row = await crud.lock_ride_metric(db, answer.ride_id)
            if row is None:
                continue
            if answer.detail is None:
                # Permanent: the id is gone (or was never valid — see the corrupted
                # ids from #427). Mark the row so it stops consuming a candidate
                # slot and a provider request on every tick (#517).
                await crud.mark_ride_metric_unfetchable(row)
                retired += 1
                continue
            ride_equipment.fill_row(row, answer.detail)
            ride_type = _retype_from_provider(row, answer, ftp)
            is_recent = (
                str(row.activity_date)[:10]
                >= (today - timedelta(days=LATE_STREAM_DAYS)).isoformat()
            )
            if (ride_type is not None and ride_type.from_stream) or not is_recent:
                row.source_metadata = ride_ingest.type_checked(row.source_metadata)
            if ride_type is None or ride_type.purpose == row.ride_purpose:
                continue
            await crud.update_ride_metric_classification(
                row,
                ride_purpose=ride_type.purpose,
                classification_confidence=ride_type.confidence,
                classification_reason=ride_type.reason,
                summary=build_rule_based_summary(
                    ride_type.purpose,
                    row.duration_seconds or 0,
                    float(row.normalized_power_w) if row.normalized_power_w else None,
                    row.tss,
                    ride_type.intervals,
                    # Without the provenance this path reprints an estimated load as
                    # a measured "TSS n", which is what #579 set out to stop.
                    tss_source=row.tss_source,
                ),
            )
            if row.ride_purpose == ride_type.purpose:
                changed.append(row.id)

        if changed:
            newest = await crud.get_latest_ride_metric(db, user.id)
            if newest is not None and newest.id in changed:
                # It names the ride's type and says when to go hard again.
                await metrics_service.refresh_rider_assessment_feedback(
                    db, user, newest, int(ftp)
                )
            # Reclassification changes what the dashboard summary should say.
            await rides_pipeline.notify_changed(db, user)
            logger.info(
                "Intervals type check user=%s changed=%s of asked=%s",
                user.id,
                len(changed),
                len(answers),
            )

    if retired:
        # Persist the markers now rather than with the rest of the tick: they
        # are facts about the provider, and a later failure in this same sync
        # (a list-endpoint error, say) must not roll them back into another
        # round of the very 404s this is meant to stop (#517).
        await db.commit()
        logger.info(
            "Intervals reclassify backfill user=%s retired=%s dead activity ids",
            user.id,
            retired,
        )
    return len(changed)


async def sync_intervals_for_user(
    db: AsyncSession, user: models.User
) -> SourceSyncResult:
    result = SourceSyncResult(source="intervals", checked=1)
    if user.intervals_token is None or not user.intervals_auto_sync_enabled:
        result.skipped = 1
        return result

    # Check the types of stored rides first — this runs every tick independent of
    # whether there are new activities, since it targets already-imported rides
    # the new-activity loop skips (#482). Best-effort: a
    # provider hiccup here must not abort the rest of the sync. Its savepoint
    # sits inside the backfill, not here (#281): the backfill commits its
    # retirements itself, after its savepoint, and a commit inside a savepoint
    # would end the outer transaction under it.
    try:
        result.reclassified = await _reclassify_unknown_intervals_rides(db, user)
    except Exception:
        logger.warning(
            "Intervals reclassify backfill failed user=%s", user.id, exc_info=True
        )

    today = app_today()
    activities = await fetch_recent_intervals_activities(
        user.intervals_token.api_key,
        user.intervals_token.athlete_id,
        oldest=today - timedelta(days=30),
        newest=today + timedelta(days=1),
    )
    # The list names the bike and the power meter of stored rides too (#403).
    await ride_equipment.store_listed(db, user.id, activities)
    valid = [
        (activity, intervals_activity_id(activity.get("id")))
        for activity in activities
        if activity.get("id") is not None
    ]
    if not valid:
        return result

    latest_seen = valid[0][1]
    if user.last_intervals_activity_id is None:
        user.last_intervals_activity_id = latest_seen
        result.skipped = len(valid)
        logger.info(
            "Intervals activity sync initialized cursor user=%s cursor=%s",
            user.id,
            latest_seen,
        )
        return result

    new_activities: list[tuple[dict, int]] = []
    cursor_found = False
    for activity, activity_id in valid:
        if _intervals_cursor_matches(activity_id, int(user.last_intervals_activity_id)):
            cursor_found = True
            break
        new_activities.append((activity, activity_id))
    if not cursor_found:
        logger.info(
            "Intervals activity sync cursor not in recent window user=%s cursor=%s fetched=%s",
            user.id,
            user.last_intervals_activity_id,
            len(valid),
        )

    imported_activities: list[ImportedActivity] = []
    # Per-activity outcome in newest-first order so the cursor only advances
    # across activities that were actually handled (imported or already
    # present), never past a transient failure — see _safe_intervals_cursor.
    outcomes: list[tuple[int, bool]] = []
    for activity, activity_id in new_activities:
        summary_imported = map_activity_to_imported_activity(activity, None, {})
        if summary_imported is None:
            result.skipped += 1
            outcomes.append((activity_id, False))
            continue
        if await find_existing_import(db, user.id, summary_imported) is not None:
            result.skipped += 1
            outcomes.append((activity_id, True))
            continue
        try:
            imported = await fetch_whole_intervals_activity(
                user.intervals_token.api_key, activity
            )
        except IntervalsDataUnavailable:
            # Transient intervals.icu failure: don't import degraded data, and
            # mark this activity unhandled so the cursor stops before it and it
            # is retried on a later tick (#352).
            logger.warning(
                "Intervals streams/detail unavailable (transient) user=%s "
                "activity=%s; leaving for retry",
                user.id,
                activity_id,
            )
            result.skipped += 1
            outcomes.append((activity_id, False))
            continue
        except IntervalsActivityNotFound:
            # The listing offered an activity that no longer exists. Permanent,
            # so count it as handled and let the cursor move past it — holding
            # the cursor here would re-request the same dead id forever (#517).
            logger.warning(
                "Intervals activity gone from provider user=%s activity=%s; skipping",
                user.id,
                activity_id,
            )
            result.skipped += 1
            outcomes.append((activity_id, True))
            continue
        if imported is None:
            result.skipped += 1
            outcomes.append((activity_id, False))
            continue
        imported_activities.append(imported)
        outcomes.append((activity_id, True))

    imported, adapted = await _persist_and_adapt(db, user, imported_activities)
    result.imported = imported
    result.adapted = adapted
    safe_cursor = _safe_intervals_cursor(outcomes, int(user.last_intervals_activity_id))
    if safe_cursor != user.last_intervals_activity_id:
        user.last_intervals_activity_id = safe_cursor
    logger.info(
        "Intervals activity sync user=%s fetched=%s new=%s imported=%s skipped=%s adapted=%s cursor_found=%s",
        user.id,
        len(activities),
        len(new_activities),
        result.imported,
        result.skipped,
        result.adapted,
        cursor_found,
    )
    return result


async def _sync_one_source(
    db: AsyncSession,
    user_id: str,
    source: str,
    usage_source: str,
    sync_fn,
) -> SourceSyncResult:
    """One provider's sync for one user, inside its own usage scope."""
    user = await crud.get_user_by_id(db, user_id)
    if user is None:
        return SourceSyncResult(source=source, checked=1, skipped=1)
    # Wrapped here rather than inside each helper because a synced ride triggers
    # coach work — the per-ride review in review_matched_ride_and_adapt is two
    # LLM calls — that ran outside every collection scope and was therefore
    # billed to nobody (#516). Steps that open their own scope (the learning
    # chain, and since ai-trainer-ops#244 the ride review itself) still report
    # under their own source; nesting means their tokens are persisted once, by
    # the inner scope.
    async with track_llm_usage(db, user, source=usage_source):
        return await sync_fn(db, user)


async def run_activity_sync(
    session_factory: async_sessionmaker[AsyncSession],
) -> ActivitySyncResult:
    started = datetime.now(timezone.utc)
    result = ActivitySyncResult()
    logger.info("Activity sync started")

    async with session_factory() as db:
        # Everyone with a connection, plan or not (#279): an athlete whose
        # first plan failed to generate still has rides to bring in.
        users = await crud.get_users_with_activity_sources(db)

    result.users = len(users)
    for user_ref in users:
        # The usage label is spelled out rather than built from `source`, so
        # every label in the app can be found by grepping for the string that
        # appears in Grafana (#549).
        for source, usage_source, sync_fn in (
            ("strava", "job:strava-sync", sync_strava_for_user),
            ("intervals", "job:intervals-sync", sync_intervals_for_user),
        ):
            try:
                async with session_factory() as db:
                    # Same shape as the request session dependency: whatever this
                    # sync spent is written once the transaction has resolved,
                    # because a sync that raises rolls back the rows recording
                    # its spend along with everything else (#560).
                    try:
                        source_result = await _sync_one_source(
                            db, user_ref.id, source, usage_source, sync_fn
                        )
                        result.add(source_result)
                        await db.commit()
                    except Exception:
                        await db.rollback()
                        raise
                    finally:
                        await flush_deferred_usage(db)
            except Exception:
                result.failed += 1
                logger.warning(
                    "Activity sync failed user=%s source=%s",
                    user_ref.id,
                    source,
                    exc_info=True,
                )

    duration_ms = round((datetime.now(timezone.utc) - started).total_seconds() * 1000)
    logger.info(
        "Activity sync finished users=%s source_checks=%s imported=%s skipped=%s adapted=%s reclassified=%s failed=%s duration_ms=%s",
        result.users,
        result.source_checks,
        result.imported,
        result.skipped,
        result.adapted,
        result.reclassified,
        result.failed,
        duration_ms,
    )
    return result


def activity_sync_job(
    session_factory: async_sessionmaker[AsyncSession],
) -> ScheduledJob:
    async def _run() -> object:
        return await run_activity_sync(session_factory)

    return ScheduledJob(
        name="activity-sync",
        run=_run,
        next_delay=lambda: max(60, int(settings.activity_sync_interval_seconds)),
    )
