"""A ride the writer planned is not stored as a rest day.

``plan_pipeline._revert_orphaned_moves`` undoes the surviving half of a move
whose other half was refused (#651). It knew a session by title, type and
minutes, and every rest day shares those: when a rebuild wanted today's rest day
in other words, today was refused, and every other day the writer had turned
from rest into a ride went back to rest. A week written with 4 hours was stored
with 1.9.
"""

from __future__ import annotations

from datetime import timedelta

import pytest

import crud
from services import plan_pipeline, rest_days
from services.dates import app_today
from tests.conftest import TestSessionLocal
from tests.factories import create_planned_user

AUTOMATIC = sorted(
    key for key, source in plan_pipeline.PLAN_SOURCES.items() if source.respect_pins
)


def _iso(offset: int) -> str:
    return (app_today() + timedelta(days=offset)).isoformat()


def _rest(
    offset: int, words: str = "Rest.", *, title: str = "Rest Day", **extra
) -> dict:
    return _ride(offset, title, 0, kind="rest", words=words, **extra)


def _ride(
    offset: int,
    title: str,
    minutes: int,
    *,
    kind: str = "endurance",
    words: str = "Steady and easy.",
    **extra,
) -> dict:
    return {
        "date": _iso(offset),
        "sport": "cycling",
        "workoutType": kind,
        "title": title,
        "description": words,
        "durationMinutes": minutes,
        "completed": False,
        **extra,
    }


def _stored(plan: list[dict]) -> dict[str, tuple]:
    return {
        day["date"]: (day["title"], day["workoutType"], day["durationMinutes"])
        for day in plan
    }


async def _commit(email: str, current: list[dict], written: list[dict], source: str):
    user_id = await create_planned_user(email, current)
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        merged = await plan_pipeline.commit_plan(
            db, user, written, base_plan=current, source=source
        )
        await db.commit()
    return _stored(merged)


def _fortnight(
    minutes: list[int], words: str, title: str = "Easy Endurance"
) -> list[dict]:
    return [
        _ride(day, title, length, words=words) if length else _rest(day, words)
        for day, length in enumerate(minutes)
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("source", AUTOMATIC)
async def test_a_rebuilt_fortnight_is_stored_as_the_writer_wrote_it(source):
    """Today keeps its session; every other day is the writer's, rides and rest.

    The training days fall on other days than before and the rest days share a
    title, as in every plan the model writes.
    """
    before = _fortnight([0, 60, 0, 60, 0, 90, 0, 0, 60, 0, 60, 0, 90, 0], "Before.")
    written = _fortnight([0, 0, 60, 0, 75, 0, 45, 0, 0, 60, 0, 75, 0, 45], "After.")

    stored = await _commit(f"fortnight-{source}@example.com", before, written, source)

    assert stored == {**_stored(written), _iso(0): _stored(before)[_iso(0)]}


@pytest.mark.asyncio
async def test_a_pinned_rest_day_in_new_words_leaves_the_other_days_alone():
    """Any refused rest day did it, not only today's."""
    before = [_ride(0, "Spin", 45), _rest(1), _rest(3, source="user")]
    written = [_ride(0, "Spin", 45), _ride(1, "Tempo", 75), _rest(3, "New words.")]

    stored = await _commit("rest-pin@example.com", before, written, "auto_adapt")

    assert stored[_iso(1)] == ("Tempo", "endurance", 75)


@pytest.mark.asyncio
async def test_a_ride_title_used_twice_is_not_a_move():
    """Today's ride kept under other words took nothing from the day after."""
    before = [_ride(0, "Easy Endurance", 60), _ride(2, "Easy Endurance", 60)]
    written = [
        _ride(0, "Easy Endurance", 60, words="New words."),
        _ride(2, "Long Endurance", 120),
    ]

    stored = await _commit("twice@example.com", before, written, "generate")

    assert stored[_iso(2)] == ("Long Endurance", "endurance", 120)


@pytest.mark.asyncio
async def test_a_session_that_landed_elsewhere_is_not_given_back():
    """One of two equal spins had no room, the plan still holds both."""
    before = [_rest(0), _ride(2, "Spin", 45), _ride(4, "Spin", 45), _rest(6), _rest(8)]
    written = [
        _ride(0, "Spin", 45),
        _ride(2, "Tempo", 75),
        _rest(4),
        _ride(6, "Spin", 45),
        _ride(8, "Spin", 45),
    ]

    stored = await _commit("elsewhere@example.com", before, written, "generate")

    assert stored[_iso(2)] == ("Tempo", "endurance", 75)
    assert stored[_iso(4)][1] == "rest"


@pytest.mark.asyncio
async def test_a_refused_arrival_gives_back_one_session_the_nearest():
    before = [_rest(0), _ride(2, "Spin", 45), _ride(5, "Spin", 45)]
    written = [_ride(0, "Spin", 45), _ride(2, "Tempo", 75), _ride(5, "Spin", 45)]

    stored = await _commit("nearest@example.com", before, written, "generate")

    assert stored[_iso(2)] == ("Spin", "endurance", 45)
    assert stored[_iso(5)] == ("Spin", "endurance", 45)


@pytest.mark.asyncio
@pytest.mark.parametrize("rest_title", ["Rest Day", "Ruhetag"])
async def test_a_ride_that_could_not_leave_today_is_not_ridden_twice(rest_title):
    """The other half of a move: today keeps its long ride, so the day after
    tomorrow keeps its rest."""
    before = [_ride(0, "Long Ride", 180), _rest(2, title=rest_title)]
    written = [_rest(0), _ride(2, "Long Ride", 180)]

    stored = await _commit(f"{rest_title[:4]}@example.com", before, written, "generate")

    assert stored[_iso(0)] == ("Long Ride", "endurance", 180)
    assert stored[_iso(2)][1] == "rest"


@pytest.mark.asyncio
async def test_a_ride_planned_again_later_is_not_a_move_from_today():
    """The writer wants one more of today's ride than the plan held: a new ride."""
    before = [_ride(0, "Spin", 45), _rest(2), _rest(4)]
    written = [_rest(0), _ride(2, "Spin", 45), _ride(4, "Spin", 45)]

    stored = await _commit("again@example.com", before, written, "generate")

    assert stored[_iso(2)] == ("Spin", "endurance", 45)
    assert stored[_iso(4)] == ("Spin", "endurance", 45)


def test_a_past_rest_day_does_not_come_back_with_a_rebuild():
    """It matched too, and a stored plan collected the rest days of past weeks."""
    today = _iso(0)
    past, now = _rest(-7), _rest(0)
    written = [_rest(0, "New words."), _ride(1, "Spin", 45)]

    kept = plan_pipeline._revert_orphaned_moves(
        [now, written[1]], [past, now], written, today
    )

    assert [day["date"] for day in kept] == [today, _iso(1)]
    assert rest_days.is_rest(kept[0])
