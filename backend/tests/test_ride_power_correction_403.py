"""A power correction on one ride, which wins over the periods (ai-trainer-ops#403).

The formula, the recompute and what follows it are #399's and are tested in
``test_power_meter_correction_399``. Here: which rule wins, that the choice
outlives everything that writes the row again, and that it is applied once.
"""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path

import pytest
import pytest_asyncio
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

import crud
import models
import schemas
from domain import efficiency_factor as ef
from domain import power_correction as pc
from routers import strava as strava_router
from services import (
    athlete_model_inference,
    duplicate_ride_repair,
    metrics_service,
    power_correction,
    ride_ingest,
    ride_type_repair,
)
from services.analysis import compute_ride_tss
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row
from tests.test_power_meter_correction_399 import (
    FTP,
    _add_correction,
    _async_none,
    _ride_input,
    _stored_ride,
)
from tests.test_strava import DummyResponse, ImportFlowHttpClient

ON = "2026-07-01"
PERIOD = pc.CorrectionPeriod(pc.RIDE_KIND_MOUNTAIN_BIKE, None, date(2026, 7, 10), 18.0)
URL = "/api/v1/users/me/ride-power-correction"
PERIODS_URL = "/api/v1/users/me/power-corrections"
PERIOD_BODY = {"rideKind": "mountain_bike", "endDate": "2026-07-10", "deviationPct": 18}


# -- Which rule wins ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("choice", "expected"), [(None, 18.0), (5.0, 5.0), (-5.0, -5.0), (0.0, None)]
)
def test_the_choice_on_the_ride_wins_over_the_period(choice, expected):
    assert (
        pc.deviation_for(
            [PERIOD],
            sport_type="MountainBikeRide",
            activity_date=ON,
            ride_choice=choice,
        )
        == expected
    )


def test_a_choice_needs_no_period_and_reaches_only_metered_bike_rides():
    def deviation(sport, source="strava"):
        return pc.deviation_for(
            [],
            sport_type=sport,
            activity_date=ON,
            activity_source=source,
            ride_choice=5.0,
        )

    assert deviation("Ride") == 5.0
    assert deviation("Run") is None
    assert deviation("Ride", pc.LOGGED_SOURCE) is None


# -- The endpoint -------------------------------------------------------------------


@pytest_asyncio.fixture
async def rider(client, auth_headers) -> str:
    async with TestSessionLocal() as session:
        user = await crud.get_user_by_email(session, "rider@example.com")
        user.current_ftp = FTP
        await _stored_ride(session, user.id, 1, ON)
        await _stored_ride(session, user.id, 2, "2026-07-02")
        await _stored_ride(session, user.id, 3, "2026-07-20", sport="Ride")
        await session.commit()
        return user.id


async def _rows(user_id: str) -> dict[int, models.RideMetric]:
    async with TestSessionLocal() as session:
        rows = await crud.get_all_ride_metrics_ordered(session, user_id)
        return {row.strava_activity_id: row for row in rows}


async def _nps(user_id: str) -> dict[int, int]:
    return {n: row.normalized_power_w for n, row in (await _rows(user_id)).items()}


@pytest.mark.asyncio
async def test_a_choice_is_set_changed_and_removed(client, auth_headers, rider):
    async def choose(body: dict) -> dict:
        response = await client.put(f"{URL}/1", json=body, headers=auth_headers)
        assert response.status_code == 200, response.text
        return response.json()

    created = await client.post(PERIODS_URL, json=PERIOD_BODY, headers=auth_headers)
    assert created.status_code == 201
    assert await _nps(rider) == {1: 254, 2: 254, 3: 300}

    own = await choose({"rule": "ride", "deviationPct": -10})
    # From the measured 300 W, not from the 254 W the period had made of it.
    assert (own["recomputedRides"], await _nps(rider)) == (1, {1: 333, 2: 254, 3: 300})
    assert own["ride"]["powerCorrectionRule"] == "ride"
    assert own["ride"]["powerCorrection"] == {
        "deviationPct": -10.0,
        "rawAvgPowerW": 280,
        "rawNormalizedPowerW": 300,
    }
    assert "powerDeviationChoicePct" not in own["ride"]

    # The same again changes nothing: applied once.
    assert (await choose({"rule": "ride", "deviationPct": -10}))["recomputedRides"] == 0

    off = await choose({"rule": "off"})
    assert (off["ride"]["powerCorrectionRule"], off["ride"]["powerCorrection"]) == (
        "off",
        None,
    )
    assert await _nps(rider) == {1: 300, 2: 254, 3: 300}

    back = await choose({"rule": "period"})
    assert back["ride"]["powerCorrectionRule"] == "period"
    assert await _nps(rider) == {1: 254, 2: 254, 3: 300}


