"""The app prices a ride itself; a provider's figure is the fallback (ai-trainer-ops#466).

The provider's load came first and unchecked. On a ride with power it stands on the
FTP stored at the provider, and on one without power it can miss most of the ride.
"""

from __future__ import annotations

import pytest

import crud
import models
from domain.fitness_ledger import LOAD_CHAIN_VERSION
from domain.training_load import (
    LOAD_SOURCE_DURATION,
    LOAD_SOURCE_HEART_RATE,
    LOAD_SOURCE_PACE,
    LOAD_SOURCE_POWER,
    LOAD_SOURCE_PROVIDER,
    LOAD_SOURCE_RPE,
    LoadSignals,
    format_load,
    hr_training_load,
    session_load,
)
from services import (
    ai_service,
    analysis,
    metrics_service,
    power_correction,
    prompts,
    summary_pipeline,
)
from services import load_chain_replay as job
from services.analysis import compute_ride_tss
from tests.conftest import TestSessionLocal

HOUR = 3600
HEART = {"max_heart_rate": 190, "resting_heart_rate": 50}


def _source(**signals) -> tuple[float, str]:
    load = session_load(LoadSignals(**signals))
    return load.tss, load.source


def _ride_without_power(**signals) -> tuple[float, str]:
    return _source(
        **{"sport_type": "Ride", "duration_seconds": 2 * HOUR, **HEART, **signals}
    )


# --- The ladder ----------------------------------------------------------------


@pytest.mark.parametrize("provider_load", [3.0, 90.0, 260.0])
def test_a_ride_without_power_is_priced_from_its_heart_rate(provider_load):
    own = hr_training_load(duration_seconds=2 * HOUR, avg_hr_bpm=125, **HEART)
    assert _ride_without_power(provider_load=provider_load, avg_hr_bpm=125) == (
        own,
        LOAD_SOURCE_HEART_RATE,
    )


@pytest.mark.parametrize("avg_hr", [None, 50, 39, 221])
def test_a_ride_without_a_usable_heart_rate_keeps_the_providers_figure(avg_hr):
    assert _ride_without_power(provider_load=90.0, avg_hr_bpm=avg_hr) == (
        90.0,
        LOAD_SOURCE_PROVIDER,
    )


@pytest.mark.parametrize(
    "provider_load, taken",
    [(19.9, False), (20.1, True), (264.0, True), (265.0, False)],
)
def test_a_figure_that_cannot_be_right_for_the_duration_is_not_taken(
    provider_load, taken
):
    source = _ride_without_power(provider_load=provider_load)[1]
    assert source == (LOAD_SOURCE_PROVIDER if taken else LOAD_SOURCE_DURATION)
    effort = _ride_without_power(provider_load=provider_load, perceived_effort=3)[1]
    assert effort == (LOAD_SOURCE_PROVIDER if taken else LOAD_SOURCE_RPE)


def test_watts_without_an_ftp_leave_the_ride_to_the_provider():
    """Its figure is a power load there, and better than one from heart rate."""
    signals = {"provider_load": 90.0, "avg_hr_bpm": 125}
    assert _ride_without_power(**signals, power_recorded=True) == (
        90.0,
        LOAD_SOURCE_PROVIDER,
    )
    assert _ride_without_power(**signals, power_recorded=True, power_tss=70.0) == (
        70.0,
        LOAD_SOURCE_POWER,
    )


@pytest.mark.parametrize("sport", ["Run", "Hike", "WeightTraining", "Workout", None])
def test_other_sports_keep_the_providers_figure(sport):
    """An easy hour costs little there, so the floor of a ride does not hold."""
    for load, avg_hr in ((60.0, 140), (5.0, 75)):
        assert _source(
            sport_type=sport,
            duration_seconds=HOUR,
            provider_load=load,
            avg_hr_bpm=avg_hr,
            **HEART,
        ) == (load, LOAD_SOURCE_PROVIDER)


def test_an_easy_heart_rate_is_no_argument_against_the_provider():
    """Without a resting heart rate the formula overstates easy work."""
    signals = {"sport_type": "Hike", "duration_seconds": HOUR, "max_heart_rate": 190}
    assert _source(**signals, provider_load=5.0, avg_hr_bpm=75) == (
        5.0,
        LOAD_SOURCE_PROVIDER,
    )
    assert _source(**signals, provider_load=5.0, avg_hr_bpm=100)[1] == (
        LOAD_SOURCE_HEART_RATE
    )


