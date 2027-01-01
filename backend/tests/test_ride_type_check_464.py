"""A ride gets its stream whichever door it comes through, and stored types are
checked once (ai-trainer-ops#464)."""

import asyncio
from datetime import timedelta

import pytest
import sqlalchemy

import crud
import models
from domain import ride_purpose_question
from services import activity_sync, ride_ingest
from services.dates import app_today
from services.intervals_service import (
    IntervalsActivityNotFound,
    IntervalsAuthError,
    IntervalsDataUnavailable,
    intervals_activity_id,
)
from tests.conftest import TestSessionLocal
from tests.test_activity_sync import _create_user

# At the test athletes' FTP of 250 W: an easy 45 minutes with one bridge.
EASY = [120.0] * 2700
EASY[700:745] = [240.0] * 45
ENDURANCE = [170.0] * 5400
VO2 = [150.0] * 900 + ([290.0] * 180 + [120.0] * 180) * 5


def _stream(watts):
    return [
        {"type": "watts", "data": watts},
        {"type": "time", "data": list(range(len(watts)))},
    ]


def _detail(external_id: str) -> dict:
    return {
        "id": external_id,
        "name": "Ride",
        "type": "Ride",
        "start_date_local": f"{app_today().isoformat()}T10:00:00",
        "moving_time": 2700,
        "icu_average_watts": 120,
        "icu_weighted_avg_watts": 130,
        "icu_training_load": 21,
    }


class Provider:
    """intervals.icu, answering from ``streams`` and raising from ``errors``."""

    def __init__(self, monkeypatch, **streams):
        self.streams = streams
        self.errors: dict[str, Exception] = {}
        self.asked: list[str] = []
        self.delay = 0.0
        self.details: dict[str, dict] = {}
        monkeypatch.setattr(
            activity_sync, "fetch_intervals_activity_detail", self.detail
        )
        monkeypatch.setattr(
            activity_sync, "fetch_intervals_activity_streams", self.stream
        )

    async def detail(self, api_key, activity_id):
        self.asked.append(activity_id)
        await asyncio.sleep(self.delay)
        if activity_id in self.errors:
            raise self.errors[activity_id]
        return {**_detail(activity_id), **self.details.get(activity_id, {})}

    async def stream(self, api_key, activity_id):
        watts = self.streams.get(activity_id)
        return _stream(watts) if watts else []


# --- The open app sees the ride before the sync does -------------------------


async def _analyse(client, auth_headers, *ids: str):
    return await client.post(
        "/api/v1/ai/analyse-activities",
        headers=auth_headers,
        json={
            "source": "intervals",
            "activities": [
                {
                    "id": index + 1,
                    "externalId": external_id,
                    "name": "Ride",
                    "type": "Ride",
                    "distance": 20000,
                    "movingTime": 2700,
                    "elapsedTime": 2700,
                    "totalElevationGain": 50,
                    "startDate": f"2026-07-{index + 1:02d}T06:00:00Z",
                    "averageWatts": 120,
                    "weightedAverageWatts": 130,
                }
                for index, external_id in enumerate(ids)
            ],
        },
    )


async def _connect(email: str = "rider@example.com") -> None:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_email(db, email)
        user.current_ftp = 250
        db.add(models.IntervalsToken(user_id=user.id, api_key="k", athlete_id="i1"))
        await db.commit()


async def _rides(email: str = "rider@example.com") -> dict[str, models.RideMetric]:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_email(db, email)
        rows = await crud.get_all_ride_metrics_ordered(db, user.id)
        return {row.external_activity_id: row for row in rows}


@pytest.mark.asyncio
async def test_a_ride_the_browser_brings_has_its_stream(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _connect()
    Provider(monkeypatch, i1=VO2)

    assert (await _analyse(client, auth_headers, "i1")).status_code == 200

    ride = (await _rides())["i1"]
    assert ride.ride_purpose == "interval_vo2max"
    assert ride.perf_signals
    assert ride.strava_activity_id == intervals_activity_id("i1")
    # Priced with the provider's own load, as the sync prices it.
    assert (ride.tss, ride.tss_source) == (21, "provider")
    assert ride_ingest.type_is_checked(ride)
    # The model is asked about the list it was asked about before.
    asked = mock_ai_service["analyse_strava_activities"].await_args.kwargs
    assert asked["streams_by_id"] == {}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error",
    [
        IntervalsDataUnavailable("busy", status_code=429, retry_after=60),
        IntervalsDataUnavailable("down"),
        IntervalsAuthError("refused"),
        IntervalsActivityNotFound("gone"),
        ValueError("no JSON"),
    ],
)
async def test_a_provider_that_fails_costs_no_ride(
    client, auth_headers, mock_ai_service, monkeypatch, error
):
    await _connect()
    Provider(monkeypatch).errors["i1"] = error

    assert (await _analyse(client, auth_headers, "i1")).status_code == 200

    ride = (await _rides())["i1"]
    # Named by its normalized power, and left for the sync to check.
    assert (ride.ride_purpose, ride.classification_confidence) == ("recovery", "medium")
    assert not ride_ingest.type_is_checked(ride)


