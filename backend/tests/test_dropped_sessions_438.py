"""The message after a plan change names the sessions that are gone for good
(ai-trainer-ops#438)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

import crud
from services import coach_summary, dropped_sessions, history_review, plan_generation
from services.dates import app_today
from services.plan_pipeline import PlanCommitResult
from services.prompts import plan_change_summary_user
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

TODAY = date(2027, 4, 30)  # a Friday


def _change(iso: str, old: tuple[str, int], new: tuple[str, int]) -> dict:
    def day(kind: str, minutes: int) -> dict:
        return {
            "date": iso,
            "workoutType": kind,
            "title": kind,
            "durationMinutes": minutes,
        }

    return {"date": iso, "old_day": day(*old), "new_day": day(*new)}


REST = ("rest", 0)
GYM = ("strength", 40)
LOST = [
    _change("2027-05-04", GYM, REST),
    _change("2027-05-06", ("tempo", 70), ("recovery", 45)),
    _change("2027-05-08", ("endurance", 60), ("endurance", 90)),
]


def test_strength_and_a_hard_session_that_went_are_found():
    assert dropped_sessions.dropped(LOST, TODAY) == [
        (date(2027, 5, 4), "strength"),
        (date(2027, 5, 6), "hard"),
    ]


def test_a_session_that_only_moved_is_not_dropped():
    moved = [
        _change("2027-05-04", GYM, REST),
        _change("2027-05-05", REST, GYM),
        _change("2027-05-13", GYM, REST),
    ]
    assert dropped_sessions.dropped(moved, TODAY) == [(date(2027, 5, 13), "strength")]


def test_a_day_added_or_already_over_is_no_loss():
    added = {**_change("2027-05-05", REST, GYM), "old_day": None}
    assert dropped_sessions.dropped([added], TODAY) == []
    assert dropped_sessions.dropped(LOST, date(2027, 5, 7)) == []


def test_the_sentence_names_only_what_the_message_left_out():
    gone = dropped_sessions.dropped(LOST, TODAY)
    text = "Ich habe die Woche umgebaut; am Donnerstag fährst du locker statt Tempo."
    assert dropped_sessions.with_the_dropped(text, gone, "German") == (
        text + "\n\nNicht mehr im Plan, ohne Ersatz: Krafttraining am Dienstag, 4.5."
    )
    named = "The strength session on Tuesday is gone, and Thursday is easy now."
    assert dropped_sessions.with_the_dropped(named, gone, "English") == named
    # The day named for another reason says nothing about what it lost.
    other = "Your week starts on Tuesday, and I kept the strength of your long rides."
    assert "strength on Tuesday" in dropped_sessions.with_the_dropped(
        other, gone, "English"
    )
    # Nor does another day's rest, in the same sentence or the same list.
    for other in (
        "Dienstag ist Ruhetag, Donnerstag wird hart.",
        "- Dienstag frei\n- Donnerstag hart",
    ):
        assert "harte Einheit am Donnerstag" in dropped_sessions.with_the_dropped(
            other, gone, "German"
        )
    assert dropped_sessions.with_the_dropped("Done.", gone, None).endswith(
        "without a replacement: strength on Tuesday, 4 May, "
        "hard session on Thursday, 6 May."
    )


def test_the_narration_is_told_what_is_gone():
    section = dropped_sessions.prompt_section(dropped_sessions.dropped(LOST, TODAY))
    prompt = plan_change_summary_user(
        LOST, {}, run_context="a rebuild", dropped_section=section
    )
    assert "on no other day: strength on Tuesday, 4 May" in prompt
    assert dropped_sessions.prompt_section([]) == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("narration_fails", [False, True])
async def test_a_rebuild_says_the_strength_it_left_out(monkeypatch, narration_fails):
    """Both ways the rebuild is told: the narration, and the fixed words when it fails."""
    when = (app_today() + timedelta(days=3)).isoformat()
    user_id = await create_user_row("dropped@example.com", ai_provider="gemini")
    changes = [_change(when, GYM, REST)]
    asked: list[str] = []

    async def rebuilt(db, user, *_args, **_kwargs):
        rows = await crud.record_plan_day_changes(
            db, user.id, [{**changes[0], "applied": True}], "history_rebuild"
        )
        return PlanCommitResult([], rows[0].batch_id, changes)

    async def narrate(*_args, dropped_section, **_kwargs):
        asked.append(dropped_section)
        if narration_fails:
            raise RuntimeError("no answer")
        return {
            "summary": "Ich habe deinen Plan aus deinen Fahrten neu aufgebaut und die "
            "langen Einheiten am Wochenende an das angepasst, was du wirklich fährst.",
            "days": [],
        }

    monkeypatch.setattr(plan_generation, "rebuild_plan", rebuilt)
    monkeypatch.setattr(coach_summary.ai_service, "summarize_plan_changes", narrate)
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [changes[0]["old_day"]])
        user = await crud.get_user_by_id(db, user_id)
        await history_review.rebuild_from_imported_rides(
            db,
            user,
            [{"id": 1, "start_date_local": when}],
            timezone_name=None,
            language="German",
        )
        await db.commit()
        messages = await crud.get_chat_messages(db, user_id)
    assert "strength" in asked[0]
    assert "Nicht mehr im Plan, ohne Ersatz: Krafttraining am" in messages[-1].content
