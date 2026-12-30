"""How a German chat reply reads (ai-trainer-ops#425): the style it is asked for, and ß."""

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from domain.german_spelling import with_eszett
from services import ai_service
from services.prompts import coach_reply_translation_system, reply_style


@pytest.mark.parametrize(
    ("written", "right"),
    [
        (
            "fliessend, planmässigen, gleichmässige",
            "fließend, planmäßigen, gleichmäßige",
        ),
        ("Schliesslich ist es draussen heiss.", "Schließlich ist es draußen heiß."),
        ("Ich weiss, die grosse Runde", "Ich weiß, die große Runde"),
        ("ausserdem Spass am Aussentraining", "außerdem Spaß am Außentraining"),
        ("Zu Fuss über die Landstrasse", "Zu Fuß über die Landstraße"),
        (
            'Mit 29" war "Alte Strasse" gleichmässig',
            'Mit 29" war "Alte Strasse" gleichmäßig',
        ),
    ],
)
def test_swiss_ss_becomes_eszett(written: str, right: str) -> None:
    assert with_eszett(written) == right


@pytest.mark.parametrize(
    "text",
    [
        "Du musst wissen, dass die Fitness nachlässt und der Stress zuverlässig wächst.",
        "Die Daten aussenden, gut aussehen, die Pässe und Flüsse genossen",
        "gross efficiency, Reissue, a big fuss, blossom",
        "Weiss und Heiss fahren mit.",
        'Deine Fahrt "Alte Strasse" und „Grosse Runde“',
    ],
)
def test_right_words_names_and_quotes_stay(text: str) -> None:
    assert with_eszett(text) == text


def _ask(question: str, reply: dict) -> tuple[dict, str]:
    """The coach's answer to ``question`` when the model says ``reply``, and the
    system prompt it was given."""
    chat = AsyncMock(return_value=json.dumps(reply))
    with patch.object(ai_service, "_chat_history", chat):
        result = asyncio.run(
            ai_service.ask_trainer(
                question=question,
                plan=[],
                profile={"name": "Rider"},
                interface_language="English",
            )
        )
    return result, chat.await_args_list[0].args[1]


def test_a_german_question_gets_the_german_style_last_in_the_prompt() -> None:
    result, prompt = _ask(
        "Wie soll ich heute fahren?",
        {"response": "Fahr heute gleichmässig und locker, das ist gut für dich."},
    )
    assert prompt.endswith(reply_style("German"))
    assert (
        result["response"] == "Fahr heute gleichmäßig und locker, das ist gut für dich."
    )


def test_an_english_question_gets_no_german_style_and_no_respelling() -> None:
    said = "That is a good ride for you: the climb on Alte Strasse."
    result, prompt = _ask("What should I ride today?", {"response": said})
    assert "How the German" not in prompt
    assert result["response"] == said


def test_a_translated_reply_is_asked_for_in_the_same_style() -> None:
    assert reply_style("German") in coach_reply_translation_system("German")
    assert reply_style("English") == ""


def test_a_translated_reply_and_plan_text_are_spelled_with_eszett() -> None:
    with patch.object(
        ai_service,
        "_chat",
        AsyncMock(
            side_effect=[
                json.dumps({"response": "Fahr gleichmässig."}),
                json.dumps({"translations": [{"id": 0, "text": "Gleichmässig"}]}),
            ]
        ),
    ):
        reply = asyncio.run(
            ai_service._reply_translated(
                "gemini", {"response": "Ride steadily."}, "German"
            )
        )
        texts = asyncio.run(ai_service.translate_plan_texts(["Steady"], "German"))
    assert reply["response"] == "Fahr gleichmäßig."
    assert texts == {"Steady": "Gleichmäßig"}


def test_a_day_summary_is_spelled_with_eszett() -> None:
    _, summaries = ai_service._split_day_summaries(
        [
            {
                "date": "2027-01-02",
                "summary": "Du fährst mit gleichmässigem Tempo und locker.",
            }
        ]
    )
    assert summaries[0]["summary"] == "Du fährst mit gleichmäßigem Tempo und locker."


def test_a_day_summary_too_short_to_name_its_language_is_respelled_too() -> None:
    _, summaries = ai_service._split_day_summaries(
        [{"date": "2027-01-02", "summary": "Gleichmässig, locker."}]
    )
    assert summaries[0]["summary"] == "Gleichmäßig, locker."
