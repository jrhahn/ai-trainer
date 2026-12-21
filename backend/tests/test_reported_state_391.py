"""The reply's ``reportedState`` beside the regex over the message
(ai-trainer-ops#391, item 3, C7; the pattern of #266).

The regex knows the words it was given; the model hears a cold in any. Either
source makes the state, and both verdicts are counted for every first draft,
so the counts can show which covers what. Only the kind and the dates are
stored.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

import crud
import models
import services.ai_service as ai_service
from auth import decode_token
from domain import medical_line
from domain.athlete_states import (
    KIND_FEVER,
    KIND_ILL,
    MAX_STATED_ILLNESS_DAYS,
    StatedState,
)
from domain.plan_day import planned_minutes
from services import metrics, plan_pipeline, reply_notes
from services.chat_capture import reported_illness
from services.coach_schema import COACH_REPLY_SCHEMA
from services.dates import app_today
from services.prompts import ask_trainer_system
from tests.conftest import TestSessionLocal

ASK = "/api/v1/ai/ask-trainer"
MONDAY = date(2026, 11, 2)
# Words the regex does not know, on purpose: the model's reading is the only one.
UNKNOWN_TO_THE_REGEX = "Mir geht's heute irgendwie nicht so gut, alles zäh."


# --- the contract ------------------------------------------------------------


def test_the_state_is_stated_after_the_span_and_before_the_updates():
    order = COACH_REPLY_SCHEMA["propertyOrdering"]
    assert order.index("affectedUntil") < order.index("reportedState")
    assert order.index("reportedState") < order.index("planUpdates")
    assert "reportedState" not in COACH_REPLY_SCHEMA["required"]
    state = COACH_REPLY_SCHEMA["properties"]["reportedState"]
    # Pain in one body part since ai-trainer-ops#342.
    assert state["properties"]["kind"]["enum"] == ["none", "ill", "fever", "pain"]
    assert state["required"] == ["kind"]
    # Kind and dates only: no field for the symptom or the athlete's words.
    assert set(state["properties"]) == {"kind", "since", "until"}


def test_the_chat_prompt_asks_for_the_state():
    prompt = ask_trainer_system({}, MONDAY.isoformat(), [], [], "", "", "", "")
    assert '"reportedState": the athlete\'s own illness or pain' in prompt


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"kind": "ill"}, {"kind": "ill", "since": None, "until": None}),
        (
            {"kind": "fever", "since": "2026-11-01", "until": "2026-11-04T00:00"},
            {"kind": "fever", "since": date(2026, 11, 1), "until": date(2026, 11, 4)},
        ),
        (
            {"kind": "none", "since": "gestern"},
            {"kind": "none", "since": None, "until": None},
        ),
        ({"kind": "tired"}, None),
        ({"since": "2026-11-01"}, None),
        ("ill", None),
        (None, None),
    ],
)
def test_the_state_is_read_as_a_kind_and_dates_or_none(value, expected):
    assert ai_service._reported_state_of({"reportedState": value}) == expected


# --- either source makes the state ---------------------------------------------


def _reported(kind: str, since=None, until=None) -> dict:
    return {"kind": kind, "since": since, "until": until}


def test_the_model_s_illness_is_the_state_when_the_regex_found_none():
    assert reported_illness(
        _reported(KIND_ILL), UNKNOWN_TO_THE_REGEX, MONDAY
    ) == StatedState(KIND_ILL, MONDAY, None)


def test_the_model_s_dates_are_kept_within_the_stated_window():
    since = MONDAY - timedelta(days=2)
    until = MONDAY + timedelta(days=3)
    assert reported_illness(
        _reported(KIND_FEVER, since, until), UNKNOWN_TO_THE_REGEX, MONDAY
    ) == StatedState(KIND_FEVER, since, until)


@pytest.mark.parametrize(
    ("since", "until"),
    [
        # A start in the future, or longer ago than a stated illness can be.
        (MONDAY + timedelta(days=1), None),
        (MONDAY - timedelta(days=MAX_STATED_ILLNESS_DAYS + 1), None),
        # An end before the start, or beyond the window.
        (None, MONDAY - timedelta(days=1)),
        (None, MONDAY + timedelta(days=MAX_STATED_ILLNESS_DAYS + 1)),
    ],
)
def test_a_date_outside_the_window_is_not_kept(since, until):
    assert reported_illness(
        _reported(KIND_ILL, since, until), UNKNOWN_TO_THE_REGEX, MONDAY
    ) == StatedState(KIND_ILL, MONDAY, None)


def test_a_date_at_the_window_s_edge_is_kept():
    since = MONDAY - timedelta(days=MAX_STATED_ILLNESS_DAYS)
    until = MONDAY + timedelta(days=MAX_STATED_ILLNESS_DAYS)
    assert reported_illness(
        _reported(KIND_ILL, since, until), UNKNOWN_TO_THE_REGEX, MONDAY
    ) == StatedState(KIND_ILL, since, until)


@pytest.mark.parametrize(
    ("reported", "message"),
    [
        # The model names none, or no field at all.
        (_reported("none"), UNKNOWN_TO_THE_REGEX),
        (None, UNKNOWN_TO_THE_REGEX),
        # The regex captured the illness already: its reading stands.
        (_reported(KIND_FEVER), "Ich habe Halsschmerzen."),
        # Glandular fever is its own state.
        (_reported(KIND_ILL), "Ich habe Pfeiffer."),
        # The message ends the illness or takes it back.
        (_reported(KIND_ILL), "Ich bin wieder gesund."),
        (_reported(KIND_ILL), "Ich war gar nicht krank."),
        # A fear or an "if", and someone else's illness (review of #1439).
        (_reported(KIND_ILL), "Ich hoffe, ich werde nicht krank."),
        (_reported(KIND_ILL), "Falls ich krank werde, was dann?"),
        (_reported(KIND_FEVER), "Meine Frau liegt flach."),
    ],
)
def test_no_state_from_the_model_where_the_message_decides(reported, message):
    assert reported_illness(reported, message, MONDAY) is None


# --- counted beside the regex ------------------------------------------------


def _count(prose: str, fields: str) -> float:
    return metrics.COACH_PROSE_CHECKS.labels(
        check="state", prose=prose, fields=fields
    )._value.get()


async def _ask_model(reply: dict, question: str, provider: str = "gemini") -> dict:
    async def fake_chat_history(provider, system_prompt, messages, **kwargs):
        return json.dumps(reply)

    with patch.object(ai_service, "_chat_history", side_effect=fake_chat_history):
        return await ai_service.ask_trainer(
            question=question,
            plan=[],
            profile={"name": "Test Rider", "currentFTP": 250},
            provider=provider,
        )


_CLAIMS = {"planChanged": False, "ftpChanged": False}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "state", "prose", "fields"),
    [
        ("Halsschmerzen seit heute.", {"kind": "ill"}, "found", "found"),
        ("Halsschmerzen seit heute.", {"kind": "none"}, "found", "clean"),
        ("Halsschmerzen seit heute.", None, "found", "absent"),
        (UNKNOWN_TO_THE_REGEX, {"kind": "ill"}, "clean", "found"),
        (UNKNOWN_TO_THE_REGEX, {"kind": "none"}, "clean", "clean"),
    ],
)
async def test_each_first_draft_is_counted_by_both_sources(
    question, state, prose, fields
):
    before = _count(prose, fields)
    reply = {"response": "Ok.", "claims": _CLAIMS}
    if state is not None:
        reply["reportedState"] = state

    result = await _ask_model(reply, question)

    assert _count(prose, fields) == before + 1
    assert result["reported_state"] == (
        None if state is None else {**state, "since": None, "until": None}
    )


@pytest.mark.asyncio
async def test_a_reply_the_schema_did_not_hold_is_not_counted():
    """The OpenAI provider ignores the schema: its replies would count as the
    field left out (the owner's word of 2026-12-20)."""
    before = _count("found", "absent")

    await _ask_model({"response": "Ok."}, "Halsschmerzen seit heute.", "openai")

    assert _count("found", "absent") == before


@pytest.mark.asyncio
async def test_a_rewrite_that_leaves_the_state_out_keeps_the_draft_s():
    """The rewrite is asked about something else; the illness the draft heard
    is still what the athlete reported."""
    replies = iter(
        [
            {
                "response": "Ok.",
                # A claim no field carries asks for a rewrite.
                "claims": {"planChanged": True, "ftpChanged": False},
                "reportedState": {"kind": "ill"},
            },
            {"response": "Ok, nichts geändert.", "claims": _CLAIMS},
        ]
    )

    async def fake_chat_history(provider, system_prompt, messages, **kwargs):
        return json.dumps(next(replies))

    with patch.object(ai_service, "_chat_history", side_effect=fake_chat_history):
        result = await ai_service.ask_trainer(
            question=UNKNOWN_TO_THE_REGEX,
            plan=[],
            profile={"name": "Test Rider", "currentFTP": 250},
            provider="gemini",
        )

    assert result.get("rewritten") is True
    assert result["reported_state"] == {"kind": "ill", "since": None, "until": None}


# --- in the chat -------------------------------------------------------------


def _hard(day: date) -> dict:
    return {
        "date": day.isoformat(),
        "workoutType": "vo2max",
        "title": "VO2max 5x4",
        "description": "5x4 min hard",
        "durationMinutes": 75,
        "intensity": "high",
    }


def _user_id(auth_headers) -> str:
    return decode_token(auth_headers["Authorization"].split(" ", 1)[1])


@pytest.mark.asyncio
async def test_an_illness_only_the_model_heard_is_stored_held_and_framed(
    client, auth_headers, mock_ai_service
):
    today = app_today()
    user_id = _user_id(auth_headers)
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [_hard(today + timedelta(1))])
        await db.commit()
    mock_ai_service["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Klingt nach einer Erkältung, heute nur locker.",
        "plan_updates": None,
        "reported_state": {"kind": "ill", "since": None, "until": None},
    }

    response = await client.post(
        ASK,
        headers={**auth_headers, "X-App-Language": "de"},
        json={"question": UNKNOWN_TO_THE_REGEX},
    )

    assert response.status_code == 200
    body = response.json()
    [chip] = body["capturedStates"]
    assert chip["label"] == f"Ill since {today.isoformat()}"
    [note] = [n for n in body["notes"] if n["kind"] == "not_a_doctor_illness"]
    assert note["text"] == medical_line.not_a_doctor(True)
    # The hold the regex's illness gets, before the coach's write.
    [day] = body["updatedPlan"]
    assert day["workoutType"] == "recovery"
    async with TestSessionLocal() as db:
        [row] = (await db.scalars(select(models.AthleteState))).all()
        [stored] = (await crud.get_training_plan(db, user_id)).plan
    assert (row.kind, row.starts_on, row.ends_on) == (
        KIND_ILL,
        today.isoformat(),
        None,
    )
    assert stored["workoutType"] == "recovery"
    assert planned_minutes(stored) > 0


