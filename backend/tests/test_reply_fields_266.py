"""The fields beside a coach reply: one sentence per changed day, and what the
reply claims happened (ai-trainer-ops#266, phase one).

The owner's answer on #136 was (b): add the fields and keep the rewrites, count
both checks for some weeks, then remove each regex whose cases the fields are
shown to cover. The owner's condition: the coach's prose stays free. So the
fields sit beside the reply and never land in its text, the prompt adds no fixed
sentence, and what is structured lives in the fields and the interface.
"""

from __future__ import annotations

import json
from datetime import timedelta
from unittest.mock import patch

import pytest

import crud
import services.ai_service as ai_service
from auth import decode_token
from services import metrics
from services.dates import app_today
from tests.conftest import TestSessionLocal


def _iso(days: int) -> str:
    return (app_today() + timedelta(days=days)).isoformat()


def _day(date: str, title: str = "Endurance Ride") -> dict:
    return {
        "date": date,
        "workoutType": "endurance",
        "title": title,
        "description": "Steady Z2",
        "durationMinutes": 90,
    }


def _count(check: str, prose: str, fields: str) -> float:
    return metrics.COACH_PROSE_CHECKS.labels(
        check=check, prose=prose, fields=fields
    )._value.get()


# --- reading the fields off the reply ----------------------------------------


def test_the_summaries_leave_the_updates_and_are_kept_beside_them():
    updates, summaries = ai_service._split_day_summaries(
        [
            {**_day(_iso(1)), "summary": "  Locker statt Intervalle.  "},
            {**_day(_iso(2)), "summary": ""},
            {**_day(_iso(3)), "summary": 42},
            _day(_iso(4)),
        ]
    )

    assert all("summary" not in update for update in updates)
    assert [update["date"] for update in updates] == [
        _iso(1),
        _iso(2),
        _iso(3),
        _iso(4),
    ]
    assert summaries == [{"date": _iso(1), "summary": "Locker statt Intervalle."}]


def test_a_summary_is_one_short_sentence_at_most():
    _, summaries = ai_service._split_day_summaries(
        [{**_day(_iso(1)), "summary": "x" * 1000}]
    )

    assert len(summaries[0]["summary"]) == ai_service._SUMMARY_MAX_CHARS
    assert summaries[0]["summary"].endswith("…")


def test_a_long_summary_is_cut_at_a_word():
    _, summaries = ai_service._split_day_summaries(
        [{**_day(_iso(1)), "summary": "Locker, " * 60}]
    )

    cut = summaries[0]["summary"]
    assert len(cut) <= ai_service._SUMMARY_MAX_CHARS
    assert cut.endswith("Locker…")


def test_a_session_sent_twice_is_said_once_and_two_sessions_each_once():
    _, summaries = ai_service._split_day_summaries(
        [
            {**_day(_iso(1)), "summary": "Erst so."},
            {**_day(_iso(1)), "summary": "Dann doch so."},
            {**_day(_iso(2)), "slot": 0, "summary": "Morgens locker."},
            {**_day(_iso(2)), "slot": 1, "summary": "Abends Kraft."},
        ]
    )

    assert summaries == [
        {"date": _iso(1), "summary": "Dann doch so."},
        {"date": _iso(2), "summary": "Morgens locker."},
        {"date": _iso(2), "summary": "Abends Kraft."},
    ]


def test_no_updates_means_no_summaries():
    assert ai_service._split_day_summaries(None) == (None, [])


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ({"planChanged": True, "ftpChanged": False}, (True, False)),
        ({"planChanged": "yes"}, (None, None)),
        (None, (None, None)),
        ("true", (None, None)),
    ],
)
def test_the_claims_are_true_false_or_left_out(claims, expected):
    read = ai_service._claims_of({"claims": claims})

    assert (read["plan_changed"], read["ftp_changed"]) == expected


# --- the coach call ------------------------------------------------------------


async def _ask(reply: dict, plan: list[dict], provider: str = "gemini") -> dict:
    async def fake_chat_history(provider, system_prompt, messages, **kwargs):
        return json.dumps(reply)

    with patch.object(ai_service, "_chat_history", side_effect=fake_chat_history):
        return await ai_service.ask_trainer(
            question="Kann ich morgen locker fahren?",
            plan=plan,
            profile={"name": "Test Rider", "currentFTP": 250},
            provider=provider,
        )


