"""A plan for one day ahead spans nothing, and a rewrite keeps the
conversation's language (ai-trainer-ops#397).

The athlete says what they will do on one day later in the week. The model
gives that day as ``affectedUntil``, and the span check of ai-trainer-ops#344
asked the coach to answer for every session from today to it, though none of
them is affected. The rewrite, asked in English, often came back in English in
a German conversation.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from services import ai_service, reply_notes
from services.dates import app_today
from services.llm import AIProviderError
from tests.conftest import notes_text

TODAY = date(2026, 12, 2)  # a Wednesday
SATURDAY = TODAY + timedelta(days=3)
_WEEKDAYS = (
    "Montag",
    "Dienstag",
    "Mittwoch",
    "Donnerstag",
    "Freitag",
    "Samstag",
    "Sonntag",
)


def _day(offset: int, kind: str, minutes: int, today: date = TODAY) -> dict:
    return {
        "date": (today + timedelta(days=offset)).isoformat(),
        "workoutType": kind,
        "title": kind,
        "durationMinutes": minutes,
    }


def _plan(today: date = TODAY) -> list[dict]:
    return [
        _day(0, "recovery", 45, today),
        _day(1, "endurance", 90, today),
        _day(2, "intervals", 75, today),
        _day(3, "endurance", 150, today),
        _day(4, "rest", 0, today),
    ]


def _bouldering(day: date) -> dict:
    return {
        "date": day.isoformat(),
        "sport": "strength",
        "workoutType": "strength",
        "title": "Bouldern",
        "description": "Bouldern statt Ausfahrt",
    }


# --- which reply speaks of one day ahead --------------------------------------


@pytest.mark.parametrize(
    ("response", "updates"),
    [
        # Entered or offered on that day, whatever else the reply says.
        ("Ich habe dir Samstag Bouldern eingetragen.", [_bouldering(SATURDAY)]),
        ("Soll ich Samstag Bouldern eintragen?", [_bouldering(SATURDAY)]),
        # Other days named beside the change are days the reply decided on.
        (
            "Heute bleibt die lockere Runde, Samstag ist jetzt Bouldern.",
            [_bouldering(SATURDAY)],
        ),
        # Nothing changed, a question about that day alone.
        ("Gehst du am Samstag statt der langen Ausfahrt bouldern?", []),
    ],
    ids=["entered", "offered", "entered-naming-today", "asked"],
)
def test_a_plan_for_one_day_ahead_leaves_no_day_in_its_span(response, updates):
    assert ai_service._left_in_span(response, updates, _plan(), TODAY, SATURDAY) == ()
    assert (
        ai_service._span_fields(updates, _plan(), TODAY, SATURDAY, response) == "clean"
    )


@pytest.mark.parametrize(
    ("response", "updates"),
    [
        # Today changed: a situation that started already (ai-trainer-ops#344).
        (
            "Heute Ruhetag, und am Samstag nur locker.",
            [{"date": TODAY.isoformat()}, {"date": SATURDAY.isoformat()}],
        ),
        # Nothing changed and today named beside the last day.
        ("Heute Pause, Samstag sehen wir weiter.", []),
        # Nothing changed and the last day not named.
        ("Gute Besserung.", []),
    ],
    ids=["today-changed", "today-named", "last-day-unnamed"],
)
def test_a_reply_about_more_than_that_day_is_held_to_its_span(response, updates):
    left = ai_service._left_in_span(response, updates, _plan(), TODAY, SATURDAY)
    assert left
    assert (
        ai_service._span_fields(updates, _plan(), TODAY, SATURDAY, response) == "found"
    )


@pytest.mark.parametrize("until", [None, TODAY], ids=["none", "today"])
def test_one_day_ahead_needs_a_day_after_today(until):
    assert not ai_service._one_day_ahead(
        "Samstag.", [_bouldering(SATURDAY)], TODAY, until
    )
    assert not ai_service._one_day_ahead("Samstag.", [], None, SATURDAY)


def test_an_update_outside_the_span_or_without_a_date_is_not_counted():
    updates = [
        {"date": (SATURDAY + timedelta(days=1)).isoformat()},
        {"date": "someday"},
        "not a day",
    ]
    assert ai_service._one_day_ahead("Am Samstag also.", updates, TODAY, SATURDAY)


# --- the rewrite request names the language -------------------------------------


def _span_findings(**extra) -> ai_service._Findings:
    return ai_service._Findings(
        [], [], [], False, left_in_span=(TODAY + timedelta(days=1),), **extra
    )


def test_the_rewrite_request_names_the_conversation_s_language():
    request = ai_service._rewrite_request(_span_findings(), "German")
    assert request.endswith("Write it in German, the language of this conversation.")


def test_the_language_is_named_once_when_it_is_the_finding():
    request = ai_service._rewrite_request(_span_findings(language="German"), "German")
    assert "Write the whole reply in German." in request
    assert "the language of this conversation" not in request


def test_without_a_known_language_the_request_names_none():
    request = ai_service._rewrite_request(_span_findings())
    assert request.endswith("in the same JSON form.")


# --- through the chat -----------------------------------------------------------

GERMAN_QUESTION = (
    "Das Wetter war gut und ich habe mich gut gefühlt, ich möchte morgen noch "
    "einmal fahren."
)
GERMAN_REPLY = "Das passt, und wir passen den Plan an, wenn du mir Bescheid gibst."
ENGLISH_REPLY = (
    "That is fair, and we will adjust the plan from there if you let me know."
)
# A claim no field carries asks for a rewrite; this one is about the plan,
# not the language.
CLAIMED = {"planChanged": True, "ftpChanged": False}
NONE_CLAIMED = {"planChanged": False, "ftpChanged": False}


def _coach(*replies):
    calls: list = []

    async def chat(provider, system_prompt, messages, json_mode=False, **kwargs):
        calls.append(messages)
        return json.dumps(replies[len(calls) - 1])

    return chat, calls


def _translator(reply):
    calls: list[tuple[str, str]] = []

    async def chat(provider, system_prompt, user_msg, json_mode=False, **kwargs):
        calls.append((system_prompt, user_msg))
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)

    return chat, calls


@pytest.mark.asyncio
async def test_a_plan_for_one_day_ahead_is_not_written_again():
    today = app_today()
    plan = _plan(today)
    day = today + timedelta(days=3)
    reply = {
        "response": f"Ich habe dir {_WEEKDAYS[day.weekday()]} Bouldern eingetragen.",
        "claims": CLAIMED,
        "affectedUntil": day.isoformat(),
        "planUpdates": [_bouldering(day)],
    }
    chat, calls = _coach(reply)

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            f"{_WEEKDAYS[day.weekday()]} gehe ich bouldern.", plan, {"name": "A"}
        )

    assert len(calls) == 1
    assert not result.get("rewritten")


@pytest.mark.asyncio
async def test_a_rewrite_is_asked_and_kept_in_the_conversation_s_language():
    chat, calls = _coach(
        {"response": GERMAN_REPLY, "claims": CLAIMED},
        {"response": ENGLISH_REPLY, "claims": NONE_CLAIMED},
    )
    translate, translations = _translator({"response": GERMAN_REPLY})

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, [], {"name": "A"})

    assert len(calls) == 2
    assert "Write it in German" in calls[1][-1]["content"]
    # The rewrite came back in English and was translated, once.
    assert len(translations) == 1
    assert "into German" in translations[0][0]
    assert ENGLISH_REPLY in translations[0][1]
    assert result["response"] == GERMAN_REPLY
    assert result["rewritten"] is True
    assert notes_text(result) == ""


@pytest.mark.asyncio
async def test_a_rewrite_in_the_right_language_is_not_translated():
    chat, calls = _coach(
        {"response": GERMAN_REPLY, "claims": CLAIMED},
        {"response": GERMAN_REPLY, "claims": NONE_CLAIMED},
    )
    translate, translations = _translator({"response": "unused"})

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, [], {"name": "A"})

    assert len(calls) == 2
    assert translations == []
    assert result["response"] == GERMAN_REPLY


@pytest.mark.asyncio
async def test_a_failed_translation_keeps_the_rewrite_and_its_note():
    chat, _calls = _coach(
        {"response": GERMAN_REPLY, "claims": CLAIMED},
        {"response": ENGLISH_REPLY, "claims": NONE_CLAIMED},
    )
    translate, translations = _translator(
        AIProviderError(key_refused=False, provider="gemini")
    )

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, [], {"name": "A"})

    assert len(translations) == 1
    assert result["response"] == ENGLISH_REPLY
    assert result["rewritten"] is True
    assert [n["kind"] for n in result["notes"]] == [reply_notes.LANGUAGE]


@pytest.mark.asyncio
async def test_a_translation_that_stays_wrong_is_not_translated_again():
    """A first draft only in the wrong language is translated, not rewritten;
    a translation that still reads English is not sent to the translator twice."""
    chat, calls = _coach({"response": ENGLISH_REPLY, "claims": NONE_CLAIMED})
    translate, translations = _translator({"response": ENGLISH_REPLY})

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, [], {"name": "A"})

    assert len(calls) == 1
    assert len(translations) == 1
    assert result["response"] == ENGLISH_REPLY
