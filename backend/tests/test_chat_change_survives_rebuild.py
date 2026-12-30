"""What the athlete asked the coach for holds against a rebuild that lands
during the reply, and the sign-up day names the first session there is.

The answers to the two starting questions rebuild the plan in the background.
An athlete who writes in those seconds read "I have entered it" while the
rebuild's day stayed, and today went on promising a first session on a day the
rebuild had made a rest day.
"""

from __future__ import annotations

from datetime import date

import pytest

import crud
from services import plan_pipeline, rest_days
from tests.test_coach_chat_247 import _apply, _captured, _iso, _plan

INTERVALS = {
    "date": _iso(1),
    "workoutType": "sweet_spot",
    "title": "4x8 Sweet Spot",
    "description": "4x8 min sweet spot.",
    "durationMinutes": 60,
}


async def _rebuilt(db, user, read: list[dict], source="generate", **day) -> None:
    """Another writer changes tomorrow, and the day after, during the reply."""
    changed = [dict(d) for d in read]
    changed[0].update(day)
    changed[1]["durationMinutes"] = 50
    await plan_pipeline.commit_plan(db, user, changed, base_plan=read, source=source)


async def _stored(db, user) -> dict[str, dict]:
    return {d["date"]: d for d in (await crud.get_training_plan(db, user.id)).plan}


REST = {
    "workoutType": "rest",
    "title": "Rest Day",
    "description": "Rest.",
    "durationMinutes": 0,
}


@pytest.mark.asyncio
async def test_the_change_asked_for_wins_over_a_rebuild_during_the_reply(db, user):
    read = (
        await plan_pipeline.commit_plan(
            db, user, _plan(), base_plan=[], source="generate"
        )
    ).plan
    await _rebuilt(db, user, read, **REST)

    outcome = await _apply(
        db, user, {"response": "Done.", "plan_updates": [INTERVALS]}, _captured(read)
    )

    stored = await _stored(db, user)
    assert stored[_iso(1)]["title"] == "4x8 Sweet Spot"
    assert stored[_iso(1)]["durationMinutes"] == 60
    assert [u["date"] for u in outcome.plan_updates] == [_iso(1)]
    # The rebuild's other days stay.
    assert stored[_iso(2)]["durationMinutes"] == 50


@pytest.mark.asyncio
async def test_a_day_the_athlete_set_during_the_reply_stays_theirs(db, user):
    read = (
        await plan_pipeline.commit_plan(
            db, user, _plan(), base_plan=[], source="generate"
        )
    ).plan
    await _rebuilt(
        db, user, read, source="user_edit", title="My own ride", durationMinutes=80
    )

    outcome = await _apply(
        db, user, {"response": "Done.", "plan_updates": [INTERVALS]}, _captured(read)
    )

    assert (await _stored(db, user))[_iso(1)]["title"] == "My own ride"
    assert outcome.plan_updates == []


@pytest.mark.asyncio
async def test_the_sign_up_day_names_the_first_session_the_rebuild_left(db, user):
    def named(offset: int) -> str:
        weekday = rest_days.WEEKDAYS_EN[date.fromisoformat(_iso(offset)).weekday()]
        return rest_days.FIRST_DAY_FREE.format(weekday=weekday)

    first = (
        await plan_pipeline.commit_plan(
            db,
            user,
            [{"date": _iso(0), **REST}, *_plan()],
            base_plan=[],
            source="generate",
        )
    ).plan
    assert first[0]["description"] == named(1)

    rebuilt = [dict(day) for day in first]
    rebuilt[1].update(REST)
    commit = await plan_pipeline.commit_plan(
        db, user, rebuilt, base_plan=first, source="generate"
    )

    assert commit.plan[0]["description"] == named(2)
    # The sentence follows the plan: today is not reported as changed.
    assert _iso(0) not in {c["date"] for c in commit.applied_changes}


def test_only_the_sign_up_sentence_of_a_rest_day_today_is_rewritten():
    words = rest_days.FIRST_DAY_FREE.format(weekday="Friday")
    today, tomorrow = "2026-12-30", "2026-12-31"
    own = [{"date": today, **REST}, {"date": tomorrow, "workoutType": "endurance"}]
    assert rest_days.with_current_first_session(own, today) == own
    past = [{"date": today, **REST, "description": words}]
    assert rest_days.with_current_first_session(past, tomorrow) == past
    [day] = rest_days.with_current_first_session(past, today)
    assert day["description"] == rest_days.FIRST_DAY_FREE_NO_SESSION