@pytest.mark.asyncio
async def test_editing_or_deleting_a_period_leaves_the_choices_alone(
    client, auth_headers, rider
):
    for number, body in (
        (1, {"rule": "ride", "deviationPct": 10}),
        (2, {"rule": "off"}),
    ):
        await client.put(f"{URL}/{number}", json=body, headers=auth_headers)

    created = await client.post(PERIODS_URL, json=PERIOD_BODY, headers=auth_headers)
    assert created.json()["recomputedRides"] == 0
    entry = created.json()["corrections"][0]["id"]
    edited = await client.put(
        f"{PERIODS_URL}/{entry}",
        json={**PERIOD_BODY, "deviationPct": 30},
        headers=auth_headers,
    )
    assert edited.json()["recomputedRides"] == 0
    await client.delete(f"{PERIODS_URL}/{entry}", headers=auth_headers)

    assert await _nps(rider) == {1: 273, 2: 300, 3: 300}


@pytest.mark.asyncio
async def test_load_fitness_ftp_and_ef_follow_once(
    client, auth_headers, rider, monkeypatch
):
    before = await _rows(rider)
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

    await client.put(
        f"{URL}/1", json={"rule": "ride", "deviationPct": 18}, headers=auth_headers
    )

    assert calls == ["chain", "ftp"]
    after = await _rows(rider)
    assert after[1].tss == pytest.approx(compute_ride_tss(3600, 300 / 1.18, FTP))
    # What the FTP estimate reads.
    assert after[1].perf_signals["power_curve"] == {"5": 322, "20": 271}
    # The rides after it keep their load; their fitness follows the chain.
    assert after[2].tss == before[2].tss
    assert after[2].ctl_after < before[1].tss
    assert after[2].atl_after != before[2].atl_after


@pytest.mark.asyncio
@pytest.mark.parametrize("measured_later", [True, False])
async def test_the_efficiency_factor_follows_the_choice(
    client, auth_headers, rider, measured_later
):
    """Also where the ride's stream was measured by the backfill, as measured."""
    async with TestSessionLocal() as session:
        row = await _stored_ride(
            session, rider, 7, ON, sport="Ride", np_w=187, avg_w=185
        )
        await _add_correction(session, rider, ride_kind=pc.RIDE_KIND_OTHER_BIKE)
        if measured_later:
            row.hr_quality = {
                ef.HR_COVERAGE_KEY: 1.0,
                ef.HR_SPIKE_SHARE_KEY: 0.0,
                ef.HR_VALID_AVG_KEY: 140.0,
                pc.STREAM_NP_KEY: 187.0,
                pc.STREAM_AVG_KEY: 185.0,
            }
            row.perf_signals = None
        await session.commit()

    for body, true_np in (
        ({"rule": "ride", "deviationPct": 10}, 187 / 1.1),
        ({"rule": "off"}, 187),
        ({"rule": "period"}, 187 / 1.18),
    ):
        response = await client.put(f"{URL}/7", json=body, headers=auth_headers)
        assert response.json()["recomputedRides"] >= 1
        row = (await _rows(rider))[7]
        assert ef.comparable_ride_ef(row) == pytest.approx(true_np / 140, abs=5e-3)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {"rule": "ride"},
        {"rule": "ride", "deviationPct": 0},
        {"rule": "ride", "deviationPct": -50},
        {"rule": "ride", "deviationPct": 101},
        {"rule": "off", "deviationPct": 5},
        {"rule": "always"},
        {},
    ],
)
async def test_a_choice_that_means_nothing_is_refused(
    client, auth_headers, rider, body
):
    response = await client.put(f"{URL}/1", json=body, headers=auth_headers)
    assert response.status_code == 422
    assert (await _rows(rider))[1].power_deviation_choice_pct is None


@pytest.mark.asyncio
async def test_only_a_recorded_bike_ride_with_power_takes_a_choice(
    client, auth_headers, rider
):
    async with TestSessionLocal() as session:
        await _stored_ride(session, rider, 4, "2026-06-01", sport="Run")
        await _stored_ride(session, rider, 5, "2026-06-02", source=pc.LOGGED_SOURCE)
        no_power = await _stored_ride(session, rider, 6, "2026-06-03")
        no_power.avg_power_w = no_power.normalized_power_w = None
        await session.commit()

    for number in (4, 5, 6):
        response = await client.put(
            f"{URL}/{number}", json={"rule": "off"}, headers=auth_headers
        )
        assert response.status_code == 409, number
        sent = schemas.RideMetricSchema.model_validate(
            (await _rows(rider))[number], from_attributes=True
        )
        assert (sent.power_correctable, sent.power_correction_rule) == (False, None)
        # Taking a choice back is always possible.
        response = await client.put(
            f"{URL}/{number}", json={"rule": "period"}, headers=auth_headers
        )
        assert response.status_code == 200


