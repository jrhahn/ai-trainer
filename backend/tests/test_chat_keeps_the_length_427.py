"""A change the coach writes in the chat keeps its length, and is no claim
without a change (ai-trainer-ops#427).

For a sore knee the coach kept Saturday's long ride at its length and put it on
flat roads. The plan stored the two-to-four-hour window instead, half an hour
longer at its upper end, and a note under the reply said the plan did not hold
the change: only the words of the days had changed.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest

import crud
from services import ai_service, plan_pipeline
from tests.conftest import TestSessionLocal
from tests.test_plan_fits_the_rider_391 import (  # noqa: F401 - the fixture
    _coming_weekday,
    _rider,
    load_weeks,
)

KNEE = "Mein Knie zwickt seit der letzten Fahrt. Soll ich trotzdem fahren?"


def _long_ride(on: str) -> dict:
    return {
        "date": on,
        "workoutType": "endurance",
        "title": "Long endurance ride",
        "description": "Ride 180–210 min steady over rolling hills.",
        "durationMinutes": 195,
        "durationMinMinutes": 180,
        "durationMaxMinutes": 210,
    }


async def _chat_change(stored: dict, update: dict) -> dict:
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await crud.upsert_training_plan(db, user.id, [stored])
        await db.flush()
        result = await plan_pipeline.commit_plan_updates(
            db,
            user,
            [{"date": stored["date"], **update}],
            base_plan=[stored],
            source="coach_chat",
        )
        await db.commit()
        saved = (await crud.get_training_plan(db, user.id)).plan
    assert result.plan == saved
    return saved[0]


def _length(day: dict) -> tuple:
    return (
        day.get("durationMinMinutes"),
        day["durationMinutes"],
        day.get("durationMaxMinutes"),
    )


@pytest.mark.asyncio
async def test_a_long_ride_made_easy_on_the_knee_keeps_its_window(client, auth_headers):
    saturday = _coming_weekday(5)
    day = await _chat_change(
        _long_ride(saturday),
        {
            "description": "195 Minuten im flachen Gelände, über 85 U/min.",
            "durationMinMinutes": 180,
            "durationMaxMinutes": 210,
        },
    )

    assert _length(day) == (180, 195, 210)
    # The text gives the length the card shows.
    assert day["description"] == "180–210 min im flachen Gelände, über 85 U/min."


@pytest.mark.asyncio
async def test_one_length_in_the_chat_is_the_length_of_card_and_text(
    client, auth_headers
):
    day = await _chat_change(
        _long_ride(_coming_weekday(5)),
        {"description": "195 Minuten im Flachen.", "durationMinutes": 195},
    )

    assert _length(day) == (None, 195, None)
    assert day["description"] == "195 Minuten im Flachen."


@pytest.mark.asyncio
async def test_a_long_ride_the_chat_adds_keeps_the_length_it_names(
    client, auth_headers
):
    """Longer than the window's lower end, which used to be widened."""
    saturday = _coming_weekday(5)
    rest = {
        "date": saturday,
        "workoutType": "rest",
        "title": "Rest",
        "durationMinutes": 0,
    }
    day = await _chat_change(
        rest,
        {
            "workoutType": "endurance",
            "title": "Endurance",
            "description": "150 minutes steady.",
            "durationMinutes": 150,
        },
    )

    assert _length(day) == (None, 150, None)


# --- The reply says the plan changed, and it did -------------------------------


async def _asked(plan: list[dict], updates: list[dict]):
    calls = []

    async def chat(provider, system_prompt, messages, *args, **kwargs):
        calls.append(messages)
        return json.dumps(
            {
                "response": "Ich habe beide Fahrten aufs Flache gelegt.",
                "planUpdates": updates,
                "claims": {"planChanged": True, "ftpChanged": False},
            }
        )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(KNEE, plan, {"name": "Jonas"})
    return result, calls


@pytest.mark.asyncio
async def test_rides_made_easy_on_the_knee_in_words_carry_their_claim():
    first = date.today() + timedelta(days=1)
    plan = [
        {
            "date": (first + timedelta(days=n)).isoformat(),
            "workoutType": "endurance",
            "title": "Endurance",
            "description": "90 minutes steady.",
            "durationMinutes": 90,
        }
        for n in range(2)
    ]
    updates = [
        {
            **day,
            "description": "90 minutes on flat roads, above 85 rpm, no standing.",
            "summary": "Flat and seated for the knee.",
        }
        for day in plan
    ]
    result, calls = await _asked(plan, updates)

    assert len(calls) == 1
    assert result["notes"] == []

    # Said again when the day already is so: a rewording, and no change.
    stored = [{k: v for k, v in u.items() if k != "summary"} for u in updates]
    again = [{**d, "description": "90 min flat, 85 rpm, no standing."} for d in stored]
    result, calls = await _asked(stored, again)
    assert len(calls) == 2
    assert [n["kind"] for n in result["notes"]] == ["uncarried_claim"]


def test_ruling_a_climb_out_is_another_ride_than_climbing():
    hilly = {"date": "2026-04-16", "description": "Steep climbs, standing."}
    update = {"date": "2026-04-16", "description": "Avoid steep climbs, standing."}

    assert ai_service._changes_the_ride(update, [hilly])
    assert not ai_service._changes_the_ride(dict(hilly), [hilly])
