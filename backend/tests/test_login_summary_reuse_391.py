"""The login summary is written again only when something is new
(ai-trainer-ops#391, C14).

The summary was cleared by every upstream notification and written anew by the
model on the next dashboard load, also when nothing it is built from had
changed. It is now kept with a digest of its inputs and the day it was written
on, and shown again while both still hold.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from sqlalchemy import select

import crud
import models
from domain import login_summary_reuse as reuse
from services import prompts, summary_pipeline
from tests.conftest import TestSessionLocal
from tests.factories import create_planned_user

DAY = date(2026, 12, 14)  # a Monday
TEXT = (
    "A steady week so far.\n- Last ride: Sunday, 13 December, 90 min endurance.\n"
    "- Next session: Thursday, 17 December, intervals."
)


def _plan_day(when: date, workout_type: str = "endurance") -> dict:
    return {
        "date": when.isoformat(),
        "workoutType": workout_type,
        "title": workout_type,
        "durationMinutes": 60,
    }


# --- the rule ---------------------------------------------------------------


def _can(text=TEXT, *, stored_basis="b", basis="b", stored_day=DAY, today=DAY, plan=()):
    return reuse.can_reuse(
        text=text,
        stored_basis=stored_basis,
        stored_day=stored_day,
        basis=basis,
        today=today,
        plan=plan,
    )


def test_the_same_inputs_on_the_same_day_are_reused():
    assert _can()


def test_other_inputs_are_written_anew():
    assert not _can(basis="other")


def test_nothing_kept_is_nothing_to_reuse():
    assert not _can(text=None)
    assert not _can(text="")
    assert not _can(stored_basis=None)
    assert not _can(stored_day=None)


def test_a_later_day_reuses_a_text_without_relative_days():
    assert _can(today=DAY + timedelta(days=2))


@pytest.mark.parametrize(
    "words",
    [
        "today",
        "Tomorrow",
        "yesterday",
        "tonight",
        "next Tuesday",
        "this week",
        "heute",
        "morgen",
        "gestern",
        "nächste Woche",
        "kommenden Samstag",
    ],
)
def test_a_relative_day_is_not_true_on_a_later_day(words):
    text = f"Good work.\n- Next session: {words}, intervals."
    assert reuse.names_a_relative_day(text)
    assert _can(text, today=DAY)
    assert not _can(text, today=DAY + timedelta(days=1))


@pytest.mark.parametrize(
    "text",
    [
        TEXT,
        "Gute Woche.\n- Nächste Einheit: Donnerstag, 17. Dezember, Intervalle.",
        "Strong ride.\n- Fatigue: low after the rest week.",
    ],
)
def test_a_weekday_with_its_date_is_not_relative(text):
    assert not reuse.names_a_relative_day(text)


def test_a_session_that_came_due_since_makes_the_text_stale():
    plan = [_plan_day(DAY + timedelta(days=1))]
    assert not _can(plan=plan, today=DAY + timedelta(days=2))
    # On the session's own day it is still ahead.
    assert _can(plan=plan, today=DAY + timedelta(days=1))


def test_a_rest_day_coming_due_changes_nothing():
    plan = [_plan_day(DAY + timedelta(days=1), "rest"), {"date": "not a date"}, "x"]
    assert _can(plan=plan, today=DAY + timedelta(days=2))


def test_a_text_older_than_a_week_is_written_anew():
    assert _can(today=DAY + timedelta(days=reuse.MAX_REUSE_DAYS))
    assert not _can(today=DAY + timedelta(days=reuse.MAX_REUSE_DAYS + 1))


def test_a_day_before_the_stored_one_is_written_anew():
    assert not _can(today=DAY - timedelta(days=1))


def test_the_basis_is_the_inputs_and_not_their_order():
    assert reuse.basis_of({"a": 1, "b": [1, 2]}) == reuse.basis_of(
        {"b": [1, 2], "a": 1}
    )
    assert reuse.basis_of({"a": 1}) != reuse.basis_of({"a": 2})
    assert reuse.basis_of({"when": DAY}) == reuse.basis_of({"when": DAY})


# --- the prompts ------------------------------------------------------------


@pytest.mark.parametrize(
    "system",
    [
        prompts.refresh_login_summary_system(),
        prompts.refresh_login_summary_system("German"),
        prompts.process_pending_feedbacks_system(),
    ],
)
def test_the_summary_prompts_name_days_by_weekday_and_date(system):
    assert prompts.SUMMARY_DAY_NAMING_RULE in system
    assert '"today", "tomorrow", "this Saturday"' not in system
    assert prompts.PLAN_TIMING_GUIDANCE not in system


def test_the_latest_activity_is_named_by_its_date():
    msg = prompts.refresh_login_summary_user(
        ride_insights=None,
        last_ride_feedback=None,
        notes=None,
        estimated_ftp=None,
        training_plan=None,
        latest_ride_date="2026-12-13 (Sunday, yesterday)",
    )
    assert "Name it by that weekday and date" in msg
    assert "Use those words" not in msg


# --- the pipeline -----------------------------------------------------------


class _Writer:
    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.calls = 0

    async def __call__(self, **_kwargs) -> str:
        self.calls += 1
        return self.texts[min(self.calls, len(self.texts)) - 1]


async def _athlete(email: str, plan: list[dict] | None = None) -> str:
    user_id = await create_planned_user(email, plan or [_plan_day(DAY + timedelta(3))])
    async with TestSessionLocal() as db:
        await crud.upsert_rider_assessment(
            db, user_id, estimated_ftp=250, rider_type="allrounder", notes="Steady."
        )
        await db.commit()
    return user_id


async def _regenerate(user_id: str) -> str | None:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        text = await summary_pipeline.regenerate(db, user, provider="gemini")
        await db.commit()
    return text


async def _invalidate(user_id: str) -> None:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        assert await summary_pipeline.invalidate(db, user)
        await db.commit()


def _on(monkeypatch, day: date) -> None:
    monkeypatch.setattr(summary_pipeline, "app_today", lambda timezone_name=None: day)


@pytest.mark.asyncio
async def test_a_cleared_summary_with_the_same_inputs_comes_back_without_a_call(
    monkeypatch,
):
    user_id = await _athlete("reuse-same@example.com")
    writer = _Writer(TEXT, "A second text.\n- Next: something else entirely.")
    monkeypatch.setattr(summary_pipeline.ai_service, "generate_login_summary", writer)
    _on(monkeypatch, DAY)

    assert await _regenerate(user_id) == TEXT
    await _invalidate(user_id)
    assert await _regenerate(user_id) == TEXT
    # Asked while the summary is still there: the same answer, no call either.
    assert await _regenerate(user_id) == TEXT

    assert writer.calls == 1
    async with TestSessionLocal() as db:
        assessment = await crud.get_rider_assessment(db, user_id)
        assert assessment.login_summary == TEXT
        assert assessment.login_summary_day == DAY


@pytest.mark.asyncio
async def test_a_changed_input_writes_a_new_summary(monkeypatch):
    user_id = await _athlete("reuse-changed@example.com")
    second = "Now with the new notes.\n- Notes: the coach read them."
    writer = _Writer(TEXT, second)
    monkeypatch.setattr(summary_pipeline.ai_service, "generate_login_summary", writer)
    _on(monkeypatch, DAY)

    assert await _regenerate(user_id) == TEXT
    async with TestSessionLocal() as db:
        await crud.upsert_rider_assessment(
            db, user_id, estimated_ftp=250, notes="Knee feels better."
        )
        await db.commit()
    assert await _regenerate(user_id) == second
    assert writer.calls == 2


@pytest.mark.asyncio
async def test_a_new_day_rewrites_a_summary_that_said_tomorrow(monkeypatch):
    user_id = await _athlete("reuse-tomorrow@example.com")
    said_tomorrow = "Good week.\n- Next session: tomorrow, intervals."
    writer = _Writer(said_tomorrow, TEXT)
    monkeypatch.setattr(summary_pipeline.ai_service, "generate_login_summary", writer)

    _on(monkeypatch, DAY)
    assert await _regenerate(user_id) == said_tomorrow
    _on(monkeypatch, DAY + timedelta(days=1))
    assert await _regenerate(user_id) == TEXT
    assert writer.calls == 2


@pytest.mark.asyncio
async def test_a_new_day_keeps_a_summary_that_named_dates(monkeypatch):
    user_id = await _athlete("reuse-dates@example.com")
    writer = _Writer(TEXT, "Should not be written.\n- Next: nothing.")
    monkeypatch.setattr(summary_pipeline.ai_service, "generate_login_summary", writer)

    _on(monkeypatch, DAY)
    assert await _regenerate(user_id) == TEXT
    await _invalidate(user_id)
    _on(monkeypatch, DAY + timedelta(days=2))
    assert await _regenerate(user_id) == TEXT
    assert writer.calls == 1


@pytest.mark.asyncio
async def test_a_session_coming_due_rewrites_the_summary(monkeypatch):
    user_id = await _athlete(
        "reuse-due@example.com", [_plan_day(DAY + timedelta(days=1))]
    )
    second = "After the session day.\n- Next: the plan's next one."
    writer = _Writer(TEXT, second)
    monkeypatch.setattr(summary_pipeline.ai_service, "generate_login_summary", writer)

    _on(monkeypatch, DAY)
    assert await _regenerate(user_id) == TEXT
    _on(monkeypatch, DAY + timedelta(days=2))
    assert await _regenerate(user_id) == second


@pytest.mark.asyncio
async def test_a_summary_another_writer_stored_is_not_reused(monkeypatch):
    """The activity analysis writes its own summary from other inputs, with no
    basis: the next request is written, never answered with the old text."""
    user_id = await _athlete("reuse-other-writer@example.com")
    second = "Written from the refresh inputs.\n- Next: as planned."
    writer = _Writer(TEXT, second)
    monkeypatch.setattr(summary_pipeline.ai_service, "generate_login_summary", writer)
    _on(monkeypatch, DAY)

    assert await _regenerate(user_id) == TEXT
    async with TestSessionLocal() as db:
        await crud.upsert_rider_assessment(
            db,
            user_id,
            estimated_ftp=250,
            login_summary="From the analysis.\n- Ride: whatever it said.",
        )
        await db.commit()
    async with TestSessionLocal() as db:
        assessment = await crud.get_rider_assessment(db, user_id)
        assert assessment.login_summary_basis is None
        assert assessment.login_summary_day is None
        assert assessment.login_summary_kept.startswith("From the analysis.")
    assert await _regenerate(user_id) == second
    assert writer.calls == 2


@pytest.mark.asyncio
async def test_no_summary_is_kept_when_the_model_wrote_none(monkeypatch):
    user_id = await _athlete("reuse-empty@example.com")
    writer = _Writer("", "")
    monkeypatch.setattr(summary_pipeline.ai_service, "generate_login_summary", writer)
    _on(monkeypatch, DAY)

    assert await _regenerate(user_id) == ""
    assert await _regenerate(user_id) == ""
    assert writer.calls == 2


@pytest.mark.asyncio
async def test_the_same_ride_asked_twice_is_summarised_once(monkeypatch):
    user_id = await _athlete("reuse-ride@example.com")
    async with TestSessionLocal() as db:
        await crud.upsert_ride_metric(
            db,
            user_id,
            strava_activity_id=4242,
            activity_date="2026-12-13",
            activity_name="Morning ride",
            duration_seconds=5400,
            ftp_used=250,
        )
        await db.commit()
    second = "With the legs rating.\n- Legs: heavy, noted."
    writer = _Writer(TEXT, second)
    monkeypatch.setattr(
        summary_pipeline.ai_service, "generate_summary_from_ride_feedbacks", writer
    )
    _on(monkeypatch, DAY)

    async def summarise() -> str:
        async with TestSessionLocal() as db:
            user = await crud.get_user_by_id(db, user_id)
            text = await summary_pipeline.summarise_ride_feedbacks(
                db, user, [4242], provider="gemini"
            )
            await db.commit()
        return text

    assert await summarise() == TEXT
    assert await summarise() == TEXT
    assert writer.calls == 1

    # A pass that only stamps a bookkeeping time is no news.
    async with TestSessionLocal() as db:
        ride = await db.scalar(
            select(models.RideMetric).where(models.RideMetric.user_id == user_id)
        )
        ride.coach_reviewed_at = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
        await db.commit()
    assert await summarise() == TEXT
    assert writer.calls == 1

    async with TestSessionLocal() as db:
        await crud.set_ride_feel_legs(db, user_id, 4242, "heavy")
        await db.commit()
    assert await summarise() == second
    assert writer.calls == 2


@pytest.mark.asyncio
async def test_ride_feedbacks_without_an_assessment_are_written_and_not_kept(
    monkeypatch,
):
    user_id = await create_planned_user("reuse-no-assessment@example.com", [])
    writer = _Writer(TEXT)
    monkeypatch.setattr(
        summary_pipeline.ai_service, "generate_summary_from_ride_feedbacks", writer
    )
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        assert await summary_pipeline.summarise_ride_feedbacks(db, user, [1]) == TEXT
        assert await crud.get_rider_assessment(db, user_id) is None


def test_a_ride_without_a_table_is_read_from_its_attributes():
    ride = SimpleNamespace(activity_date="2026-12-13", tss=50)
    assert summary_pipeline._row_values(ride) == {
        "activity_date": "2026-12-13",
        "tss": 50,
    }
    assert json.dumps(summary_pipeline._row_values(ride))
