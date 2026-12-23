"""The backfill that measures the HR stream quality of older rides (follows ai-trainer-ops#389).

The provider is stubbed throughout: no request leaves the machine, no model is
called.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import inspect
from types import SimpleNamespace

import pytest
from sqlalchemy import select

import crud
import models
from domain import efficiency_factor as ef
from domain.power_correction import STREAM_AVG_KEY, STREAM_NP_KEY
from services import ef_hr_quality_backfill as backfill
from services import intervals_service
from services.backfill_pacing import RATE_LIMIT_BACKOFF_S, Backoff
from services.athlete_model_inference import infer_performance_attributes
from services.dates import app_today
from services.intervals_service import IntervalsAuthError, IntervalsDataUnavailable
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

NOW = datetime.now(timezone.utc)
TODAY = app_today(NOW)

# What analysis stored on a ride before #389: a power envelope, no HR quality.
LEGACY_SIGNALS = {"duration_s": 3600, "power_curve": {"20": 200}}
# A stream measured whole: its heart rate and its power.
MEASURED_POWER = {
    ef.HR_COVERAGE_KEY: 1.0,
    ef.HR_SPIKE_SHARE_KEY: 0.0,
    ef.HR_VALID_AVG_KEY: 131.0,
    STREAM_NP_KEY: 200.0,
    STREAM_AVG_KEY: 200.0,
}


@pytest.fixture(autouse=True)
def _fresh_backoff():
    backfill.BACKOFF.clear()
    yield
    backfill.BACKOFF.clear()


def _streams(*, hr: bool = True, n: int = 600) -> list[dict]:
    """intervals.icu's typed-stream list, a steady ride with a clean strap."""
    streams = [
        {"type": "time", "data": list(range(n))},
        {"type": "watts", "data": [200] * n},
    ]
    if hr:
        streams.append({"type": "heartrate", "data": [130 + (i % 3) for i in range(n)]})
    return streams


def _row(**fields):
    base = dict(
        activity_date=TODAY.isoformat(),
        sport_type="Ride",
        duration_seconds=3600,
        normalized_power_w=200,
        avg_power_w=196,
        intensity_factor=0.7,
        perf_signals=None,
        hr_quality=None,
        activity_source="intervals",
        external_activity_id="i100",
        provider_unfetchable_at=None,
        avg_heart_rate_bpm=None,
    )
    base.update(fields)
    return SimpleNamespace(**base)


# -- Which rides need it ------------------------------------------------------


def test_a_steady_endurance_ride_without_quality_figures_needs_it():
    assert ef.needs_hr_quality_backfill(_row())


def test_the_stored_average_heart_rate_does_not_decide():
    # Older rides often lack it while the stream carries a heart rate.
    assert ef.needs_hr_quality_backfill(_row(avg_heart_rate_bpm=None))


@pytest.mark.parametrize(
    "fields",
    [
        {"sport_type": "running"},
        {"duration_seconds": ef.EF_MIN_DURATION_S - 1},
        {"normalized_power_w": None},
        {"avg_power_w": None},
        {"normalized_power_w": 262, "avg_power_w": 200},  # VI 1.31
        {"intensity_factor": 0.9},
        {"intensity_factor": 0.5},
        {"intensity_factor": None},
        {"perf_signals": dict(LEGACY_SIGNALS, **MEASURED_POWER)},
        {"hr_quality": dict(MEASURED_POWER)},
        # Its stream had a heart rate and no power: asked once, not again.
        {
            "hr_quality": {
                ef.HR_COVERAGE_KEY: 1.0,
                ef.STREAM_POWER_BACKFILL_KEY: ef.BACKFILL_NO_POWER,
            }
        },
        {"hr_quality": {ef.HR_QUALITY_BACKFILL_KEY: "x"}},
        # Marked by the first backfill, which wrote onto ``perf_signals``.
        {"perf_signals": dict(LEGACY_SIGNALS, **{ef.HR_QUALITY_BACKFILL_KEY: "x"})},
    ],
)
def test_a_ride_that_could_not_count_or_is_done_is_left_alone(fields):
    assert not ef.needs_hr_quality_backfill(_row(**fields))