@pytest.mark.asyncio
async def test_the_reply_carries_its_summaries_and_claims_but_the_plan_does_not():
    plan = [_day(_iso(1), "Threshold Intervals"), _day(_iso(2))]
    result = await _ask(
        {
            "response": "Morgen fährst du locker: 60 Minuten statt der Intervalle.",
            "planUpdates": [
                {
                    **_day(_iso(1), "Lockere Runde"),
                    "durationMinutes": 60,
                    "summary": "Morgen locker 60 Minuten statt der Intervalle.",
                }
            ],
            "claims": {"planChanged": True, "ftpChanged": False},
        },
        plan,
    )

    assert result["day_summaries"] == [
        {"date": _iso(1), "summary": "Morgen locker 60 Minuten statt der Intervalle."}
    ]
    assert result["claims"] == {"plan_changed": True, "ftp_changed": False}
    assert "summary" not in result["plan_updates"][0]
    # The coach's own words are left as they were written.
    assert (
        result["response"]
        == "Morgen fährst du locker: 60 Minuten statt der Intervalle."
    )


@pytest.mark.asyncio
async def test_a_first_draft_is_counted_by_both_checks():
    """The reply claims a change and carries none: the field finds it. The
    regexes over the prose are gone: their label reads "none" (#266)."""
    plan = [_day(_iso(1))]
    before = (
        _count("plan_claim", "none", "found"),
        _count("ftp_claim", "none", "clean"),
    )
    regex_before = _count("plan_claim", "found", "found")

    async def replies(provider, system_prompt, messages, **kwargs):
        return json.dumps(
            {
                "response": "Ich habe deinen Plan angepasst: morgen ist jetzt locker.",
                "claims": {"planChanged": True, "ftpChanged": False},
            }
        )

    with patch.object(ai_service, "_chat_history", side_effect=replies) as chat:
        await ai_service.ask_trainer(
            question="Kann ich morgen locker fahren?",
            plan=plan,
            profile={"name": "Test Rider", "currentFTP": 250},
            provider="gemini",
        )

    # The field asked for a rewrite; only the first draft is counted.
    assert chat.call_count == 2
    assert _count("plan_claim", "none", "found") == before[0] + 1
    assert _count("plan_claim", "found", "found") == regex_before
    assert _count("ftp_claim", "none", "clean") == before[1] + 1


@pytest.mark.asyncio
async def test_a_change_the_reply_claims_and_carries_is_no_finding():
    plan = [_day(_iso(1), "Threshold Intervals")]
    clean_before = _count("plan_claim", "none", "clean")
    found_before = _count("plan_claim", "none", "found")

    await _ask(
        {
            "response": "Morgen fährst du locker statt der Intervalle.",
            "planUpdates": [
                {
                    **_day(_iso(1), "Lockere Runde"),
                    "durationMinutes": 60,
                    "summary": "Morgen locker 60 Minuten.",
                }
            ],
            "claims": {"planChanged": True, "ftpChanged": False},
        },
        plan,
    )

    assert _count("plan_claim", "none", "clean") == clean_before + 1
    assert _count("plan_claim", "none", "found") == found_before


@pytest.mark.asyncio
async def test_a_change_carried_and_claimed_as_none_is_counted_as_understated():
    """Nothing rewrites it, but it says how honest the claims are."""
    plan = [_day(_iso(1), "Threshold Intervals")]
    before = _count("plan_claim", "none", "understated")

    await _ask(
        {
            "response": "Morgen fährst du locker statt der Intervalle.",
            "planUpdates": [
                {
                    **_day(_iso(1), "Lockere Runde"),
                    "durationMinutes": 60,
                    "summary": "Morgen locker 60 Minuten.",
                }
            ],
            "claims": {"planChanged": False, "ftpChanged": False},
        },
        plan,
    )

    assert _count("plan_claim", "none", "understated") == before + 1


@pytest.mark.asyncio
async def test_every_changed_day_with_its_sentence_is_named_by_the_fields():
    """The regex over the prose is gone: its label reads "none" (#266)."""
    plan = [_day(_iso(1), "Threshold Intervals")]
    clean_before = _count("day_named", "none", "clean")
    regex_before = _count("day_named", "clean", "clean")

    await _ask(
        {
            "response": "Morgen fährst du locker statt der Intervalle.",
            "planUpdates": [
                {
                    **_day(_iso(1), "Lockere Runde"),
                    "durationMinutes": 60,
                    "summary": "Morgen locker 60 Minuten.",
                }
            ],
            "claims": {"planChanged": True, "ftpChanged": False},
        },
        plan,
    )

    assert _count("day_named", "none", "clean") == clean_before + 1
    assert _count("day_named", "clean", "clean") == regex_before


