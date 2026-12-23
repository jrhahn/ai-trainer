"""Strava rides stored as "cycling" get the type their default name states.

ai-trainer-ops#405. No provider is asked and no model: a call to either fails the
test.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import crud
import models
from domain import power_correction as pc
from domain.activity_identity import sport_type_in_strava_default_name
from routers import strava as strava_router
from services import (
    activity_sync,
    ai_service,
    athlete_model_inference,
    metrics_service,
    power_correction,
    ride_ingest,
    strava_service,
)
from services import ride_type_repair as repair
from services.analysis import compute_ride_tss
from services.dates import app_today
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

NOW = datetime.now(timezone.utc)
TODAY = app_today(NOW)
FTP = 280
DEFAULT_NAME = "Morning Mountain Bike Ride"


@pytest.fixture(autouse=True)
def _nobody_is_asked(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the repair by name must ask nobody")

    monkeypatch.setattr(ai_service, "get_provider", refuse)
    monkeypatch.setattr(repair, "fetch_recent_activities", refuse)
    monkeypatch.setattr(strava_service.httpx, "AsyncClient", refuse)
    repair.BACKOFF.clear()
    yield
    repair.BACKOFF.clear()


async def _athlete(email: str) -> str:
    """An athlete without any connection: the names are already stored."""
    return await create_user_row(email, [], is_onboarded=True, current_ftp=FTP)


async def _ride(user_id: str, number: int, name: str | None, **fields) -> None:
    values = dict(
        strava_activity_id=number,
        activity_source="strava",
        external_activity_id=str(number),
        activity_date=(TODAY - timedelta(days=number)).isoformat(),
        activity_name=name,
        sport_type="cycling",
        duration_seconds=3600,
        avg_power_w=200,
        normalized_power_w=236,
        tss=compute_ride_tss(3600, 236, FTP),
        tss_source="power",
        ftp_used=FTP,
        perf_signals={"power_curve": {"1200": 260}},
    )
    async with TestSessionLocal() as db:
        await crud.upsert_ride_metric(db, user_id, **{**values, **fields})
        await db.commit()


async def _rows(user_id: str) -> dict[int, models.RideMetric]:
    async with TestSessionLocal() as db:
        rows = await crud.get_all_ride_metrics_ordered(db, user_id)
        return {row.strava_activity_id: row for row in rows}


async def _correct(user_id: str, kind: str) -> None:
    async with TestSessionLocal() as db:
        await crud.create_power_meter_correction(
            db,
            user_id,
            ride_kind=kind,
            start_date=None,
            end_date=TODAY.isoformat(),
            deviation_pct=18.0,
        )
        user = await crud.get_user_by_id(db, user_id)
        await power_correction.apply_power_corrections(db, user, quiet=True)
        await db.commit()


async def _run(now: datetime = NOW) -> repair.RepairResult:
    return await repair.run_ride_type_repair(TestSessionLocal, now=now)


def _counts(result: repair.RepairResult) -> tuple[int, int, int]:
    return result.strava_repaired, result.strava_left, result.strava_failed


# -- The name -----------------------------------------------------------------


@pytest.mark.parametrize("part", ["Morning", "Lunch", "Afternoon", "Evening", "Night"])
def test_stravas_own_name_states_the_type(part):
    name = f"{part} Mountain Bike Ride"
    assert sport_type_in_strava_default_name(name) == "MountainBikeRide"


@pytest.mark.parametrize(
    "name",
    [
        None,
        "",
        "Morning Ride",
        "Mountain Bike Ride",
        "morning mountain bike ride",
        "Morning Mountain Bike Ride ",
        "Morning Mountain Bike Ride with Kim",
        "Epic Morning Mountain Bike Ride",
        "Early Mountain Bike Ride",
        "Mountainbike-Fahrt am Morgen",
        "FIT Cycling 2026-05-01",
    ],
)
def test_any_other_name_states_nothing(name):
    assert sport_type_in_strava_default_name(name) is None


# -- Stored rides -------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_default_name_gives_the_type_back_and_the_rest_is_counted(caplog):
    user_id = await _athlete("strava-type@example.com")
    await _ride(user_id, 1, DEFAULT_NAME, source_metadata={"strava_activity_id": 1})
    await _ride(user_id, 2, "Mountain bike with Kim", source_metadata={"a": 1})
    await _ride(user_id, 3, None)
    before = await _rows(user_id)

    with caplog.at_level("INFO", logger=repair.__name__):
        result = await _run()

    assert _counts(result) == (1, 2, 0)
    assert "repaired=1 left=2 failed=0" in caplog.text
    rows = await _rows(user_id)
    assert [rows[n].sport_type for n in (1, 2, 3)] == [
        "MountainBikeRide",
        "cycling",
        "cycling",
    ]
    assert rows[1].source_metadata == {"strava_activity_id": 1}
    mark = {repair.REPAIR_KEY: repair.NO_TYPE_IN_NAME}
    assert rows[2].source_metadata == {"a": 1, **mark}
    assert rows[3].source_metadata == mark
    for number, row in rows.items():
        for column in ("avg_power_w", "normalized_power_w", "tss", "perf_signals"):
            assert getattr(row, column) == getattr(before[number], column)

    assert _counts(await _run()) == (0, 0, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [
        {"activity_source": "fit"},
        {"activity_source": "logged"},
        {"sport_type": "Ride"},
        {"sport_type": "GravelRide"},
    ],
)
async def test_uploaded_typed_in_and_typed_rides_are_never_touched(fields):
    user_id = await _athlete("strava-others@example.com")
    await _ride(user_id, 1, DEFAULT_NAME, **fields)
    # Beside a ride of the same athlete that is repaired.
    await _ride(user_id, 2, DEFAULT_NAME)
    await _correct(user_id, pc.RIDE_KIND_MOUNTAIN_BIKE)
    before = (await _rows(user_id))[1]
    assert _counts(await _run()) == (1, 0, 0)
    row = (await _rows(user_id))[1]
    assert row.sport_type == fields.get("sport_type", "cycling")
    for column in ("source_metadata", "power_correction", "normalized_power_w", "tss"):
        assert getattr(row, column) == getattr(before, column)


@pytest.mark.asyncio
async def test_an_average_that_equals_the_np_is_left_alone():
    user_id = await _athlete("strava-average@example.com")
    await _ride(user_id, 1, DEFAULT_NAME, avg_power_w=236)
    await _run()
    row = (await _rows(user_id))[1]
    assert (row.sport_type, row.avg_power_w) == ("MountainBikeRide", 236)


@pytest.mark.asyncio
async def test_the_names_are_read_while_intervals_icu_is_backed_off():
    user_id = await _athlete("strava-backoff@example.com")
    await _ride(user_id, 1, DEFAULT_NAME)
    repair.BACKOFF.hit(NOW)
    result = await _run()
    assert result.skipped_for_backoff and result.strava_repaired == 1


# -- What follows -------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_mountain_bike_correction_applies_once_and_quietly(monkeypatch):
    user_id = await _athlete("strava-mtb@example.com")
    for number in (1, 2):
        await _ride(user_id, number, DEFAULT_NAME)
    await _ride(user_id, 3, "Home loop")
    await _correct(user_id, pc.RIDE_KIND_MOUNTAIN_BIKE)
    assert all(row.power_correction is None for row in (await _rows(user_id)).values())
    async with TestSessionLocal() as db:
        db.add(
            models.RiderAssessment(
                user_id=user_id,
                rider_type="allrounder",
                last_ride_feedback="Good.",
                login_summary="Six weeks.",
            )
        )
        await db.commit()
    calls: list[str] = []
    replay = metrics_service.replay_load_chain

    def counted_replay(rows):
        calls.append("chain")
        return replay(rows)

    async def counted_model(*_args, **_kwargs):
        calls.append("ftp")

    monkeypatch.setattr(metrics_service, "replay_load_chain", counted_replay)
    monkeypatch.setattr(
        athlete_model_inference, "refresh_performance_model", counted_model
    )

    assert _counts(await _run()) == (2, 1, 0)

    assert calls == ["chain", "ftp"]
    rows = await _rows(user_id)
    for number in (1, 2):
        row = rows[number]
        assert (row.normalized_power_w, row.avg_power_w) == (200, 169)
        assert row.perf_signals["power_curve"] == {"1200": 220}
        assert row.tss == compute_ride_tss(3600, 236 / 1.18, FTP)
        assert row.power_correction["raw"]["normalized_power_w"] == 236
    assert (rows[3].normalized_power_w, rows[3].power_correction) == (236, None)
    assert rows[1].ctl_after > 0
    async with TestSessionLocal() as db:
        assessment = await crud.get_rider_assessment(db, user_id)
        assert assessment.last_ride_feedback == "Good."
        assert assessment.login_summary == "Six weeks."

    assert _counts(await _run()) == (0, 0, 0)
    assert calls == ["chain", "ftp"]


@pytest.mark.asyncio
async def test_a_correction_for_other_bikes_is_undone():
    user_id = await _athlete("strava-undo@example.com")
    await _ride(user_id, 1, DEFAULT_NAME)
    await _correct(user_id, pc.RIDE_KIND_OTHER_BIKE)
    assert (await _rows(user_id))[1].normalized_power_w == 200
    await _run()
    row = (await _rows(user_id))[1]
    assert (row.normalized_power_w, row.avg_power_w) == (236, 200)
    assert row.power_correction is None


@pytest.mark.asyncio
async def test_a_failing_write_is_undone_given_up_and_stops_nobody_else(monkeypatch):
    broken = await _athlete("strava-broken@example.com")
    fine = await _athlete("strava-fine@example.com")
    for user_id in (broken, fine):
        await _ride(user_id, 1, DEFAULT_NAME)
    apply = power_correction.apply_power_corrections
    tried: list[str] = []

    async def failing(db, user, **kwargs):
        tried.append(user.id)
        if user.id == broken:
            raise RuntimeError("no")
        return await apply(db, user, **kwargs)

    monkeypatch.setattr(power_correction, "apply_power_corrections", failing)
    assert _counts(await _run()) == (1, 0, 1)
    assert (await _rows(fine))[1].sport_type == "MountainBikeRide"

    # Once a day, on three days; the ride is counted as left when it is given up.
    assert _counts(await _run(NOW + timedelta(minutes=1))) == (0, 0, 0)
    assert _counts(await _run(NOW + timedelta(days=1))) == (0, 0, 1)
    assert _counts(await _run(NOW + timedelta(days=2))) == (0, 1, 1)
    assert _counts(await _run(NOW + timedelta(days=3))) == (0, 0, 0)
    assert tried.count(broken) == repair.MAX_ATTEMPTS
    row = (await _rows(broken))[1]
    assert (row.sport_type, row.power_correction) == ("cycling", None)
    assert row.source_metadata == {repair.REPAIR_KEY: repair.GAVE_UP}


# -- New rides ----------------------------------------------------------------

_LISTED = {
    "id": 101,
    "name": "Trail day",
    "type": "Ride",
    "sport_type": "MountainBikeRide",
    "distance": 20000.0,
    "moving_time": 3600,
    "elapsed_time": 3700,
    "total_elevation_gain": 400.0,
    "start_date": f"{TODAY}T08:00:00Z",
    "start_date_local": f"{TODAY}T10:00:00",
}


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ({}, "MountainBikeRide"),
        ({"sport_type": None}, "Ride"),
        ({"sport_type": "GravelRide"}, "GravelRide"),
    ],
)
def test_the_sync_stores_stravas_type(given, stored):
    imported = activity_sync._strava_activity_to_imported_activity(
        {**_LISTED, **given}, {}, {}
    )
    assert imported.sport_type == stored


@pytest.mark.asyncio
async def test_the_activity_list_stores_stravas_type(client, auth_headers, monkeypatch):
    stored: list[dict] = []

    async def analyse(*_args, **_kwargs):
        return {
            "estimatedFTP": None,
            "riderType": "allrounder",
            "notes": "n",
            "rideInsights": "i",
            "lastRideFeedback": "f",
            "loginSummary": "s",
            "planUpdates": [],
        }

    async def ingest(_db, _user, rides, **_kwargs):
        stored.extend(rides)
        return ride_ingest.IngestResult()

    monkeypatch.setattr(ai_service, "analyse_strava_activities", analyse)
    monkeypatch.setattr(ride_ingest, "ingest_rides", ingest)
    response = await client.post(
        "/api/v1/ai/analyse-activities",
        headers=auth_headers,
        json={"source": "strava", "activities": [_LISTED]},
    )
    assert response.status_code == 200, response.text
    assert [ride["sport_type"] for ride in stored] == ["MountainBikeRide"]


@pytest.mark.asyncio
async def test_the_history_import_stores_stravas_type(monkeypatch):
    user_id = await _athlete("strava-history@example.com")

    class _Resp:
        is_success = True
        status_code = 200

        def __init__(self, data):
            self._data = data

        def json(self):
            return self._data

    async def answer(_client, url, **kwargs):
        if url.endswith("/streams"):
            return _Resp({})
        return _Resp([_LISTED] if kwargs["params"]["page"] == 1 else [])

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    async def no_weather(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(strava_router.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(strava_router, "_get_with_retry", answer)
    monkeypatch.setattr(strava_router, "enrich_activity_weather", no_weather)
    monkeypatch.setattr(strava_router, "async_session_maker", TestSessionLocal)

    await strava_router._run_import_background(
        user_id=user_id, access_token="tok", ftp=float(FTP), after_ts=0
    )

    assert (await _rows(user_id))[101].sport_type == "MountainBikeRide"