def test_other_sports_do_not_keep_a_figure_that_missed_the_session():
    signals = {
        "sport_type": "Run",
        "duration_seconds": HOUR,
        "avg_hr_bpm": 150,
        **HEART,
    }
    own = hr_training_load(duration_seconds=HOUR, avg_hr_bpm=150, **HEART)
    assert _source(**signals, provider_load=own / 3 - 1) == (
        own,
        LOAD_SOURCE_HEART_RATE,
    )
    assert _source(**signals, provider_load=own / 3 + 1)[1] == LOAD_SOURCE_PROVIDER
    assert _source(**signals, provider_load=140.0)[1] == LOAD_SOURCE_HEART_RATE
    paced = {"gap_speed_m_s": 3.0, "threshold_speed_m_s": 3.5}
    assert _source(**signals, **paced, provider_load=3.0)[1] == LOAD_SOURCE_PACE


def test_a_providers_figure_is_shown_as_an_estimate():
    assert (
        format_load(41, LOAD_SOURCE_PROVIDER)
        == "load ~41 (provider-computed, medium confidence)"
    )


# --- A ride on its way in ------------------------------------------------------


def _priced(**ride) -> dict:
    return analysis.build_ride_metrics_chain(
        [
            {
                "strava_activity_id": 1,
                "activity_date": "2026-07-01",
                "sport_type": "GravelRide",
                "duration_seconds": 2 * HOUR,
                "_summary_tss": 90.0,
                **ride,
            }
        ],
        240.0,
        **HEART,
    )[0]


def test_a_ride_with_normalized_power_is_held_against_the_apps_ftp():
    metric = _priced(_summary_np_w=180, _summary_avg_hr_bpm=130)
    assert metric["tss"] == compute_ride_tss(2 * HOUR, 180.0, 240.0)
    assert metric["tss_source"] == "power"
    assert "TSS" in metric["summary"]


def test_a_ride_with_power_and_no_ftp_keeps_the_providers_figure():
    [metric] = analysis.build_ride_metrics_chain(
        [
            {
                "strava_activity_id": 1,
                "activity_date": "2026-07-01",
                "sport_type": "Ride",
                "duration_seconds": 2 * HOUR,
                "_summary_tss": 90.0,
                "_summary_np_w": 180,
                "_summary_avg_hr_bpm": 130,
            }
        ],
        0.0,
        **HEART,
    )
    assert (metric["tss"], metric["tss_source"]) == (90.0, "provider")


def test_a_strap_that_was_off_for_most_of_the_ride_prices_nothing():
    def streams(worn: int) -> dict:
        return {
            "time": {"data": list(range(100))},
            "heartrate": {"data": [130] * worn + [0] * (100 - worn)},
        }

    on = _priced(_summary_avg_hr_bpm=130, streams=streams(60))
    off = _priced(_summary_avg_hr_bpm=130, streams=streams(40))
    assert on["tss_source"] == "heart_rate"
    assert (off["tss"], off["tss_source"]) == (90.0, "provider")
    assert off["avg_heart_rate_bpm"] == 130


# --- Stored rides --------------------------------------------------------------


def _row(number: int, **values) -> models.RideMetric:
    return models.RideMetric(
        **{
            "strava_activity_id": number,
            "external_activity_id": str(number),
            "activity_source": "intervals",
            "activity_date": f"2026-07-{number:02}",
            "sport_type": "Ride",
            "duration_seconds": 2 * HOUR,
            "tss": 90.0,
            "tss_source": "provider",
            "ftp_used": 240,
            "ride_purpose": "endurance",
            "summary": "Endurance · TSS 90 · 2h00m",
            **values,
        }
    )


async def _athlete(rows, **user) -> str:
    async with TestSessionLocal() as db:
        athlete = models.User(
            email="rider@example.com",
            hashed_password="x",
            **{"current_ftp": 260, "load_chain_version": 1, **HEART, **user},
        )
        db.add(athlete)
        await db.flush()
        for row in rows:
            row.user_id = athlete.id
            db.add(row)
        await db.commit()
        return athlete.id


async def _stored(user_id: str) -> list[models.RideMetric]:
    async with TestSessionLocal() as db:
        return await crud.get_all_ride_metrics_ordered(db, user_id)


