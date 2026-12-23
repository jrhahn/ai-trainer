"""EF counts a ride on its real normalized power (ai-trainer-ops#401).

A ride stored from the browser's activity list carried its normalized power as
its average too, so it looked perfectly steady. No provider is called here.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

import schemas
from domain import efficiency_factor as ef
from domain import power_correction as pc
from routers.intervals import _activity_response
from services import ef_hr_quality_backfill as backfill
from services import power_correction
from services.analysis import (
    _normalized_power,
    build_ride_metrics_chain,
    stream_power_figures,
)

DAY = date(2026, 7, 1)
FTP = 280.0
N = 3600


def _watts(low: float, high: float) -> list[float]:
    """Two minutes at each: the wider apart, the higher the VI."""
    return [float(high if (i // 120) % 2 else low) for i in range(N)]


def _streams(watts: list[float] | None, *, hr: float = 130.0) -> dict:
    streams = {
        "time": {"data": [float(i) for i in range(N)]},
        "heartrate": {"data": [hr] * N},
    }
    if watts is not None:
        streams["watts"] = {"data": watts}
    return streams


STEADY = _watts(190, 200)
SURGING = _watts(60, 270)
# As wind and short rises make it: uneven, and within the limit.
OUTDOORS = _watts(130, 240)


def _row(**fields) -> SimpleNamespace:
    base = dict(
        activity_date=DAY.isoformat(),
        activity_source="intervals",
        sport_type="Ride",
        duration_seconds=N,
        normalized_power_w=195,
        avg_power_w=195,
        intensity_factor=round(195 / FTP, 3),
        ftp_used=round(FTP),
        tss=50.0,
        tss_source="power",
        ride_purpose="endurance",
        summary=None,
        avg_heart_rate_bpm=None,
        perf_signals=None,
        hr_quality=None,
        power_correction=None,
        power_deviation_choice_pct=None,
    )
    base.update(fields)
    return SimpleNamespace(**base)


CLEAN_HR = {
    ef.HR_COVERAGE_KEY: 1.0,
    ef.HR_SPIKE_SHARE_KEY: 0.0,
    ef.HR_VALID_AVG_KEY: 130.0,
}


# -- Where the equal figures came from ----------------------------------------


@pytest.mark.parametrize(
    ("fields", "average"),
    [
        ({"icu_average_watts": 162}, 162),
        ({"icu_average_watts": 0, "average_watts": 150}, 0),
        ({"average_watts": 150}, 150),
        ({}, None),
    ],
)
def test_the_activity_list_never_reports_np_as_the_average(fields, average):
    activity = {
        "id": "i1",
        "type": "Ride",
        "start_date_local": "2026-07-01T08:00:00",
        "moving_time": N,
        "icu_weighted_avg_watts": 195,
        **fields,
    }
    answer = _activity_response(activity)
    assert answer["average_watts"] == average
    assert answer["weighted_average_watts"] == 195
    # What the browser posts back for the analysis validates as it is.
    posted = schemas.StravaActivitySchema.model_validate(answer)
    assert posted.average_watts == average


# -- Which figures count ------------------------------------------------------


@pytest.mark.parametrize(
    ("average", "counts"), [(195, False), (196, False), (194, True)]
)
def test_headline_figures_count_only_with_np_above_the_average(average, counts):
    row = _row(avg_power_w=average, hr_quality=dict(CLEAN_HR))
    assert (ef.comparable_ride_ef(row) is not None) is counts


def test_a_measured_ride_counts_on_its_stream_not_its_headline_figures():
    row = _row(normalized_power_w=210, avg_power_w=210, intensity_factor=0.75)
    assert backfill.apply_stream_quality(row, _streams(STEADY)) == backfill.MEASURED
    np_w = _normalized_power(STEADY, [float(i) for i in range(N)])
    assert ef.stream_power(row) == (round(np_w, 1), 195.0)
    assert ef.comparable_ride_ef(row) == round(round(np_w, 1) / 130.0, 3)
    # The row keeps what it had: NP, load and intensity are not rewritten.
    assert (row.normalized_power_w, row.avg_power_w) == (210, 210)
    assert (row.intensity_factor, row.tss) == (0.75, 50.0)


def test_a_surging_ride_stored_as_steady_does_not_count_once_measured():
    row = _row()
    backfill.apply_stream_quality(row, _streams(SURGING))
    np_w, avg_w = ef.stream_power(row)
    assert np_w / avg_w > ef.EF_MAX_VARIABILITY_INDEX
    assert ef.comparable_ride_ef(row) is None
    assert not ef.needs_hr_quality_backfill(row)


def test_the_intensity_is_the_streams_too():
    # 0.78 on a headline NP of 195; the stream's 210 W is 0.84: too hard.
    row = _row(intensity_factor=0.78)
    backfill.apply_stream_quality(row, _streams([210.0] * N))
    assert ef.comparable_ride_ef(row) is None
    row = _row(intensity_factor=0.74)
    backfill.apply_stream_quality(row, _streams([210.0] * N))
    assert ef.comparable_ride_ef(row) == round(210 / 130.0, 3)


def test_an_even_trainer_ride_counts_when_its_stream_says_so():
    [ride] = build_ride_metrics_chain(
        [
            {
                "strava_activity_id": 1,
                "activity_date": DAY.isoformat(),
                "sport_type": "VirtualRide",
                "duration_seconds": N,
                "streams": _streams([195.0] * N),
            }
        ],
        FTP,
    )
    assert ride["normalized_power_w"] == ride["avg_power_w"] == 195
    row = _row(perf_signals=ride["perf_signals"])
    assert ef.comparable_ride_ef(row) == 1.5
    assert not ef.needs_hr_quality_backfill(row)


# -- What the backfill measures ----------------------------------------------


@pytest.mark.parametrize(
    ("np_w", "fetched"), [(195, True), (220, True), (260, True), (261, False)]
)
def test_the_backfill_reaches_up_to_the_wider_variability_index(np_w, fetched):
    row = _row(normalized_power_w=np_w, avg_power_w=200, intensity_factor=0.7)
    assert ef.EF_BACKFILL_MAX_VARIABILITY_INDEX == 1.30
    assert ef.needs_hr_quality_backfill(row) is fetched


@pytest.mark.parametrize("before", ["cycling", "MountainBikeRide"])
def test_a_measured_ride_counts_once_its_type_is_corrected(before):
    """ai-trainer-ops#411: from the stored figures, without another fetch."""
    row = _row(normalized_power_w=220, avg_power_w=200, sport_type=before)
    assert ef.needs_hr_quality_backfill(row)
    backfill.apply_stream_quality(row, _streams(OUTDOORS))
    np_w, avg_w = ef.stream_power(row)
    assert 1.05 < np_w / avg_w <= ef.EF_MAX_VARIABILITY_INDEX
    assert ef.comparable_ride_ef(row) is None

    row.sport_type = "Ride"
    assert not ef.needs_hr_quality_backfill(row)
    assert ef.comparable_ride_ef(row) == round(np_w / 130.0, 3)


