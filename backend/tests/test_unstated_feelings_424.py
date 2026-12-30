"""The coach repeats what the athlete said about how they feel, and no more
(ai-trainer-ops#424).

"Müde" was answered with "the legs feel heavy", because the rule for the reply
listed heavy legs among what the message reports; and an athlete with no ride
on record read about "your current recovery values", which the rules named and
the app does not have.
"""

from __future__ import annotations

import json
from datetime import date
from unittest.mock import patch

import pytest

import models
from domain import complaint, unstated_feelings
from domain.unstated_feelings import HEAVY_LEGS, POOR_SLEEP, SORE_MUSCLES
from services import ai_service
from services.prompts import (
    coach_static_prefix,
    next_ride_recommendation_system,
    ride_metrics_context_section,
)
from tests.conftest import notes_text

TODAY = date(2026, 4, 16)
TIRED = "Ich bin heute müde, soll ich trotzdem trainieren?"


def _symptoms(reply: str, words: str = TIRED, data: str = "") -> tuple[str, ...]:
    return unstated_feelings.find(reply, words, data).symptoms


def _value(reply: str, words: str = TIRED, data: str = "") -> str | None:
    return unstated_feelings.find(reply, words, data).recovery_value


@pytest.mark.parametrize(
    ("reply", "found"),
    [
        ("Ich verstehe, dass die Beine sich schwer anfühlen.", (HEAVY_LEGS,)),
        ("Mit deinen schweren Beinen lieber locker.", (HEAVY_LEGS,)),
        ("I hear your legs are feeling heavy today.", (HEAVY_LEGS,)),
        ("Schade, dass du schlecht geschlafen hast.", (POOR_SLEEP,)),
        ("Sorry about the poor sleep.", (POOR_SLEEP,)),
        ("Dein Muskelkater braucht einen Tag.", (SORE_MUSCLES,)),
    ],
)
def test_a_symptom_put_on_the_athlete_is_found(reply, found):
    assert _symptoms(reply) == found


@pytest.mark.parametrize(
    "reply",
    [
        "Ich verstehe, dass du müde bist. Heute reicht eine lockere Runde.",
        "Sind deine Beine schwer?",
        "Fühlen sich deine Beine schwer an, oder ist es der Kopf?",
        "Wenn deine Beine schwer sind, nimm den Tag frei.",
        "If your legs feel heavy, stop after 20 minutes.",
        "Deine Beine sind nicht schwer.",
        "Schwere Beine sind nach so einem Block normal.",
        "Damit du am Samstag mit frischen Beinen startest.",
    ],
)
def test_a_question_a_condition_and_general_talk_state_nothing(reply):
    assert _symptoms(reply) == ()


@pytest.mark.parametrize(
    ("words", "data"),
    [
        ("Meine Beine sind wie Blei.", ""),
        ("My legs are toast", ""),
        (TIRED, "    Athlete legs: heavy"),
        (TIRED, "Athlete's own subjective leg-feel rating after the ride: heavy."),
        (TIRED, 'Coach notes: "had heavy legs after the last block"'),
    ],
)
def test_what_the_athlete_or_the_data_says_may_be_repeated(words, data):
    assert _symptoms("Deine Beine fühlen sich schwer an.", words, data) == ()


def test_fresh_legs_in_the_data_are_no_heavy_ones():
    assert _symptoms("Deine Beine sind schwer.", TIRED, "Athlete legs: fresh")


@pytest.mark.parametrize(
    ("reply", "words"),
    [
        ("Mit Blick auf deine aktuellen Erholungswerte passt das.", "Erholungswerte"),
        ("Your recovery metrics look fine.", "recovery metrics"),
        ("Deine HRV spricht für einen lockeren Tag.", "HRV"),
        ("Based on your sleep data, take it easy.", "sleep data"),
    ],
)
def test_a_recovery_value_of_the_athletes_is_found(reply, words):
    assert words in _value(reply)


@pytest.mark.parametrize(
    "reply",
    [
        "HRV ist ein brauchbares Maß für die Erholung.",
        "Wenn deine HRV morgens niedrig ist, mach langsam.",
        "Hast du deine Schlafdaten im Blick?",
        "Deine Form (TSB) ist positiv.",
        "Nimm dir Zeit für deine Erholung.",
    ],
)
def test_talk_about_recovery_without_a_value_of_theirs_is_left_alone(reply):
    assert _value(reply) is None


def test_a_value_the_athlete_gave_may_be_named():
    reply = "Deine HRV spricht für einen lockeren Tag."
    assert _value(reply, "Meine HRV war heute 38.") is None
    assert _value(reply, "Mein Whoop sagt rot.") is None
    assert _value(reply, TIRED, "Memory: tracks HRV every morning") is None