@pytest.mark.asyncio
async def test_the_not_a_doctor_line_is_said_once_a_week(
    client, auth_headers, mock_ai_service
):
    mock_ai_service["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Ok.",
        "plan_updates": None,
        "reported_state": {"kind": "ill", "since": None, "until": None},
    }

    first = (
        await client.post(ASK, headers=auth_headers, json={"question": "Bah."})
    ).json()
    second = (
        await client.post(ASK, headers=auth_headers, json={"question": "Bah."})
    ).json()

    assert reply_notes.NOT_A_DOCTOR_ILLNESS in [n["kind"] for n in first["notes"]]
    assert reply_notes.NOT_A_DOCTOR_ILLNESS not in [
        n["kind"] for n in second["notes"] or []
    ]


@pytest.mark.asyncio
async def test_no_state_where_the_model_heard_none(
    client, auth_headers, mock_ai_service
):
    mock_ai_service["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Ok.",
        "plan_updates": None,
        "reported_state": {"kind": "none", "since": None, "until": None},
    }

    body = (
        await client.post(
            ASK, headers=auth_headers, json={"question": UNKNOWN_TO_THE_REGEX}
        )
    ).json()

    assert body["capturedStates"] == []
    async with TestSessionLocal() as db:
        assert (await db.scalars(select(models.AthleteState))).all() == []


