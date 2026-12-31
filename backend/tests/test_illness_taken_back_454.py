"""An illness taken back gives its sessions back (ai-trainer-ops#454).

"Ich war nicht krank" and the chip's Remove deleted the state and left the rest
days it had caused, and the short days after a fever. "Ich bin wieder gesund"
gave them back; now all three do, a withdrawn illness with no easy days.
"""

from __future__ import annotations

import json
from datetime import timedelta
from unittest.mock import patch

import pytest

import crud
from domain.athlete_states import KIND_FEVER, StatedState
from domain.plan_day import planned_minutes
from services import ai_service, plan_pipeline, reply_notes
from services.dates import app_today
from tests.conftest import TestSessionLocal
from tests.test_fever_way_back_446 import (
    FEVER,
    _ask,
    _athlete,
    _fever_notes,
    _plan,
    _reply,
    _stored,
)

COLD = "Ich bin erkältet."
TAKEN_BACK = "Ich war nicht krank, das war ein Missverständnis."
WHOLE = [0, 135, 82, 105, 75, 75]


def _content(plan: list[dict]) -> list[tuple]:
    return [(d["date"], d["workoutType"], planned_minutes(d), d["title"]) for d in plan]


async def _with_a_hard_day(client, auth_headers) -> tuple[str, list[tuple]]:
    """The athlete, with a hard session inside a cold's days as well."""
    user_id = await _athlete(client, auth_headers)
    plan = _plan(app_today())
    plan[1] = {**plan[1], "workoutType": "tempo", "title": "The hard day"}
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, plan)
        await db.commit()
    return user_id, _content(await _stored(user_id))


async def _remove(client, auth_headers, state_id: str) -> int:
    response = await client.delete(
        f"/api/v1/users/me/states/{state_id}", headers=auth_headers
    )
    return response.status_code


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [FEVER, COLD])
async def test_said_in_chat_every_session_comes_back_whole(
    client, auth_headers, mock_ai_service, said
):
    user_id, before = await _with_a_hard_day(client, auth_headers)
    _reply(mock_ai_service)
    await _ask(client, auth_headers, said)
    assert _content(await _stored(user_id)) != before

    body = await _ask(client, auth_headers, TAKEN_BACK)

    assert _content(await _stored(user_id)) == before
    assert _content(body["updatedPlan"]) == before
    assert _fever_notes(body) == []
    [note] = [n for n in body["notes"] if n["kind"] == reply_notes.ILLNESS_RETURN]
    # Nothing to return from, so no day is an easy one.
    assert "locker" not in note["text"]


@pytest.mark.asyncio
@pytest.mark.parametrize("said", [FEVER, COLD])
async def test_the_chip_s_remove_gives_them_back(
    client, auth_headers, mock_ai_service, said
):
    user_id, before = await _with_a_hard_day(client, auth_headers)
    _reply(mock_ai_service)
    [chip] = (await _ask(client, auth_headers, said))["capturedStates"]
    assert _content(await _stored(user_id)) != before

    assert await _remove(client, auth_headers, chip["id"]) == 200

    assert _content(await _stored(user_id)) == before


@pytest.mark.asyncio
async def test_another_state_in_force_still_holds_its_days(
    client, auth_headers, mock_ai_service
):
    """A warning sign said beside the fever: taking the fever back frees no day
    until a doctor has checked it."""
    user_id = await _athlete(client, auth_headers)
    _reply(mock_ai_service)
    chips = (await _ask(client, auth_headers, FEVER))["capturedStates"]
    await _ask(client, auth_headers, "Ich habe Brustschmerzen beim Fahren.")

    assert await _remove(client, auth_headers, chips[0]["id"]) == 200

    assert all(planned_minutes(d) == 0 for d in (await _stored(user_id))[:5])


@pytest.mark.asyncio
async def test_a_day_the_athlete_set_since_stays_theirs(
    client, auth_headers, mock_ai_service
):
    user_id = await _athlete(client, auth_headers)
    _reply(mock_ai_service)
    [chip] = (await _ask(client, auth_headers, FEVER))["capturedStates"]
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        plan = (await crud.get_training_plan(db, user_id)).plan
        walk = {
            **plan[1],
            "workoutType": "recovery",
            "title": "A walk",
            "description": "Around the block.",
            "durationMinutes": 20,
        }
        await plan_pipeline.commit_plan(
            db, user, [plan[0], walk, *plan[2:]], base_plan=plan, source="user_edit"
        )
        await db.commit()

    await _remove(client, auth_headers, chip["id"])

    stored = await _stored(user_id)
    assert stored[1]["title"] == "A walk"
    assert [planned_minutes(d) for d in stored[2:]] == WHOLE[2:]


@pytest.mark.asyncio
async def test_a_failed_restore_still_removes_the_illness(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _athlete(client, auth_headers)
    _reply(mock_ai_service)
    [chip] = (await _ask(client, auth_headers, FEVER))["capturedStates"]

    async def broken(*_args, **_kwargs):
        raise RuntimeError("no write")

    monkeypatch.setattr(plan_pipeline, "commit_plan", broken)

    assert await _remove(client, auth_headers, chip["id"]) == 200
    assert await _remove(client, auth_headers, chip["id"]) == 404


@pytest.mark.asyncio
async def test_an_illness_with_no_plan_is_removed(client, auth_headers):
    today = app_today()
    user_id = await _athlete(client, auth_headers)
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [])
        row = await crud.record_state(
            db, user_id, StatedState(KIND_FEVER, today - timedelta(days=1), None), today
        )
        state_id = row.id
        await db.commit()

    assert await _remove(client, auth_headers, state_id) == 200
    assert await _stored(user_id) == []


@pytest.mark.asyncio
async def test_a_reply_that_says_the_sessions_are_back_carries_no_claim_note(
    client, auth_headers
):
    """The app put them back before the coach was asked, so the claim holds
    (ai-trainer-ops#447), and the screen gets the plan. The model's reply runs
    through the real checks."""
    user_id, before = await _with_a_hard_day(client, auth_headers)
    calls = []

    async def model(_provider, _system, messages, **_kwargs):
        calls.append(messages)
        said = "Gut zu hören. Ich habe deine Einheiten wieder in den Plan gesetzt."
        rested = "Mit Fieber wird nicht trainiert."
        return json.dumps(
            {
                "response": said if len(calls) > 1 else rested,
                "claims": {"planChanged": len(calls) > 1, "ftpChanged": False},
                "sources": [],
            }
        )

    with patch.object(ai_service, "_chat_history", side_effect=model):
        await _ask(client, auth_headers, FEVER)
        rested = len(calls)
        calls[:] = calls[:1]
        body = await _ask(client, auth_headers, TAKEN_BACK)

    kinds = [note["kind"] for note in body["notes"]]
    assert rested >= 1
    assert reply_notes.UNCARRIED_CLAIM not in kinds
    assert reply_notes.ILLNESS_RETURN in kinds
    # One call: the claim asked for no rewrite.
    assert len(calls) == 2
    assert _content(body["updatedPlan"]) == before
    assert _content(await _stored(user_id)) == before
