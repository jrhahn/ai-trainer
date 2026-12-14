"""Service tests for the weekly prediction job (#383, ai-trainer-ops#383).

The job checks due checkable predictions by code and asks the model only to
propose new ones. Every test replaces the proposal with a fake; none calls a
model.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

import crud
import models
import schemas
from domain import prediction_claims
from domain.fitness_ledger import ALPHA_CTL
from domain.passwords import hash_password
from services import ai_service, prediction_evaluation
from tests.conftest import TestSessionLocal

# Monday 2027-06-07, 07:05 UTC: the job's own slot.
NOW = datetime(2027, 6, 7, 7, 5, tzinfo=timezone.utc)
TODAY = date(2027, 6, 7)


def _day(date_: str) -> dict:
    return {
        "date": date_,
        "workoutType": "endurance",
        "title": f"Ride {date_}",
        "description": "Endurance ride",
        "durationMinutes": 60,
        "completed": True,
    }


async def _create_user_with_history(
    *,
    email: str,
    activity_count: int,
    onboarded: bool = True,
    cycling_ctl: float = 50.0,
) -> str:
    """An athlete whose last ride, on 2027-05-28, left a cycling CTL of
    ``cycling_ctl``; one hour a ride, one ride a day back from there."""
    async with TestSessionLocal() as db:
        user = models.User(
            email=email,
            name="Test Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            is_onboarded=onboarded,
            bike_type="road",
            training_goal="general_fitness",
            fitness_level="intermediate",
            current_ftp=250,
            ai_provider="gemini",
        )
        db.add(user)
        await db.flush()
        await crud.upsert_training_plan(db, user.id, [_day("2027-06-07")])
        for i in range(activity_count):
            day = 28 - i
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=90000 + i,
                    activity_source="strava",
                    external_activity_id=str(90000 + i),
                    activity_date=f"2027-05-{day:02d}",
                    activity_start_datetime=f"2027-05-{day:02d}T08:00:00",
                    activity_name=f"Ride {i}",
                    sport_type="Ride",
                    duration_seconds=3600,
                    tss=60.0,
                    ctl_after=cycling_ctl - i,
                    atl_after=40.0,
                    ctl_by_sport={"cycling": cycling_ctl - i},
                )
            )
        await db.commit()
        return user.id


async def _predictions(user_id: str) -> list[models.AthletePrediction]:
    async with TestSessionLocal() as db:
        return await crud.list_athlete_predictions(db, user_id, include_resolved=True)


async def _seed_checkable(
    user_id: str,
    *,
    metric: str = "ctl",
    sport: str | None = "cycling",
    comparison: str = "at_least",
    target: float = 45.0,
    due: date = date(2027, 6, 1),
    confidence: float = 0.5,
) -> str:
    async with TestSessionLocal() as db:
        row = await crud.record_athlete_prediction(
            db,
            user_id,
            prediction=prediction_claims.claim_text(
                metric, sport, comparison, target, due
            ),
            expected_outcome="checked by the app",
            confidence=confidence,
            metric=metric,
            sport=sport,
            comparison=comparison,
            target_value=target,
            due_date=due,
        )
        await db.commit()
        return row.id


def _no_proposals(monkeypatch) -> list[dict]:
    """Replace the model's proposals with none; return the calls it got."""
    calls: list[dict] = []

    async def fake_generate(metrics_section, **kwargs):
        calls.append(kwargs)
        return []

    monkeypatch.setattr(
        prediction_evaluation.ai_service, "generate_athlete_predictions", fake_generate
    )
    return calls


async def _run():
    return await prediction_evaluation.run_prediction_evaluation(
        TestSessionLocal, now=NOW, timezone_name="UTC"
    )


def _decayed(ctl: float, days: int) -> float:
    return round(ctl * (1 - ALPHA_CTL) ** days, 1)


# ---------------------------------------------------------------------------
# Checking, by code
# ---------------------------------------------------------------------------