async def _run() -> job.ReplayResult:
    return await job.run_load_chain_replay(TestSessionLocal)


@pytest.mark.asyncio
async def test_stored_provider_loads_are_priced_again_once():
    user_id = await _athlete(
        [
            _row(1, normalized_power_w=180, avg_power_w=160, avg_heart_rate_bpm=130),
            _row(2, avg_heart_rate_bpm=125),
            _row(3),
            _row(4, sport_type="Hike", avg_heart_rate_bpm=95, tss=30.0),
            _row(5, tss=70.0, tss_source="heart_rate"),
            _row(6, tss=4.0),
        ]
    )
    assert await _run() == job.ReplayResult(users=1, failed=0)

    rides = await _stored(user_id)
    assert [(r.tss, r.tss_source) for r in rides] == [
        # The FTP the ride was stored with, not today's.
        (compute_ride_tss(2 * HOUR, 180.0, 240.0), "power"),
        (
            hr_training_load(duration_seconds=2 * HOUR, avg_hr_bpm=125, **HEART),
            "heart_rate",
        ),
        (90.0, "provider"),
        (30.0, "provider"),
        (70.0, "heart_rate"),
        (100.0, "duration"),
    ]
    assert rides[0].ftp_used == 240 and rides[0].intensity_factor == 0.75
    assert rides[0].summary == "Endurance · NP 180 W · TSS 112 · 2h00m"
    assert rides[1].summary.startswith("Endurance · load ~")
    assert rides[2].summary.startswith("Endurance · load ~90 (provider-computed")
    assert rides[4].summary == "Endurance · TSS 90 · 2h00m"

    chain = [(r.ctl_after, r.atl_after, r.tsb_after, r.ctl_by_sport) for r in rides]
    metrics_service.replay_load_chain(rides)
    assert chain == [
        (r.ctl_after, r.atl_after, r.tsb_after, r.ctl_by_sport) for r in rides
    ]
    assert rides[-1].ctl_after > 0

    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        assert user.load_chain_version == LOAD_CHAIN_VERSION
        # And again would change nothing.
        await job.replay_user(db, user)
        assert not [row for row in db.dirty if db.is_modified(row)]
    assert await _run() == job.ReplayResult(users=0, failed=0)


@pytest.mark.asyncio
async def test_an_effort_the_athlete_logged_comes_before_the_duration():
    user_id = await _athlete([_row(1, tss=4.0)])
    async with TestSessionLocal() as db:
        db.add(
            models.WorkoutLog(
                user_id=user_id,
                date="2026-07-01",
                sport_type="cycling",
                actual_duration_minutes=120,
                completed_at="2026-07-01T10:00:00",
                perceived_effort=2,
            )
        )
        await db.commit()
    await _run()
    assert (await _stored(user_id))[0].tss_source == "rpe"


def test_only_a_providers_load_is_priced_again():
    row = _row(1, tss_source="heart_rate", normalized_power_w=180)
    assert not job.reprice_provider_load(
        row,
        ftp=240,
        threshold_speed_m_s=None,
        perceived_effort=None,
        **HEART,
    )
    assert (row.tss, row.tss_source) == (90.0, "heart_rate")


@pytest.mark.asyncio
async def test_a_ride_with_power_and_no_ftp_stays_as_it_is():
    user_id = await _athlete(
        [_row(1, normalized_power_w=180, avg_heart_rate_bpm=130, ftp_used=None)],
        current_ftp=None,
    )
    await _run()
    assert (await _stored(user_id))[0].tss_source == "provider"


@pytest.mark.asyncio
async def test_what_the_athlete_said_stays():
    said = {
        "ride_purpose": "recovery",
        "classification_confidence": "athlete",
        "classification_reason": "You said so.",
        "label_override": "Great",
        "user_note": "windy",
        "coach_note": "well done",
        "feel_legs": "heavy",
        "power_deviation_choice_pct": 10.0,
    }
    user_id = await _athlete([_row(1, avg_heart_rate_bpm=125, **said)])
    await _run()
    [ride] = await _stored(user_id)
    assert ride.tss_source == "heart_rate"
    assert {key: getattr(ride, key) for key in said} == said


