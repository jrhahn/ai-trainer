"""The nightly run counts only real changes and stays silent otherwise
(ai-trainer-ops#391, item 1, C5).

A third of the nightly run's day changes over a month left the session as it
was: same type, length and targets, the description or purpose reworded. Each
was a plan-history row, and each run a chat message saying the days "remain
right where they belong". The prompt asks the model not to (#666); this holds it
in code. A strength day was also given a heart-rate target.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

import crud
import models
from domain.passwords import hash_password
from services import (
    coach_summary,
    plan_inputs,
    plan_maintenance,
    plan_pipeline,
    rest_days,
)
from services.dates import app_today
from tests.conftest import TestSessionLocal


def _iso(days: int) -> str:
    # The app's day, which the night below runs on too: a night on another
    # zone's day failed these tests between 23:00 and 24:00 UTC.
    return (app_today() + timedelta(days=days)).isoformat()


def _ride(date: str) -> dict:
    return {
        "date": date,
        "workoutType": "endurance",
        "title": f"Ride {date}",
        "description": "Endurance ride",
        "durationMinutes": 60,
        "targetPower": {"low": 150, "high": 180},
    }


def _gym(date: str) -> dict:
    return {
        "date": date,
        "sport": "strength",
        "workoutType": "strength",
        "title": "Gym",
        "description": "Squats and deadlifts",
        "durationMinutes": 45,
        "strengthExercises": [{"exercise": "Back squat", "sets": 3, "reps": 5}],
    }


# ---------------------------------------------------------------------------
# What counts as a change
# ---------------------------------------------------------------------------

_DAY = _ride("2026-06-10")


@pytest.mark.parametrize(
    "rewording",
    [
        {"description": "Endurance ride, bestätigt"},
        {"title": "Kept: steady endurance"},
        {"workoutPurpose": "Maintained to build the base"},
        {"keyFocusPoints": ["Stay relaxed", "Drink every 15 min"]},
        # The same session spelled differently is the same session.
        {"workoutType": " Endurance ", "durationMinutes": 60},
        {"targetPower": {"low": 150, "high": 180}},
        # As stored, the update with or without the target's words.
        {"sport": "cycling", "description": "Confirmed"},
    ],
)
def test_a_rewording_is_no_change(rewording):
    update = {"date": _DAY["date"], **rewording}

    kept, dropped = plan_pipeline.material_updates([_DAY], [update])

    assert kept == [] and dropped == [update]


@pytest.mark.parametrize(
    "change",
    [
        {"workoutType": "recovery"},
        {"sport": "running"},
        {"durationMinutes": 75},
        {"durationMinMinutes": 50, "durationMaxMinutes": 70},
        {"targetPower": {"low": 160, "high": 190}},
        {"targetHeartRate": {"low": 120, "high": 140}},
        {"intervals": [{"duration": 300, "power": 250, "rest": 120}]},
        {"strengthExercises": [{"exercise": "Back squat", "sets": 3, "reps": 5}]},
        {"timeOfDay": "pm"},
    ],
)
def test_a_change_to_the_session_is_kept(change):
    update = {"date": _DAY["date"], "description": "New words", **change}

    kept, dropped = plan_pipeline.material_updates([_DAY], [update])

    assert kept == [update] and dropped == []


def test_a_day_not_in_the_plan_is_an_addition_and_kept():
    addition = _ride("2026-06-20")

    kept, dropped = plan_pipeline.material_updates([_DAY], [addition])

    assert kept == [addition] and dropped == []


def test_the_update_is_compared_with_the_session_it_targets():
    """On a two-a-day the PM session is the one an update with slot 1 targets."""
    morning = _ride("2026-06-10")
    evening = {**_ride("2026-06-10"), "slot": 1, "durationMinutes": 30}
    same_evening = {"date": "2026-06-10", "slot": 1, "durationMinutes": 30}
    longer_evening = {"date": "2026-06-10", "slot": 1, "durationMinutes": 60}

    kept, dropped = plan_pipeline.material_updates(
        [morning, evening], [same_evening, longer_evening]
    )

    assert kept == [longer_evening] and dropped == [same_evening]


def test_a_heart_rate_target_on_a_gym_day_is_no_change():
    """The target would be stripped at the gate, so it changes nothing there."""
    gym = _gym("2026-06-11")
    update = {
        "date": gym["date"],
        "targetHeartRate": {"low": 111, "high": 130},
        "description": "Squats and deadlifts, 111 bis 130 bpm",
    }

    kept, dropped = plan_pipeline.material_updates([gym], [update])

    assert kept == [] and dropped == [update]


# ---------------------------------------------------------------------------
# No heart-rate target off the bike, the run or the walk
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "day",
    [
        _gym("2026-06-11"),
        # A gym session by type alone, from before the sport field.
        {k: v for k, v in _gym("2026-06-11").items() if k != "sport"},
        # And by sport alone, whatever its type says.
        {**_gym("2026-06-11"), "workoutType": "circuit"},
        {"date": "2026-06-11", "workoutType": "rest", "durationMinutes": 20},
        {"date": "2026-06-11", "workoutType": "Mobility", "durationMinutes": 20},
    ],
)
def test_a_day_that_is_no_endurance_session_loses_its_heart_rate(day):
    with_target = {
        **day,
        "targetHeartRate": {"low": 111, "high": 130},
        "description": "Easy, 111 bis 130 bpm",
        "intervals": [{"duration": 600, "heartRate": 125, "rest": 60}],
    }

    cleaned = plan_pipeline.without_misplaced_heart_rate(with_target)

    assert "targetHeartRate" not in cleaned
    assert "bpm" not in cleaned["description"]
    assert all("heartRate" not in i for i in cleaned["intervals"])


def test_an_endurance_day_keeps_its_heart_rate():
    ride = {**_ride("2026-06-11"), "targetHeartRate": {"low": 120, "high": 140}}

    assert plan_pipeline.without_misplaced_heart_rate(ride) is ride


def test_a_gym_day_without_a_heart_rate_is_returned_as_it_is():
    gym = _gym("2026-06-11")

    assert plan_pipeline.without_misplaced_heart_rate(gym) is gym


# ---------------------------------------------------------------------------
# The night
# ---------------------------------------------------------------------------


async def _athlete(email: str, plan: list[dict]) -> str:
    async with TestSessionLocal() as db:
        user = models.User(
            email=email,
            name="Test Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            is_onboarded=True,
            bike_type="road",
            training_goal="general_fitness",
            fitness_level="intermediate",
            current_ftp=250,
            ai_provider="gemini",
            sports=["cycling", "strength"],
            training_days=[
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            ],
        )
        db.add(user)
        await db.flush()
        await crud.upsert_training_plan(db, user.id, plan)
        await plan_inputs.record(db, user)
        await db.commit()
        return user.id


@pytest.fixture
def quiet_context(monkeypatch):
    async def nothing(*_args, **_kwargs):
        return ""

    monkeypatch.setattr(plan_maintenance, "training_weather_context_for_user", nothing)


@pytest.fixture
def narrations(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    async def narrate(*_args, **kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(coach_summary, "narrate_plan_changes", narrate)
    return calls


def _model_returns(monkeypatch, updates: list[dict]) -> None:
    async def adapt(*_args, **_kwargs):
        return updates

    monkeypatch.setattr(plan_maintenance.ai_service, "adapt_training_plan", adapt)


async def _plan(user_id: str) -> list[dict]:
    async with TestSessionLocal() as db:
        return list((await crud.get_training_plan(db, user_id)).plan)


async def _count(model, user_id: str) -> int:
    async with TestSessionLocal() as db:
        return await db.scalar(
            select(func.count()).select_from(model).where(model.user_id == user_id)
        )


async def _history_dates(user_id: str) -> set[str]:
    async with TestSessionLocal() as db:
        rows = await db.scalars(
            select(models.PlanDayHistory).where(
                models.PlanDayHistory.user_id == user_id
            )
        )
        return {row.date for row in rows}


async def _night(user_id: str) -> bool:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        changed = await plan_maintenance.maintain_user_training_plan(db, user)
        await db.commit()
        return changed


@pytest.mark.asyncio
async def test_a_night_that_only_rewords_writes_and_says_nothing(
    monkeypatch, quiet_context, narrations
):
    # Yesterday's ride missed gives the night a reason to run.
    plan = [_ride(_iso(-1)), _ride(_iso(1)), _gym(_iso(2))]
    user_id = await _athlete("reworded-391@example.com", plan)
    stored = await _plan(user_id)
    _model_returns(
        monkeypatch,
        [
            {**_ride(_iso(1)), "description": "Endurance ride — bestätigt"},
            {
                "date": _iso(2),
                "workoutPurpose": "Kept as planned",
                "targetHeartRate": {"low": 111, "high": 130},
            },
        ],
    )

    assert await _night(user_id) is False

    assert await _plan(user_id) == stored
    assert narrations == []
    assert await _count(models.PlanDayHistory, user_id) == 0
    assert await _count(models.ChatMessage, user_id) == 0


@pytest.mark.asyncio
async def test_a_night_with_a_real_change_names_only_that_day(
    monkeypatch, quiet_context, narrations
):
    # The rest day a row of its own, as the nightly fill writes it
    # (ai-trainer-ops#391 C4), so the history holds this night's change alone.
    plan = [
        _ride(_iso(-1)),
        _ride(_iso(1)),
        rest_days.free_day(_iso(2)),
        _ride(_iso(3)),
    ]
    user_id = await _athlete("mixed-391@example.com", plan)
    _model_returns(
        monkeypatch,
        [
            {**_ride(_iso(1)), "description": "Endurance ride — beibehalten"},
            {**_ride(_iso(3)), "workoutType": "recovery", "durationMinutes": 40},
        ],
    )

    assert await _night(user_id) is True

    by_date = {d["date"]: d for d in await _plan(user_id)}
    # The reworded day stays as the athlete read it.
    assert by_date[_iso(1)]["description"] == "Endurance ride"
    assert by_date[_iso(3)]["workoutType"] == "recovery"
    (narration,) = narrations
    assert {c["date"] for c in narration["applied_changes"]} == {_iso(3)}
    assert await _history_dates(user_id) == {_iso(3)}


@pytest.mark.asyncio
async def test_the_night_strips_a_heart_rate_target_from_a_gym_day(
    monkeypatch, quiet_context, narrations
):
    plan = [_ride(_iso(-1)), _gym(_iso(2))]
    user_id = await _athlete("gym-hr-391@example.com", plan)
    _model_returns(
        monkeypatch,
        [
            {
                **_gym(_iso(2)),
                "durationMinutes": 60,
                "targetHeartRate": {"low": 111, "high": 130},
                "description": "Squats and deadlifts, 111 bis 130 bpm",
            }
        ],
    )

    assert await _night(user_id) is True

    gym = {d["date"]: d for d in await _plan(user_id)}[_iso(2)]
    assert gym["durationMinutes"] == 60
    assert "targetHeartRate" not in gym
    assert "bpm" not in gym["description"]


def test_of_two_updates_for_one_session_the_applied_one_is_judged():
    """The merge applies the last update for a session, so a real change sent
    before a rewording of the same day is no change (review of #1438)."""
    real = {"date": _DAY["date"], "durationMinutes": 90}
    reworded = {"date": _DAY["date"], "description": "Confirmed"}

    assert plan_pipeline.material_updates([_DAY], [real, reworded]) == (
        [],
        [real, reworded],
    )
    assert plan_pipeline.material_updates([_DAY], [reworded, real]) == (
        [real],
        [reworded],
    )
