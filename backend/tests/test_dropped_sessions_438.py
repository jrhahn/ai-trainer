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


# Thursday's tempo became an easy hour, Tuesday is free.
NOW = [change["new_day"] for change in LOST]


def _with(text: str, gone: list, language: str | None, plan: list[dict] = NOW) -> str:
    return dropped_sessions.with_the_dropped(text, gone, language, plan=plan)


def test_the_sentence_names_only_what_the_message_left_out():
    gone = dropped_sessions.dropped(LOST, TODAY)
    text = "Ich habe die Woche umgebaut; am Donnerstag fährst du locker statt Tempo."
    assert _with(text, gone, "German") == (
        text + "\n\nNicht mehr im Plan, ohne Ersatz: Krafttraining am Dienstag, 4.5."
    )
    named = "The strength session on Tuesday is gone, and Thursday is easy now."
    assert _with(named, gone, "English") == named
    # The day named for another reason says nothing about what it lost.
    other = "Your week starts on Tuesday, and I kept the strength of your long rides."
    assert "strength on Tuesday" in _with(other, gone, "English")
    # Nor does another day's rest, in the same sentence or the same list.
    for other in (
        "Dienstag ist Ruhetag, Donnerstag wird hart.",
        "- Dienstag frei\n- Donnerstag hart",
    ):
        assert "harte Einheit am Donnerstag" in _with(other, gone, "German")


def test_only_a_day_without_a_session_lost_one_without_a_replacement():
    """ai-trainer-ops#448: "without a replacement" was said of a day with an easy hour."""
    gone = dropped_sessions.dropped(LOST, TODAY)
    assert _with("Fertig.", gone, "German") == (
        "Fertig.\n\nNicht mehr im Plan, ohne Ersatz: Krafttraining am Dienstag, 4.5."
        "\n\nNicht mehr im Plan: harte Einheit am Donnerstag, 6.5."
    )
    assert _with("Done.", gone, None) == (
        "Done.\n\nNo longer in the plan, without a replacement: "
        "strength on Tuesday, 4 May.\n\n"
        "No longer in the plan: hard session on Thursday, 6 May."
    )
    # A ride stands beside the strength that went, or a race without a length.
    for kind, minutes in (("endurance", 60), ("race", 0)):
        beside = _change("2027-05-04", REST, (kind, minutes))["new_day"]
        said = _with("Done.", gone[:1], "English", [*NOW, beside])
        assert "without a replacement" not in said


def test_the_narration_is_told_what_is_gone():
    section = dropped_sessions.prompt_section(dropped_sessions.dropped(LOST, TODAY))
    prompt = plan_change_summary_user(
        LOST, {}, run_context="a rebuild", dropped_section=section
    )
    assert "on no other day: strength on Tuesday, 4 May" in prompt
    assert dropped_sessions.prompt_section([]) == ""


@pytest.mark.asyncio
async def test_a_rebuild_says_the_strength_it_left_out(monkeypatch):
    when = (app_today() + timedelta(days=3)).isoformat()
    user_id = await create_user_row("dropped@example.com", ai_provider="gemini")
    changes = [_change(when, GYM, REST)]

    async def rebuilt(db, user, *_args, **_kwargs):
        rows = await crud.record_plan_day_changes(
            db, user.id, [{**changes[0], "applied": True}], "history_rebuild"
        )
        return PlanCommitResult([changes[0]["new_day"]], rows[0].batch_id, changes)

    monkeypatch.setattr(plan_generation, "rebuild_plan", rebuilt)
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
    assert "Nicht mehr im Plan, ohne Ersatz: Krafttraining am" in messages[-1].content


@pytest.mark.asyncio
async def test_the_nights_message_looks_at_the_plan_for_the_day_s_session(monkeypatch):
    when = (app_today() + timedelta(days=3)).isoformat()
    user_id = await create_user_row("night@example.com", ai_provider="gemini")
    change = _change(when, ("tempo", 60), ("recovery", 45))

    async def narrate(*_args, **_kwargs):
        return {"summary": "Ich habe deine Woche an den Schlaf angepasst.", "days": []}

    monkeypatch.setattr(coach_summary.ai_service, "summarize_plan_changes", narrate)
    async with TestSessionLocal() as db:
        rows = await crud.record_plan_day_changes(
            db, user_id, [{**change, "applied": True}], "nightly_maintenance"
        )
        row = await coach_summary.narrate_plan_changes(
            db,
            await crud.get_user_by_id(db, user_id),
            batch_id=rows[0].batch_id,
            source="nightly_maintenance",
            applied_changes=[change],
            plan=[change["new_day"]],
            reply_language="German",
        )
    assert "Nicht mehr im Plan: harte Einheit am" in row.summary
