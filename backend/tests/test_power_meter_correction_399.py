"""A power meter that read wrong for a period, corrected (ai-trainer-ops#399)."""

from __future__ import annotations

import copy
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
import pytest_asyncio

import crud
import models
from domain import efficiency_factor as ef
from domain import power_correction as pc
from domain.activity_identity import is_bike_ride, is_mountain_bike_ride
from services import athlete_model_inference, metrics_service, ride_ingest
from services import power_correction
from services.analysis import compute_ride_tss
from services.dates import app_today
from tests.conftest import TestSessionLocal

FTP = 250
PERIOD_END = date(2026, 7, 10)


@pytest_asyncio.fixture
async def athlete(db):
    """The athlete as a request sees them: relationships loaded, so the
    last-ride feedback can read their assessment."""
    created = await crud.create_user(
        db, email="power-meter@example.com", name="Rider", hashed_password="x"
    )
    return await crud.get_user_by_id(db, created.id)


def _period(
    kind: str = pc.RIDE_KIND_MOUNTAIN_BIKE,
    start: date | None = None,
    end: date = PERIOD_END,
    pct: float = 18.0,
) -> pc.CorrectionPeriod:
    return pc.CorrectionPeriod(kind, start, end, pct)


# -- The formula ------------------------------------------------------------------


def test_true_power_divides_by_one_plus_the_deviation():
    # 18 % too much: 300 W measured is 300 / 1.18, not 300 × 0.82 = 246 W.
    assert pc.true_power(300, 18) == pytest.approx(254.237, abs=1e-3)
    assert pc.true_watts(300, 18) == 254
    assert pc.true_watts(300, 18) != round(300 * (1 - 0.18))


def test_a_meter_that_read_too_little_has_a_negative_deviation():
    assert pc.true_power(200, -20) == pytest.approx(250.0)


def test_no_deviation_leaves_the_watts_as_measured():
    assert pc.correction_divisor(None) == 1.0
    assert pc.true_watts(287, None) == 287
    assert pc.true_watts(None, 18) is None


@pytest.mark.parametrize(
    ("pct", "valid"),
    [
        (-50.0, False),
        (-49.9, True),
        (-0.5, True),
        (0.0, False),
        (18.0, True),
        (100.0, True),
        (100.1, False),
    ],
)
def test_the_deviation_bounds(pct, valid):
    assert pc.deviation_is_valid(pct) is valid


# -- Which rides a period covers ---------------------------------------------------


@pytest.mark.parametrize(
    ("sport", "kind"),
    [
        ("MountainBikeRide", pc.RIDE_KIND_MOUNTAIN_BIKE),
        ("EMountainBikeRide", pc.RIDE_KIND_MOUNTAIN_BIKE),
        ("mtb", pc.RIDE_KIND_MOUNTAIN_BIKE),
        ("Ride", pc.RIDE_KIND_OTHER_BIKE),
        ("VirtualRide", pc.RIDE_KIND_OTHER_BIKE),
        ("GravelRide", pc.RIDE_KIND_OTHER_BIKE),
        ("cycling", pc.RIDE_KIND_OTHER_BIKE),
        ("Handcycle", pc.RIDE_KIND_OTHER_BIKE),
        ("Run", None),
        ("WeightTraining", None),
        ("Workout", None),
        ("", None),
        (None, None),
    ],
)
def test_the_ride_kind_comes_from_the_stored_sport_type(sport, kind):
    assert pc.ride_kind(sport) == kind


def test_the_identity_helpers_split_mountain_bikes_from_other_bikes():
    assert is_mountain_bike_ride("MountainBikeRide")
    assert not is_mountain_bike_ride("Ride")
    assert is_bike_ride("Ride") and is_bike_ride("MountainBikeRide")
    assert not is_bike_ride("Workout") and not is_bike_ride(None)


@pytest.mark.parametrize(
    ("on", "covered"),
    [
        ("2019-01-01", True),  # an open start reaches back to the first ride
        ("2026-07-09", True),
        ("2026-07-10", True),  # the end date is inclusive
        ("2026-07-10T18:30:00", True),
        ("2026-07-11", False),
        ("not a date", False),
        (None, False),
    ],
)
def test_an_open_start_runs_up_to_and_including_the_end(on, covered):
    deviation = pc.deviation_for(
        [_period()], sport_type="MountainBikeRide", activity_date=on
    )
    assert (deviation == 18.0) is covered
    assert covered or deviation is None