def test_a_hope_beside_a_statement_still_lets_the_model_report():
    message = "Mir ist ganz komisch. Ich hoffe, das wird nichts."
    assert reported_illness(_reported(KIND_ILL), message, MONDAY) == StatedState(
        KIND_ILL, MONDAY, None
    )


def test_someone_else_beside_the_athlete_still_lets_the_model_report():
    message = "Meine Frau hat mich angesteckt."
    assert reported_illness(_reported(KIND_ILL), message, MONDAY) == StatedState(
        KIND_ILL, MONDAY, None
    )


@pytest.mark.asyncio
async def test_a_failed_hold_keeps_the_chip_and_the_note(
    client, auth_headers, mock_ai_service, monkeypatch
):
    today = app_today()
    user_id = _user_id(auth_headers)
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [_hard(today + timedelta(1))])
        await db.commit()
    real = plan_pipeline.commit_plan

    async def commit_plan(*args, source, **kwargs):
        if source == "illness_hold":
            raise RuntimeError("database gone")
        return await real(*args, source=source, **kwargs)

    monkeypatch.setattr(plan_pipeline, "commit_plan", commit_plan)
    mock_ai_service["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Ok.",
        "plan_updates": None,
        "reported_state": {"kind": "ill", "since": None, "until": None},
    }

    response = await client.post(
        ASK, headers=auth_headers, json={"question": UNKNOWN_TO_THE_REGEX}
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body["capturedStates"]) == 1
    assert reply_notes.NOT_A_DOCTOR_ILLNESS in [n["kind"] for n in body["notes"]]


@pytest.mark.asyncio
async def test_a_failed_write_costs_the_state_not_the_reply(
    client, auth_headers, mock_ai_service, monkeypatch
):
    async def record_state(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(crud, "record_state", record_state)
    mock_ai_service["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Ok.",
        "plan_updates": None,
        "reported_state": {"kind": "ill", "since": None, "until": None},
    }

    response = await client.post(
        ASK, headers=auth_headers, json={"question": UNKNOWN_TO_THE_REGEX}
    )

    assert response.status_code == 200
    assert response.json()["capturedStates"] == []