@pytest.mark.asyncio
async def test_a_reply_the_schema_did_not_hold_is_not_counted():
    """The OpenAI provider ignores the schema, so its replies have no fields."""
    before = _count("plan_claim", "none", "absent")

    await _ask(
        {"response": "Gute Frage, morgen bleibt wie geplant."},
        [_day(_iso(1))],
        provider="openai",
    )

    assert _count("plan_claim", "none", "absent") == before


@pytest.mark.asyncio
async def test_a_claim_left_out_is_counted_as_absent():
    before = (
        _count("plan_claim", "none", "absent"),
        _count("ftp_claim", "none", "absent"),
    )

    await _ask({"response": "Gute Frage, morgen bleibt wie geplant."}, [_day(_iso(1))])

    assert _count("plan_claim", "none", "absent") == before[0] + 1
    assert _count("ftp_claim", "none", "absent") == before[1] + 1


@pytest.mark.asyncio
async def test_an_ftp_claimed_as_set_is_found_by_the_field_alone():
    """Nothing in a chat turn sets the FTP, so a reply that says it did is wrong.
    The regex over the prose is gone: its label reads "none" (#266)."""
    before = _count("ftp_claim", "none", "found")
    regex_before = _count("ftp_claim", "found", "found")

    await _ask(
        {
            "response": "Ich habe deine FTP auf 270 W gesetzt.",
            "claims": {"planChanged": False, "ftpChanged": True},
        },
        [_day(_iso(1))],
    )

    assert _count("ftp_claim", "none", "found") == before + 1
    assert _count("ftp_claim", "found", "found") == regex_before


@pytest.mark.asyncio
async def test_a_changed_day_without_its_sentence_is_counted_by_the_fields():
    plan = [_day(_iso(1), "Threshold Intervals"), _day(_iso(2))]
    found_before = _count("day_named", "none", "found")
    clean_before = _count("day_named", "none", "clean")
    regex_before = _count("day_named", "clean", "found")

    await _ask(
        {
            "response": "Morgen und übermorgen fährst du locker.",
            "planUpdates": [
                {**_day(_iso(1), "Lockere Runde"), "durationMinutes": 45},
                {
                    **_day(_iso(2), "Lockere Runde"),
                    "durationMinutes": 45,
                    "summary": "Übermorgen locker 45 Minuten.",
                },
            ],
            "claims": {"planChanged": True, "ftpChanged": False},
        },
        plan,
    )

    # Counted once, for the first draft: the rewrite it asks for is not.
    assert _count("day_named", "none", "found") == found_before + 1
    assert _count("day_named", "none", "clean") == clean_before
    assert _count("day_named", "clean", "found") == regex_before


# --- a change over several days: the span check beside affectedUntil -----------


def _week() -> list[dict]:
    return [_day(_iso(n), "Threshold Intervals") for n in range(0, 4)]


def _rest_today() -> dict:
    return {
        **_day(_iso(0), "Ruhetag"),
        "workoutType": "rest",
        "durationMinutes": 0,
        "summary": "Heute Ruhetag.",
    }


@pytest.mark.asyncio
async def test_a_span_announced_and_left_in_the_plan_is_found_by_both_checks():
    """ "Den Rest der Woche" over a one-day change, with an affectedUntil that
    leaves the sessions after it as they were."""
    before = _count("span_claim", "found", "found")

    await _ask(
        {
            "response": "Heute Ruhetag, und den Rest der Woche lassen wir ruhig.",
            "claims": {"planChanged": True, "ftpChanged": False},
            "affectedUntil": _iso(3),
            "planUpdates": [_rest_today()],
        },
        _week(),
    )

    assert _count("span_claim", "found", "found") == before + 1


@pytest.mark.asyncio
async def test_a_span_the_reply_never_dates_is_found_by_the_prose_alone():
    before = (
        _count("span_claim", "found", "clean"),
        _count("span_claim", "found", "found"),
    )

    await _ask(
        {
            "response": "Heute Ruhetag, und den Rest der Woche lassen wir ruhig.",
            "claims": {"planChanged": True, "ftpChanged": False},
            "affectedUntil": "",
            "planUpdates": [_rest_today()],
        },
        _week(),
    )

    assert _count("span_claim", "found", "clean") == before[0] + 1
    assert _count("span_claim", "found", "found") == before[1]


@pytest.mark.asyncio
async def test_a_dated_span_the_prose_does_not_announce_is_found_by_the_fields():
    """The wording the regex knows is not the only way to leave a span open."""
    before = _count("span_claim", "clean", "found")

    await _ask(
        {
            "response": "Heute machst du Pause.",
            "claims": {"planChanged": True, "ftpChanged": False},
            "affectedUntil": _iso(2),
            "planUpdates": [_rest_today()],
        },
        _week(),
    )

    assert _count("span_claim", "clean", "found") == before + 1


