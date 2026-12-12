"""The coach reads its notes as hypotheses that can be out of date (#1379).

Framed as "remember these", a six-month-old "recent" FTP and a race already
ridden steered the coach as if they were current.
"""

import json
from unittest.mock import patch

import pytest

from services import ai_service
from services.prompts import coach_notes_section, next_ride_recommendation_user

NOTES = (
    "FTP & target context:\n- FTP 300 W (recent estimate)\n"
    "Race & event priorities:\n- Preparing for a race with 4,000 m climbing"
)


def test_no_notes_no_section():
    assert coach_notes_section("", "2026-12-12") == ""


def test_the_section_dates_the_notes_and_frames_them_as_hypotheses():
    section = coach_notes_section(NOTES, "2026-12-12")
    assert "today is 2026-12-12" in section
    assert "hypothesis, not a fact" in section
    assert "win over a note" in section
    assert "ask the athlete once" in section
    assert section.endswith(NOTES)


def test_a_prompt_that_cannot_ask_is_told_not_to_build_on_stale_lines():
    section = coach_notes_section(NOTES, "2026-12-12", can_ask=False)
    assert "ask the athlete" not in section
    assert "do not build on it." in section


@pytest.mark.asyncio
async def test_the_chat_frames_its_notes_as_hypotheses():
    captured: list[str] = []

    async def fake_chat_history(provider, system_prompt, messages, **kwargs):
        captured.append(system_prompt)
        return json.dumps({"response": "Noted.", "planUpdates": [], "sources": []})

    with patch.object(ai_service, "_chat_history", side_effect=fake_chat_history):
        await ai_service.ask_trainer(
            question="Wie trainiere ich im Winter?",
            plan=[],
            profile={"currentFTP": 270},
            coach_memory=NOTES,
        )

    prompt = captured[-1]
    assert "remember these" not in prompt
    # The framing comes first and the marked notes right after it.
    framing = prompt.index("hypothesis, not a fact")
    assert framing < prompt.index("FTP 300 W (recent estimate)")
    assert "ask the athlete once" in prompt[framing : prompt.index("FTP 300 W")]


def test_the_next_ride_frames_its_notes_as_hypotheses():
    prompt = next_ride_recommendation_user(
        rides=[], plan=[], profile={}, rider_assessment=None, coach_memory=NOTES
    )
    assert "hypothesis, not a fact" in prompt
    assert "ask the athlete" not in prompt