def test_a_ride_above_the_limit_is_measured_and_does_not_count():
    row = _row(normalized_power_w=230, avg_power_w=200, intensity_factor=0.7)
    assert backfill.apply_stream_quality(row, _streams(SURGING)) == backfill.MEASURED
    assert ef.stream_power(row) is not None
    assert ef.comparable_ride_ef(row) is None


@pytest.mark.parametrize("column", ["perf_signals", "hr_quality"])
def test_a_ride_measured_before_is_fetched_once_more_for_its_power(column):
    row = _row(**{column: dict(CLEAN_HR)})
    assert ef.needs_hr_quality_backfill(row)
    backfill.apply_stream_quality(row, _streams(STEADY))
    assert not ef.needs_hr_quality_backfill(row)
    assert ef.comparable_ride_ef(row) is not None


@pytest.mark.parametrize("watts", [None, STEADY[:-1], [0.0] * N])
def test_a_stream_without_usable_power_is_marked_and_not_fetched_again(watts):
    row = _row()
    backfill.apply_stream_quality(row, _streams(watts))
    assert row.hr_quality == {
        **CLEAN_HR,
        ef.STREAM_POWER_BACKFILL_KEY: ef.BACKFILL_NO_POWER,
    }
    assert not ef.needs_hr_quality_backfill(row)
    assert ef.comparable_ride_ef(row) is None