@pytest.mark.parametrize(
    ("on", "covered"),
    [
        ("2026-02-28", False),
        ("2026-03-01", True),
        ("2026-03-31", True),
        ("2026-04-01", False),
    ],
)
def test_a_closed_period_includes_both_ends(on, covered):
    period = _period(start=date(2026, 3, 1), end=date(2026, 3, 31), pct=-5)
    deviation = pc.deviation_for(
        [period], sport_type="MountainBikeRide", activity_date=on
    )
    assert deviation == (-5.0 if covered else None)


def test_a_mountain_bike_period_leaves_the_road_bike_alone():
    periods = [_period()]
    assert (
        pc.deviation_for(periods, sport_type="Ride", activity_date="2026-07-01") is None
    )
    assert (
        pc.deviation_for(periods, sport_type="Run", activity_date="2026-07-01") is None
    )
    road = [_period(kind=pc.RIDE_KIND_OTHER_BIKE, pct=-3)]
    assert pc.deviation_for(road, sport_type="Ride", activity_date="2026-07-01") == -3.0
    assert (
        pc.deviation_for(
            road, sport_type="MountainBikeRide", activity_date="2026-07-01"
        )
        is None
    )


def test_a_session_typed_in_by_hand_is_never_corrected():
    assert (
        pc.deviation_for(
            [_period(kind=pc.RIDE_KIND_OTHER_BIKE)],
            sport_type="cycling",
            activity_date="2026-07-01",
            activity_source=pc.LOGGED_SOURCE,
        )
        is None
    )


def test_periods_overlap_only_for_the_same_kind_of_ride():
    open_start = _period()
    assert pc.periods_overlap(
        open_start, _period(start=date(2026, 7, 10), end=date(2026, 8, 1))
    )
    assert not pc.periods_overlap(
        open_start, _period(start=date(2026, 7, 11), end=date(2026, 8, 1))
    )
    assert pc.periods_overlap(open_start, _period(end=date(2020, 1, 1)))
    assert not pc.periods_overlap(open_start, _period(kind=pc.RIDE_KIND_OTHER_BIKE))


# -- A ride on its way in ------------------------------------------------------------


def _streams(watts: float = 300.0, seconds: int = 3600, hr: float = 140.0) -> dict:
    return {
        "time": {"data": list(range(seconds))},
        "watts": {"data": [watts] * seconds},
        "heartrate": {"data": [hr] * seconds},
    }


def test_the_ride_input_is_corrected_without_changing_the_fetched_stream():
    streams = _streams()
    ride = {
        "streams": streams,
        "_summary_avg_power_w": 280,
        "_summary_np_w": 300,
        "_summary_tss": 100.0,
        "_provider_intervals": [{"avg_power": 354, "duration_secs": 600}, "odd"],
    }
    before = copy.deepcopy(ride)

    updates = pc.corrected_ride_input(ride, 18.0)

    assert ride == before
    assert updates["streams"]["watts"]["data"][0] == pytest.approx(300 / 1.18)
    assert updates["streams"]["time"] is streams["time"]
    assert updates["_summary_avg_power_w"] == pytest.approx(280 / 1.18)
    assert updates["_summary_np_w"] == pytest.approx(300 / 1.18)
    # A power load scales with the square of the watts.
    assert updates["_summary_tss"] == pytest.approx(100 / 1.18**2)
    assert updates["_provider_intervals"][0]["avg_power"] == pytest.approx(300.0)
    assert updates["_provider_intervals"][1] == "odd"


def test_a_ride_without_watts_has_nothing_to_correct():
    assert not pc.ride_input_has_power({"streams": {"heartrate": {"data": [1]}}})
    assert pc.ride_input_has_power({"_summary_np_w": 200})
    assert pc.corrected_ride_input({"streams": {}}, 18.0) == {}


def test_the_interval_block_of_a_summary_is_read_back_at_true_power():
    raw = "Threshold intervals: 3×10 min @ 300 W · TSS 90 · 1h20m"
    intervals = pc.summary_intervals(raw, 18.0)
    assert len(intervals) == 3
    assert intervals[0] == {
        "duration_secs": 600,
        "avg_power": pytest.approx(254.24, abs=0.01),
    }
    assert pc.summary_intervals("Endurance · NP 200 W · TSS 50 · 1h00m", 18.0) == []
    assert pc.summary_intervals(None, 18.0) == []
    assert pc.summary_intervals("Mixed: 0×5 min @ 300 W", 18.0) == []


