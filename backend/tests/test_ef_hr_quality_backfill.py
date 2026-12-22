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
from services import ef_hr_quality_backfill as backfill
from services import intervals_service
from services.dates import app_today
from services.intervals_service import IntervalsAuthError, IntervalsDataUnavailable
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

NOW = datetime.now(timezone.utc)
TODAY = app_today(NOW)

# What analysis stored on a ride before #389: a power envelope, no HR quality.
LEGACY_SIGNALS = {"duration_s": 3600, "power_curve": {"20": 200}}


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
        sport_type="cycling",
        duration_seconds=3600,
        normalized_power_w=200,
        avg_power_w=196,
        intensity_factor=0.7,
        perf_signals=dict(LEGACY_SIGNALS),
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
        {"normalized_power_w": 220, "avg_power_w": 200},  # VI 1.10
        {"intensity_factor": 0.9},
        {"intensity_factor": 0.5},
        {"intensity_factor": None},
        {"perf_signals": None},
        {"perf_signals": {}},
        {"perf_signals": dict(LEGACY_SIGNALS, **{ef.HR_COVERAGE_KEY: 1.0})},
        {"perf_signals": dict(LEGACY_SIGNALS, **{ef.HR_QUALITY_BACKFILL_KEY: "x"})},
    ],
)
def test_a_ride_that_could_not_count_or_is_done_is_left_alone(fields):
    assert not ef.needs_hr_quality_backfill(_row(**fields))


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


def test_a_measured_stream_adds_the_analysis_figures_and_keeps_the_rest():
    row = _row(avg_heart_rate_bpm=None)
    outcome = backfill.apply_stream_quality(
        row, intervals_service.sanitize_intervals_streams(_streams())
    )
    assert outcome == backfill.MEASURED
    assert row.perf_signals[ef.HR_COVERAGE_KEY] == 1.0
    assert row.perf_signals[ef.HR_SPIKE_SHARE_KEY] == 0.0
    assert row.perf_signals[ef.HR_VALID_AVG_KEY] == 131.0
    assert row.perf_signals["power_curve"] == {"20": 200}
    assert ef.HR_QUALITY_BACKFILL_KEY not in row.perf_signals
    assert row.avg_heart_rate_bpm == 131
    # And now the ride counts.
    assert ef.comparable_ride_ef(row) == round(200 / 131.0, 3)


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
    assert row.perf_signals[ef.HR_QUALITY_BACKFILL_KEY] == ef.BACKFILL_NO_HEART_RATE
    assert row.avg_heart_rate_bpm is None
    assert not ef.needs_hr_quality_backfill(row)


def test_no_stream_at_all_marks_the_ride():
    row = _row(avg_heart_rate_bpm=None)
    assert backfill.apply_stream_quality(row, {}) == ef.BACKFILL_NO_STREAM
    assert row.perf_signals[ef.HR_QUALITY_BACKFILL_KEY] == ef.BACKFILL_NO_STREAM
    assert row.perf_signals["power_curve"] == {"20": 200}


def test_transient_failures_on_separate_days_are_counted_then_marked():
    row = _row()
    outcomes = [
        backfill.record_transient_failure(row, TODAY + timedelta(days=day))
        for day in range(ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS)
    ]
    assert outcomes == [backfill.DEFERRED] * (
        ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS - 1
    ) + [ef.BACKFILL_FAILED]
    assert row.perf_signals[ef.HR_QUALITY_BACKFILL_KEY] == ef.BACKFILL_FAILED
    assert ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY not in row.perf_signals
    assert ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY not in row.perf_signals
    assert not ef.needs_hr_quality_backfill(row)


def test_an_outage_of_a_few_hours_costs_a_ride_one_attempt():
    row = _row()
    for _ in range(ef.HR_QUALITY_BACKFILL_MAX_ATTEMPTS + 2):
        assert backfill.record_transient_failure(row, TODAY) == backfill.DEFERRED
    assert row.perf_signals[ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY] == 1
    assert row.perf_signals[ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY] == (
        TODAY.isoformat()
    )
    assert ef.needs_hr_quality_backfill(row)


def test_a_measurement_after_a_failed_attempt_clears_the_count():
    row = _row()
    backfill.record_transient_failure(row, TODAY)
    assert row.perf_signals[ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY] == 1
    backfill.apply_stream_quality(
        row, intervals_service.sanitize_intervals_streams(_streams())
    )
    assert ef.HR_QUALITY_BACKFILL_ATTEMPTS_KEY not in row.perf_signals
    assert ef.HR_QUALITY_BACKFILL_LAST_ATTEMPT_KEY not in row.perf_signals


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


async def _athlete(email: str, *, rides: int = 1, auto_sync: bool = True) -> str:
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
                duration_seconds=3600,
                normalized_power_w=200,
                avg_power_w=196,
                intensity_factor=0.7,
                perf_signals=dict(LEGACY_SIGNALS),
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
        return [row.perf_signals for row in rows]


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
    assert backfill.BACKOFF.until == NOW + timedelta(
        seconds=backfill.RATE_LIMIT_BACKOFF_S
    )

    paused = _Provider([])
    later = NOW + timedelta(seconds=backfill.RATE_LIMIT_BACKOFF_S - 1)
    result = await _run(monkeypatch, paused, now=later)
    assert result.skipped_for_backoff
    assert paused.asked == []

    after = NOW + timedelta(seconds=backfill.RATE_LIMIT_BACKOFF_S)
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
    assert await _signals(user_id) == [LEGACY_SIGNALS]


def test_the_pause_doubles_on_each_429_in_a_row_up_to_a_day():
    pause = backfill._Backoff()
    waits = []
    for _ in range(7):
        pause.hit(NOW)
        waits.append((pause.until - NOW).total_seconds())
    hour = backfill.RATE_LIMIT_BACKOFF_S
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
    assert (await _signals(ids[0])) == [LEGACY_SIGNALS]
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
        LEGACY_SIGNALS, **{ef.HR_COVERAGE_KEY: 0.5, ef.HR_SPIKE_SHARE_KEY: 0.2}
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
    assert await _signals(user_id) == [fresh]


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
    assert ef.EFFICIENCY_HISTORY_ROW_LIMIT == 500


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
    hour = backfill.RATE_LIMIT_BACKOFF_S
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
