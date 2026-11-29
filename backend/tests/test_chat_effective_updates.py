"""A coach update that leaves its day as it was is no change (2026-11-29).

The coach answered "irgendwas ist hier nicht in sync" with "Ich habe das
korrigiert" and one update that rewrote Sunday exactly as it stood. The screen
said "Trainingsplan aktualisiert: 1 Tag geändert", the history recorded nothing,
and the claim went through because the honesty check did not know "korrigiert".
"""

from __future__ import annotations

from datetime import timedelta

import pytest

import crud
from auth import decode_token
from services import ai_service
from services.dates import app_today
from tests.conftest import TestSessionLocal


def _days_ahead(n: int) -> str:
    return (app_today() + timedelta(days=n)).isoformat()


SUNDAY = {
    "workoutType": "strength",
    "title": "Core and Upper Body Strength",
    "description": "45 min core and upper body.",
    "durationMinutes": 45,
}
TUESDAY = {
    "workoutType": "endurance",
    "title": "Mid-Week Aerobic Endurance Ride",
    "description": "75 min steady Z2.",
    "durationMinutes": 75,
}


async def _store_plan(auth_headers) -> str:
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(
            db,
            user_id,
            [
                {"date": _days_ahead(2), **SUNDAY},
                {"date": _days_ahead(4), **TUESDAY},
            ],
        )
        await db.commit()
    return user_id


async def _stored_count(user_id: str) -> int | None:
    async with TestSessionLocal() as db:
        messages = await crud.get_chat_messages(db, user_id)
    return [m for m in messages if m.role == "assistant"][-1].plan_update_count


@pytest.mark.asyncio
async def test_an_update_that_changes_nothing_is_not_counted(
    client, auth_headers, mock_ai_service
):
    user_id = await _store_plan(auth_headers)
    mock_ai_service["ask_trainer"].return_value = {
        "response": "Schau kurz nach, ob es jetzt richtig angezeigt wird.",
        "plan_updates": [{"date": _days_ahead(2), **SUNDAY}],
    }

    response = await client.post(
        "/api/v1/ai/ask-trainer",
        headers=auth_headers,
        json={"question": "irgendwas ist hier nicht in sync"},
    )

    assert response.status_code == 200
    assert response.json()["planUpdates"] is None
    assert await _stored_count(user_id) is None


@pytest.mark.asyncio
async def test_only_the_days_that_changed_are_counted(
    client, auth_headers, mock_ai_service
):
    user_id = await _store_plan(auth_headers)
    mock_ai_service["ask_trainer"].return_value = {
        "response": "Dienstag ist jetzt eine kürzere Ausfahrt.",
        "plan_updates": [
            {"date": _days_ahead(2), **SUNDAY},
            {"date": _days_ahead(4), **TUESDAY, "durationMinutes": 60},
        ],
    }

    response = await client.post(
        "/api/v1/ai/ask-trainer",
        headers=auth_headers,
        json={"question": "Dienstag bitte kürzer"},
    )

    assert response.status_code == 200
    updates = response.json()["planUpdates"]
    assert [u["date"] for u in updates] == [_days_ahead(4)]
    assert await _stored_count(user_id) == 1


@pytest.mark.parametrize(
    "text",
    [
        "Ich habe das korrigiert: Heute am Sonntag steht jetzt verbindlich das "
        "45-minütige Krafttraining im Plan.",
        "Ich habe den Dienstag im Plan berichtigt.",
        "I've corrected Tuesday in your plan.",
        "I've fixed the plan for Sunday.",
    ],
)
def test_a_correction_is_a_claimed_change(text):
    assert ai_service._claimed_change(text) == text[:160]


def test_a_correction_denied_is_none():
    assert ai_service._claimed_change("Ich habe am Plan nichts korrigiert.") is None