def _ride_input(
    activity_id: int,
    on: str,
    sport: str = "MountainBikeRide",
    watts: float = 300.0,
) -> dict:
    return {
        "strava_activity_id": activity_id,
        "activity_source": "strava",
        "external_activity_id": str(activity_id),
        "activity_name": f"Ride {activity_id}",
        "activity_date": on,
        "sport_type": sport,
        "duration_seconds": 3600,
        "streams": _streams(watts),
    }


async def _add_correction(db, user_id: str, **kwargs) -> models.PowerMeterCorrection:
    values = dict(
        ride_kind=pc.RIDE_KIND_MOUNTAIN_BIKE,
        start_date=None,
        end_date=PERIOD_END.isoformat(),
        deviation_pct=18.0,
    )
    values.update(kwargs)
    return await crud.create_power_meter_correction(db, user_id, **values)


@pytest.mark.asyncio
async def test_the_ingest_stores_a_covered_ride_at_true_power(db, athlete, monkeypatch):
    monkeypatch.setattr(
        ride_ingest.rides_pipeline, "notify_changed", _async_none, raising=True
    )
    athlete.current_ftp = FTP
    await _add_correction(db, athlete.id)
    mtb = _ride_input(1, "2026-07-01")
    road = _ride_input(2, "2026-07-01", sport="Ride")
    fetched = mtb["streams"]

    await ride_ingest.ingest_rides(
        db, athlete, [mtb, road], ftp=FTP, policy=ride_ingest.FIT_UPLOAD
    )

    rows = {
        r.strava_activity_id: r
        for r in await crud.get_all_ride_metrics_ordered(db, athlete.id)
    }
    corrected, untouched = rows[1], rows[2]
    assert corrected.normalized_power_w == 254
    assert corrected.avg_power_w == 254
    assert corrected.intensity_factor == pytest.approx(300 / 1.18 / FTP, abs=1e-3)
    assert corrected.tss == pytest.approx(
        compute_ride_tss(3600, 300 / 1.18, FTP), abs=0.2
    )
    assert corrected.perf_signals["power_curve"]["20"] == 254
    assert corrected.power_correction["deviation_pct"] == 18.0
    assert corrected.power_correction["raw"]["normalized_power_w"] == 300
    assert corrected.power_correction["raw"]["power_curve"]["20"] == 300
    assert untouched.normalized_power_w == 300
    assert untouched.power_correction is None
    # What reads the rides after the ingest reads true watts; the stream the
    # caller fetched is not changed under it.
    assert mtb["streams"]["watts"]["data"][0] == pytest.approx(300 / 1.18)
    assert fetched["watts"]["data"][0] == 300.0


@pytest.mark.asyncio
async def test_a_ride_stored_again_is_corrected_once(db, athlete, monkeypatch):
    monkeypatch.setattr(ride_ingest.rides_pipeline, "notify_changed", _async_none)
    await _add_correction(db, athlete.id)
    ride = _ride_input(1, "2026-07-01")

    await ride_ingest.ingest_rides(
        db, athlete, [ride], ftp=FTP, policy=ride_ingest.FIT_UPLOAD
    )
    # The same ride dict handed over twice is not corrected twice.
    await ride_ingest.ingest_rides(
        db, athlete, [ride], ftp=FTP, policy=ride_ingest.FIT_UPLOAD
    )
    # A fresh fetch of it is corrected from what was measured.
    await ride_ingest.ingest_rides(
        db,
        athlete,
        [_ride_input(1, "2026-07-01")],
        ftp=FTP,
        policy=ride_ingest.FIT_UPLOAD,
    )

    [row] = await crud.get_all_ride_metrics_ordered(db, athlete.id)
    assert row.normalized_power_w == 254
    assert row.power_correction["raw"]["normalized_power_w"] == 300


@pytest.mark.asyncio
async def test_without_a_correction_the_ingest_stores_what_was_measured(
    db, athlete, monkeypatch
):
    monkeypatch.setattr(ride_ingest.rides_pipeline, "notify_changed", _async_none)
    ride = _ride_input(1, "2026-07-01")

    await ride_ingest.ingest_rides(
        db, athlete, [ride], ftp=FTP, policy=ride_ingest.FIT_UPLOAD
    )

    [row] = await crud.get_all_ride_metrics_ordered(db, athlete.id)
    assert row.normalized_power_w == 300
    assert row.power_correction is None
    assert power_correction.RIDE_INPUT_KEY not in ride