@pytest.mark.asyncio
async def test_a_power_correction_is_applied_once_and_can_be_taken_back():
    raw = {
        "normalized_power_w": 200,
        "avg_power_w": 180,
        "provider_tss": 108.0,
        "summary": "Endurance · NP 200 W · TSS 108 · 2h00m",
    }
    user_id = await _athlete(
        [
            _row(
                1,
                normalized_power_w=182,
                avg_power_w=164,
                tss=89.3,
                power_correction={"deviation_pct": 10.0, "raw": raw},
            )
        ]
    )
    await _run()
    [ride] = await _stored(user_id)
    assert ride.tss == compute_ride_tss(2 * HOUR, 200 / 1.1, 240.0)
    assert ride.normalized_power_w == 182
    assert ride.power_correction == {"deviation_pct": 10.0, "raw": raw}

    assert power_correction.reapply_to_row(ride, [], 260)
    assert (ride.tss, ride.tss_source) == (
        compute_ride_tss(2 * HOUR, 200.0, 240.0),
        "power",
    )


@pytest.mark.asyncio
async def test_a_blunted_heart_rate_prices_nothing():
    """While a medication lowers it, the figure stays the provider's (#184)."""
    user_id = await _athlete(
        [_row(1, avg_heart_rate_bpm=100)], heart_rate_targets_off=True
    )
    await _run()
    assert (await _stored(user_id))[0].tss_source == "provider"


@pytest.mark.asyncio
async def test_the_badge_and_the_last_ride_feedback_follow_the_new_load(monkeypatch):
    planned = {
        "date": "2026-07-01",
        "workoutType": "endurance",
        "durationMinutes": 120,
        "targetPower": {"low": 150, "high": 180},
    }
    user_id = await _athlete(
        [
            _row(
                1,
                normalized_power_w=180,
                matched_plan_snapshot=planned,
                match_score=1,
                match_label="old",
            )
        ]
    )
    async with TestSessionLocal() as db:
        await crud.upsert_rider_assessment(
            db, user_id, estimated_ftp=250, last_ride_feedback="TSS 90"
        )
        await db.commit()
    await _run()
    [ride] = await _stored(user_id)
    assert ride.match_label != "old"
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        assert "TSS 112" in user.rider_assessment.last_ride_feedback


def test_a_new_ftp_prices_every_ride_with_normalized_power():
    """Also one that had to take another source while there was no FTP."""
    rides = [
        _row(1, normalized_power_w=180),
        _row(2, normalized_power_w=180, tss_source="heart_rate"),
        _row(3, normalized_power_w=180, sport_type="Run"),
    ]
    metrics_service._recalculate_metric_chain(rides, 200)
    own = compute_ride_tss(2 * HOUR, 180.0, 200.0)
    assert [(r.tss, r.tss_source) for r in rides] == [
        (own, "power"),
        (own, "power"),
        (90.0, "provider"),
    ]


# --- Where the load is written out ---------------------------------------------


def test_the_login_summary_says_which_load_is_an_estimate():
    def told(source: str | None) -> str:
        return prompts.refresh_login_summary_user(
            None,
            None,
            None,
            250,
            None,
            latest_ride_sport_type="Ride",
            latest_ride_tss=81.4,
            latest_ride_tss_source=source,
        )

    assert "TSS 81" in told("power") and "TSS 81" in told(None)
    assert "load ~81 (estimated from HR" in told("heart_rate")


@pytest.mark.parametrize(
    "language, source, text",
    [
        (None, "power", "TSS 90"),
        (None, "provider", "load ~90 (provider-computed"),
        ("German", "power", "TSS 90"),
        ("German", "provider", "Belastung ~90 (geschätzt)"),
    ],
)
def test_the_fallback_summary_says_it_too(language, source, text):
    summary = ai_service._fallback_login_summary_from_rides(
        [_row(1, tss_source=source)], language
    )
    assert text in summary


@pytest.mark.asyncio
async def test_the_summary_is_told_where_the_load_comes_from(monkeypatch):
    seen = {}

    async def refresh(*_args, **kwargs):
        seen.update(kwargs)
        return "A summary."

    monkeypatch.setattr(ai_service, "generate_login_summary", refresh)
    user_id = await _athlete([_row(1, tss_source="heart_rate")])
    async with TestSessionLocal() as db:
        await crud.upsert_rider_assessment(db, user_id, estimated_ftp=250)
        await db.commit()
        user = await crud.get_user_by_id(db, user_id)
        await summary_pipeline.regenerate(db, user, provider="gemini")
    assert seen["latest_ride_tss_source"] == "heart_rate"