@pytest.mark.asyncio
async def test_someone_elses_ride_is_not_found(client, auth_headers, rider):
    other = await create_user_row("not-the-rider@example.com", [])
    async with TestSessionLocal() as session:
        await _stored_ride(session, other, 77, ON)
        await session.commit()

    response = await client.put(
        f"{URL}/77",
        json={"rule": "off", "externalActivityId": "77"},
        headers=auth_headers,
    )

    assert response.status_code == 404
    assert (await _rows(other))[77].power_deviation_choice_pct is None
    assert (await client.put(f"{URL}/1", json={"rule": "off"})).status_code == 401


# -- What writes the row again --------------------------------------------------------


async def _choose(user_id: str, number: int, pct: float | None) -> None:
    async with TestSessionLocal() as session:
        user = await crud.get_user_by_id(session, user_id)
        row = await crud.get_ride_metric_by_strava_id(session, user_id, number)
        row.power_deviation_choice_pct = pct
        await session.flush()
        await power_correction.apply_power_corrections(session, user, quiet=True)
        await session.commit()


async def _ingest(user_id: str, *rides: dict) -> None:
    async with TestSessionLocal() as session:
        user = await crud.get_user_by_id(session, user_id)
        await ride_ingest.ingest_rides(
            session, user, list(rides), ftp=FTP, policy=ride_ingest.FIT_UPLOAD
        )
        await session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("period", [True, False])
@pytest.mark.parametrize(("choice", "np_w"), [(10.0, 273), (0.0, 300)])
async def test_a_choice_survives_a_reimport_and_is_applied_once(
    monkeypatch, period, choice, np_w
):
    monkeypatch.setattr(ride_ingest.rides_pipeline, "notify_changed", _async_none)
    user_id = await create_user_row("again@example.com", [], current_ftp=FTP)
    if period:
        async with TestSessionLocal() as session:
            await _add_correction(session, user_id)
            await session.commit()
    await _ingest(user_id, _ride_input(1, ON))
    await _choose(user_id, 1, choice)
    first = (await _rows(user_id))[1]

    again = _ride_input(1, ON)
    await _ingest(user_id, again, _ride_input(2, ON, sport="Ride"))

    row = (await _rows(user_id))[1]
    assert row.power_deviation_choice_pct == choice
    assert row.normalized_power_w == first.normalized_power_w == np_w
    assert row.tss == pytest.approx(first.tss, abs=0.2)
    assert (row.power_correction is None) == (choice == 0.0)
    # The review of the ride reads its watts by the same rule.
    assert again["streams"]["watts"]["data"][0] == pytest.approx(
        300 / (1 + choice / 100)
    )
    # The other ride has no choice and no period.
    assert (await _rows(user_id))[2].normalized_power_w == 300


@pytest.mark.asyncio
async def test_a_reimport_under_another_providers_id_finds_the_choice(monkeypatch):
    """The same recording from a second source is written to the row found by its
    start, and priced by the choice made there."""
    monkeypatch.setattr(ride_ingest.rides_pipeline, "notify_changed", _async_none)
    user_id = await create_user_row("two-sources@example.com", [], current_ftp=FTP)
    start = {"activity_start_datetime": f"{ON}T08:00:00", "activity_name": "Loop"}
    await _ingest(user_id, {**_ride_input(1, ON), **start})
    await _choose(user_id, 1, 10.0)

    await _ingest(
        user_id,
        {
            **_ride_input(2, ON),
            **start,
            "activity_source": "intervals",
            "external_activity_id": "i2",
        },
    )

    [row] = (await _rows(user_id)).values()
    assert (row.normalized_power_w, row.power_deviation_choice_pct) == (273, 10.0)


class _RideWithPower(ImportFlowHttpClient):
    async def get(self, url, params=None, headers=None):
        if "/activities/222/streams" in url:
            return DummyResponse(200, _ride_input(222, ON, watts=200.0)["streams"])
        return await super().get(url, params=params, headers=headers)