def test_a_failed_second_measurement_keeps_the_first():
    row = _row(hr_quality=dict(CLEAN_HR), avg_power_w=190)
    before = ef.comparable_ride_ef(row)
    assert backfill.apply_stream_quality(row, {}) == ef.BACKFILL_NO_STREAM
    assert not ef.needs_hr_quality_backfill(row)
    assert before is not None and ef.comparable_ride_ef(row) == before


def test_the_stream_figures_are_the_analysiss():
    time = [float(i) for i in range(N)]
    assert stream_power_figures(SURGING, time) == {
        pc.STREAM_NP_KEY: round(_normalized_power(SURGING, time), 1),
        pc.STREAM_AVG_KEY: 165.0,
    }
    assert stream_power_figures(SURGING, time[:-1]) is None
    assert stream_power_figures([], []) is None


# -- The power-meter correction applies exactly once --------------------------


def _period(pct: float) -> pc.CorrectionPeriod:
    return pc.CorrectionPeriod(pc.RIDE_KIND_OTHER_BIKE, None, DAY, pct)


def _expect(row, true_np: float) -> None:
    assert ef.stream_power(row)[0] == pytest.approx(true_np, abs=0.06)
    assert ef.comparable_ride_ef(row) == pytest.approx(true_np / 130.0, abs=2e-3)


def _through_edit_and_delete(row) -> None:
    """From a ride corrected by 18 %: edited to 10 %, applied again, deleted."""
    _expect(row, 195 / 1.18)
    assert power_correction.reapply_to_row(row, [_period(10.0)], None)
    _expect(row, 195 / 1.10)
    assert not power_correction.reapply_to_row(row, [_period(10.0)], None)
    _expect(row, 195 / 1.10)
    assert power_correction.reapply_to_row(row, [], None)
    _expect(row, 195.0)


@pytest.mark.parametrize("measured_first", [True, False])
def test_backfilled_power_is_corrected_once(measured_first):
    streams = _streams([195.0] * N)
    row = _row()
    if measured_first:
        backfill.apply_stream_quality(row, streams)
        _expect(row, 195.0)
        power_correction.reapply_to_row(row, [_period(18.0)], None)
    else:
        power_correction.reapply_to_row(row, [_period(18.0)], None)
        backfill.apply_stream_quality(row, streams)
    # What the meter measured is what is stored.
    assert row.hr_quality[pc.STREAM_NP_KEY] == 195.0
    _through_edit_and_delete(row)


def test_freshly_analysed_power_is_corrected_once():
    ride = {
        "strava_activity_id": 1,
        "activity_date": DAY.isoformat(),
        "activity_source": "intervals",
        "sport_type": "Ride",
        "duration_seconds": N,
        "streams": _streams([195.0] * N),
    }

    def price(one: dict) -> dict:
        return build_ride_metrics_chain([one], FTP)[0]

    power_correction.prepare_ride_inputs([ride], [_period(18.0)], price)
    priced = price(ride)
    row = _row(
        **{
            key: priced[key]
            for key in (
                "normalized_power_w",
                "avg_power_w",
                "intensity_factor",
                "perf_signals",
            )
        },
        power_correction=ride[power_correction.RIDE_INPUT_KEY],
    )
    assert row.power_correction["raw"][pc.STREAM_NP_KEY] == 195.0
    _through_edit_and_delete(row)


def test_a_stored_analysis_corrected_later_is_corrected_once():
    [ride] = build_ride_metrics_chain(
        [
            {
                "strava_activity_id": 1,
                "activity_date": DAY.isoformat(),
                "sport_type": "Ride",
                "duration_seconds": N,
                "streams": _streams([195.0] * N),
            }
        ],
        FTP,
    )
    row = _row(perf_signals=ride["perf_signals"])
    power_correction.reapply_to_row(row, [_period(18.0)], None)
    _through_edit_and_delete(row)