@pytest.mark.parametrize("signals", [None, {}, dict(LEGACY_SIGNALS)])
def test_the_stored_signals_do_not_decide(signals):
    # Most older rides were analysed without any: the stream decides.
    assert ef.needs_hr_quality_backfill(_row(perf_signals=signals))


def test_a_failed_attempt_alone_does_not_end_the_backfill():
    row = _row(hr_quality={ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY: 1})
    assert ef.needs_hr_quality_backfill(row)


def test_the_ride_just_inside_the_limits_still_needs_it():
    assert ef.needs_hr_quality_backfill(
        _row(duration_seconds=ef.EF_MIN_DURATION_S, intensity_factor=0.8)
    )


def test_candidates_are_recent_intervals_rides_newest_first_and_bounded():
    window_start = TODAY - timedelta(days=ef.EF_CHART_DAYS - 1)
    newest = _row(external_activity_id="new")
    oldest_in = _row(
        external_activity_id="edge", activity_date=window_start.isoformat()
    )
    rows = [
        newest,
        _row(activity_source="strava"),
        _row(external_activity_id=None),
        _row(provider_unfetchable_at=NOW),
        _row(activity_date=(TODAY + timedelta(days=1)).isoformat()),
        _row(intensity_factor=0.95),
        oldest_in,
        _row(activity_date=(window_start - timedelta(days=1)).isoformat()),
    ]
    assert backfill.backfill_candidates(rows, TODAY, 10) == [newest, oldest_in]
    assert backfill.backfill_candidates(rows, TODAY, 1) == [newest]


# -- Measuring ----------------------------------------------------------------


@pytest.mark.parametrize("signals", [None, {}, dict(LEGACY_SIGNALS)])
def test_a_measured_stream_goes_on_its_own_column_and_the_ride_counts(signals):
    row = _row(avg_heart_rate_bpm=None, perf_signals=signals)
    outcome = backfill.apply_stream_quality(
        row, intervals_service.sanitize_intervals_streams(_streams())
    )
    assert outcome == backfill.MEASURED
    assert row.hr_quality == {
        ef.HR_COVERAGE_KEY: 1.0,
        ef.HR_SPIKE_SHARE_KEY: 0.0,
        ef.HR_VALID_AVG_KEY: 131.0,
        STREAM_NP_KEY: 200.0,
        STREAM_AVG_KEY: 200.0,
    }
    assert row.perf_signals == signals  # what the inference reads is untouched
    assert row.avg_heart_rate_bpm == 131
    # And now the ride counts.
    assert ef.comparable_ride_ef(row) == round(200 / 131.0, 3)
    assert not ef.needs_hr_quality_backfill(row)


def test_the_figures_of_a_fresh_analysis_win_over_the_backfill():
    row = _row(
        perf_signals={
            ef.HR_COVERAGE_KEY: 1.0,
            ef.HR_SPIKE_SHARE_KEY: 0.0,
            ef.HR_VALID_AVG_KEY: 125.0,
        },
        hr_quality={
            ef.HR_COVERAGE_KEY: 1.0,
            ef.HR_SPIKE_SHARE_KEY: 0.0,
            ef.HR_VALID_AVG_KEY: 131.0,
        },
    )
    assert ef.comparable_ride_ef(row) == round(200 / 125.0, 3)


def test_a_noisy_backfilled_stream_does_not_count():
    row = _row(
        hr_quality={
            ef.HR_COVERAGE_KEY: 0.5,
            ef.HR_SPIKE_SHARE_KEY: 0.0,
            ef.HR_VALID_AVG_KEY: 131.0,
            STREAM_NP_KEY: 200.0,
            STREAM_AVG_KEY: 196.0,
        }
    )
    assert ef.comparable_ride_ef(row) is None
    assert not ef.needs_hr_quality_backfill(row)


