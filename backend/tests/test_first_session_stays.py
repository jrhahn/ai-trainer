"""An automatic rebuild in the first days does not put the first session off.

The answers to the starting questions rebuild a new plan minutes after sign-up.
The coach had announced a first ride, the rebuild made that day a rest day, and
the first week began with five empty days.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

import crud
import models
from services import ai_service, plan_generation, plan_inputs
from services.dates import app_today
from tests.conftest import TestSessionLocal
from tests.test_activity_sync import _create_user


def _iso(offset: int) -> str:
    return (app_today(timezone_name="UTC") + timedelta(days=offset)).isoformat()


def _plan(*sessions: int, minutes: int = 45) -> list[dict]:
    """A fortnight with rides on these days from today on, and rest between."""
    return [
        {
            "date": _iso(offset),
            "workoutType": "endurance" if offset in sessions else "rest",
            "title": "Easy ride" if offset in sessions else "Rest day",
            "description": "Steady." if offset in sessions else "Rest.",
            "durationMinutes": minutes if offset in sessions else 0,
        }
        for offset in range(14)
    ]


def _sessions(plan: list[dict]) -> dict[str, int]:
    return {
        day["date"]: day["durationMinutes"]
        for day in plan
        if day["workoutType"] != "rest"
    }


@pytest.mark.parametrize(
    ("proposed", "expected"),
    [
        # Put off: the announced one stays, the rest is the rebuild's.
        ((5, 7), {_iso(2): 45, _iso(5): 60, _iso(7): 60}),
        # On the day, or earlier: the rebuild's own.
        ((2, 5), {_iso(2): 60, _iso(5): 60}),
        ((1, 5), {_iso(1): 60, _iso(5): 60}),
    ],
)
def test_the_first_session_is_not_put_off(proposed, expected):
    kept = plan_generation.keep_first_session(
        _plan(*proposed, minutes=60), _plan(2, 4), _iso(0)
    )
    assert _sessions(kept) == expected
    assert [day["date"] for day in kept] == [_iso(n) for n in range(14)]


def test_without_a_session_ahead_there_is_none_to_keep():
    proposed = _plan(5)
    assert plan_generation.keep_first_session(proposed, _plan(), _iso(0)) is proposed


async def _rebuilt(monkeypatch, *, days_ago: int | None, change: dict | None = None):
    user_id = await _create_user(email=f"first-{days_ago}-{change}@example.com")
    async with TestSessionLocal() as db:
        user = await db.get(models.User, user_id)
        user.training_days = None
        if days_ago is not None:
            user.opening_message_at = datetime.now(timezone.utc) - timedelta(
                days=days_ago
            )
        await crud.upsert_training_plan(db, user_id, _plan(2, 4))
        await plan_inputs.record(db, user)
        for field, value in (change or {}).items():
            setattr(user, field, value)
        await db.commit()

    async def generate(*_args, **_kwargs):
        return _plan(5, 7, minutes=60)

    monkeypatch.setattr(ai_service, "generate_training_plan", generate)
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await plan_generation.generate_plan_for_user(db, user, "UTC")
        await db.commit()
    async with TestSessionLocal() as db:
        return _sessions((await crud.get_training_plan(db, user_id)).plan)


@pytest.mark.asyncio
async def test_a_rebuild_right_after_sign_up_keeps_it(monkeypatch):
    assert list(await _rebuilt(monkeypatch, days_ago=0)) == [_iso(2), _iso(5), _iso(7)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("days_ago", "change"),
    [
        (plan_generation.FIRST_SESSION_HOLDS_DAYS + 1, None),
        (None, None),
        # What the athlete changed themselves may move it.
        (0, {"weekly_hours": 3}),
    ],
)
async def test_otherwise_the_plan_is_the_rebuilds(monkeypatch, days_ago, change):
    stored = await _rebuilt(monkeypatch, days_ago=days_ago, change=change)
    assert list(stored) == [_iso(5), _iso(7)]
