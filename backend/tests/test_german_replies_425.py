"""How a German chat reply reads (ai-trainer-ops#425): the style it is asked for, and ß."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from domain.german_spelling import with_eszett
from services import ai_service
from services import prompts as p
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


# The texts a new athlete reads first, by the prompt that writes them, with the
# fields its style paragraph names.
FIRST_TEXTS = {
    "opening": (
        lambda language: p.opening_message_system(language or "English", "cycling"),
        '"message", "question" and the option labels',
    ),
    "narration": (p.plan_change_summary_system, '"summary" and every "reason"'),
    "analysis": (
        lambda language: p.analyse_activities_system("cycling", 250, language),
        '"notes", "lastRideFeedback", "rideInsights" and "loginSummary"',
    ),
    "login_summary": (p.refresh_login_summary_system, '"loginSummary"'),
    "ride_feedbacks": (p.process_pending_feedbacks_system, '"loginSummary"'),
    "ride_rating": (p.rate_workout_system, '"feedback" and "follow_up_question"'),
}


@pytest.mark.parametrize("name", FIRST_TEXTS)
def test_the_first_texts_end_with_the_style_for_their_own_fields(name: str) -> None:
    build, fields = FIRST_TEXTS[name]
    german = build("German")
    assert german.endswith(reply_style("German", fields))
    assert f"How the German in {fields} must read" in german
    for other in ("English", None):
        assert "How the German" not in build(other)


def _written(answer: dict, call) -> tuple[object, str]:
    """What ``call`` returns when the model answers ``answer``, and its prompt."""
    chat = AsyncMock(return_value=json.dumps(answer))
    with patch.object(ai_service, "_chat", chat):
        result = asyncio.run(call())
    assert chat.await_count == 1
    return result, chat.await_args.args[1]


SWISS = "Du fährst heute gleichmässig und das ist gut für dich."
RIGHT = "Du fährst heute gleichmäßig und das ist gut für dich."


def test_the_opening_message_keeps_every_part_and_the_english_statement() -> None:
    assumption = {
        "category": "recovery",
        "statement": "Rides on Strasse",
        "question": "Fährst du regelmässig?",
        "options": [{"label": "Ja, regelmässig", "stance": "confirms"}],
    }
    (message, assumptions), _ = _written(
        {"message": SWISS, "hypotheses": [assumption, "junk"]},
        lambda: ai_service.write_opening_message({}, "German", "cycling"),
    )
    assert message == RIGHT
    assert assumptions == [
        {
            **assumption,
            "question": "Fährst du regelmäßig?",
            "options": [{"label": "Ja, regelmäßig", "stance": "confirms"}],
        },
        "junk",
    ]


@pytest.mark.parametrize(
    "said", [{"language_samples": ["Wie soll ich heute fahren?"]}, {}]
)
def test_the_narration_of_a_rebuild_is_styled_and_respelled(said: dict) -> None:
    parsed, prompt = _written(
        {"summary": SWISS, "days": [{"date": "2027-01-02", "reason": SWISS}]},
        lambda: ai_service.summarize_plan_changes(
            [], {}, run_context="rebuild", reply_language="German", **said
        ),
    )
    assert parsed == {
        "summary": RIGHT,
        "days": [{"date": "2027-01-02", "reason": RIGHT}],
    }
    assert "How the German" in prompt


def test_the_narration_for_an_athlete_who_writes_english_is_not_styled() -> None:
    _, prompt = _written(
        {"summary": "Your week is lighter.", "days": []},
        lambda: ai_service.summarize_plan_changes(
            [],
            {},
            run_context="rebuild",
            reply_language="German",
            language_samples=["What should I ride today, and is it hard?"],
        ),
    )
    assert "How the German" not in prompt


def test_a_ride_rating_is_respelled_and_keeps_its_fields() -> None:
    result, _ = _written(
        {
            "feedback": SWISS,
            "flag_for_adaptation": True,
            "needs_athlete_feedback": True,
            "follow_up_question": "War es draussen heiss?",
            "suggested_feedback_tags": ["cut_short"],
        },
        lambda: ai_service.rate_completed_workout(
            {"feedback": {"notes": "ok"}}, {}, reply_language="German"
        ),
    )
    assert result == {
        "feedback": RIGHT,
        "flag_for_adaptation": True,
        "needs_athlete_feedback": True,
        "follow_up_question": "War es draußen heiß?",
        "suggested_feedback_tags": ["cut_short"],
    }


def test_the_login_summaries_are_respelled() -> None:
    said = f"{SWISS}\n- Form: Du bist gleichmässig gefahren und das passt."
    right = f"{RIGHT}\n- Form: Du bist gleichmäßig gefahren und das passt."
    refreshed, _ = _written(
        {"loginSummary": said},
        lambda: ai_service.generate_login_summary(
            None, None, None, None, reply_language="German"
        ),
    )
    ride = SimpleNamespace(activity_date="2027-01-02")
    after_feedback, _ = _written(
        {"loginSummary": said},
        lambda: ai_service.generate_summary_from_ride_feedbacks(
            [ride], reply_language="German"
        ),
    )
    assert (refreshed, after_feedback) == (right, right)


def test_the_first_analysis_is_respelled_but_never_an_activity_name() -> None:
    parsed, _ = _written(
        {
            "notes": SWISS,
            "lastRideFeedback": SWISS,
            "rideInsights": [{"id": 1, "name": "Alte Strasse", "note": SWISS}],
            "loginSummary": SWISS,
            "riderType": "allrounder",
        },
        lambda: ai_service.analyse_fit_activity(
            "cycling", 60, None, None, reply_language="German"
        ),
    )
    assert parsed == {
        "notes": RIGHT,
        "lastRideFeedback": RIGHT,
        "rideInsights": [{"id": 1, "name": "Alte Strasse", "note": RIGHT}],
        "loginSummary": RIGHT,
        "riderType": "allrounder",
        "estimatedFTP": None,
    }