def test_a_marker_is_not_a_measurement():
    row = _row(hr_quality={ef.HR_QUALITY_BACKFILL_KEY: ef.BACKFILL_NO_HEART_RATE})
    assert ef.stored_hr_quality(row) is None
    assert ef.comparable_ride_ef(row) is None


def test_a_stored_average_heart_rate_is_kept():
    row = _row(avg_heart_rate_bpm=140)
    backfill.apply_stream_quality(
        row, intervals_service.sanitize_intervals_streams(_streams())
    )
    assert row.avg_heart_rate_bpm == 140


def test_a_stream_without_heart_rate_marks_the_ride():
    row = _row(avg_heart_rate_bpm=None)
    outcome = backfill.apply_stream_quality(
        row, intervals_service.sanitize_intervals_streams(_streams(hr=False))
    )
    assert outcome == ef.BACKFILL_NO_HEART_RATE
    assert row.hr_quality == {ef.HR_QUALITY_BACKFILL_KEY: ef.BACKFILL_NO_HEART_RATE}
    assert row.perf_signals is None
    assert row.avg_heart_rate_bpm is None
    assert not ef.needs_hr_quality_backfill(row)


def test_no_stream_at_all_marks_the_ride():
    row = _row(avg_heart_rate_bpm=None)
    assert backfill.apply_stream_quality(row, {}) == ef.BACKFILL_NO_STREAM
    assert row.hr_quality == {ef.HR_QUALITY_BACKFILL_KEY: ef.BACKFILL_NO_STREAM}
    assert row.perf_signals is None


def test_a_heart_rate_out_of_step_with_the_time_marks_the_ride():
    streams = intervals_service.sanitize_intervals_streams(_streams())
    streams["heartrate"]["data"] = streams["heartrate"]["data"][:-1]
    row = _row()
    assert backfill.apply_stream_quality(row, streams) == ef.BACKFILL_NO_HEART_RATE


def test_a_marker_after_failed_attempts_drops_the_count():
    row = _row()
    backfill.record_transient_failure(row, TODAY)
    backfill.apply_stream_quality(row, {})
    assert row.hr_quality == {ef.HR_QUALITY_BACKFILL_KEY: ef.BACKFILL_NO_STREAM}


def test_transient_failures_on_separate_days_are_counted_then_marked():
    row = _row()
    outcomes = [
        backfill.record_transient_failure(row, TODAY + timedelta(days=day))
        for day in range(ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS)
    ]
    assert outcomes == [backfill.DEFERRED] * (
        ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS - 1
    ) + [ef.BACKFILL_FAILED]
    assert row.hr_quality[ef.HR_QUALITY_BACKFILL_KEY] == ef.BACKFILL_FAILED
    assert ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY not in row.hr_quality
    assert ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY not in row.hr_quality
    assert not ef.needs_hr_quality_backfill(row)


def test_an_outage_of_a_few_hours_costs_a_ride_one_attempt():
    row = _row()
    for _ in range(ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS + 2):
        assert backfill.record_transient_failure(row, TODAY) == backfill.DEFERRED
    assert row.hr_quality[ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY] == 1
    assert row.hr_quality[ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY] == (
        TODAY.isoformat()
    )
    assert ef.needs_hr_quality_backfill(row)


def test_a_measurement_after_a_failed_attempt_clears_the_count():
    row = _row()
    backfill.record_transient_failure(row, TODAY)
    assert row.hr_quality[ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY] == 1
    backfill.apply_stream_quality(
        row, intervals_service.sanitize_intervals_streams(_streams())
    )
    assert ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY not in row.hr_quality
    assert ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY not in row.hr_quality


def test_a_stored_zero_average_heart_rate_counts_as_empty():
    row = _row(avg_heart_rate_bpm=0)
    backfill.apply_stream_quality(
        row, intervals_service.sanitize_intervals_streams(_streams())
    )
    assert row.avg_heart_rate_bpm == 131