def test_no_model_call_is_left_that_could_grade_a_prediction():
    assert not hasattr(ai_service, "evaluate_athlete_predictions")


@pytest.mark.asyncio
async def test_a_due_prediction_that_held_is_a_hit(monkeypatch):
    user_id = await _create_user_with_history(
        email="hit@example.com", activity_count=10
    )
    await _seed_checkable(user_id, target=45.0, confidence=0.5)
    _no_proposals(monkeypatch)

    result = await _run()

    assert result.evaluated == 1
    (stored,) = await _predictions(user_id)
    assert stored.status == "correct"
    # The ledger of 2027-05-28, decayed through four rest days to 2027-06-01.
    assert stored.actual_value == _decayed(50.0, 4)
    assert stored.actual_outcome == f"Cycling CTL was {_decayed(50.0, 4):.1f}"
    assert stored.evaluated_at is not None
    assert stored.confidence == pytest.approx(0.7)
    assert stored.stated_confidence == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_a_due_prediction_that_failed_is_a_miss(monkeypatch):
    user_id = await _create_user_with_history(
        email="miss@example.com", activity_count=10
    )
    await _seed_checkable(user_id, comparison="at_most", target=40.0)
    _no_proposals(monkeypatch)

    await _run()

    (stored,) = await _predictions(user_id)
    assert stored.status == "incorrect"
    assert stored.actual_value == _decayed(50.0, 4)
    assert stored.confidence == pytest.approx(0.3)


@pytest.mark.asyncio
async def test_a_prediction_is_checked_only_two_days_after_its_due_date(monkeypatch):
    user_id = await _create_user_with_history(
        email="notyet@example.com", activity_count=10
    )
    on_the_edge = await _seed_checkable(user_id, due=date(2027, 6, 5), target=40.0)
    too_early = await _seed_checkable(user_id, due=date(2027, 6, 6), target=44.0)
    _no_proposals(monkeypatch)

    result = await _run()

    assert result.evaluated == 1
    status = {p.id: p.status for p in await _predictions(user_id)}
    assert status == {on_the_edge: "correct", too_early: "pending"}


@pytest.mark.asyncio
async def test_a_metric_the_app_cannot_compute_is_unverifiable(monkeypatch):
    user_id = await _create_user_with_history(
        email="unverifiable@example.com", activity_count=10
    )
    # No performance snapshot, so no estimated FTP for that day.
    await _seed_checkable(user_id, metric="ftp", sport=None, target=250.0)
    _no_proposals(monkeypatch)

    await _run()

    (stored,) = await _predictions(user_id)
    assert stored.status == "unverifiable"
    assert stored.actual_value is None
    assert stored.actual_outcome == "No estimated FTP could be computed for 2027-06-01"
    assert stored.confidence == pytest.approx(0.5)
    async with TestSessionLocal() as db:
        assert await crud.get_athlete_prediction_accuracy(db, user_id) == (0, 0)


@pytest.mark.asyncio
async def test_an_estimate_comes_from_the_snapshot_of_its_day(monkeypatch):
    user_id = await _create_user_with_history(
        email="snapshot@example.com", activity_count=10
    )
    async with TestSessionLocal() as db:
        for recorded, ftp in [
            (datetime(2027, 5, 1, 9, tzinfo=timezone.utc), 300),  # too old
            (datetime(2027, 5, 30, 9, tzinfo=timezone.utc), 262),  # the one
            (datetime(2027, 6, 2, 9, tzinfo=timezone.utc), 240),  # after the day
        ]:
            await crud.create_athlete_performance_snapshot(
                db,
                user_id,
                attributes={"ftp": {"estimate": ftp, "confidence": 0.7}},
                recorded_at=recorded,
            )
        await db.commit()
    await _seed_checkable(user_id, metric="ftp", sport=None, target=260.0)
    _no_proposals(monkeypatch)

    await _run()

    (stored,) = await _predictions(user_id)
    assert (stored.status, stored.actual_value) == ("correct", 262.0)