def test_a_ride_that_cannot_be_priced_as_measured_is_left_as_it_came():
    ride = _ride_input(1, "2026-07-01")
    assert (
        power_correction.prepare_ride_inputs([ride], [_period()], lambda _ride: None)
        == 0
    )
    assert ride[power_correction.RIDE_INPUT_KEY] is None
    assert ride["streams"]["watts"]["data"][0] == 300.0


async def _async_none(*_args, **_kwargs):
    return None


# -- A stored ride, derived again --------------------------------------------------


SIGNALS = {
    "duration_s": 3600,
    "power_curve": {"5": 380, "20": 320},
    "first_half_power": 290,
    "second_half_power": 270,
    ef.HR_COVERAGE_KEY: 1.0,
    ef.HR_SPIKE_SHARE_KEY: 0.0,
    ef.HR_VALID_AVG_KEY: 140.0,
}


async def _stored_ride(
    db,
    user_id: str,
    activity_id: int,
    on: str,
    *,
    sport: str = "MountainBikeRide",
    np_w: int = 300,
    avg_w: int = 280,
    tss: float | None = None,
    tss_source: str = "power",
    summary: str | None = None,
    source: str = "strava",
) -> models.RideMetric:
    return await crud.upsert_ride_metric(
        db,
        user_id,
        strava_activity_id=activity_id,
        activity_source=source,
        external_activity_id=str(activity_id),
        activity_date=on,
        sport_type=sport,
        duration_seconds=3600,
        avg_power_w=avg_w,
        normalized_power_w=np_w,
        intensity_factor=round(np_w / FTP, 3),
        tss=compute_ride_tss(3600, np_w, FTP) if tss is None else tss,
        tss_source=tss_source,
        ftp_used=FTP,
        ride_purpose="endurance",
        perf_signals=dict(SIGNALS),
        summary=summary or f"Endurance · NP {np_w} W · TSS 144 · 1h00m",
    )


def _measured(row: models.RideMetric) -> tuple:
    return (
        row.avg_power_w,
        row.normalized_power_w,
        row.intensity_factor,
        row.tss,
        row.tss_source,
        row.perf_signals,
        row.summary,
    )


@pytest.mark.asyncio
async def test_derived_again_from_the_measured_figures_not_from_the_last_correction(
    db, athlete
):
    row = await _stored_ride(db, athlete.id, 1, "2026-07-01")
    measured = _measured(row)

    assert power_correction.reapply_to_row(row, [_period(pct=18)], FTP)
    assert row.normalized_power_w == 254
    assert row.avg_power_w == 237
    assert row.intensity_factor == pytest.approx(300 / 1.18 / FTP, abs=1e-3)
    assert row.tss == compute_ride_tss(3600, 300 / 1.18, FTP)
    assert row.perf_signals["power_curve"] == {"5": 322, "20": 271}
    assert row.perf_signals["first_half_power"] == 246
    assert row.perf_signals[ef.HR_VALID_AVG_KEY] == 140.0
    assert row.summary.startswith("Endurance · NP 254 W")

    # Edited to 10 %: 300 / 1.10, not 254 / 1.10.
    assert power_correction.reapply_to_row(row, [_period(pct=10)], FTP)
    assert row.normalized_power_w == 273
    assert row.power_correction["raw"]["normalized_power_w"] == 300

    # Unchanged: nothing to do.
    assert not power_correction.reapply_to_row(row, [_period(pct=10)], FTP)

    # Deleted: back to exactly what was measured.
    assert power_correction.reapply_to_row(row, [], FTP)
    assert _measured(row) == measured
    assert row.power_correction is None


@pytest.mark.asyncio
async def test_a_providers_load_scales_with_the_square(db, athlete):
    row = await _stored_ride(
        db, athlete.id, 1, "2026-07-01", tss=100.0, tss_source="provider"
    )

    power_correction.reapply_to_row(row, [_period()], FTP)

    assert row.tss == round(100 / 1.18**2, 1)
    assert row.tss_source == "provider"
    power_correction.reapply_to_row(row, [], FTP)
    assert row.tss == 100.0