@pytest.mark.asyncio
async def test_an_import_that_replaces_every_ride_keeps_the_choice(monkeypatch):
    monkeypatch.setattr(strava_router.httpx, "AsyncClient", _RideWithPower)
    user_id = await create_user_row("replaced@example.com", [], current_ftp=FTP)

    async def replace_all() -> dict[int, models.RideMetric]:
        await strava_router._run_import_background(
            user_id=user_id,
            access_token="tok",
            ftp=float(FTP),
            after_ts=0,
            replace_existing=True,
        )
        return await _rows(user_id)

    first = (await replace_all())[222]
    assert first.normalized_power_w == 200
    await _choose(user_id, 222, 25.0)

    rows = await replace_all()

    assert rows[222].id != first.id
    assert rows[222].power_deviation_choice_pct == 25.0
    assert rows[222].normalized_power_w == 160
    assert rows[111].power_deviation_choice_pct is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("choice", "np_w"), [(10.0, 273), (0.0, 300)])
async def test_a_retyped_ride_keeps_the_choice(choice, np_w):
    """The type repair decides the corrections again: the period for mountain
    bikes now covers the ride, and the choice still wins."""
    user_id = await create_user_row("retyped@example.com", [], current_ftp=FTP)
    async with TestSessionLocal() as session:
        for number in (1, 2):
            row = await _stored_ride(session, user_id, number, ON, sport="cycling")
            row.activity_name = "Morning Mountain Bike Ride"
        await _add_correction(session, user_id)
        await session.commit()
    await _choose(user_id, 1, choice)

    await ride_type_repair.run_ride_type_repair(TestSessionLocal)

    rows = await _rows(user_id)
    assert {row.sport_type for row in rows.values()} == {"MountainBikeRide"}
    assert {n: r.normalized_power_w for n, r in rows.items()} == {1: np_w, 2: 254}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("on_kept", "on_copy", "stays", "np_w"),
    [(None, 10.0, 10.0, 273), (None, 0.0, 0.0, 300), (5.0, 10.0, 5.0, 286)],
)
async def test_merging_a_duplicate_carries_the_choice_over(
    on_kept, on_copy, stays, np_w
):
    from tests.test_duplicate_rides_404 import ICU, ICU_NUMBER, ROUNDED

    user_id = await create_user_row("merged@example.com", [], current_ftp=FTP)
    async with TestSessionLocal() as session:
        # Two rows of one ride cannot come in any more; the old ones were stored
        # directly.
        await _add_correction(session, user_id)
        for number, external, choice in (
            (ICU_NUMBER, ICU, on_kept),
            (ROUNDED, str(ROUNDED), on_copy),
        ):
            session.add(
                models.RideMetric(
                    user_id=user_id,
                    strava_activity_id=number,
                    external_activity_id=external,
                    activity_source="intervals",
                    activity_date=ON,
                    sport_type="MountainBikeRide",
                    duration_seconds=3600,
                    avg_power_w=280,
                    normalized_power_w=300,
                    tss=compute_ride_tss(3600, 300, FTP),
                    tss_source="power",
                    ftp_used=FTP,
                    power_deviation_choice_pct=choice,
                )
            )
        await session.flush()
        user = await crud.get_user_by_id(session, user_id)
        await power_correction.apply_power_corrections(session, user, quiet=True)
        await session.commit()

    result = await duplicate_ride_repair.run_duplicate_ride_repair(TestSessionLocal)

    assert (result.merged, result.failed) == (1, 0)
    [row] = (await _rows(user_id)).values()
    assert (row.power_deviation_choice_pct, row.normalized_power_w) == (stays, np_w)
    assert row.tss == pytest.approx(
        compute_ride_tss(3600, 300 / (1 + stays / 100), FTP)
    )
    # The chain was replayed after the ride was derived again.
    assert row.ctl_after == pytest.approx(row.tss / 42, rel=0.05)


# -- The migration ---------------------------------------------------------------------


def test_the_migration_goes_up_twice_and_down(tmp_path):
    path = (
        Path(__file__).parent.parent
        / "alembic"
        / "versions"
        / "20261222_000003_ride_power_choice_and_equipment.py"
    )
    spec = importlib.util.spec_from_file_location("_ride_power_choice", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'rides.db'}")

    def run(direction: str) -> set[str]:
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(migration, direction)()
        return {c["name"] for c in sa.inspect(engine).get_columns("ride_metrics")}

    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE ride_metrics (id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(sa.text("INSERT INTO ride_metrics (id) VALUES ('a')"))
    new = {"power_deviation_choice_pct", "equipment"}
    assert run("upgrade") == run("upgrade") == {"id", *new}
    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT * FROM ride_metrics")).all() == [
            ("a", None, None)
        ]
    assert run("downgrade") == run("downgrade") == {"id"}
