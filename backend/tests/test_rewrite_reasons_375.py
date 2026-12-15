"""Why a coach reply was rewritten, and its affectedUntil, kept with the reply
(ai-trainer-ops#375).

The reasons went only into ``coach_rewrites_total``, which names no athlete,
and ``affectedUntil`` was not kept at all, so one athlete's rewrites could not
be read back. They are stored on the assistant ``chat_messages`` row now.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext

import crud
from services import ai_service, chat_capture, coach_chat
from services.dates import app_today
from services.llm import AIRateLimitError

INVENTED = "98765"
PROFILE = {"name": "A"}


def _coach(*replies):
    calls: list = []

    async def chat(provider, system_prompt, messages, json_mode=False, **kwargs):
        calls.append(messages)
        reply = replies[len(calls) - 1]
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)

    return chat, calls


def _plan(today: date) -> list[dict]:
    return [
        {
            "date": (today + timedelta(days=i)).isoformat(),
            "workoutType": "endurance",
            "title": f"Easy {i}",
            "description": "Easy aerobic ride",
            "durationMinutes": 60,
        }
        for i in range(7)
    ]


def _rest(day: dict) -> dict:
    return {**day, "workoutType": "rest", "title": "Ruhetag", "durationMinutes": 0}


async def _ask(chat, plan, question="Halskratzen, ich will nicht krank werden."):
    with patch.object(ai_service, "_chat_history", side_effect=chat):
        return await ai_service.ask_trainer(question, plan, PROFILE)


def _span_replies(today: date, plan: list[dict]) -> tuple[dict, dict]:
    """A first draft that rests today only though its own affectedUntil is in
    three days, and a rewrite that rests every one of them until a day later."""
    first = {
        "response": "Heute ist jetzt ein Ruhetag, damit du dich auskurierst.",
        "claims": {"planChanged": True, "ftpChanged": False},
        "affectedUntil": (today + timedelta(days=3)).isoformat(),
        "planUpdates": [_rest(plan[0])],
    }
    second = {
        **first,
        "response": "Ruhetage jetzt am " + ", ".join(d["date"] for d in plan[:5]) + ".",
        "affectedUntil": (today + timedelta(days=4)).isoformat(),
        "planUpdates": [_rest(d) for d in plan[:5]],
    }
    return first, second


def _captured(plan: list[dict]) -> chat_capture.Captured:
    return chat_capture.Captured(
        plan=plan,
        profile={},
        availability_constraints=[],
        lifted_constraints=[],
        captured_constraints=[],
        new_location=None,
        captured_goals=[],
        captured_states=[],
        illness_restored={},
        illness_easy_until=None,
        heart_rate_stripped=False,
        red_flag=None,
        heart_rate_newly_off=False,
        race_proposal=None,
        race_offer=None,
        profile_proposal=None,
        captured_day_preferences=[],
    )


async def _store(db, user, result: dict):
    await coach_chat.apply_reply(
        db,
        user,
        result,
        _captured([]),
        question="Wie geht's weiter?",
        already_in_chat=False,
        notes_in_german=True,
        timezone_name="UTC",
    )
    [reply] = [
        m for m in await crud.get_chat_messages(db, user.id) if m.role == "assistant"
    ]
    return reply


# --- the reasons, in order ---------------------------------------------------


def test_the_reasons_are_the_checks_that_failed_in_a_fixed_order():
    findings = ai_service._Findings(
        ["98765"], [], [], False, span_claim="x", left_in_span=(date(2026, 12, 4),)
    )
    assert findings.reasons() == ["numbers", "span", "left_in_span"]
    # The counter's label is the same list, joined.
    assert findings.reason() == "numbers+span+left_in_span"


# --- what ask_trainer hands on ---------------------------------------------


@pytest.mark.asyncio
async def test_a_rewritten_reply_carries_its_reasons_and_both_spans():
    today = app_today()
    plan = _plan(today)
    chat, calls = _coach(*_span_replies(today, plan))

    result = await _ask(chat, plan)

    assert len(calls) == 2
    assert result["rewrite_reasons"] == ["left_in_span"]
    assert result["affected_until"] == today + timedelta(days=4)
    assert result["draft_affected_until"] == today + timedelta(days=3)


@pytest.mark.asyncio
async def test_a_reply_written_once_carries_no_reasons_but_its_span():
    today = app_today()
    plan = _plan(today)
    _first, second = _span_replies(today, plan)
    chat, calls = _coach(second)

    result = await _ask(chat, plan)

    assert len(calls) == 1
    assert "rewrite_reasons" not in result
    assert "draft_affected_until" not in result
    assert result["affected_until"] == today + timedelta(days=4)


@pytest.mark.asyncio
async def test_a_failed_rewrite_still_names_why_it_was_asked_for():
    plan = _plan(app_today())
    chat, _calls = _coach(
        {"response": f"Your threshold is {INVENTED} W.", "planUpdates": []},
        AIRateLimitError("busy"),
    )

    result = await _ask(chat, plan, question="How is my threshold?")

    assert result["response"].startswith(f"Your threshold is {INVENTED} W.")
    assert result["rewrite_reasons"] == ["numbers"]
    assert result["affected_until"] is None
    assert result["draft_affected_until"] is None


# --- what is stored ----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_stored_reply_holds_why_it_was_rewritten(db, user):
    today = app_today()
    plan = _plan(today)
    chat, _calls = _coach(*_span_replies(today, plan))
    result = await _ask(chat, plan)

    reply = await _store(db, user, result)

    assert reply.rewrite_reasons == ["left_in_span"]
    assert reply.affected_until == today + timedelta(days=4)
    assert reply.draft_affected_until == today + timedelta(days=3)


@pytest.mark.asyncio
async def test_a_reply_not_rewritten_is_stored_without_reasons(db, user):
    today = app_today()
    reply = await _store(
        db,
        user,
        {"response": "Ruh dich aus.", "affected_until": today + timedelta(days=2)},
    )

    assert reply.rewrite_reasons is None
    assert reply.affected_until == today + timedelta(days=2)
    assert reply.draft_affected_until is None


@pytest.mark.asyncio
async def test_a_reply_without_a_span_stores_none(db, user):
    reply = await _store(
        db,
        user,
        {"response": "Fine.", "affected_until": "not a date", "rewrite_reasons": []},
    )

    assert reply.rewrite_reasons is None
    assert reply.affected_until is None
    assert reply.draft_affected_until is None


# --- the migration -----------------------------------------------------------

MIGRATION_PATH = (
    Path(__file__).parent.parent
    / "alembic"
    / "versions"
    / "20261213_000001_chat_rewrite_reasons.py"
)
COLUMNS = {"rewrite_reasons", "affected_until", "draft_affected_until"}


def _run(engine, direction: str) -> None:
    spec = importlib.util.spec_from_file_location("_rewrite_reasons", MIGRATION_PATH)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(migration, direction)()


def _columns(engine) -> dict[str, dict]:
    return {c["name"]: c for c in sa.inspect(engine).get_columns("chat_messages")}


def test_the_migration_adds_nullable_columns_and_keeps_old_rows(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'chat.db'}")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE chat_messages (id VARCHAR(36) PRIMARY KEY, "
                "role VARCHAR(20) NOT NULL, content TEXT NOT NULL)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO chat_messages VALUES ('old', 'assistant', 'Ride easy.')"
            )
        )

    _run(engine, "upgrade")
    _run(engine, "upgrade")  # a second run finds them there and does nothing

    columns = _columns(engine)
    assert COLUMNS <= set(columns)
    assert all(columns[name]["nullable"] for name in COLUMNS)
    with engine.connect() as conn:
        row = conn.execute(
            sa.text(
                "SELECT content, rewrite_reasons, affected_until, "
                "draft_affected_until FROM chat_messages WHERE id = 'old'"
            )
        ).one()
    assert tuple(row) == ("Ride easy.", None, None, None)

    _run(engine, "downgrade")
    _run(engine, "downgrade")
    assert not COLUMNS & set(_columns(engine))