@pytest.mark.asyncio
async def test_a_load_not_made_from_power_stays(db, athlete):
    row = await _stored_ride(
        db, athlete.id, 1, "2026-07-01", tss=55.0, tss_source="heart_rate"
    )

    power_correction.reapply_to_row(row, [_period()], FTP)

    assert (row.tss, row.tss_source) == (55.0, "heart_rate")
    assert row.normalized_power_w == 254


@pytest.mark.asyncio
async def test_an_interval_summary_quotes_true_watts(db, athlete):
    row = await _stored_ride(
        db,
        athlete.id,
        1,
        "2026-07-01",
        summary="Threshold intervals: 3×10 min @ 300 W · TSS 144 · 1h00m",
    )
    row.ride_purpose = "interval_threshold"

    power_correction.reapply_to_row(row, [_period()], FTP)

    assert row.summary.startswith("Threshold intervals: 3×10 min @ 254 W")


@pytest.mark.asyncio
async def test_rows_without_power_or_typed_in_by_hand_are_left_alone(db, athlete):
    no_power = await crud.upsert_ride_metric(
        db,
        athlete.id,
        strava_activity_id=1,
        activity_date="2026-07-01",
        sport_type="MountainBikeRide",
        duration_seconds=3600,
        tss=40.0,
        tss_source="heart_rate",
    )
    logged = await _stored_ride(
        db, athlete.id, 2, "2026-07-01", sport="cycling", source=pc.LOGGED_SOURCE
    )
    periods = [_period(), _period(kind=pc.RIDE_KIND_OTHER_BIKE)]

    assert not power_correction.reapply_to_row(no_power, periods, FTP)
    assert not power_correction.reapply_to_row(logged, periods, FTP)
    assert logged.normalized_power_w == 300


def test_a_stored_rides_stream_and_laps_follow_its_correction():
    fetched = {
        "streams": {"watts": {"data": [300.0]}},
        "_provider_intervals": [{"avg_power": 300.0, "duration_secs": 600}],
    }
    assert power_correction.ride_input_at_true_power(fetched, None) == {}
    corrected = power_correction.ride_input_at_true_power(
        fetched, {"deviation_pct": 18.0, "raw": {}}
    )
    true_w = pytest.approx(300 / 1.18)
    assert corrected["_provider_intervals"][0]["avg_power"] == true_w
    assert corrected["streams"]["watts"]["data"] == [true_w]


# -- What follows: the load chain, the badges, EF, the FTP estimate ------------------


@pytest.mark.asyncio
async def test_the_load_chain_after_the_corrected_ride_is_replayed(db, athlete):
    athlete.current_ftp = FTP
    await _stored_ride(db, athlete.id, 1, "2026-07-01")
    later = await _stored_ride(db, athlete.id, 2, "2026-07-02", sport="Ride")
    metrics_service.replay_load_chain(
        await crud.get_all_ride_metrics_ordered(db, athlete.id)
    )
    before = (later.ctl_after, later.atl_after, later.tsb_after)
    await _add_correction(db, athlete.id)

    changed = await power_correction.apply_power_corrections(db, athlete)

    assert changed == 1
    rows = await crud.get_all_ride_metrics_ordered(db, athlete.id)
    # The road ride kept its own figures and inherits the lighter load before it.
    assert rows[1].normalized_power_w == 300
    assert rows[1].atl_after < before[1]
    assert rows[1].ctl_after < before[0]
    expected = copy.deepcopy([(r.ctl_after, r.atl_after, r.tsb_after) for r in rows])
    metrics_service.replay_load_chain(rows)
    assert [(r.ctl_after, r.atl_after, r.tsb_after) for r in rows] == expected


@pytest.mark.asyncio
async def test_nothing_to_derive_is_no_work(db, athlete, monkeypatch):
    await _stored_ride(db, athlete.id, 1, "2026-08-01")
    called = []
    monkeypatch.setattr(
        metrics_service, "replay_load_chain", lambda rows: called.append(rows)
    )
    await _add_correction(db, athlete.id)

    assert await power_correction.apply_power_corrections(db, athlete) == 0
    assert called == []


@pytest.mark.asyncio
async def test_the_badge_is_scored_again(db, athlete, monkeypatch):
    row = await _stored_ride(db, athlete.id, 1, "2026-07-01")
    row.matched_plan_snapshot = {"workoutType": "endurance"}
    scored = []
    monkeypatch.setattr(
        metrics_service.plan_compliance,
        "score_and_label",
        lambda metric, snapshot: (
            scored.append(metric.normalized_power_w) or (80, "close")
        ),
    )
    await _add_correction(db, athlete.id)

    await power_correction.apply_power_corrections(db, athlete)

    assert scored == [254]
    assert (row.match_score, row.match_label) == (80, "close")


