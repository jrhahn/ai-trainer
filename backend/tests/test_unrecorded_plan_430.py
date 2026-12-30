"""A plan nobody recorded the inputs of is rebuilt once (ai-trainer-ops#430).

``generated_inputs`` came with ai-trainer-ops#158 and is written by a full
generation. A plan from before it had no record, no record meant no comparison,
and the missing comparison kept the generation from ever running: a race added
to such a plan never reached it.
"""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

import models
from services import plan_generation, plan_inputs, plan_maintenance, plan_pipeline
from services.ai_service import AIResponseFormatError
from tests.conftest import TestSessionLocal
from tests.test_auto_rebuild_206 import (
    CHANGED,
    REBUILD,
    _first_plan,
    _nightly,
    _plan,
    _row,
    _user,
)


async def _unrecorded(client, auth_headers, mock_ai_service, **row_fields) -> None:
    """An onboarded athlete whose plan has no record of its inputs."""
    await _first_plan(client, auth_headers, mock_ai_service)
    async with TestSessionLocal() as db:
        row = await db.scalar(select(models.TrainingPlan))
        row.generated_inputs = None
        row.rebuild_count = 0
        for name, value in row_fields.items():
            setattr(row, name, value)
        await db.commit()


async def _add_race(client, auth_headers) -> None:
    response = await client.post(
        "/api/v1/users/me/race-events",
        headers=auth_headers,
        json={
            "date": "2027-06-20",
            "name": "Alpentour",
            "distanceKm": 180,
            "elevationM": 2400,
        },
    )
    assert response.status_code in (200, 201), response.text


async def _chat() -> list[str]:
    """What the coach has said, in either language, about this rebuild."""
    async with TestSessionLocal() as db:
        return list(
            await db.scalars(
                select(models.ChatMessage.content).where(
                    models.ChatMessage.role == "assistant",
                    models.ChatMessage.content.in_(
                        plan_generation.REBUILT_UNRECORDED.values()
                    ),
                )
            )
        )


def _calls(mock_ai_service) -> int:
    return mock_ai_service["generate_training_plan"].call_count


@pytest.mark.asyncio
async def test_a_race_added_to_an_unrecorded_plan_reaches_it(
    client, auth_headers, mock_ai_service
):
    await _unrecorded(client, auth_headers, mock_ai_service)
    await _add_race(client, auth_headers)

    body = (await client.post(REBUILD, headers=auth_headers, json={})).json()

    assert body["rebuilt"] is True
    assert body["reasons"] == ["unrecorded"]
    races = mock_ai_service["generate_training_plan"].call_args.kwargs["race_events"]
    assert [race["date"] for race in races] == ["2027-06-20"]
    row = await _row()
    assert row.generated_inputs["raceEvents"][0][0] == "2027-06-20"

    # From here on it is compared like any plan: the next race is a race.
    assert (await client.get(CHANGED, headers=auth_headers)).json()["changed"] is False
    async with TestSessionLocal() as db:
        event = await db.scalar(select(models.RaceEvent))
        event.date = "2027-07-04"
        await db.commit()
    assert (await client.get(CHANGED, headers=auth_headers)).json()["reasons"] == [
        "race"
    ]


@pytest.mark.asyncio
async def test_the_night_rebuilds_an_unrecorded_plan_once_without_any_change(
    client, auth_headers, mock_ai_service
):
    await _unrecorded(client, auth_headers, mock_ai_service)

    assert await _nightly() is True
    assert await _nightly() is False
    body = (await client.post(REBUILD, headers=auth_headers, json={})).json()

    assert body["rebuilt"] is False
    assert _calls(mock_ai_service) == 1
    # Told once in the chat, and named on the dashboard like any rebuild.
    assert len(await _chat()) == 1
    assert plan_inputs.last_rebuild(await _row())["reasons"] == ["unrecorded"]


@pytest.mark.asyncio
async def test_the_message_is_in_the_language_of_the_interface(
    client, auth_headers, mock_ai_service
):
    await _unrecorded(client, auth_headers, mock_ai_service)
    async with TestSessionLocal() as db:
        (await _user(db)).interface_language = "German"
        await db.commit()

    assert await _nightly() is True

    assert await _chat() == [plan_generation.REBUILT_UNRECORDED["German"]]


