from __future__ import annotations

from datetime import date
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select

from auth import decode_token
from database import async_session_maker
import models
import schemas
from routers import intervals as intervals_router
from services import import_jobs
from services.intervals_service import (
    IntervalsAPIError,
    IntervalsAuthError,
    intervals_activity_id,
)


@pytest.fixture(autouse=True)
def _intervals_accepts_keys(monkeypatch):
    """Saving a key asks intervals.icu first (ai-trainer-ops#212). No test here
    reaches the real API: this one accepts every key, and a test that needs a
    refusal or an outage patches over it."""

    async def listing(*_args, **_kwargs):
        return [], 0

    monkeypatch.setattr(intervals_router, "fetch_activity_listing", listing)


@pytest.mark.asyncio
async def test_a_key_intervals_refuses_is_not_saved(client, auth_headers, monkeypatch):
    async def refused(*_args, **_kwargs):
        raise IntervalsAuthError("rejected")

    monkeypatch.setattr(intervals_router, "fetch_activity_listing", refused)

    response = await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "typed-wrong", "athleteId": "0"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Intervals.icu rejected the API key"
    connection = await client.get("/api/v1/intervals/connection", headers=auth_headers)
    assert connection.json()["connected"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outage", [IntervalsAPIError("list error 503"), httpx.ConnectError("down")]
)
async def test_a_key_is_kept_when_intervals_does_not_answer(
    client, auth_headers, monkeypatch, outage
):
    async def failing(*_args, **_kwargs):
        raise outage

    monkeypatch.setattr(intervals_router, "fetch_activity_listing", failing)

    response = await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "fine-but-unchecked", "athleteId": "0"},
    )

    assert response.status_code == 200
    assert response.json()["connected"] is True


@pytest.mark.asyncio
async def test_intervals_connection_can_be_configured(client, auth_headers):
    response = await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={
            "apiKey": "secret-intervals-key",
            "athleteId": "0",
            "athleteName": "Intervals Rider",
        },
    )

    assert response.status_code == 200
    # The key itself never comes back, only its hint (ai-trainer-ops#307).
    assert response.json() == {
        "connected": True,
        "athleteId": "0",
        "athleteName": "Intervals Rider",
        "keyHint": "secr…-key",
    }

    profile = await client.get("/api/v1/users/me", headers=auth_headers)
    assert profile.status_code == 200
    assert profile.json()["intervalsConnection"] == {
        "athleteId": "0",
        "athleteName": "Intervals Rider",
        "keyHint": "secr…-key",
    }
    assert profile.json()["intervalsAnalysisComplete"] is False
    assert profile.json()["lastIntervalsActivityId"] is None