@pytest.mark.asyncio
async def test_weekly_hours_are_the_seven_days_ending_on_the_due_date(monkeypatch):
    user_id = await _create_user_with_history(
        email="hours@example.com", activity_count=10
    )
    # Rides on 05-19..05-28, an hour each: 05-22..05-28 are seven of them.
    await _seed_checkable(
        user_id,
        metric="weekly_hours",
        sport=None,
        comparison="at_least",
        target=7.5,
        due=date(2027, 5, 28),
    )
    _no_proposals(monkeypatch)

    await _run()

    (stored,) = await _predictions(user_id)
    assert (stored.status, stored.actual_value) == ("incorrect", 7.0)


@pytest.mark.asyncio
async def test_an_old_free_text_prediction_is_left_alone(monkeypatch):
    user_id = await _create_user_with_history(
        email="freetext@example.com", activity_count=10
    )
    async with TestSessionLocal() as db:
        await crud.record_athlete_prediction(
            db,
            user_id,
            prediction="The athlete will be fully recovered tomorrow",
            expected_outcome="Resting HR baseline",
            confidence=0.5,
        )
        await db.commit()
    _no_proposals(monkeypatch)

    result = await _run()

    assert result.evaluated == 0
    (stored,) = await _predictions(user_id)
    assert (stored.status, stored.actual_outcome, stored.confidence) == (
        "pending",
        None,
        0.5,
    )


@pytest.mark.asyncio
async def test_checks_run_for_an_athlete_with_too_little_history(monkeypatch):
    user_id = await _create_user_with_history(
        email="thin@example.com",
        activity_count=prediction_evaluation.PREDICTION_MIN_ACTIVITIES - 1,
    )
    await _seed_checkable(user_id)
    calls = _no_proposals(monkeypatch)

    result = await _run()

    assert (result.evaluated, result.generated) == (1, 0)
    assert calls == []


@pytest.mark.asyncio
async def test_skips_users_with_too_little_history_and_nothing_due(monkeypatch):
    await _create_user_with_history(
        email="thin2@example.com",
        activity_count=prediction_evaluation.PREDICTION_MIN_ACTIVITIES - 1,
    )
    calls = _no_proposals(monkeypatch)

    result = await _run()

    assert result.checked == 1
    assert result.skipped == 1
    assert calls == []


@pytest.mark.asyncio
async def test_an_athlete_not_onboarded_is_skipped(monkeypatch):
    user_id = await _create_user_with_history(
        email="new@example.com", activity_count=10, onboarded=False
    )
    await _seed_checkable(user_id)
    calls = _no_proposals(monkeypatch)

    result = await _run()

    assert result.evaluated == 0
    assert calls == []
    assert (await _predictions(user_id))[0].status == "pending"


# ---------------------------------------------------------------------------
# Proposing, by the model, validated by the schema
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_new_predictions_are_stored_with_their_fields(monkeypatch):
    user_id = await _create_user_with_history(
        email="predict@example.com", activity_count=10
    )
    seen: dict = {}

    async def fake_generate(metrics_section, **kwargs):
        assert metrics_section
        seen.update(kwargs)
        return [
            schemas.PredictionCandidate(
                metric="ctl",
                sport="cycling",
                comparison="at_least",
                target_value=48.0,
                due_date=date(2027, 7, 5),
                confidence=0.7,
                category="general",
            ),
            schemas.PredictionCandidate(
                metric="weekly_hours",
                comparison="at_most",
                target_value=8.0,
                due_date=date(2027, 6, 20),
                confidence=0.4,
            ),
        ]

    monkeypatch.setattr(
        prediction_evaluation.ai_service, "generate_athlete_predictions", fake_generate
    )

    result = await _run()

    assert (result.evaluated, result.generated) == (0, 2)
    assert seen["today"] == TODAY
    # What the app computes today is what the model may predict about.
    assert seen["current_values"] == {
        "ctl:cycling": _decayed(50.0, 10),
        "weekly_hours": 0.0,
    }
    assert seen["limit"] == ai_service.MAX_GENERATED_PREDICTIONS
    stored = {p.metric: p for p in await _predictions(user_id)}
    ctl = stored["ctl"]
    assert ctl.prediction == "Cycling CTL at least 48.0 on 2027-07-05"
    assert (ctl.sport, ctl.comparison, ctl.target_value, ctl.due_date) == (
        "cycling",
        "at_least",
        48.0,
        date(2027, 7, 5),
    )
    assert ctl.stated_confidence == pytest.approx(0.7)
    assert ctl.status == "pending"
    hours = stored["weekly_hours"]
    assert hours.prediction == (
        "Weekly training hours at most 8.0 h in the 7 days ending 2027-06-20"
    )
    assert hours.sport is None


