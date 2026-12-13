"""A session the coach puts on a rest day lands there (ai-trainer-ops#376).

A rest day is a gap in the plan: no row. The athlete could not train on
Tuesday and said tomorrow, Monday, suits. The coach moved Tuesday's strength
session to Monday and said so. Tuesday became a rest day; Monday had no row,
so the update was dropped as "not part of your plan", and the session was on
neither day.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

import crud
from services import plan_pipeline, reply_notes
from services.dates import app_today_iso
from services.prompts import PLAN_HORIZON_DAYS
from tests.test_coach_chat_247 import _apply, _captured, _kinds

STRENGTH = {
    "workoutType": "strength",
    "sport": "strength",
    "title": "Core and Upper Body Strength",
    "description": "Core and upper body, heart rate under 130 bpm.",
    "durationMinutes": 45,
}


def _iso(offset: int) -> str:
    return (
        date.fromisoformat(app_today_iso(None, "UTC")) + timedelta(days=offset)
    ).isoformat()


def _ride(offset: int) -> dict:
    return {
        "date": _iso(offset),
        "workoutType": "endurance",
        "title": f"Easy {offset}",
        "description": "Easy aerobic ride",
        "durationMinutes": 60,
    }


def _week() -> list[dict]:
    """Today a ride, tomorrow (Monday) a rest day with no row, the day after
    (Tuesday) strength, then rides."""
    return [_ride(0), {"date": _iso(2), **STRENGTH}, _ride(3), _ride(4), _ride(6)]


async def _stored(db, user, plan: list[dict]) -> list[dict]:
    committed = await plan_pipeline.commit_plan(
        db, user, plan, base_plan=[], source="generate", timezone_name="UTC"
    )
    return committed.plan


def _on(plan: list[dict], iso: str) -> list[dict]:
    return [day for day in plan if day.get("date") == iso]


@pytest.mark.asyncio
async def test_a_session_moved_onto_a_rest_day_lands_there(db, user):
    plan = await _stored(db, user, _week())
    assert _on(plan, _iso(1)) == []
    # The athlete's "Tuesday I can't", stored as the capture stores it.
    await crud.upsert_availability_constraint(
        db,
        user.id,
        constraint_type="no_training",
        constraint_date=_iso(2),
        expires_on=_iso(2),
    )
    tuesday_out = {"constraintType": "no_training", "constraintDate": _iso(2)}
    result = {
        "response": "Moved your strength session from Tuesday to tomorrow.",
        "plan_updates": [
            {
                "date": _iso(2),
                "workoutType": "rest",
                "title": "Rest",
                "durationMinutes": 0,
            },
            {"date": _iso(1), **STRENGTH},
        ],
        "day_summaries": [
            {"date": _iso(2), "summary": "Tuesday kept free."},
            {"date": _iso(1), "summary": "Strength moved to Monday."},
        ],
    }

    outcome = await _apply(
        db,
        user,
        result,
        _captured(plan, availability_constraints=[tuesday_out]),
        german=True,
    )

    assert reply_notes.UNRESOLVED_DATES not in _kinds(outcome.notes)
    stored = (await crud.get_training_plan(db, user.id)).plan
    assert stored == outcome.updated_plan
    (monday,) = _on(stored, _iso(1))
    assert monday["workoutType"] == "strength"
    assert monday["title"] == STRENGTH["title"]
    assert monday["durationMinutes"] == 45
    assert [d["workoutType"] for d in _on(stored, _iso(2))] == ["rest"]
    # The reply, its count and its day lines agree with the plan.
    assert {u["date"] for u in outcome.plan_updates} == {_iso(1), _iso(2)}
    assert {s["date"] for s in outcome.day_summaries} == {_iso(1), _iso(2)}
    reply = (await crud.get_chat_messages(db, user.id))[-1]
    assert reply.plan_update_count == 2


@pytest.mark.asyncio
async def test_a_rest_update_on_a_rest_day_is_no_change_and_no_note(db, user):
    plan = await _stored(db, user, _week())

    outcome = await _apply(
        db,
        user,
        {
            "response": "Tomorrow stays a rest day.",
            "plan_updates": [{"date": _iso(1), "workoutType": "rest"}],
        },
        _captured(plan),
    )

    assert outcome.notes == []
    assert outcome.plan_updates == []
    assert _on((await crud.get_training_plan(db, user.id)).plan, _iso(1)) == []
    reply = (await crud.get_chat_messages(db, user.id))[-1]
    assert reply.plan_update_count is None


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", [-2, PLAN_HORIZON_DAYS + 1])
async def test_a_day_outside_the_window_is_still_not_changed_and_said(db, user, offset):
    plan = await _stored(db, user, _week())

    outcome = await _apply(
        db,
        user,
        {"response": "Added it.", "plan_updates": [{"date": _iso(offset), **STRENGTH}]},
        _captured(plan),
    )

    assert _kinds(outcome.notes) == [reply_notes.UNRESOLVED_DATES]
    assert _iso(offset) in outcome.notes[0]["text"]
    assert _on((await crud.get_training_plan(db, user.id)).plan, _iso(offset)) == []


@pytest.mark.asyncio
async def test_the_last_day_of_the_window_takes_a_session(db, user):
    plan = await _stored(db, user, _week())
    last = _iso(PLAN_HORIZON_DAYS)

    outcome = await _apply(
        db,
        user,
        {"response": "Added it.", "plan_updates": [{"date": last, **STRENGTH}]},
        _captured(plan),
    )

    assert outcome.notes == []
    (day,) = _on(outcome.updated_plan, last)
    assert day["workoutType"] == "strength"


@pytest.mark.asyncio
async def test_a_session_put_on_a_blocked_rest_day_gets_the_constraint_note(db, user):
    plan = await _stored(db, user, _week())
    await crud.upsert_availability_constraint(
        db,
        user.id,
        constraint_type="no_training",
        constraint_date=_iso(1),
        expires_on=_iso(1),
    )
    blocked = {"constraintType": "no_training", "constraintDate": _iso(1)}

    outcome = await _apply(
        db,
        user,
        {"response": "Moved it.", "plan_updates": [{"date": _iso(1), **STRENGTH}]},
        _captured(plan, availability_constraints=[blocked]),
    )

    assert _kinds(outcome.notes) == [reply_notes.CONSTRAINT_OVERRIDE]
    assert _on((await crud.get_training_plan(db, user.id)).plan, _iso(1)) == []
    reply = (await crud.get_chat_messages(db, user.id))[-1]
    assert reply.flagged_constraint_dates == [_iso(1)]


@pytest.mark.asyncio
async def test_other_writers_still_add_no_day(db, user):
    """Only the coach chat asks for gap days: a ride review or a completion
    mark that names a date without a row changes nothing, as before."""
    plan = await _stored(db, user, _week())

    commit = await plan_pipeline.commit_plan_updates(
        db,
        user,
        [{"date": _iso(1), **STRENGTH}],
        base_plan=plan,
        source="ride_review",
        timezone_name="UTC",
    )

    assert commit.applied_changes == []
    assert _on(commit.plan, _iso(1)) == []


@pytest.mark.asyncio
async def test_a_gap_day_and_a_patch_land_in_one_write(db, user):
    plan = await _stored(db, user, _week())

    commit = await plan_pipeline.commit_plan_updates(
        db,
        user,
        [
            {"date": _iso(3), "durationMinutes": 75},
            {"date": _iso(5), **STRENGTH},
            {"date": _iso(1), "workoutType": "rest"},
        ],
        base_plan=plan,
        source="coach_chat",
        timezone_name="UTC",
        gap_days_within=PLAN_HORIZON_DAYS,
    )

    assert sorted(c["date"] for c in commit.applied_changes) == [_iso(3), _iso(5)]
    assert _on(commit.plan, _iso(3))[0]["durationMinutes"] == 75
    assert _on(commit.plan, _iso(5))[0]["workoutType"] == "strength"
    assert _on(commit.plan, _iso(1)) == []


def test_gap_day_sessions_reads_only_gap_days_in_the_window():
    today = "2026-12-13"
    plan = [{"date": "2026-12-13", **STRENGTH}, {"date": "2026-12-15", **STRENGTH}]
    updates = [
        {"date": "2026-12-15", "durationMinutes": 30},  # has a row: a patch
        {"date": "2026-12-14", **STRENGTH},  # a gap in the window
        {"date": "2026-12-12", **STRENGTH},  # yesterday
        {"date": "2026-12-28", **STRENGTH},  # past the horizon
        {"date": "2026-12-14x", **STRENGTH},  # no date at all
        "not an update",
    ]

    days = plan_pipeline.gap_day_sessions(plan, updates, today, horizon_days=14)

    assert [d["date"] for d in days] == ["2026-12-14"]
    assert plan_pipeline.gap_day_sessions(plan, [], today, horizon_days=14) == []
    assert plan_pipeline.gap_day_sessions(plan, updates, "", horizon_days=14) == []


def test_two_sessions_on_one_gap_day_take_two_slots():
    days = plan_pipeline.gap_day_sessions(
        [],
        [{"date": "2026-12-14", **STRENGTH}, {"date": "2026-12-14", **STRENGTH}],
        "2026-12-13",
        horizon_days=14,
    )

    assert [d.get("slot", 0) for d in days] == [0, 1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "update",
    [{"durationMinutes": 45}, {"workoutType": "endurance", "durationMinutes": 0}],
)
async def test_an_update_naming_no_session_on_a_rest_day_is_said(db, user, update):
    """Neither a session nor a rest day: nothing to add, so the note stays."""
    plan = await _stored(db, user, _week())

    outcome = await _apply(
        db,
        user,
        {"response": "Done.", "plan_updates": [{"date": _iso(1), **update}]},
        _captured(plan),
    )

    assert _kinds(outcome.notes) == [reply_notes.UNRESOLVED_DATES]
    assert _on((await crud.get_training_plan(db, user.id)).plan, _iso(1)) == []