# --- The rule for the reply ----------------------------------------------------


def test_the_rule_for_fatigue_names_no_symptom_the_athlete_may_not_have():
    rule = complaint.prompt_rule(complaint.kinds(TIRED, TODAY))

    assert "general fatigue" in rule
    assert "add no other symptom" in rule
    assert "legs" not in rule and "sleep" not in rule and "motivation" not in rule


def test_no_fixed_rule_offers_a_recovery_value():
    for prompt in (coach_static_prefix(), next_ride_recommendation_system()):
        assert "if provided" not in prompt
        assert "HRV/sleep" not in prompt and "sleep/HRV" not in prompt


# --- One rewrite ---------------------------------------------------------------


async def _asked(question: str, *replies: str, history=None, **kwargs):
    calls: list[tuple[str, list]] = []

    async def chat(provider, system_prompt, messages, *args, **kw):
        calls.append((system_prompt, messages))
        return json.dumps(
            {
                "response": replies[len(calls) - 1],
                "claims": {"planChanged": False, "ftpChanged": False},
            }
        )

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "app_today", lambda **_kw: TODAY),
    ):
        result = await ai_service.ask_trainer(
            question,
            [],
            {"name": "Rider"},
            conversation_history=history,
            **kwargs,
        )
    return result, calls


@pytest.mark.asyncio
async def test_an_invented_symptom_costs_one_rewrite_and_no_note():
    heavy = "Ich verstehe, dass deine Beine sich schwer anfühlen. Mach heute frei."
    result, calls = await _asked(TIRED, heavy, "Du bist müde, mach heute frei.")

    assert len(calls) == 2
    assert "says the athlete has heavy legs" in calls[1][1][-1]["content"]
    assert result["rewrite_reasons"] == ["symptom"]
    assert result["notes"] == []

    kept, _calls = await _asked(TIRED, heavy, heavy)
    assert kept["notes"] == []


@pytest.mark.asyncio
async def test_a_recovery_value_that_stays_gets_a_note():
    reply = "Mit Blick auf deine Erholungswerte passt eine lockere Runde."
    result, calls = await _asked(TIRED, reply, reply)

    assert len(calls) == 2
    assert result["rewrite_reasons"] == ["recovery_value"]
    assert notes_text(result) == (
        "Diese Antwort spricht von Erholungswerten. Die App misst keine "
        "(etwa HRV oder Schlaf)."
    )


@pytest.mark.asyncio
async def test_what_the_athlete_said_earlier_counts_and_what_the_coach_said_does_not():
    reply = "Deine Beine sind schwer, also heute locker."
    said = [{"role": "user", "content": "Gestern waren meine Beine schwer."}]
    _result, calls = await _asked(TIRED, reply, history=said)
    assert len(calls) == 1

    invented = [{"role": "assistant", "content": "Deine Beine sind schwer."}]
    _result, calls = await _asked(TIRED, reply, "Mach locker.", history=invented)
    assert len(calls) == 2


@pytest.mark.asyncio
async def test_the_coachs_notes_count_as_said():
    reply = "Deine Beine sind schwer, also heute locker."
    _result, calls = await _asked(
        TIRED, reply, coach_memory="Reports heavy legs after every block."
    )
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ("Deine Beine sind schwer, also heute locker.", "symptom"),
        ("Your HRV is low, so ride easy.", "recovery_value"),
    ],
)
async def test_a_research_passage_says_nothing_about_the_athlete(reply, reason):
    result, calls = await _asked(
        TIRED,
        reply,
        "Mach heute locker.",
        science_context="Riders with a low HRV reported heavy legs and poor sleep.",
    )
    assert len(calls) == 2
    assert result["rewrite_reasons"] == [reason]


@pytest.mark.asyncio
async def test_the_legs_the_athlete_tapped_reach_the_check_as_the_prompt_writes_them():
    ride = models.RideMetric(
        strava_activity_id=1,
        activity_date="2026-04-15",
        sport_type="Ride",
        duration_seconds=3600,
        feel_legs="heavy",
    )
    _result, calls = await _asked(
        TIRED,
        "Deine Beine sind schwer, also heute locker.",
        metrics_history_section=ride_metrics_context_section([ride], today=TODAY),
    )
    assert len(calls) == 1


def test_a_tag_question_inside_the_sentence_is_let_through():
    """Known and accepted: the words that mark a condition or a denial also turn
    up elsewhere, and a missed finding costs less than a needless rewrite."""
    assert _symptoms("Deine Beine sind schwer, oder.", TIRED) == ()