@pytest.mark.asyncio
async def test_a_span_whose_every_session_changed_is_clean():
    plan = [
        _day(_iso(0), "Threshold Intervals"),
        {**_day(_iso(1)), "workoutType": "rest", "durationMinutes": 0},
    ]
    before = _count("span_claim", "clean", "clean")

    await _ask(
        {
            "response": "Heute fährst du nur locker.",
            "claims": {"planChanged": True, "ftpChanged": False},
            "affectedUntil": _iso(1),
            "planUpdates": [
                {
                    **_day(_iso(0), "Lockere Runde"),
                    "durationMinutes": 45,
                    "summary": "Heute locker 45 Minuten.",
                }
            ],
        },
        plan,
    )

    assert _count("span_claim", "clean", "clean") == before + 1


@pytest.mark.asyncio
async def test_a_reply_that_changes_several_days_is_not_counted_for_the_span():
    """The span check applies to a change of one day or none, and so does its count."""
    labels = [
        (prose, fields) for prose in ("found", "clean") for fields in ("found", "clean")
    ]
    before = [_count("span_claim", *label) for label in labels]

    await _ask(
        {
            "response": "Heute und morgen fährst du locker, den Rest der Woche ruhig.",
            "claims": {"planChanged": True, "ftpChanged": False},
            "affectedUntil": _iso(3),
            "planUpdates": [
                {
                    **_day(_iso(n), "Lockere Runde"),
                    "durationMinutes": 45,
                    "summary": "Locker 45 Minuten.",
                }
                for n in (0, 1)
            ],
        },
        _week(),
    )

    assert [_count("span_claim", *label) for label in labels] == before


def test_without_a_plan_or_a_date_the_fields_say_nothing_about_a_span():
    today = app_today()
    assert ai_service._span_fields([], None, today, today + timedelta(days=2)) is None
    assert ai_service._span_fields([], _week(), None, today) is None
    # A span that ends today leaves no day after the one the reply changes.
    assert ai_service._span_fields([], _week(), today, today) == "clean"


# --- what the athlete gets ------------------------------------------------------


@pytest.mark.asyncio
async def test_only_the_days_the_plan_took_get_their_sentence_and_never_in_the_text(
    client, auth_headers, mock_ai_service
):
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [_day(_iso(2)), _day(_iso(3))])
        await db.commit()
    reply = "Übermorgen fährst du locker, 45 Minuten."
    mock_ai_service["ask_trainer"].return_value = {
        "response": reply,
        "plan_updates": [
            {**_day(_iso(2), "Lockere Runde"), "durationMinutes": 45},
            # A day past the plan's window: dropped, so it gets no sentence. A
            # rest day inside the window would take the session
            # (ai-trainer-ops#376).
            {**_day(_iso(30), "Lange Runde"), "durationMinutes": 180},
        ],
        "day_summaries": [
            {"date": _iso(2), "summary": "Übermorgen locker 45 Minuten."},
            {"date": _iso(30), "summary": "In einem Monat eine lange Runde."},
        ],
        "claims": {"plan_changed": True, "ftp_changed": False},
    }

    response = await client.post(
        "/api/v1/ai/ask-trainer",
        headers=auth_headers,
        json={"question": "Kann ich übermorgen locker fahren?"},
    )

    assert response.status_code == 200, response.text
    shown = [{"date": _iso(2), "summary": "Übermorgen locker 45 Minuten."}]
    assert response.json()["daySummaries"] == shown
    history = (await client.get("/api/v1/users/me/chat", headers=auth_headers)).json()
    assistant = [m for m in history["messages"] if m["role"] == "assistant"][-1]
    assert assistant["daySummaries"] == shown
    # The coach's text is its own: no sentence of the fields is in it.
    assert assistant["content"] == reply
    async with TestSessionLocal() as db:
        stored = {
            d["date"]: d for d in (await crud.get_training_plan(db, user_id)).plan
        }
    assert "summary" not in stored[_iso(2)]


@pytest.mark.asyncio
async def test_a_reply_that_changes_nothing_shows_no_sentence(
    client, auth_headers, mock_ai_service
):
    mock_ai_service["ask_trainer"].return_value = {
        "response": "Morgen bleibt wie geplant.",
        "day_summaries": [{"date": _iso(1), "summary": "Morgen locker."}],
    }

    response = await client.post(
        "/api/v1/ai/ask-trainer",
        headers=auth_headers,
        json={"question": "Bleibt morgen so?"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["daySummaries"] == []