@pytest.mark.asyncio
async def test_a_slow_provider_does_not_hold_the_request(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _connect()
    monkeypatch.setattr(activity_sync, "ANALYSIS_FETCH_BUDGET_S", 0.05)
    Provider(monkeypatch, i1=VO2).delay = 30

    response = await asyncio.wait_for(_analyse(client, auth_headers, "i1"), 15)

    assert response.status_code == 200
    assert (await _rides())["i1"].ride_purpose == "recovery"


@pytest.mark.asyncio
async def test_a_history_asks_for_the_newest_few_only(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _connect()
    provider = Provider(monkeypatch)
    ids = [f"i{n}" for n in range(1, 11)]
    provider.details = {
        f"i{n}": {"start_date_local": f"2026-07-{n:02d}T08:00:00"} for n in range(1, 11)
    }

    await _analyse(client, auth_headers, *ids)
    assert provider.asked == ["i10", "i9", "i8"]
    assert set(await _rides()) == set(ids)

    # Stored by now: nothing is asked for again.
    provider.asked.clear()
    await _analyse(client, auth_headers, *ids)
    assert provider.asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "asked"), [(500, ["i2", "i1"]), (429, ["i2"])])
async def test_one_bad_ride_does_not_cost_the_others_their_stream(
    client, auth_headers, mock_ai_service, monkeypatch, status, asked
):
    await _connect()
    provider = Provider(monkeypatch, i1=VO2)
    provider.errors["i2"] = IntervalsDataUnavailable("no", status_code=status)

    await _analyse(client, auth_headers, "i1", "i2")
    assert provider.asked == asked


# --- Stored rides ------------------------------------------------------------


async def _store(user_id: str, external_id: str, *, age: int = 5, **fields) -> None:
    async with TestSessionLocal() as db:
        await crud.upsert_ride_metric(
            db,
            user_id,
            **{
                "strava_activity_id": intervals_activity_id(external_id),
                "activity_source": "intervals",
                "external_activity_id": external_id,
                "source_metadata": {"intervals_activity_id": external_id},
                "activity_date": (app_today() - timedelta(days=age)).isoformat(),
                "sport_type": "Ride",
                "duration_seconds": 2700,
                "avg_power_w": 120,
                "normalized_power_w": 130,
                "tss": 21.0,
                "tss_source": "power",
                "ftp_used": 250,
                "ctl_after": 40.0,
                "ride_purpose": "interval_sprints",
                "classification_confidence": "high",
                "summary": "Sprint intervals: 3×1 min @ 240 W",
                **fields,
            },
        )
        await db.commit()


async def _check(user_id: str) -> int:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        changed = await activity_sync._reclassify_unknown_intervals_rides(db, user)
        await db.commit()
        return changed


async def _ride(user_id: str, external_id: str) -> models.RideMetric:
    async with TestSessionLocal() as db:
        row = await crud.get_ride_metric_by_external_id(db, user_id, external_id)
        assert row is not None
        return row


async def _athlete(name: str) -> str:
    return await _create_user(email=f"{name}@example.com", intervals=True)


@pytest.mark.asyncio
async def test_a_wrong_stored_type_is_corrected_once_and_nothing_else(monkeypatch):
    user_id = await _athlete("corrected")
    await _store(user_id, "i1")
    provider = Provider(monkeypatch, i1=EASY)

    assert await _check(user_id) == 1

    ride = await _ride(user_id, "i1")
    assert (ride.ride_purpose, ride.classification_confidence) == ("recovery", "high")
    assert ride.summary.startswith("Recovery")
    assert (ride.tss, ride.tss_source, ride.ctl_after) == (21.0, "power", 40.0)
    assert (ride.avg_power_w, ride.normalized_power_w) == (120, 130)
    assert ride.perf_signals is None  # the FTP estimate reads these
    assert ride.source_metadata["intervals_activity_id"] == "i1"

    provider.asked.clear()
    assert await _check(user_id) == 0
    assert provider.asked == []


@pytest.mark.asyncio
async def test_a_hard_ride_stored_from_its_summary_gets_its_type_back(monkeypatch):
    user_id = await _athlete("hard")
    await _store(
        user_id, "i1", ride_purpose="endurance", classification_confidence="medium"
    )
    Provider(monkeypatch, i1=VO2)

    assert await _check(user_id) == 1
    assert (await _ride(user_id, "i1")).ride_purpose == "interval_vo2max"


@pytest.mark.asyncio
async def test_the_athletes_word_stays(monkeypatch):
    user_id = await _athlete("stated")
    stated = ride_purpose_question.ATHLETE_STATED_CONFIDENCE
    await _store(user_id, "i1", classification_confidence=stated)
    provider = Provider(monkeypatch, i1=EASY)

    assert await _check(user_id) == 0
    assert provider.asked == []


