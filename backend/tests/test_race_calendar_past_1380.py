"""Past races in the notes' race calendar read as past to the coach (#1380)."""

import json
from unittest.mock import patch

import pytest

from services import ai_service
from services.coach_memory import mark_past_races
from services.dates import app_today_iso
from services.prompts import next_ride_recommendation_user

NOTES = (
    "Goals & motivations:\n- 2025-01-01 is not a race line.\n\n"
    "Race calendar:\n"
    "- 2026-08-30 at 07:00: 120 km, 4000 m climbing\n"
    "- 2027-05-01: 80 km, 1200 m climbing"
)


def test_only_race_lines_before_today_are_marked():
    marked = mark_past_races(NOTES, "2026-12-12")
    assert "- 2026-08-30 at 07:00: 120 km, 4000 m climbing (past)" in marked
    assert "- 2027-05-01: 80 km, 1200 m climbing\n" not in marked
    assert marked.endswith("- 2027-05-01: 80 km, 1200 m climbing")
    assert "- 2025-01-01 is not a race line." in marked


def test_a_race_today_is_not_past():
    assert "(past)" not in mark_past_races(NOTES, "2026-08-30")


def test_marking_twice_marks_once():
    once = mark_past_races(NOTES, "2026-12-12")
    assert mark_past_races(once, "2026-12-12") == once


def test_no_notes():
    assert mark_past_races("", "2026-12-12") == ""


@pytest.mark.asyncio
async def test_the_chat_sees_the_ridden_race_as_past():
    captured: list[str] = []

    async def fake_chat_history(provider, system_prompt, messages, **kwargs):
        captured.append(system_prompt)
        return json.dumps({"response": "Ok.", "planUpdates": [], "sources": []})

    notes = "Race calendar:\n- 2020-06-01: 100 km, 2000 m climbing"
    with patch.object(ai_service, "_chat_history", side_effect=fake_chat_history):
        await ai_service.ask_trainer(
            question="Was jetzt?", plan=[], profile={}, coach_memory=notes
        )
    assert "- 2020-06-01: 100 km, 2000 m climbing (past)" in captured[-1]


def test_the_next_ride_sees_the_ridden_race_as_past():
    assert app_today_iso() > "2020-06-01"
    prompt = next_ride_recommendation_user(
        rides=[],
        plan=[],
        profile={},
        rider_assessment=None,
        coach_memory="Race calendar:\n- 2020-06-01: 100 km, 2000 m climbing",
    )
    assert "- 2020-06-01: 100 km, 2000 m climbing (past)" in prompt
