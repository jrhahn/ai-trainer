"""The Efficiency Factor trend: power per heartbeat across weeks (ai-trainer-ops#389)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import crud
import models
from domain import athlete_states, efficiency_factor as ef, medical_line
from services import plan_context, plan_priors
from services.analysis import compute_ride_performance_signals
from services.dates import app_today
from services.prompts import coach_static_prefix, efficiency_factor_section
from tests.conftest import TestSessionLocal

TODAY = date(2026, 12, 20)

CLEAN = {
    ef.HR_COVERAGE_KEY: 1.0,
    ef.HR_SPIKE_SHARE_KEY: 0.0,
    ef.HR_VALID_AVG_KEY: 130.0,
}


def _ride(
    on: date = TODAY,
    *,
    np_w: float | None = 195,
    avg_w: float | None = None,
    hr: float = 130.0,
    duration: int = 3600,
    intensity: float | None = 0.7,
    sport: str | None = "Ride",
    signals: dict | None = None,
):
    blob = dict(CLEAN, **{ef.HR_VALID_AVG_KEY: hr}) if signals is None else signals
    if avg_w is None and np_w is not None:
        avg_w = np_w / 1.02  # a steady ride
    return SimpleNamespace(
        activity_date=on.isoformat(),
        sport_type=sport,
        duration_seconds=duration,
        normalized_power_w=np_w,
        avg_power_w=avg_w,
        intensity_factor=intensity,
        perf_signals=blob,
    )


# -- The thresholds are what the issue asked for ------------------------------


def test_the_comparable_ride_thresholds_are_named_and_pinned():
    assert ef.EF_MIN_DURATION_S == 45 * 60
    assert ef.EF_MAX_VARIABILITY_INDEX == 1.20
    assert (ef.EF_MIN_INTENSITY_FACTOR, ef.EF_MAX_INTENSITY_FACTOR) == (0.55, 0.80)
    assert ef.EF_MIN_HR_COVERAGE == 0.95
    assert ef.EF_MAX_HR_SPIKE_SHARE == 0.01
    assert ef.HR_SPIKE_BPM_PER_S == 10.0
    assert (ef.HR_PLAUSIBLE_MIN_BPM, ef.HR_PLAUSIBLE_MAX_BPM) == (40, 220)


def test_the_trend_window_and_minimum_are_named_and_pinned():
    assert ef.EF_WINDOW_DAYS == 28
    assert ef.EF_MIN_RIDES_PER_WINDOW == 3
    assert ef.EF_TREND_CHANGE == 0.04


# -- The heart-rate stream ----------------------------------------------------


def test_a_clean_stream_is_fully_covered_with_no_spikes():
    hr = [120 + (i % 3) for i in range(600)]
    quality = ef.hr_stream_quality(hr, list(range(600)))

    assert quality[ef.HR_COVERAGE_KEY] == 1.0
    assert quality[ef.HR_SPIKE_SHARE_KEY] == 0.0
    assert quality[ef.HR_VALID_AVG_KEY] == pytest.approx(121.0, abs=0.1)


def test_dropouts_lower_the_coverage_but_not_the_average():
    hr = [130] * 90 + [0] * 10
    quality = ef.hr_stream_quality(hr, list(range(100)))

    assert quality[ef.HR_COVERAGE_KEY] == 0.9
    assert quality[ef.HR_VALID_AVG_KEY] == 130.0
    # Across a dropout the step is measured over the gap, so it is no spike.
    assert quality[ef.HR_SPIKE_SHARE_KEY] == 0.0


def test_a_jump_no_heart_makes_in_a_second_is_a_spike():
    hr = [120] * 100
    hr[50] = 150  # +30 and -30 bpm in one second each
    quality = ef.hr_stream_quality(hr, list(range(100)))

    assert quality[ef.HR_SPIKE_SHARE_KEY] == round(2 / 99, 4)


def test_a_step_at_the_spike_rate_is_not_a_spike():
    hr = [120, 130, 120]
    assert ef.hr_stream_quality(hr, [0, 1, 2])[ef.HR_SPIKE_SHARE_KEY] == 0.0
    hr = [120, 131, 120]
    assert ef.hr_stream_quality(hr, [0, 1, 2])[ef.HR_SPIKE_SHARE_KEY] == 1.0


def test_implausible_values_do_not_count_as_heart_rate():
    hr = [39, 40, 220, 221, None, "x"]
    quality = ef.hr_stream_quality(hr, list(range(6)))

    assert quality[ef.HR_COVERAGE_KEY] == round(2 / 6, 4)
    assert quality[ef.HR_VALID_AVG_KEY] == 130.0


def test_a_stream_without_heart_rate_or_out_of_step_has_no_quality():
    assert ef.hr_stream_quality([], []) is None
    assert ef.hr_stream_quality([120, 121], [0]) is None
    assert ef.hr_stream_quality([0, 0], [0, 1]) == {
        ef.HR_COVERAGE_KEY: 0.0,
        ef.HR_SPIKE_SHARE_KEY: 0.0,
    }


def test_the_analysis_stores_the_quality_with_the_ride_signals():
    n = 3000
    streams = {
        "watts": {"data": [200] * n},
        "time": {"data": list(range(n))},
        "heartrate": {"data": [140] * (n - 30) + [0] * 30},
    }
    signals = compute_ride_performance_signals(streams)

    assert signals[ef.HR_COVERAGE_KEY] == 0.99
    assert signals[ef.HR_SPIKE_SHARE_KEY] == 0.0
    assert signals[ef.HR_VALID_AVG_KEY] == 140.0


def test_a_ride_without_heart_rate_stores_no_quality():
    streams = {"watts": {"data": [200] * 100}, "time": {"data": list(range(100))}}

    assert ef.HR_COVERAGE_KEY not in compute_ride_performance_signals(streams)


# -- Which rides are comparable -----------------------------------------------


def test_a_steady_endurance_ride_with_clean_heart_rate_counts():
    assert ef.comparable_ride_ef(_ride(np_w=195, hr=130)) == 1.5


@pytest.mark.parametrize(
    ("duration", "counts"), [(45 * 60, True), (45 * 60 - 1, False), (None, False)]
)
def test_a_ride_needs_45_minutes(duration, counts):
    assert (ef.comparable_ride_ef(_ride(duration=duration)) is not None) is counts


@pytest.mark.parametrize(
    ("np_w", "avg_w", "counts"),
    [
        (239, 200, True),
        (240, 200, True),  # 1.20 itself
        (241, 200, False),
        (200, 0, False),
        (None, 200, False),
    ],
)
def test_a_ride_needs_fairly_even_power(np_w, avg_w, counts):
    ride = _ride(np_w=np_w, avg_w=avg_w)
    assert (ef.comparable_ride_ef(ride) is not None) is counts


@pytest.mark.parametrize(
    ("intensity", "counts"),
    [
        (0.55, True),
        (0.549, False),
        (0.80, True),
        (0.801, False),
        (None, False),
    ],
)
def test_a_ride_needs_endurance_intensity(intensity, counts):
    assert (ef.comparable_ride_ef(_ride(intensity=intensity)) is not None) is counts


@pytest.mark.parametrize(
    ("coverage", "spikes", "counts"),
    [
        (0.95, 0.01, True),
        (0.9499, 0.0, False),
        (1.0, 0.0101, False),
    ],
)
def test_a_ride_needs_a_clean_heart_rate_stream(coverage, spikes, counts):
    signals = {
        ef.HR_COVERAGE_KEY: coverage,
        ef.HR_SPIKE_SHARE_KEY: spikes,
        ef.HR_VALID_AVG_KEY: 130.0,
    }
    assert (ef.comparable_ride_ef(_ride(signals=signals)) is not None) is counts


@pytest.mark.parametrize(
    "signals",
    [
        None,
        {},
        {"avg_hr": 130, "power_curve": {}},
        {ef.HR_COVERAGE_KEY: 1.0, ef.HR_SPIKE_SHARE_KEY: 0.0},
        {ef.HR_COVERAGE_KEY: True, ef.HR_SPIKE_SHARE_KEY: 0.0, "hr_valid_avg": 130},
    ],
)
def test_a_ride_analysed_before_the_quality_was_stored_does_not_count(signals):
    ride = _ride()
    ride.perf_signals = signals
    assert ef.comparable_ride_ef(ride) is None


@pytest.mark.parametrize("sport", ["Ride", "VirtualRide"])
def test_a_road_ride_counts_outdoors_and_virtual(sport):
    assert ef.comparable_ride_ef(_ride(sport=sport)) == 1.5


@pytest.mark.parametrize(
    "sport",
    [
        "MountainBikeRide",
        "EMountainBikeRide",
        "MTB",
        "GravelRide",
        "Gravel Bike",
        "Cyclocross",
        "EBikeRide",
        "Velomobile",
        "Handcycle",
        # No word on which bike it was.
        "cycling",
        "Workout",
        "",
        None,
        "Run",
    ],
)
def test_any_other_type_does_not_count(sport):
    assert ef.comparable_ride_ef(_ride(sport=sport)) is None


def test_an_implausible_ef_does_not_count():
    assert ef.comparable_ride_ef(_ride(np_w=60, avg_w=58, hr=130)) is None
    assert ef.comparable_ride_ef(_ride(np_w=600, avg_w=590, hr=140)) is None


# -- The trend ----------------------------------------------------------------


def _weeks(efs_previous: list[float], efs_recent: list[float]) -> list:
    rows = []
    for i, value in enumerate(efs_previous):
        rows.append(_ride(TODAY - timedelta(days=30 + 3 * i), np_w=value * 130))
    for i, value in enumerate(efs_recent):
        rows.append(_ride(TODAY - timedelta(days=2 + 3 * i), np_w=value * 130))
    return rows


def test_too_few_comparable_rides_say_nothing_about_a_trend():
    trend = ef.efficiency_trend(_weeks([1.5, 1.5, 1.5], [1.6, 1.6]), TODAY)

    assert trend.direction == ef.INSUFFICIENT
    assert trend.change is None
    assert (trend.previous_rides, trend.recent_rides) == (3, 2)
    assert len(trend.points) == 5


def test_three_rides_a_window_are_enough():
    trend = ef.efficiency_trend(_weeks([1.5] * 3, [1.6] * 3), TODAY)

    assert trend.direction == ef.RISING
    assert trend.previous_median == 1.5
    assert trend.recent_median == 1.6
    assert trend.change == pytest.approx(0.0667, abs=1e-4)


def test_a_clear_fall_is_falling():
    trend = ef.efficiency_trend(_weeks([1.6] * 4, [1.5] * 4), TODAY)

    assert trend.direction == ef.FALLING


@pytest.mark.parametrize(
    ("recent", "direction"),
    [(1.56, ef.RISING), (1.55, ef.STEADY), (1.45, ef.STEADY), (1.44, ef.FALLING)],
)
def test_four_percent_is_the_line_between_steady_and_moving(recent, direction):
    assert ef.efficiency_trend(_weeks([1.5] * 3, [recent] * 3), TODAY).direction == (
        direction
    )


def test_the_median_does_not_follow_one_odd_ride():
    trend = ef.efficiency_trend(_weeks([1.5] * 3, [1.5, 1.5, 2.5]), TODAY)

    assert trend.direction == ef.STEADY


def test_mountain_bike_rides_do_not_move_the_trend():
    # ai-trainer-ops#411: the same rider's EF is lower on the mountain bike.
    road = _weeks([1.5] * 3, [1.5] * 3)
    trail = [
        _ride(TODAY - timedelta(days=d), np_w=1.2 * 130, sport="MountainBikeRide")
        for d in range(0, 20)
    ]

    assert ef.efficiency_trend(road + trail, TODAY) == ef.efficiency_trend(road, TODAY)
    assert ef.efficiency_trend(road, TODAY).direction == ef.STEADY


def test_mountain_bike_rides_do_not_fill_a_window():
    rows = _weeks([1.5] * 3, [1.6] * 2)
    rows.append(_ride(TODAY, np_w=1.6 * 130, sport="MountainBikeRide"))
    trend = ef.efficiency_trend(rows, TODAY)

    assert trend.recent_rides == 2
    assert trend.direction == ef.INSUFFICIENT


def test_the_windows_are_the_last_28_days_and_the_28_before():
    rows = [
        _ride(TODAY - timedelta(days=27), np_w=1.6 * 130),
        _ride(TODAY - timedelta(days=28), np_w=1.5 * 130),
        _ride(TODAY - timedelta(days=55), np_w=1.5 * 130),
        _ride(TODAY - timedelta(days=56), np_w=9),  # outside both
        _ride(TODAY + timedelta(days=1), np_w=1.6 * 130),  # not yet
    ]
    trend = ef.efficiency_trend(rows, TODAY)

    assert (trend.recent_rides, trend.previous_rides) == (1, 2)


def test_the_chart_reaches_back_twelve_months():
    assert ef.EF_CHART_DAYS == 365
    assert ef.chart_start(date(2026, 12, 20)) == date(2025, 12, 21)


def test_rides_older_than_the_windows_do_not_move_the_trend():
    # The chart covers 12 months (ai-trainer-ops#400); the verdict still compares
    # the last 28 days with the 28 before, whatever the months before hold.
    weeks = _weeks([1.5] * 3, [1.6] * 3)
    summer = [_ride(TODAY - timedelta(days=d), np_w=2.0 * 130) for d in range(56, 365)]
    alone = ef.efficiency_trend(weeks, TODAY)
    trend = ef.efficiency_trend(weeks + summer, TODAY)

    assert len(trend.points) == len(alone.points) + len(summer)
    assert replace(trend, points=[]) == replace(alone, points=[])
    assert trend.direction == ef.RISING


def test_the_chart_is_in_date_order_and_bounded():
    rows = [
        _ride(TODAY - timedelta(days=ef.EF_CHART_DAYS)),
        _ride(TODAY - timedelta(days=ef.EF_CHART_DAYS - 1)),
        _ride(TODAY),
        _ride(TODAY - timedelta(days=10)),
        SimpleNamespace(activity_date="not a date"),
    ]
    points = ef.efficiency_trend(rows, TODAY).points

    assert [p.on for p in points] == [
        TODAY - timedelta(days=ef.EF_CHART_DAYS - 1),
        TODAY - timedelta(days=10),
        TODAY,
    ]


def test_the_statement_carries_both_medians_and_the_change():
    trend = ef.efficiency_trend(_weeks([1.5] * 3, [1.6] * 4), TODAY)

    assert ef.trend_statement(trend) == (
        "Median EF 1.50 on 3 comparable rides in the 28 days before, 1.60 on 4 in "
        "the last 28 days (+7 %)."
    )


# -- What the coach is told -------------------------------------------------------


def _trend(direction: str):
    efs = {
        ef.RISING: ([1.5] * 3, [1.6] * 3),
        ef.FALLING: ([1.6] * 3, [1.5] * 3),
        ef.STEADY: ([1.5] * 3, [1.5] * 3),
        ef.INSUFFICIENT: ([1.5], [1.6]),
    }[direction]
    return ef.efficiency_trend(_weeks(*efs), TODAY)


@pytest.mark.parametrize("direction", [ef.STEADY, ef.INSUFFICIENT])
def test_the_coach_hears_nothing_while_the_trend_holds_or_is_unknown(direction):
    assert efficiency_factor_section(_trend(direction)) == ""
    assert efficiency_factor_section(None) == ""


def test_a_rise_is_progress_the_coach_may_name():
    section = efficiency_factor_section(_trend(ef.RISING))

    assert "aerobic progress you may name" in section
    assert "road rides only, outdoors or virtual" in section
    assert "Median EF 1.50" in section
    assert "caution" not in section


def test_a_fall_asks_for_caution_and_never_blocks_a_session():
    section = efficiency_factor_section(_trend(ef.FALLING))

    assert "a reason for more caution" in section
    assert "never cancels or blocks a session on its own" in section
    assert "was ill" not in section


@pytest.mark.parametrize("direction", [ef.RISING, ef.FALLING])
def test_the_caveats_travel_with_the_figure(direction):
    section = efficiency_factor_section(_trend(direction))

    for caveat in ("Heat", "fuelling", "fatigue", "caffeine", "wrist-optical"):
        assert caveat in section


def test_a_fall_after_an_illness_asks_for_more_care_without_a_diagnosis():
    section = efficiency_factor_section(
        _trend(ef.FALLING), illness_until=date(2026, 12, 10)
    )

    assert "ill until 2026-12-10" in section
    assert "never as a diagnosis" in section
    # The app's own not-a-doctor line, reused rather than reworded.
    assert medical_line.not_a_doctor(False) in section


def test_the_health_rule_is_not_said_twice():
    section = efficiency_factor_section(
        _trend(ef.FALLING),
        illness_until=date(2026, 12, 10),
        health_rule_present=True,
    )

    assert "ill until 2026-12-10" in section
    assert medical_line.not_a_doctor(False) not in section


def test_a_rise_says_nothing_of_an_illness():
    section = efficiency_factor_section(
        _trend(ef.RISING), illness_until=date(2026, 12, 10)
    )

    assert "was ill" not in section
    assert medical_line.not_a_doctor(False) not in section


def test_the_static_prefix_carries_none_of_it():
    assert "Efficiency Factor" not in coach_static_prefix()


# -- From the database ------------------------------------------------------------


async def _store(db, user_id: str, rows: list) -> None:
    for i, row in enumerate(rows):
        await crud.upsert_ride_metric(
            db,
            user_id,
            strava_activity_id=1000 + i,
            activity_date=row.activity_date,
            sport_type=row.sport_type,
            duration_seconds=row.duration_seconds,
            normalized_power_w=round(row.normalized_power_w),
            avg_power_w=round(row.avg_power_w),
            intensity_factor=row.intensity_factor,
            perf_signals=row.perf_signals,
        )


def _relative_weeks(today: date, previous: float, recent: float) -> list:
    rows = []
    for i in range(3):
        rows.append(_ride(today - timedelta(days=30 + 3 * i), np_w=previous * 130))
        rows.append(_ride(today - timedelta(days=2 + 3 * i), np_w=recent * 130))
    return rows


@pytest.mark.asyncio
async def test_the_last_illness_end_is_read_from_the_stated_states(db, user):
    await crud.record_state(
        db,
        user.id,
        athlete_states.StatedState("ill", date(2026, 12, 1), date(2026, 12, 5)),
        date(2026, 12, 1),
    )
    await crud.record_state(
        db,
        user.id,
        athlete_states.StatedState("tired", date(2026, 12, 15), None),
        date(2026, 12, 15),
    )

    assert await crud.last_illness_end(db, user.id, TODAY, date(2026, 11, 23)) == date(
        2026, 12, 5
    )
    assert await crud.last_illness_end(db, user.id, TODAY, date(2026, 12, 6)) is None
    # An illness said after today is not one yet.
    assert (
        await crud.last_illness_end(db, user.id, date(2026, 11, 30), date(2026, 11, 1))
        is None
    )


@pytest.mark.asyncio
async def test_an_illness_still_going_ends_today(db, user):
    await crud.record_state(
        db,
        user.id,
        athlete_states.StatedState("fever", date(2026, 12, 18), None, TODAY),
        TODAY,
    )

    assert await crud.last_illness_end(db, user.id, TODAY, TODAY) == TODAY


@pytest.mark.asyncio
async def test_the_writer_context_carries_a_falling_trend_after_an_illness(db, user):
    today = app_today()
    await _store(db, user.id, _relative_weeks(today, 1.6, 1.4))
    await crud.record_state(
        db,
        user.id,
        athlete_states.StatedState(
            "ill", today - timedelta(days=20), today - timedelta(days=15)
        ),
        today - timedelta(days=20),
    )
    await db.flush()

    context = await plan_context.plan_writer_context(db, user.id, [])

    keys = [key for key, _text in context.sections]
    assert "efficiency" in keys
    text = dict(context.sections)["efficiency"]
    assert "a reason for more caution" in text
    assert f"ill until {(today - timedelta(days=15)).isoformat()}" in text
    # The illness is over and out of the athlete-state section: the EF block
    # draws the line itself.
    assert plan_priors.HEALTH_REPLY_RULE not in context.coherence
    assert medical_line.not_a_doctor(False) in text


@pytest.mark.asyncio
async def test_the_health_rule_of_a_current_illness_is_not_repeated(db, user):
    today = app_today()
    await _store(db, user.id, _relative_weeks(today, 1.6, 1.4))
    await crud.record_state(
        db,
        user.id,
        athlete_states.StatedState("ill", today - timedelta(days=1), None, today),
        today,
    )
    await db.flush()

    context = await plan_context.plan_writer_context(db, user.id, [])

    assert context.coherence.count(plan_priors.HEALTH_REPLY_RULE) == 1
    assert medical_line.not_a_doctor(False) not in context.coherence


@pytest.mark.asyncio
async def test_a_steady_trend_adds_nothing_to_the_writer_context(db, user):
    today = app_today()
    await _store(db, user.id, _relative_weeks(today, 1.5, 1.5))
    await db.flush()

    context = await plan_context.plan_writer_context(db, user.id, [])

    assert "efficiency" not in [key for key, _text in context.sections]


@pytest.mark.asyncio
async def test_a_rise_reaches_the_writer_without_an_illness_lookup(
    db, user, monkeypatch
):
    today = app_today()
    await _store(db, user.id, _relative_weeks(today, 1.4, 1.6))
    await db.flush()

    async def no_lookup(*args, **kwargs):
        raise AssertionError("an illness only matters to a falling trend")

    monkeypatch.setattr(crud, "last_illness_end", no_lookup)
    section = await plan_context.efficiency_section_for_user(
        db, user.id, today, await plan_context.athlete_activity_history(db, user.id)
    )

    assert "aerobic progress" in section


def test_the_athlete_reads_the_block_under_its_own_title():
    title, function = plan_context.SECTION_SOURCES["efficiency"]

    assert title == "Efficiency Factor"
    assert function is ef.efficiency_trend


# -- The endpoint -------------------------------------------------------------


async def _rider_id() -> str:
    async with TestSessionLocal() as session:
        return (await crud.get_user_by_email(session, "rider@example.com")).id


@pytest.mark.asyncio
async def test_the_endpoint_says_too_few_rides_with_none(client, auth_headers):
    response = await client.get(
        "/api/v1/users/me/efficiency-factor", headers=auth_headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["direction"] == "insufficient"
    assert body["points"] == []
    assert body["windowDays"] == 28
    assert body["minRidesPerWindow"] == 3
    assert body["afterIllness"] is False
    assert body["healthNote"] is None


@pytest.mark.asyncio
async def test_the_endpoint_returns_the_rising_trend(client, auth_headers):
    user_id = await _rider_id()
    async with TestSessionLocal() as session:
        await _store(session, user_id, _relative_weeks(app_today(), 1.4, 1.6))
        await session.commit()

    body = (
        await client.get("/api/v1/users/me/efficiency-factor", headers=auth_headers)
    ).json()

    assert body["direction"] == "rising"
    assert len(body["points"]) == 6
    assert body["points"][0]["ef"] == pytest.approx(1.4, abs=0.01)
    assert body["recentRides"] == body["previousRides"] == 3
    assert body["change"] == pytest.approx(0.143, abs=0.005)
    assert body["healthNote"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(("header", "german"), [("de", True), ("en", False)])
async def test_a_fall_after_an_illness_carries_the_not_a_doctor_line(
    client, auth_headers, header, german
):
    user_id = await _rider_id()
    today = app_today()
    async with TestSessionLocal() as session:
        await _store(session, user_id, _relative_weeks(today, 1.6, 1.4))
        await crud.record_state(
            session,
            user_id,
            athlete_states.StatedState(
                "fever", today - timedelta(days=12), today - timedelta(days=8)
            ),
            today - timedelta(days=12),
        )
        await session.commit()

    body = (
        await client.get(
            "/api/v1/users/me/efficiency-factor",
            headers={**auth_headers, "X-App-Language": header},
        )
    ).json()

    assert body["direction"] == "falling"
    assert body["afterIllness"] is True
    assert body["healthNote"] == medical_line.not_a_doctor(german)


@pytest.mark.asyncio
async def test_a_fall_without_an_illness_draws_no_health_link(client, auth_headers):
    user_id = await _rider_id()
    async with TestSessionLocal() as session:
        await _store(session, user_id, _relative_weeks(app_today(), 1.6, 1.4))
        await session.commit()

    body = (
        await client.get("/api/v1/users/me/efficiency-factor", headers=auth_headers)
    ).json()

    assert body["direction"] == "falling"
    assert body["afterIllness"] is False
    assert body["healthNote"] is None


@pytest.mark.asyncio
async def test_the_endpoint_covers_twelve_months_of_a_busy_athlete(
    client, auth_headers
):
    """ai-trainer-ops#400: other activities do not push old rides off the chart.

    Two walks a day for a year are more rows than the 500 the endpoint used to
    read; the ride on the chart's first day still comes back, the one before it
    does not.
    """
    user_id = await _rider_id()
    today = app_today()
    first = today - timedelta(days=364)
    async with TestSessionLocal() as session:
        await _store(session, user_id, [_ride(first), _ride(first - timedelta(days=1))])
        for i in range(730):
            session.add(
                models.RideMetric(
                    user_id=user_id,
                    strava_activity_id=50_000 + i,
                    activity_source="intervals",
                    external_activity_id=f"walk-{i}",
                    activity_name="Morning walk" if i % 2 else "Evening walk",
                    activity_date=(today - timedelta(days=i // 2)).isoformat(),
                    sport_type="walking",
                    duration_seconds=1800,
                )
            )
        await session.commit()

    body = (
        await client.get("/api/v1/users/me/efficiency-factor", headers=auth_headers)
    ).json()

    assert [point["date"] for point in body["points"]] == [first.isoformat()]