@pytest.mark.asyncio
async def test_an_answer_given_during_the_check_stays(monkeypatch):
    user_id = await _athlete("meanwhile")
    await _store(user_id, "i1", ride_purpose="unknown", classification_confidence="low")
    Provider(monkeypatch, i1=EASY)
    lock = crud.lock_ride_metric

    async def lock_after_the_answer(db, ride_id):
        # Another request wrote it after the check had read the ride.
        await db.execute(
            sqlalchemy.update(models.RideMetric)
            .where(models.RideMetric.id == ride_id)
            .values(
                ride_purpose="tempo",
                classification_confidence=ride_purpose_question.ATHLETE_STATED_CONFIDENCE,
            )
            .execution_options(synchronize_session=False)
        )
        return await lock(db, ride_id)

    monkeypatch.setattr(crud, "lock_ride_metric", lock_after_the_answer)

    assert await _check(user_id) == 0
    ride = await _ride(user_id, "i1")
    assert (ride.ride_purpose, ride.classification_confidence) == ("tempo", "athlete")


@pytest.mark.asyncio
async def test_normalized_power_alone_overrules_no_type(monkeypatch):
    user_id = await _athlete("no-evidence")
    await _store(user_id, "i1")
    await _store(user_id, "i2", ride_purpose="unknown")
    Provider(monkeypatch)

    assert await _check(user_id) == 1
    assert (await _ride(user_id, "i1")).ride_purpose == "interval_sprints"
    assert (await _ride(user_id, "i2")).ride_purpose == "recovery"


@pytest.mark.asyncio
async def test_a_ride_without_power_still_asks(monkeypatch):
    user_id = await _athlete("no-power")
    nothing = dict(
        ride_purpose="unknown",
        classification_confidence="low",
        avg_power_w=None,
        normalized_power_w=None,
    )
    await _store(user_id, "old", **nothing)
    await _store(user_id, "today", age=0, **nothing)
    provider = Provider(monkeypatch)

    assert await _check(user_id) == 0
    assert (await _ride(user_id, "old")).ride_purpose == "unknown"
    # Today's stream may still arrive; the old ride's will not.
    provider.asked.clear()
    await _check(user_id)
    assert provider.asked == ["today"]


@pytest.mark.asyncio
async def test_the_check_is_bounded_and_goes_on(monkeypatch):
    user_id = await _athlete("bounded")
    for n in range(12):
        await _store(user_id, f"i{n:02d}", age=5 + n)
    provider = Provider(monkeypatch, **{f"i{n:02d}": EASY for n in range(12)})

    assert await _check(user_id) == activity_sync.INTERVALS_RECLASSIFY_LIMIT
    assert provider.asked[0] == "i00"  # newest first
    assert await _check(user_id) == 2
    assert await _check(user_id) == 0


@pytest.mark.asyncio
async def test_a_provider_that_refuses_calls_is_left_alone(monkeypatch):
    user_id = await _athlete("refused")
    for n in range(4):
        await _store(user_id, f"i{n}", age=5 + n)
    provider = Provider(monkeypatch, i0=EASY, i3=EASY)
    provider.errors["i1"] = IntervalsDataUnavailable("one bad ride", status_code=500)
    provider.errors["i2"] = IntervalsDataUnavailable("too many", status_code=429)

    assert await _check(user_id) == 1
    assert provider.asked == ["i0", "i1", "i2"]
    provider.errors.clear()
    assert await _check(user_id) == 1  # i3; i1 and i2 have no stream


@pytest.mark.asyncio
async def test_a_refused_key_ends_the_check_and_keeps_what_it_read(monkeypatch):
    user_id = await _athlete("refused-key")
    for n in range(3):
        await _store(user_id, f"i{n}", age=5 + n)
    provider = Provider(monkeypatch, i0=EASY)
    provider.errors["i1"] = IntervalsAuthError("refused")

    assert await _check(user_id) == 1
    assert provider.asked == ["i0", "i1"]


@pytest.mark.asyncio
async def test_a_corrected_ride_is_read_at_true_power(monkeypatch):
    """The meter showed a fifth too much: 290 W were 242 W, no VO2max."""
    user_id = await _athlete("meter")
    await _store(user_id, "i1", power_correction={"deviation_pct": 20.0, "raw": {}})
    Provider(monkeypatch, i1=VO2)

    await _check(user_id)
    assert (await _ride(user_id, "i1")).ride_purpose != "interval_vo2max"


@pytest.mark.asyncio
async def test_the_last_rides_feedback_follows_its_type(monkeypatch):
    """It said to wait for fresh legs after "sprint intervals"."""
    user_id = await _athlete("feedback")
    await _store(user_id, "i1")
    async with TestSessionLocal() as db:
        await crud.upsert_rider_assessment(
            db, user_id, estimated_ftp=250, last_ride_feedback="next hard session"
        )
        await db.commit()
    Provider(monkeypatch, i1=EASY)

    await _check(user_id)

    async with TestSessionLocal() as db:
        assessment = await crud.get_rider_assessment(db, user_id)
    assert "next hard session" not in assessment.last_ride_feedback
    assert "Recovery" in assessment.last_ride_feedback


@pytest.mark.asyncio
async def test_a_run_is_not_asked_about(monkeypatch):
    user_id = await _athlete("runner")
    await _store(user_id, "i1", sport_type="Run", ride_purpose="run")
    provider = Provider(monkeypatch)
    assert await _check(user_id) == 0
    assert provider.asked == []