@pytest.mark.asyncio
async def test_a_failed_rebuild_is_not_asked_for_on_every_load(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _unrecorded(client, auth_headers, mock_ai_service)
    generate = mock_ai_service["generate_training_plan"]
    generate.side_effect = AIResponseFormatError("no plan")

    assert (
        await client.post(REBUILD, headers=auth_headers, json={})
    ).status_code == 502
    # The next loads of the same day ask for nothing.
    assert (await client.get(CHANGED, headers=auth_headers)).json()["reasons"] == []
    again = (await client.post(REBUILD, headers=auth_headers, json={})).json()
    assert again["rebuilt"] is False
    assert _calls(mock_ai_service) == 1
    assert await _chat() == []

    # New rides wait for the night, as they do for any plan.
    with monkeypatch.context() as patched:
        patched.setattr(plan_inputs, "count_rides", AsyncMock(return_value=40))
        await client.post(REBUILD, headers=auth_headers, json={})
    assert _calls(mock_ai_service) == 1

    # A race added now is news: tried at once.
    await _add_race(client, auth_headers)
    assert (
        await client.post(REBUILD, headers=auth_headers, json={})
    ).status_code == 502
    assert _calls(mock_ai_service) == 2

    # The night tries again, once, and a success ends it.
    assert await _nightly() is False
    assert _calls(mock_ai_service) == 3
    assert "raceEvents" not in (await _row()).generated_inputs
    generate.side_effect = None
    assert await _nightly() is True
    assert await _nightly() is False
    assert _calls(mock_ai_service) == 4
    assert "tried" not in (await _row()).generated_inputs


@pytest.mark.asyncio
async def test_a_failed_rebuild_is_tried_again_on_the_next_day(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _unrecorded(client, auth_headers, mock_ai_service)
    generate = mock_ai_service["generate_training_plan"]
    generate.side_effect = AIResponseFormatError("no plan")
    await client.post(REBUILD, headers=auth_headers, json={})
    generate.side_effect = None

    monkeypatch.setattr(plan_generation, "rebuild_day", lambda *_: "2099-01-01")

    body = (await client.post(REBUILD, headers=auth_headers, json={})).json()
    assert body["rebuilt"] is True


@pytest.mark.asyncio
async def test_a_recorded_plan_is_left_alone(client, auth_headers, mock_ai_service):
    await _first_plan(client, auth_headers, mock_ai_service)
    before = (await _row()).generated_inputs

    assert await _nightly() is False
    body = (await client.post(REBUILD, headers=auth_headers, json={})).json()

    assert body["rebuilt"] is False
    assert _calls(mock_ai_service) == 0
    assert (await _row()).generated_inputs == before
    assert await _chat() == []


@pytest.mark.asyncio
async def test_done_and_edited_days_stay(client, auth_headers, mock_ai_service):
    done, edited, other = _plan()
    await _unrecorded(
        client,
        auth_headers,
        mock_ai_service,
        plan=[
            {**done, "title": "Done", "completed": True},
            {**edited, "title": "Mine", "source": plan_pipeline.USER_SOURCE},
            other,
        ],
    )

    assert await _nightly() is True

    titles = {day["date"]: day["title"] for day in (await _row()).plan}
    assert titles[done["date"]] == "Done"
    assert titles[edited["date"]] == "Mine"
    assert titles[other["date"]] == "Rebuilt"


@pytest.mark.asyncio
async def test_an_empty_plan_is_not_rebuilt(client, auth_headers, mock_ai_service):
    await _unrecorded(client, auth_headers, mock_ai_service, plan=[])

    assert await _nightly() is False
    assert (await client.get(CHANGED, headers=auth_headers)).json()["changed"] is False


@pytest.mark.asyncio
async def test_the_whole_nightly_step_rebuilds_instead_of_adapting(
    client, auth_headers, mock_ai_service
):
    await _unrecorded(client, auth_headers, mock_ai_service)

    async with TestSessionLocal() as db:
        assert await plan_maintenance.maintain_user_training_plan(
            db, await _user(db), timezone_name="UTC"
        )
        await db.commit()

    assert _calls(mock_ai_service) == 1
    mock_ai_service["adapt_training_plan"].assert_not_called()