@pytest.mark.asyncio
async def test_get_intervals_activities_returns_items_until_cursor(
    client, auth_headers, monkeypatch
):
    async def fake_fetch_recent_activities(*args, **kwargs):
        return [
            {
                "id": "new",
                "name": "New Ride",
                "type": "Ride",
                "start_date_local": "2026-06-07T08:00:00",
                "moving_time": 1800,
                "average_watts": 220,
            },
            {
                "id": "old",
                "name": "Already Seen Ride",
                "type": "Ride",
                "start_date_local": "2026-06-06T08:00:00",
                "moving_time": 1800,
                "average_watts": 180,
            },
        ]

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )

    await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "secret", "athleteId": "0"},
    )
    old_cursor = intervals_activity_id("old")
    response = await client.get(
        f"/api/v1/intervals/activities?after_id={old_cursor}",
        headers=auth_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert [activity["name"] for activity in body] == ["New Ride"]
    assert body[0]["id"] == intervals_activity_id("new")
    assert body[0]["distance"] == 0
    assert body[0]["total_elevation_gain"] == 0
    schemas.StravaActivitySchema.model_validate(body[0])


@pytest.mark.asyncio
async def test_get_intervals_activities_includes_current_app_day(
    client, auth_headers, monkeypatch
):
    captured: dict[str, object] = {}

    async def fake_fetch_recent_activities(*args, **kwargs):
        captured.update(kwargs)
        return []

    monkeypatch.setattr(intervals_router, "app_today", lambda: date(2026, 6, 10))
    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )

    await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "secret", "athleteId": "0"},
    )
    response = await client.get(
        "/api/v1/intervals/activities?months=1",
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert captured["oldest"] == date(2026, 5, 11)
    assert captured["newest"] == date(2026, 6, 11)


@pytest.mark.asyncio
async def test_get_intervals_activities_accepts_js_rounded_cursor(
    client, auth_headers, monkeypatch
):
    async def fake_fetch_recent_activities(*args, **kwargs):
        return [
            {
                "id": "i156039190",
                "name": "Mittelberg Hiking",
                "type": "Hike",
                "start_date_local": "2026-06-10T09:26:13",
                "moving_time": 7200,
            },
            {
                "id": "i154017725",
                "name": "Darmstadt Road Cycling",
                "type": "Ride",
                "start_date_local": "2026-06-03T17:25:00",
                "moving_time": 3600,
            },
        ]

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )

    await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "secret", "athleteId": "0"},
    )
    response = await client.get(
        "/api/v1/intervals/activities?after_id=8736852676899880000",
        headers=auth_headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert [activity["name"] for activity in body] == ["Mittelberg Hiking"]
    assert body[0]["type"] == "Hike"


def test_intervals_activity_response_defaults_match_analysis_schema():
    activity = intervals_router._activity_response(
        {
            "id": "no-distance",
            "name": "No Distance Ride",
            "type": "Ride",
            "start_date_local": "2026-06-07T08:00:00",
            "moving_time": 1800,
        }
    )

    parsed = schemas.StravaActivitySchema.model_validate(activity)

    assert parsed.distance == 0
    assert parsed.total_elevation_gain == 0
    assert parsed.moving_time == 1800


@pytest.mark.asyncio
async def test_intervals_import_success_and_dedupe(auth_headers, monkeypatch):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])

    async def fake_fetch_recent_activities(*args, **kwargs):
        return [
            {
                "id": "i123",
                "name": "Garmin Morning Ride",
                "type": "Ride",
                "start_date_local": "2026-06-01T07:30:00",
                "moving_time": 240,
            }
        ]

    async def fake_fetch_activity_detail(*args, **kwargs):
        return {"average_watts": 210, "icu_training_load": 12.5}

    async def fake_fetch_activity_streams(*args, **kwargs):
        return {
            "watts": [200, 220, 210, 230],
            "time": [0, 60, 120, 180],
            "heartrate": [145, 150, 152, 154],
        }

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_detail", fake_fetch_activity_detail
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_streams", fake_fetch_activity_streams
    )

    for _ in range(2):
        await intervals_router.run_intervals_import(
            user_id=user_id,
            api_key="secret",
            athlete_id="0",
            oldest=date(2026, 6, 1),
            newest=date(2026, 6, 7),
            ftp=280,
        )

    progress = intervals_router._intervals_import_progress[user_id]
    assert progress["status"] == "done"
    assert progress["imported"] == 1

    async with async_session_maker() as session:
        rows = list(
            await session.scalars(
                select(models.RideMetric).where(models.RideMetric.user_id == user_id)
            )
        )

    assert len(rows) == 1
    ride = rows[0]
    assert ride.strava_activity_id == intervals_activity_id("i123")
    assert ride.activity_name == "Garmin Morning Ride"
    # Provider average (average_watts=210) wins over the stream mean of 215
    # ([200,220,210,230]/4) — the stream is downsampled/lossy (#466).
    assert ride.avg_power_w == 210
    assert ride.tss is not None


@pytest.mark.asyncio
async def test_intervals_import_invalidates_cached_login_summary(
    auth_headers, monkeypatch
):
    """Re-importing can change a ride's classification, so the cached login
    summary must be cleared for lazy regeneration (#482)."""
    import crud

    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])

    async def fake_fetch_recent_activities(*args, **kwargs):
        return [
            {
                "id": "i777",
                "name": "Evening Ride",
                "type": "Ride",
                "start_date_local": "2026-06-02T18:00:00",
                "moving_time": 240,
            }
        ]

    async def fake_fetch_activity_detail(*args, **kwargs):
        return {"average_watts": 210}

    async def fake_fetch_activity_streams(*args, **kwargs):
        return {"watts": [200, 220, 210, 230], "time": [0, 60, 120, 180]}

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_detail", fake_fetch_activity_detail
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_streams", fake_fetch_activity_streams
    )

    # Seed a cached login summary that must be cleared by the import.
    async with async_session_maker() as session:
        await crud.upsert_rider_assessment(
            session, user_id, estimated_ftp=280, login_summary="stale summary text"
        )
        await session.commit()

    await intervals_router.run_intervals_import(
        user_id=user_id,
        api_key="secret",
        athlete_id="0",
        oldest=date(2026, 6, 1),
        newest=date(2026, 6, 7),
        ftp=280,
    )

    async with async_session_maker() as session:
        assessment = await crud.get_rider_assessment(session, user_id)
    assert assessment is not None
    assert not assessment.login_summary  # cleared for lazy regeneration


@pytest.mark.asyncio
async def test_intervals_import_auth_failure_sets_error(auth_headers, monkeypatch):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])

    async def fake_fetch_recent_activities(*args, **kwargs):
        raise IntervalsAuthError("Intervals.icu credentials were rejected")

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )

    await intervals_router.run_intervals_import(
        user_id=user_id,
        api_key="bad-secret",
        athlete_id="0",
        oldest=date(2026, 6, 1),
        newest=date(2026, 6, 7),
        ftp=280,
    )

    progress = intervals_router._intervals_import_progress[user_id]
    assert progress["status"] == "error"
    # A fixed sentence the interface translates, not the exception (#284).
    assert progress["error"] == import_jobs.IMPORT_ERRORS["rejected"]


