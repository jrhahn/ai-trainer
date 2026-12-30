from __future__ import annotations

from datetime import datetime, timezone

import pytest

import crud
import models
from domain.passwords import hash_password
from services import plan_inputs, plan_maintenance
from tests.conftest import TestSessionLocal


def _day(date: str, completed: bool = False) -> dict:
    return {
        "date": date,
        "workoutType": "endurance",
        "title": f"Ride {date}",
        "description": "Endurance ride",
        "durationMinutes": 60,
        "completed": completed,
    }


async def _create_user_with_plan(
    *,
    email: str,
    plan: list[dict],
    onboarded: bool = True,
) -> str:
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
        await crud.upsert_training_plan(db, user.id, plan)
        await plan_inputs.record(db, user)
        await db.commit()
        return user.id


async def _get_plan(user_id: str) -> list[dict]:
    async with TestSessionLocal() as db:
        plan = await crud.get_training_plan(db, user_id)
        assert plan is not None
        return plan.plan


@pytest.mark.asyncio
async def test_daily_maintenance_updates_stale_incomplete_plan(monkeypatch):
    user_id = await _create_user_with_plan(
        email="stale@example.com",
        plan=[_day("2026-06-08"), _day("2026-06-10")],
    )

    # Rescheduling is two entries under the targeted-update contract (#666): the
    # session on its new date, and the original date cleared so it does not sit
    # on the calendar twice.
    async def fake_adapt_training_plan(plan, *args, **kwargs):
        return [
            {**plan[0], "date": "2026-06-09"},
            {**plan[0], "workoutType": "rest", "title": "Rest", "durationMinutes": 0},
        ]

    monkeypatch.setattr(
        plan_maintenance.ai_service,
        "adapt_training_plan",
        fake_adapt_training_plan,
    )

    async def fake_weather_context(*args, **kwargs):
        return ""

    monkeypatch.setattr(
        plan_maintenance,
        "training_weather_context_for_user",
        fake_weather_context,
    )

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 9, 2, 5, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert result.checked == 1
    assert result.updated == 1
    assert result.failed == 0
    by_date = {d["date"]: d for d in await _get_plan(user_id)}
    assert by_date["2026-06-09"]["workoutType"] == "endurance"
    assert by_date["2026-06-08"]["workoutType"] == "rest"
    # The day the run never mentioned comes back byte-identical — the whole
    # point of returning updates rather than a rewritten week.
    assert by_date["2026-06-10"] == _day("2026-06-10")


@pytest.mark.asyncio
async def test_daily_maintenance_is_noop_for_current_plan(monkeypatch):
    """Nothing missed and a full window ahead — no run, and therefore no message."""
    full_window = [_day(f"2026-06-{9 + i:02d}") for i in range(12)]
    user_id = await _create_user_with_plan(
        email="current@example.com",
        plan=full_window,
    )
    called = False

    async def fake_adapt_training_plan(*args, **kwargs):
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(
        plan_maintenance.ai_service,
        "adapt_training_plan",
        fake_adapt_training_plan,
    )

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 9, 2, 5, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert result.checked == 1
    assert result.skipped == 1
    assert called is False
    assert await _get_plan(user_id) == full_window


@pytest.mark.asyncio
async def test_daily_maintenance_skips_users_who_are_not_onboarded(monkeypatch):
    await _create_user_with_plan(
        email="not-onboarded@example.com",
        plan=[_day("2026-06-08")],
        onboarded=False,
    )
    called = False

    async def fake_adapt_training_plan(*args, **kwargs):
        nonlocal called
        called = True
        return []

    monkeypatch.setattr(
        plan_maintenance.ai_service,
        "adapt_training_plan",
        fake_adapt_training_plan,
    )

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 9, 2, 5, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert result.checked == 0
    assert called is False


@pytest.mark.asyncio
async def test_daily_maintenance_uses_timezone_for_today(monkeypatch):
    user_id = await _create_user_with_plan(
        email="timezone@example.com",
        plan=[_day("2026-06-08")],
    )

    async def fake_adapt_training_plan(plan, *args, **kwargs):
        return [{**plan[0], "date": "2026-06-09"}]

    monkeypatch.setattr(
        plan_maintenance.ai_service,
        "adapt_training_plan",
        fake_adapt_training_plan,
    )

    async def fake_weather_context(*args, **kwargs):
        return ""

    monkeypatch.setattr(
        plan_maintenance,
        "training_weather_context_for_user",
        fake_weather_context,
    )

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 8, 22, 30, tzinfo=timezone.utc),
        timezone_name="Europe/Berlin",
    )

    assert result.updated == 1
    dates = {d["date"] for d in await _get_plan(user_id)}
    assert "2026-06-09" in dates