@pytest.mark.asyncio
async def test_the_newest_rides_feedback_is_rewritten(db, athlete, monkeypatch):
    await _stored_ride(db, athlete.id, 1, "2026-07-01")
    written = []

    async def record(_db, _user, latest, ftp):
        written.append((latest.normalized_power_w, ftp))

    monkeypatch.setattr(metrics_service, "refresh_rider_assessment_feedback", record)
    await _add_correction(db, athlete.id)

    await power_correction.apply_power_corrections(db, athlete)

    assert written == [(254, FTP)]


@pytest.mark.asyncio
async def test_a_failed_model_refresh_does_not_undo_the_correction(
    db, athlete, monkeypatch
):
    await _stored_ride(db, athlete.id, 1, "2026-07-01")

    async def boom(*_args, **_kwargs):
        raise RuntimeError("no model")

    monkeypatch.setattr(athlete_model_inference, "refresh_performance_model", boom)
    await _add_correction(db, athlete.id)

    assert await power_correction.apply_power_corrections(db, athlete) == 1
    [row] = await crud.get_all_ride_metrics_ordered(db, athlete.id)
    assert row.normalized_power_w == 254


@pytest.mark.asyncio
async def test_the_ftp_estimate_reads_true_power(db, athlete):
    today = app_today()
    for i in range(4):
        row = await _stored_ride(
            db, athlete.id, i + 1, (today - timedelta(days=2 + i)).isoformat()
        )
        row.perf_signals = {**SIGNALS, "power_curve": {"20": 320, "60": 290}}
    await db.flush()
    before = await athlete_model_inference.refresh_performance_model(db, athlete)
    measured_ftp = before.attributes["ftp"]["estimate"]
    await _add_correction(db, athlete.id, end_date=today.isoformat())

    await power_correction.apply_power_corrections(db, athlete)

    model = await crud.get_athlete_performance_model(db, athlete.id)
    assert measured_ftp >= 270
    assert model.attributes["ftp"]["estimate"] == pytest.approx(
        measured_ftp / 1.18, abs=2
    )


def test_the_efficiency_factor_reads_the_corrected_row():
    on = date(2026, 7, 1)
    row = SimpleNamespace(
        activity_date=on.isoformat(),
        sport_type="Ride",
        duration_seconds=3600,
        normalized_power_w=300,
        avg_power_w=296,
        intensity_factor=0.75,
        perf_signals=dict(SIGNALS),
        ftp_used=400,
        tss=50.0,
        tss_source="power",
        ride_purpose="endurance",
        summary=None,
        power_correction=None,
        power_deviation_choice_pct=None,
        activity_source="strava",
    )
    measured = ef.comparable_ride_ef(row)

    power_correction.reapply_to_row(row, [_period(pc.RIDE_KIND_OTHER_BIKE)], None)

    # EF is read off the row: the corrected NP over the same heart rate.
    assert measured == pytest.approx(300 / 140, abs=1e-3)
    assert ef.comparable_ride_ef(row) == pytest.approx(254 / 140, abs=1e-3)
    assert [p.ef for p in ef.efficiency_trend([row], on).points] == [
        ef.comparable_ride_ef(row)
    ]


# -- The endpoints -------------------------------------------------------------------


async def _rider() -> str:
    async with TestSessionLocal() as session:
        return (await crud.get_user_by_email(session, "rider@example.com")).id


async def _seed(user_id: str) -> None:
    async with TestSessionLocal() as session:
        rider = await crud.get_user_by_id(session, user_id)
        rider.current_ftp = FTP
        await _stored_ride(session, user_id, 1, "2026-07-01")
        await _stored_ride(session, user_id, 2, "2026-07-01", sport="Ride")
        await _stored_ride(session, user_id, 3, "2026-07-11")
        await session.commit()


async def _nps(user_id: str) -> dict[int, int]:
    async with TestSessionLocal() as session:
        rows = await crud.get_all_ride_metrics_ordered(session, user_id)
        return {r.strava_activity_id: r.normalized_power_w for r in rows}


URL = "/api/v1/users/me/power-corrections"
BODY = {"rideKind": "mountain_bike", "endDate": "2026-07-10", "deviationPct": 18}


