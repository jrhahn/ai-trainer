"""A ride day whose watt range is only in its description shows the coach that
range (weekly coach review, ai-trainer-ops#143).

The nightly writer sometimes leaves ``targetPower`` empty and writes the range
into the description. The chat's slim view of a plan day dropped the
description, so the coach saw no watts for the day, prescribed a range of its
own and wrote that into the day."""

from __future__ import annotations

import datetime
import json

import pytest

from services import ai_service

DAY = "2026-12-12"
WATTS = "140-180 W"

RIDE_WITHOUT_TARGET = {
    "date": DAY,
    "workoutType": "endurance",
    "title": "Endurance ride",
    "description": f"90 minutes steady at {WATTS}, cadence 85-95.",
    "durationMinutes": 90,
}


def test_a_ride_without_target_power_keeps_its_description():
    slim = ai_service._slim_plan_entry(RIDE_WITHOUT_TARGET)
    assert WATTS in slim["description"]


def test_a_ride_with_target_power_stays_as_slim_as_it_was():
    day = {**RIDE_WITHOUT_TARGET, "targetPower": {"min": 140, "max": 180}}
    slim = ai_service._slim_plan_entry(day)
    assert "description" not in slim
    assert slim["targetPower"] == {"min": 140, "max": 180}


@pytest.mark.parametrize(
    "day",
    [
        {**RIDE_WITHOUT_TARGET, "workoutType": "rest", "durationMinutes": 0},
        {**RIDE_WITHOUT_TARGET, "sport": "running"},
        {**RIDE_WITHOUT_TARGET, "workoutType": "strength"},
        {**RIDE_WITHOUT_TARGET, "description": None},
        {**RIDE_WITHOUT_TARGET, "description": "   "},
    ],
    ids=["rest", "run", "strength", "no-description", "blank-description"],
)
def test_other_days_carry_no_description(day):
    assert "description" not in ai_service._slim_plan_entry(day)


def test_a_long_description_is_cut_to_its_start():
    day = {**RIDE_WITHOUT_TARGET, "description": f"Steady at {WATTS}. " + "x" * 2000}
    excerpt = ai_service._slim_plan_entry(day)["description"]
    assert excerpt.startswith(f"Steady at {WATTS}.")
    assert len(excerpt) == ai_service.SLIM_DESCRIPTION_MAX_CHARS
    assert excerpt.endswith("…")


@pytest.mark.asyncio
async def test_the_chat_prompt_shows_the_watts_of_the_description(monkeypatch):
    captured: dict[str, str] = {}
    monkeypatch.setattr(
        ai_service,
        "app_today",
        lambda timezone_name=None: datetime.date.fromisoformat(DAY),
    )

    async def fake_chat_history(
        provider: str,
        system_prompt: str,
        messages: list[dict[str, str]],
        json_mode: bool = False,
        task: str = "coach",
        response_schema: dict | None = None,
    ) -> str:
        captured["system_prompt"] = system_prompt
        return json.dumps({"response": "Ok.", "sources": []})

    monkeypatch.setattr(ai_service, "_chat_history", fake_chat_history)

    await ai_service.ask_trainer(
        "Welche Watt fahre ich heute?",
        plan=[RIDE_WITHOUT_TARGET],
        profile={},
        timezone_name="Europe/Berlin",
    )

    upcoming = captured["system_prompt"].split(
        "Upcoming plan (today and future only", 1
    )[1]
    assert WATTS in upcoming