# -- The provider's answer carries its status ---------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 503])
async def test_a_transient_stream_failure_says_which_status(monkeypatch, status):
    class _Resp:
        status_code = status
        is_success = False

    class _Client:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, *a, **k):
            return _Resp()

    monkeypatch.setattr(intervals_service.httpx, "AsyncClient", _Client)
    with pytest.raises(IntervalsDataUnavailable) as caught:
        await intervals_service.fetch_activity_streams("key", "i1")
    assert caught.value.status_code == status


# -- The job against the database --------------------------------------------


async def _athlete(
    email: str, *, rides: int = 1, auto_sync: bool = True, signals: dict | None = None
) -> str:
    user_id = await create_user_row(
        email, [], is_onboarded=True, intervals_auto_sync_enabled=auto_sync
    )
    async with TestSessionLocal() as db:
        db.add(
            models.IntervalsToken(
                user_id=user_id, api_key="key", athlete_id="i1", athlete_name="R"
            )
        )
        for i in range(rides):
            await crud.upsert_ride_metric(
                db,
                user_id,
                strava_activity_id=hash((email, i)) & 0xFFFFFFF,
                activity_source="intervals",
                external_activity_id=f"{email}-{i}",
                activity_date=(TODAY - timedelta(days=i)).isoformat(),
                sport_type="Ride",
                duration_seconds=3600,
                normalized_power_w=200,
                avg_power_w=196,
                intensity_factor=0.7,
                perf_signals=signals,
            )
        await db.commit()
    return user_id


async def _signals(user_id: str) -> list[dict]:
    async with TestSessionLocal() as db:
        rows = await db.scalars(
            select(models.RideMetric)
            .where(models.RideMetric.user_id == user_id)
            .order_by(models.RideMetric.activity_date.desc())
        )
        return [row.hr_quality for row in rows]