@pytest.mark.asyncio
async def test_create_edit_and_delete_each_derive_the_rides_again(client, auth_headers):
    user_id = await _rider()
    await _seed(user_id)

    created = await client.post(URL, json=BODY, headers=auth_headers)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["recomputedRides"] == 1
    [entry] = body["corrections"]
    assert entry == {
        "id": entry["id"],
        "rideKind": "mountain_bike",
        "startDate": None,
        "endDate": "2026-07-10",
        "deviationPct": 18.0,
    }
    assert await _nps(user_id) == {1: 254, 2: 300, 3: 300}

    rides = (
        await client.get("/api/v1/users/me/ride-metrics-history", headers=auth_headers)
    ).json()["rides"]
    marked = {r["stravaActivityId"]: r["powerCorrection"] for r in rides}
    assert marked[1] == {
        "deviationPct": 18.0,
        "rawAvgPowerW": 280,
        "rawNormalizedPowerW": 300,
    }
    assert marked[2] is None

    edited = await client.put(
        f"{URL}/{entry['id']}",
        json={**BODY, "endDate": "2026-07-11", "deviationPct": 10},
        headers=auth_headers,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["recomputedRides"] == 2
    assert await _nps(user_id) == {1: 273, 2: 300, 3: 273}

    deleted = await client.delete(f"{URL}/{entry['id']}", headers=auth_headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"corrections": [], "recomputedRides": 2}
    assert await _nps(user_id) == {1: 300, 2: 300, 3: 300}

    listed = await client.get(URL, headers=auth_headers)
    assert listed.json() == {"corrections": [], "recomputedRides": 0}


@pytest.mark.asyncio
async def test_an_overlapping_period_is_refused(client, auth_headers):
    first = await client.post(URL, json=BODY, headers=auth_headers)
    entry_id = first.json()["corrections"][0]["id"]

    overlap = await client.post(
        URL,
        json={**BODY, "startDate": "2026-07-10", "endDate": "2026-08-01"},
        headers=auth_headers,
    )
    assert overlap.status_code == 409
    # Another kind of ride, or the period after it, is fine.
    other = await client.post(
        URL, json={**BODY, "rideKind": "other_bike"}, headers=auth_headers
    )
    assert other.status_code == 201
    after = await client.post(
        URL,
        json={**BODY, "startDate": "2026-07-11", "endDate": "2026-08-01"},
        headers=auth_headers,
    )
    assert after.status_code == 201
    # An entry does not overlap itself when it is edited.
    edited = await client.put(
        f"{URL}/{entry_id}", json={**BODY, "deviationPct": 12}, headers=auth_headers
    )
    assert edited.status_code == 200
    # ...but an edit into its neighbour is refused.
    into = await client.put(
        f"{URL}/{entry_id}",
        json={**BODY, "endDate": "2026-07-20"},
        headers=auth_headers,
    )
    assert into.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        {**BODY, "deviationPct": 0},
        {**BODY, "deviationPct": -50},
        {**BODY, "deviationPct": 101},
        {**BODY, "rideKind": "run"},
        {**BODY, "startDate": "2026-07-11"},
        {"rideKind": "mountain_bike", "deviationPct": 18},
    ],
)
async def test_an_entry_that_means_nothing_is_refused(client, auth_headers, body):
    response = await client.post(URL, json=body, headers=auth_headers)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_someone_elses_entry_is_not_found(client, auth_headers, db, athlete):
    theirs = await _add_correction(db, athlete.id)
    await db.commit()

    edit = await client.put(f"{URL}/{theirs.id}", json=BODY, headers=auth_headers)
    delete = await client.delete(f"{URL}/{theirs.id}", headers=auth_headers)

    assert edit.status_code == delete.status_code == 404
    assert await crud.get_power_meter_correction(db, athlete.id, theirs.id) is not None


def test_the_api_marker_reads_only_a_stored_block():
    from schemas import RideMetricSchema

    base = {"stravaActivityId": 1, "activityDate": "2026-07-01", "sportType": "Ride"}
    assert RideMetricSchema.model_validate(base).power_correction is None
    garbled = RideMetricSchema.model_validate(
        {**base, "powerCorrection": {"deviationPct": 18.0}}
    )
    assert garbled.power_correction.deviation_pct == 18.0
    odd = RideMetricSchema.model_validate(
        {**base, "powerCorrection": {"raw": {}, "deviation_pct": None}}
    )
    assert odd.power_correction is None