@pytest.mark.asyncio
async def test_intervals_import_summary_only_when_streams_missing(
    auth_headers, monkeypatch
):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])

    async def fake_fetch_recent_activities(*args, **kwargs):
        return [
            {
                "id": "i-summary",
                "name": "Summary Only Ride",
                "type": "Ride",
                "start_date_local": "2026-06-02T08:00:00",
                "moving_time": 3600,
                "average_watts": 180,
                "icu_weighted_avg_watts": 190,
                "icu_training_load": 42.0,
            }
        ]

    async def fake_fetch_activity_detail(*args, **kwargs):
        return {}

    async def fake_fetch_activity_streams(*args, **kwargs):
        return {}

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_detail", fake_fetch_activity_detail
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_streams", fake_fetch_activity_streams
    )

    await intervals_router.run_intervals_import(
        user_id=user_id,
        api_key="secret",
        athlete_id="0",
        oldest=date(2026, 6, 1),
        newest=date(2026, 6, 7),
        ftp=250,
    )

    async with async_session_maker() as session:
        ride = await session.scalar(
            select(models.RideMetric).where(models.RideMetric.user_id == user_id)
        )

    assert ride is not None
    assert ride.activity_name == "Summary Only Ride"
    assert ride.avg_power_w == 180
    assert ride.normalized_power_w == 190
    # Against the app's FTP, not the 42 from the one stored at the provider
    # (ai-trainer-ops#466).
    assert (ride.tss, ride.tss_source) == (57.8, "power")
    # 190 W of normalized power at an FTP of 250 W, and no more than that to go by.
    assert ride.ride_purpose == "tempo"
    assert ride.classification_confidence == "medium"


@pytest.mark.asyncio
async def test_intervals_import_skips_activity_on_transient_failure(
    auth_headers, monkeypatch
):
    """A transient intervals failure is surfaced in failed_activities, not imported degraded (#352)."""
    from services.intervals_service import IntervalsDataUnavailable

    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])

    async def fake_fetch_recent_activities(*args, **kwargs):
        return [
            {
                "id": "i-transient",
                "name": "Streams down",
                "type": "Ride",
                "start_date_local": "2026-06-02T08:00:00",
                "moving_time": 3600,
            }
        ]

    async def fake_fetch_activity_detail(*args, **kwargs):
        return {}

    async def fake_fetch_activity_streams(*args, **kwargs):
        raise IntervalsDataUnavailable("transient 429")

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_detail", fake_fetch_activity_detail
    )
    monkeypatch.setattr(
        intervals_router, "fetch_activity_streams", fake_fetch_activity_streams
    )

    await intervals_router.run_intervals_import(
        user_id=user_id,
        api_key="secret",
        athlete_id="0",
        oldest=date(2026, 6, 1),
        newest=date(2026, 6, 7),
        ftp=250,
    )

    progress = intervals_router._intervals_import_progress[user_id]
    assert progress["status"] == "done"
    assert progress["imported"] == 0
    assert len(progress["failed_activities"]) == 1
    assert "retry" in progress["failed_activities"][0]["reason"].lower()

    async with async_session_maker() as session:
        ride = await session.scalar(
            select(models.RideMetric).where(models.RideMetric.user_id == user_id)
        )
    assert ride is None  # nothing imported with degraded data


# ---------------------------------------------------------------------------
# Import endpoints: start guard, progress polling, error status (#326)
# ---------------------------------------------------------------------------


async def _seed_intervals_token(user_id: str) -> None:
    async with async_session_maker() as session:
        session.add(
            models.IntervalsToken(
                user_id=user_id, api_key="secret", athlete_id="0", athlete_name="Rider"
            )
        )
        await session.commit()


@pytest.mark.asyncio
async def test_start_intervals_import_starts(client, auth_headers, monkeypatch):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    await _seed_intervals_token(user_id)
    intervals_router._intervals_import_progress.pop(user_id, None)
    monkeypatch.setattr(intervals_router, "run_intervals_import", AsyncMock())

    resp = await client.post("/api/v1/intervals/import-history", headers=auth_headers)
    assert resp.status_code == 202
    assert resp.json()["status"] == "started"
    assert intervals_router._intervals_import_progress[user_id]["status"] == "running"


@pytest.mark.asyncio
async def test_start_intervals_import_already_running(
    client, auth_headers, monkeypatch
):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    await _seed_intervals_token(user_id)
    intervals_router._intervals_import_progress[user_id] = {"status": "running"}
    monkeypatch.setattr(intervals_router, "run_intervals_import", AsyncMock())

    resp = await client.post("/api/v1/intervals/import-history", headers=auth_headers)
    assert resp.status_code == 202
    assert resp.json()["status"] == "already_running"