class _Provider:
    """A stubbed intervals.icu: answers per call, records what was asked."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.asked: list[str] = []

    async def __call__(self, api_key, activity_id):
        self.asked.append(activity_id)
        answer = self.answers.pop(0) if self.answers else _streams()
        if isinstance(answer, Exception):
            raise answer
        return answer


class _Sleep:
    def __init__(self):
        self.calls: list[float] = []

    async def __call__(self, seconds):
        self.calls.append(seconds)


async def _run(monkeypatch, provider, *, now=NOW, sleep=None, **kwargs):
    monkeypatch.setattr(backfill, "fetch_activity_streams", provider)
    return await backfill.run_ef_hr_quality_backfill(
        TestSessionLocal, now=now, sleep=sleep or _Sleep(), **kwargs
    )


@pytest.mark.asyncio
async def test_a_run_measures_the_rides_and_the_next_run_fetches_nothing(monkeypatch):
    user_id = await _athlete("ef-measure@example.com", rides=2)
    provider = _Provider([_streams(), _streams(hr=False)])

    result = await _run(monkeypatch, provider)

    assert (result.users, result.measured, result.marked) == (1, 1, 1)
    newest, older = await _signals(user_id)
    assert newest[ef.HR_COVERAGE_KEY] == 1.0
    assert older[ef.HR_QUALITY_BACKFILL_KEY] == ef.BACKFILL_NO_HEART_RATE

    again = _Provider([])
    await _run(monkeypatch, again)
    assert again.asked == []


@pytest.mark.asyncio
async def test_the_average_heart_rate_column_is_filled_when_empty(monkeypatch):
    user_id = await _athlete("ef-avg-hr@example.com")
    await _run(monkeypatch, _Provider([_streams()]))
    async with TestSessionLocal() as db:
        row = await db.scalar(
            select(models.RideMetric).where(models.RideMetric.user_id == user_id)
        )
    assert row.avg_heart_rate_bpm == 131


@pytest.mark.asyncio
async def test_a_run_fetches_at_most_the_batch_and_pauses_between_requests(
    monkeypatch,
):
    await _athlete("ef-batch-a@example.com", rides=4)
    await _athlete("ef-batch-b@example.com", rides=4)
    provider = _Provider([])
    sleep = _Sleep()

    result = await _run(
        monkeypatch, provider, sleep=sleep, rides_per_user=3, pause_s=2.5
    )

    assert len(provider.asked) == 6
    assert result.measured == 6
    # A pause before every request but the first, across athletes too.
    assert sleep.calls == [2.5] * 5


@pytest.mark.asyncio
async def test_a_429_stops_the_run_and_pauses_the_job(monkeypatch):
    await _athlete("ef-429-a@example.com", rides=2)
    await _athlete("ef-429-b@example.com", rides=2)
    provider = _Provider([IntervalsDataUnavailable("429", status_code=429)])

    result = await _run(monkeypatch, provider)

    assert result.rate_limited
    assert len(provider.asked) == 1  # nothing after the 429, not even the next athlete
    assert backfill.BACKOFF.until == NOW + timedelta(seconds=RATE_LIMIT_BACKOFF_S)

    paused = _Provider([])
    later = NOW + timedelta(seconds=RATE_LIMIT_BACKOFF_S - 1)
    result = await _run(monkeypatch, paused, now=later)
    assert result.skipped_for_backoff
    assert paused.asked == []

    after = NOW + timedelta(seconds=RATE_LIMIT_BACKOFF_S)
    resumed = _Provider([])
    result = await _run(monkeypatch, resumed, now=after)
    assert len(resumed.asked) == 4
    assert backfill.BACKOFF.until is None


@pytest.mark.asyncio
async def test_a_429_does_not_mark_the_ride(monkeypatch):
    user_id = await _athlete("ef-429-keep@example.com")
    await _run(
        monkeypatch, _Provider([IntervalsDataUnavailable("429", status_code=429)])
    )
    assert await _signals(user_id) == [None]


def test_the_pause_doubles_on_each_429_in_a_row_up_to_a_day():
    pause = Backoff()
    waits = []
    for _ in range(7):
        pause.hit(NOW)
        waits.append((pause.until - NOW).total_seconds())
    hour = RATE_LIMIT_BACKOFF_S
    assert waits == [
        hour,
        2 * hour,
        4 * hour,
        8 * hour,
        16 * hour,
        24 * hour,
        24 * hour,
    ]


@pytest.mark.asyncio
async def test_a_ride_that_keeps_failing_is_given_up_after_its_attempts(monkeypatch):
    user_id = await _athlete("ef-flaky@example.com")
    days = ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS
    for day in range(days):
        result = await _run(
            monkeypatch,
            _Provider([IntervalsDataUnavailable("503", status_code=503)]),
            now=NOW + timedelta(days=day),
        )
        assert result.provider_unavailable
    [signals] = await _signals(user_id)
    assert signals[ef.HR_QUALITY_BACKFILL_KEY] == ef.BACKFILL_FAILED

    again = _Provider([])
    await _run(monkeypatch, again, now=NOW + timedelta(days=days))
    assert again.asked == []


@pytest.mark.asyncio
async def test_an_outage_stops_the_run_without_pausing_the_job(monkeypatch):
    await _athlete("ef-outage-a@example.com", rides=2)
    await _athlete("ef-outage-b@example.com", rides=2)
    provider = _Provider([IntervalsDataUnavailable("timeout", status_code=None)])

    result = await _run(monkeypatch, provider)

    assert result.provider_unavailable
    assert not result.rate_limited
    assert len(provider.asked) == 1  # no request spent on the rest
    assert backfill.BACKOFF.until is None


@pytest.mark.asyncio
async def test_an_athlete_whose_key_is_rejected_does_not_stop_the_others(
    monkeypatch,
):
    first = await _athlete("ef-auth-a@example.com")
    second = await _athlete("ef-auth-b@example.com")
    ids = sorted([first, second])
    provider = _Provider([IntervalsAuthError("rejected"), _streams()])

    result = await _run(monkeypatch, provider)

    assert (result.failed, result.measured) == (1, 1)
    assert (await _signals(ids[0])) == [None]
    assert ef.HR_COVERAGE_KEY in (await _signals(ids[1]))[0]


@pytest.mark.asyncio
async def test_athletes_without_a_syncing_intervals_connection_are_left_out(
    monkeypatch,
):
    await _athlete("ef-off@example.com", auto_sync=False)
    await create_user_row("ef-none@example.com", [], is_onboarded=True)
    provider = _Provider([])
    result = await _run(monkeypatch, provider)
    assert provider.asked == []
    assert result.users == 0


@pytest.mark.asyncio
async def test_a_ride_measured_meanwhile_is_not_overwritten(monkeypatch):
    user_id = await _athlete("ef-race@example.com")
    fresh = dict(
        LEGACY_SIGNALS,
        **dict(MEASURED_POWER, **{ef.HR_COVERAGE_KEY: 0.5, ef.HR_SPIKE_SHARE_KEY: 0.2}),
    )

    async def reanalysed_while_fetching(api_key, activity_id):
        async with TestSessionLocal() as other:
            row = await other.scalar(
                select(models.RideMetric).where(models.RideMetric.user_id == user_id)
            )
            row.perf_signals = fresh
            await other.commit()
        return _streams()

    monkeypatch.setattr(backfill, "fetch_activity_streams", reanalysed_while_fetching)
    result = await backfill.run_ef_hr_quality_backfill(
        TestSessionLocal, now=NOW, sleep=_Sleep()
    )
    assert result.measured == 0
    assert await _signals(user_id) == [None]


def test_the_job_first_runs_soon_after_start_then_hourly():
    job = backfill.ef_hr_quality_backfill_job(TestSessionLocal)
    assert job.name == "ef-hr-quality-backfill"
    assert [job.next_delay() for _ in range(3)] == [
        backfill.FIRST_RUN_DELAY_S,
        backfill.RUN_INTERVAL_S,
        backfill.RUN_INTERVAL_S,
    ]
    assert backfill.FIRST_RUN_DELAY_S == 600
    assert backfill.RUN_INTERVAL_S == 3600


def test_the_bounds_are_pinned():
    assert backfill.RIDES_PER_USER == 10
    assert backfill.PAUSE_BETWEEN_FETCHES_S == 3.0
    assert ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS == 3
    # Every activity counts, not only rides: five a day for 12 months fit.
    assert ef.EFFICIENCY_HISTORY_ROW_LIMIT == 2000 > 5 * ef.EF_CHART_DAYS


def test_the_job_is_registered_with_the_app():
    import main  # noqa: PLC0415

    source = inspect.getsource(main.lifespan)
    assert "register(ef_hr_quality_backfill_job(async_session_maker))" in source


@pytest.mark.asyncio
async def test_rides_done_before_a_stop_are_still_counted(monkeypatch):
    await _athlete("ef-partial@example.com", rides=3)
    provider = _Provider(
        [_streams(), _streams(hr=False), IntervalsDataUnavailable("x", status_code=429)]
    )
    result = await _run(monkeypatch, provider)
    assert result.rate_limited
    assert (result.measured, result.marked) == (1, 1)


@pytest.mark.asyncio
async def test_an_outage_after_a_pause_keeps_the_doubling(monkeypatch):
    await _athlete("ef-alternate@example.com", rides=2)
    hour = RATE_LIMIT_BACKOFF_S
    await _run(monkeypatch, _Provider([IntervalsDataUnavailable("x", status_code=429)]))
    later = NOW + timedelta(seconds=hour)
    await _run(
        monkeypatch,
        _Provider([IntervalsDataUnavailable("x", status_code=502)]),
        now=later,
    )
    assert backfill.BACKOFF.streak == 1
    await _run(
        monkeypatch,
        _Provider([IntervalsDataUnavailable("x", status_code=429)]),
        now=later,
    )
    assert backfill.BACKOFF.until == later + timedelta(seconds=2 * hour)


async def _history(user_id: str) -> list:
    async with TestSessionLocal() as db:
        return await crud.get_ride_metrics_history(
            db, user_id, limit=ef.EFFICIENCY_HISTORY_ROW_LIMIT
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("signals", [None, {}])
async def test_a_ride_without_stored_signals_is_measured_and_counts(
    monkeypatch, signals
):
    user_id = await _athlete("ef-empty@example.com", rides=1, signals=signals)
    assert ef.efficiency_trend(await _history(user_id), TODAY).points == []
    provider = _Provider([_streams()])

    result = await _run(monkeypatch, provider)

    assert result.measured == 1
    assert provider.asked == ["ef-empty@example.com-0"]
    [row] = await _history(user_id)
    assert row.perf_signals == signals
    assert row.hr_quality[ef.HR_COVERAGE_KEY] == 1.0
    [point] = ef.efficiency_trend([row], TODAY).points
    assert point.ef == round(200 / 131.0, 3)


@pytest.mark.asyncio
async def test_the_inference_input_is_unchanged_by_the_backfill(monkeypatch):
    user_id = await _athlete("ef-inference@example.com", rides=3)
    async with TestSessionLocal() as db:
        # One ride analysed with a power stream, so the inference has input.
        await crud.upsert_ride_metric(
            db,
            user_id,
            strava_activity_id=777,
            activity_source="intervals",
            external_activity_id="powered",
            activity_date=(TODAY - timedelta(days=5)).isoformat(),
            duration_seconds=3600,
            normalized_power_w=260,
            avg_power_w=200,
            intensity_factor=0.9,  # too hard: not a candidate
            perf_signals={"power_curve": {"1": 600, "5": 330, "20": 270}},
        )
        await db.commit()
    before = await _history(user_id)
    attributes_before = infer_performance_attributes(before, now=NOW)
    signals_before = [(row.id, row.perf_signals) for row in before]

    result = await _run(monkeypatch, _Provider([]))

    assert result.measured == 3
    after = await _history(user_id)
    assert [(row.id, row.perf_signals) for row in after] == signals_before
    assert sum(1 for row in after if row.perf_signals) == 1
    assert infer_performance_attributes(after, now=NOW) == attributes_before
    assert sum(1 for row in after if ef.comparable_ride_ef(row) is not None) == 3


async def _old_ride(
    db, user_id: str, name: str, days_ago: int, hr_quality: dict | None = None
) -> None:
    row = await crud.upsert_ride_metric(
        db,
        user_id,
        strava_activity_id=90_000 + days_ago,
        activity_source="intervals",
        external_activity_id=name,
        activity_date=(TODAY - timedelta(days=days_ago)).isoformat(),
        duration_seconds=3600,
        normalized_power_w=200,
        avg_power_w=196,
        intensity_factor=0.7,
    )
    row.hr_quality = hr_quality


@pytest.mark.asyncio
async def test_the_backfill_reaches_back_twelve_months_past_other_activities(
    monkeypatch,
):
    """ai-trainer-ops#400: the chart's 12 months, whatever else was recorded.

    A ride an earlier run marked or measured is not fetched again.
    """
    user_id = await _athlete("ef-year@example.com", rides=0)
    marked = {ef.HR_QUALITY_BACKFILL_KEY: ef.BACKFILL_NO_HEART_RATE}
    measured = dict(MEASURED_POWER)
    async with TestSessionLocal() as db:
        await _old_ride(db, user_id, "summer", 200)
        await _old_ride(db, user_id, "first-day", 364)
        await _old_ride(db, user_id, "too-old", 365)
        await _old_ride(db, user_id, "marked", 210, marked)
        await _old_ride(db, user_id, "measured", 220, measured)
        for i in range(600):
            db.add(
                models.RideMetric(
                    user_id=user_id,
                    strava_activity_id=50_000 + i,
                    activity_source="intervals",
                    external_activity_id=f"walk-{i}",
                    activity_name="Morning walk" if i % 2 else "Evening walk",
                    activity_date=(TODAY - timedelta(days=i // 4)).isoformat(),
                    sport_type="walking",
                    duration_seconds=1800,
                )
            )
        await db.commit()
    provider = _Provider([])

    result = await _run(monkeypatch, provider)

    assert provider.asked == ["summer", "first-day"]
    assert result.measured == 2
    again = _Provider([])
    await _run(monkeypatch, again)
    assert again.asked == []
