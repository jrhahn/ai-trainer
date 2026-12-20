"""The athlete's earlier messages reach the coach with the day they were written.

Only the current message carried a date. On 2026-12-03 the coach read the
athlete's "heute Krafttraining, morgen frei" of the day before as that day's and
asked how the strength session was going; it had been done the day before, and
the day was a rest day (the weekly coach review of 2026-12-07).
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

import crud
import models
from services import chat_context
from services.dates import local_date, written_on_stamp
from tests.conftest import TestSessionLocal

ASK = "/api/v1/ai/ask-trainer"
# Thursday 2026-12-03, 17:00 in Berlin.
NOW = datetime(2026, 12, 3, 16, 0, tzinfo=timezone.utc)
BERLIN = "Europe/Berlin"


async def _say(db, user, role: str, content: str, at: datetime) -> None:
    message = await crud.create_chat_message(
        db, user.id, role=role, content=content, timestamp=at.isoformat()
    )
    message.created_at = at
    await db.flush()


def test_the_stamp_names_the_day_and_what_its_today_means():
    assert written_on_stamp(date(2026, 12, 2)) == (
        '[Written on Wednesday, December 2, 2026 (2026-12-02); its "today" is that day]'
    )


def test_the_day_is_the_athletes_and_a_naive_time_is_utc():
    late = datetime(2026, 12, 2, 23, 30)

    assert local_date(late, "UTC") == date(2026, 12, 2)
    assert local_date(late, BERLIN) == date(2026, 12, 3)
    assert local_date(late.replace(tzinfo=timezone.utc), BERLIN) == date(2026, 12, 3)


@pytest.mark.asyncio
async def test_yesterdays_words_carry_their_day_and_todays_do_not(db, user):
    yesterday = NOW - timedelta(days=1, hours=11)
    await _say(db, user, "user", "heute Krafttraining, morgen frei", yesterday)
    await _say(
        db,
        user,
        "assistant",
        "Heute Kraft, morgen Ruhetag.",
        yesterday + timedelta(seconds=1),
    )
    await _say(db, user, "user", "Krafttraining war gut", NOW - timedelta(hours=1))

    conversation = await chat_context.load_conversation(
        db,
        user.id,
        "Und morgen?",
        fallback_language="English",
        timezone_name=BERLIN,
        now=NOW,
    )

    assert conversation.model_history == [
        {
            "role": "user",
            # Its day words resolved from that day (ai-trainer-ops#391 C9).
            "content": f"{written_on_stamp(date(2026, 12, 2))}\n"
            "heute [Mi 2026-12-02] Krafttraining, morgen [Do 2026-12-03] frei",
        },
        # The coach's own words stay as they were: a stamp there invites one in
        # its next reply.
        {"role": "assistant", "content": "Heute Kraft, morgen Ruhetag."},
        {"role": "user", "content": "Krafttraining war gut"},
    ]
    # What the app reads (the language, the climbs named) is the words alone.
    assert [m["content"] for m in conversation.history] == [
        "heute Krafttraining, morgen frei",
        "Heute Kraft, morgen Ruhetag.",
        "Krafttraining war gut",
    ]
    assert conversation.reply_language == "German"


@pytest.mark.asyncio
async def test_a_message_written_after_midnight_in_berlin_is_todays(db, user):
    # 23:30 UTC on 12-02 is 00:30 on 12-03 in Berlin.
    await _say(db, user, "user", "heute frei", datetime(2026, 12, 2, 23, 30))

    conversation = await chat_context.load_conversation(
        db,
        user.id,
        "ok",
        fallback_language="German",
        timezone_name=BERLIN,
        now=NOW,
    )

    # Its "heute" is Berlin's day as well (ai-trainer-ops#391 C9).
    assert conversation.model_history == [
        {"role": "user", "content": "heute [Do 2026-12-03] frei"}
    ]


@pytest.mark.asyncio
async def test_the_chat_route_hands_the_model_the_dated_history(
    client, auth_headers, mock_ai_service
):
    await client.post(
        ASK, json={"question": "heute Krafttraining?"}, headers=auth_headers
    )
    async with TestSessionLocal() as db:
        first = await db.scalar(
            select(models.ChatMessage)
            .where(models.ChatMessage.role == "user")
            .order_by(models.ChatMessage.created_at)
            .limit(1)
        )
        earlier = first.created_at - timedelta(days=2)
        await db.execute(
            update(models.ChatMessage)
            .where(models.ChatMessage.user_id == first.user_id)
            .values(created_at=earlier)
        )
        await db.commit()

    await client.post(ASK, json={"question": "Und heute?"}, headers=auth_headers)

    history = mock_ai_service["ask_trainer"].await_args.kwargs["conversation_history"]
    assert history[0]["role"] == "user"
    assert history[0]["content"].startswith("[Written on ")
    # Its "heute" is the day it was written, the day its stamp names
    # (ai-trainer-ops#391 C9).
    stamped = re.match(
        r"\[Written on [^(]+\((\d{4}-\d{2}-\d{2})\)[^\]]*\]\n"
        r"heute \[\w\w (\d{4}-\d{2}-\d{2})\] Krafttraining\?$",
        history[0]["content"],
    )
    assert stamped and stamped.group(1) == stamped.group(2)
    assert not history[-1]["content"].startswith("[")