@pytest.mark.asyncio
async def test_get_intervals_import_progress_reports_status_then_idle(
    client, auth_headers
):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    intervals_router._intervals_import_progress[user_id] = (
        intervals_router.mark_finished(
            {
                "status": "done",
                "total": 1,
                "processed": 1,
                "imported": 1,
                "skipped": 0,
                "failed_activities": [],
                "error": "",
            }
        )
    )

    resp = await client.get("/api/v1/intervals/import-progress", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "done"

    intervals_router._intervals_import_progress.pop(user_id, None)
    idle = await client.get("/api/v1/intervals/import-progress", headers=auth_headers)
    assert idle.json()["status"] == "idle"


@pytest.mark.asyncio
async def test_intervals_import_api_error_sets_error(auth_headers, monkeypatch):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])

    async def fake_fetch_recent_activities(*args, **kwargs):
        raise IntervalsAPIError("Intervals.icu list error 500")

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )
    await intervals_router.run_intervals_import(
        user_id=user_id,
        api_key="k",
        athlete_id="0",
        oldest=date(2026, 6, 1),
        newest=date(2026, 6, 7),
        ftp=250,
    )

    progress = intervals_router._intervals_import_progress[user_id]
    assert progress["status"] == "error"
    assert progress["error"] == import_jobs.IMPORT_ERRORS["unavailable"]
    assert "finished_at" in progress


@pytest.mark.asyncio
async def test_intervals_import_generic_error_sets_error(auth_headers, monkeypatch):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])

    async def fake_fetch_recent_activities(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(
        intervals_router, "fetch_recent_activities", fake_fetch_recent_activities
    )
    await intervals_router.run_intervals_import(
        user_id=user_id,
        api_key="k",
        athlete_id="0",
        oldest=date(2026, 6, 1),
        newest=date(2026, 6, 7),
        ftp=250,
    )

    progress = intervals_router._intervals_import_progress[user_id]
    assert progress["status"] == "error"
    # The exception stays in the log; the athlete reads a fixed sentence (#284).
    assert progress["error"] == import_jobs.IMPORT_ERRORS["failed"]
    assert "finished_at" in progress


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (IntervalsAuthError("rejected"), 403),  # not 401: that signs the athlete out
        (IntervalsAPIError("list error 503"), 502),
        (httpx.ConnectError("unreachable"), 502),
    ],
)
async def test_a_rejected_key_and_an_outage_are_told_apart(
    client, auth_headers, monkeypatch, failure, status
):
    # ai-trainer-ops#88: the connect form tells the athlete to re-copy the key
    # only when intervals.icu actually refused it.
    async def failing_fetch(*_args, **_kwargs):
        raise failure

    monkeypatch.setattr(intervals_router, "fetch_recent_activities", failing_fetch)
    await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "secret", "athleteId": "0"},
    )

    response = await client.get("/api/v1/intervals/activities", headers=auth_headers)

    assert response.status_code == status


@pytest.mark.asyncio
async def test_the_check_counts_usable_rides_and_rides_withheld_from_strava(
    client, auth_headers, monkeypatch
):
    """A working key with only Strava rides behind it reaches nothing; the
    check says so instead of "the key works" (owner, 2026-10-21)."""

    async def listing(*_args, **_kwargs):
        return [{"id": 1}], 3

    monkeypatch.setattr(intervals_router, "fetch_activity_listing", listing)
    await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "secret", "athleteId": "0"},
    )

    response = await client.get("/api/v1/intervals/check", headers=auth_headers)

    assert response.status_code == 200
    assert response.json() == {"usable": 1, "fromStrava": 3}


@pytest.mark.asyncio
async def test_the_check_needs_a_connection(client, auth_headers):
    response = await client.get("/api/v1/intervals/check", headers=auth_headers)
    assert response.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("failure", "status"),
    [
        (IntervalsAuthError("rejected"), 403),
        (IntervalsAPIError("list error 503"), 502),
        (httpx.ConnectError("unreachable"), 502),
    ],
)
async def test_the_check_tells_a_rejected_key_from_an_outage(
    client, auth_headers, monkeypatch, failure, status
):
    async def failing(*_args, **_kwargs):
        raise failure

    # Saved while intervals.icu still took the key; it fails the check after.
    await client.put(
        "/api/v1/intervals/connection",
        headers=auth_headers,
        json={"apiKey": "secret", "athleteId": "0"},
    )
    monkeypatch.setattr(intervals_router, "fetch_activity_listing", failing)

    response = await client.get("/api/v1/intervals/check", headers=auth_headers)

    assert response.status_code == status