@pytest.mark.asyncio
async def test_daily_maintenance_is_idempotent_for_same_day(monkeypatch):
    user_id = await _create_user_with_plan(
        email="idempotent@example.com",
        plan=[_day("2026-06-08")],
    )

    async def fake_adapt_training_plan(plan, *args, **kwargs):
        return [{**plan[0], "date": "2026-06-09"}]

    monkeypatch.setattr(
        plan_maintenance.ai_service,
        "adapt_training_plan",
        fake_adapt_training_plan,
    )

    async def fake_weather_context(*args, **kwargs):
        return ""

    monkeypatch.setattr(
        plan_maintenance,
        "training_weather_context_for_user",
        fake_weather_context,
    )

    first = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 9, 2, 5, tzinfo=timezone.utc),
        timezone_name="UTC",
    )
    second = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 9, 2, 10, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert first.updated == 1
    assert second.updated == 0
    assert second.skipped == 1
    assert "2026-06-09" in {d["date"] for d in await _get_plan(user_id)}


@pytest.mark.asyncio
async def test_daily_maintenance_isolates_per_user_failures(monkeypatch):
    failing_user_id = await _create_user_with_plan(
        email="failing@example.com",
        plan=[_day("2026-06-08")],
    )
    ok_user_id = await _create_user_with_plan(
        email="ok@example.com",
        plan=[_day("2026-06-08")],
    )

    async def fake_adapt_training_plan(plan, _feedback, profile, *args, **kwargs):
        if profile["email"] == "failing@example.com":
            raise RuntimeError("boom")
        return [{**plan[0], "date": "2026-06-09"}]

    monkeypatch.setattr(
        plan_maintenance.ai_service,
        "adapt_training_plan",
        fake_adapt_training_plan,
    )

    async def fake_weather_context(*args, **kwargs):
        return ""

    monkeypatch.setattr(
        plan_maintenance,
        "training_weather_context_for_user",
        fake_weather_context,
    )

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 9, 2, 5, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert result.checked == 2
    assert result.failed == 1
    assert result.updated == 1
    assert {d["date"] for d in await _get_plan(failing_user_id)} == {"2026-06-08"}
    assert "2026-06-09" in {d["date"] for d in await _get_plan(ok_user_id)}


@pytest.mark.asyncio
async def test_daily_maintenance_does_not_overwrite_concurrent_user_edits(monkeypatch):
    """Regression for #302: AI write must not clobber edits made during the AI call."""
    user_id = await _create_user_with_plan(
        email="concurrent-edit@example.com",
        plan=[
            _day("2026-06-08"),  # stale — AI will tweak; user also edits this day
            _day("2026-06-10"),  # future — AI will tweak; user leaves it alone
        ],
    )

    # Simulate a concurrent user write by intercepting the re-read inside
    # maintain_user_training_plan: the first get_training_plan call returns the
    # original plan, the second (after the AI call) returns the user-edited version.
    original_get = crud.get_training_plan
    call_count = 0

    async def fake_get_training_plan(db, uid):
        nonlocal call_count
        row = await original_get(db, uid)
        if uid == user_id:
            call_count += 1
            if call_count == 2 and row is not None:
                # Simulate user having changed 2026-06-08 while AI was running.
                user_edited = [
                    {
                        **_day("2026-06-08"),
                        "title": "User Changed Title",
                        "durationMinutes": 45,
                    },
                    _day("2026-06-10"),
                ]
                row.plan = user_edited
        return row

    # Each tweak changes the session, not only its words: a reworded day is
    # no change and is dropped before the write (ai-trainer-ops#391 C5).
    async def fake_adapt_training_plan(plan, *args, **kwargs):
        return [
            {**_day("2026-06-08"), "title": "AI Version", "durationMinutes": 75},
            {**plan[1], "title": "AI Tweaked Future", "durationMinutes": 75},
        ]

    async def fake_weather_context(*args, **kwargs):
        return ""

    monkeypatch.setattr(
        plan_maintenance, "training_weather_context_for_user", fake_weather_context
    )
    monkeypatch.setattr(
        plan_maintenance.ai_service, "adapt_training_plan", fake_adapt_training_plan
    )
    monkeypatch.setattr(
        plan_maintenance.crud, "get_training_plan", fake_get_training_plan
    )

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=datetime(2026, 6, 9, 2, 5, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert result.updated == 1
    saved = await _get_plan(user_id)
    by_date = {d["date"]: d for d in saved}
    # User's concurrent edit of 2026-06-08 must win over AI's version.
    assert by_date["2026-06-08"]["title"] == "User Changed Title"
    assert by_date["2026-06-08"]["durationMinutes"] == 45
    # Untouched day gets AI tweak applied.
    assert by_date["2026-06-10"]["title"] == "AI Tweaked Future"
    assert by_date["2026-06-10"]["durationMinutes"] == 75


def test_seconds_until_next_daily_run_uses_configured_hour_and_timezone():
    seconds = plan_maintenance.JOB.seconds_until_next_run(
        datetime(2026, 6, 9, 23, 0, tzinfo=timezone.utc),
        timezone_name="Europe/Berlin",
    )

    assert seconds == 60 * 60