@pytest.mark.asyncio
async def test_existing_predictions_are_passed_to_the_model(monkeypatch):
    user_id = await _create_user_with_history(
        email="existing@example.com", activity_count=10
    )
    async with TestSessionLocal() as db:
        await crud.record_athlete_prediction(
            db,
            user_id,
            prediction="Will PR the local climb",
            expected_outcome="A new best time",
        )
        await db.commit()
    calls = _no_proposals(monkeypatch)

    await _run()

    assert "Will PR the local climb" in calls[0]["existing_predictions"]


@pytest.mark.asyncio
async def test_the_model_is_asked_only_for_what_is_missing(monkeypatch):
    user_id = await _create_user_with_history(
        email="room@example.com", activity_count=10
    )
    for week in range(prediction_evaluation.MAX_PENDING_PREDICTIONS - 2):
        await _seed_checkable(user_id, due=date(2027, 7, 1), target=40.0 + week)
    calls = _no_proposals(monkeypatch)

    await _run()

    assert calls[0]["limit"] == 2


@pytest.mark.asyncio
async def test_no_proposals_while_the_open_predictions_are_full(monkeypatch):
    user_id = await _create_user_with_history(
        email="full@example.com", activity_count=10
    )
    for week in range(prediction_evaluation.MAX_PENDING_PREDICTIONS):
        await _seed_checkable(user_id, due=date(2027, 7, 1), target=40.0 + week)
    calls = _no_proposals(monkeypatch)

    await _run()

    assert calls == []


@pytest.mark.asyncio
async def test_isolates_per_user_failures(monkeypatch):
    failing_id = await _create_user_with_history(
        email="fail@example.com", activity_count=10
    )
    ok_id = await _create_user_with_history(email="ok@example.com", activity_count=10)

    async def fake_generate(metrics_section, **kwargs):
        return [
            schemas.PredictionCandidate(
                metric="ctl",
                sport="cycling",
                comparison="at_least",
                target_value=48.0,
                due_date=date(2027, 7, 5),
                confidence=0.7,
            )
        ]

    original = crud.record_athlete_prediction

    async def flaky_record(db, user_id, **kwargs):
        if user_id == failing_id:
            raise RuntimeError("boom")
        return await original(db, user_id, **kwargs)

    monkeypatch.setattr(
        prediction_evaluation.ai_service, "generate_athlete_predictions", fake_generate
    )
    monkeypatch.setattr(
        prediction_evaluation.crud, "record_athlete_prediction", flaky_record
    )

    result = await _run()

    assert result.checked == 2
    assert result.failed == 1
    assert {p.prediction for p in await _predictions(ok_id)}
    assert not await _predictions(failing_id)


def test_seconds_until_next_weekly_run_uses_monday_07():
    seconds = prediction_evaluation.JOB.seconds_until_next_run(
        datetime(2026, 6, 8, 1, 0, tzinfo=timezone.utc),  # Monday 01:00
        timezone_name="UTC",
    )
    assert seconds == 6 * 60 * 60
