"""A recovery week keeps to its target hours (ai-trainer-ops#419).

The season plan gave a recovery week 50-65 % of the reference hours and told
every writer so, and a fortnight still came back with far more in one: nothing
looked at the sum. A writer nobody watches gets one rewrite with it. A change
in the chat stays, and the note under the reply says what the week holds.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import crud
import models
from domain.passwords import hash_password
from services import ai_service, plan_context, plan_pipeline, plan_priors, season_plan
from services.dates import app_today
from services.plan_priors import PRIOR_RECOVERY_WEEK
from tests.conftest import TestSessionLocal

TODAY = date(2026, 4, 16)  # a Thursday
MONDAY = date(2026, 4, 20)
TARGETS = {MONDAY: (4.0, 5.5)}


def _day(on: date, minutes: int = 60, kind: str = "endurance", **fields) -> dict:
    return {
        "date": on.isoformat(),
        "workoutType": kind,
        "title": "Ride",
        "description": "Easy.",
        "durationMinutes": minutes,
        **fields,
    }


def _week(*minutes: int, monday: date = MONDAY) -> list[dict]:
    return [
        _day(monday + timedelta(days=offset), length, "endurance" if length else "rest")
        for offset, length in enumerate(minutes)
    ]


# Six hours before the recovery week, more than its target.
BEFORE = _week(0, 0, 0, 90, 90, 90, 90, monday=MONDAY - timedelta(days=7))[3:]


def _find(plan, *, today=TODAY, targets=TARGETS, done=None, last=None):
    return [
        d
        for d in plan_priors.find_prior_departures(
            [*BEFORE, *plan] if today == TODAY else plan,
            today,
            recovery_weeks=targets,
            done_minutes_by_date=done,
            last_week_minutes=last,
        )
        if d.prior == PRIOR_RECOVERY_WEEK
    ]


def test_a_recovery_week_over_its_target_is_named_with_its_sum():
    (found,) = _find(_week(0, 60, 0, 90, 0, 180, 180))

    assert found.week_hours == (8.5, 5.5)
    assert found.dates == tuple(MONDAY + timedelta(days=n) for n in range(7))
    assert "with a target of 4-5.5 h, and it holds 8.5 h, " in found.statement
    assert "more than the week before it (6.0 h)." in found.statement
    assert "Saturday 2026-04-25 180 min" in found.statement
    assert "To keep to the target's 330 min" in found.statement
    assert "180 min less than now" in found.statement


@pytest.mark.parametrize(("last", "over"), [(160, False), (161, True)])
def test_ten_minutes_over_the_target_are_rounding(last, over):
    assert bool(_find(_week(0, 60, 0, 60, 0, 60, last))) is over


def test_a_load_week_is_not_held_to_a_recovery_target():
    assert _find(_week(0, 60, 0, 90, 0, 240, 240), targets={}) == []
    assert _find(_week(0, 60, 0, 90, 0, 240, 240), targets=None) == []


def test_a_window_counts_at_its_middle_and_a_race_not_at_all():
    """As the season plan counts the week the writer reads its target for."""
    saturday, sunday = MONDAY + timedelta(days=5), MONDAY + timedelta(days=6)
    window = _day(saturday, 180, durationMinMinutes=120, durationMaxMinutes=240)

    assert _find([window, _day(sunday, 160)]) == []
    assert _find([window, _day(sunday, 300, "race")]) == []
    assert _find([window, _day(sunday, 170)])


def test_what_is_ridden_counts_and_a_week_already_ridden_is_nobodys_to_fix():
    today = MONDAY + timedelta(days=5)
    done = {MONDAY: 120, MONDAY + timedelta(days=2): 150}
    plan = _week(60, 0, 60, 0, 0, 90, 0)

    (found,) = _find(plan, today=today, done=done)
    assert found.week_hours == (6.0, 5.5)
    assert "with what is already done" in found.statement
    assert "Already done: 270 min." in found.statement

    # The planned ride replaced by a longer one this morning: nothing to plan.
    assert _find(plan, today=today, done={**done, today: 200}) == []
    # And a week that is over is judged by nobody.
    assert _find(plan, today=MONDAY + timedelta(days=7), done=done) == []


def test_the_targets_are_the_season_plans_recovery_weeks():
    rows = [
        SimpleNamespace(
            activity_date=(MONDAY - timedelta(days=n)).isoformat(),
            duration_seconds=4500,
        )
        for n in range(1, 57)
    ]
    weeks = season_plan.season_weeks(MONDAY, [], rows, weekly_hours=10)
    targets = season_plan.recovery_targets(weeks)

    assert targets == {w.start: w.hours for w in weeks if w.recovery}
    assert targets
    # No reference hours, no target to hold a week to.
    unknown = season_plan.season_weeks(MONDAY, [], [])
    assert any(w.recovery for w in unknown)
    assert season_plan.recovery_targets(unknown) == {}


def _after(before: list[dict], *minutes: int) -> list[tuple[float, float]]:
    """What the check says of a recovery week of ``minutes`` after ``before``."""
    found = plan_priors.find_prior_departures(
        [*before, *_week(*minutes)], TODAY, recovery_weeks=TARGETS
    )
    return [d.week_hours for d in found if d.prior == PRIOR_RECOVERY_WEEK]


def _load_week(*minutes: int) -> list[dict]:
    return _week(0, 0, 0, *minutes, monday=MONDAY - timedelta(days=7))[3:]


def test_a_recovery_week_inside_its_target_is_no_longer_than_the_week_before():
    """The longest week of the block was the recovery week (ai-trainer-ops#428)."""
    # Five hours planned, target 4 to 5.5.
    five = (0, 60, 0, 60, 0, 90, 90)

    assert _after(_load_week(60, 60, 60, 90), *five) == [(5.0, 4.5)]
    assert _after(_load_week(60, 60, 80, 90), *five) == []
    # A race is load too, so the week that held it counts with it.
    raced = [*_load_week(60, 60, 60), _day(MONDAY - timedelta(days=1), 120, "race")]
    assert _after(raced, *five) == []


def test_after_a_lost_week_the_recovery_week_may_still_fill_its_target():
    """An illness left the week before empty: the bottom of the target, 4 h, is
    the limit, not nothing."""
    assert _after(_load_week(0, 0, 0, 0), 0, 60, 0, 60, 0, 60, 70) == []
    assert _after(_load_week(0, 0, 0, 0), 0, 60, 0, 60, 0, 90, 90) == [(5.0, 4.0)]


def test_a_recovery_week_that_is_running_is_compared_with_what_was_ridden():
    plan = _week(0, 60, 0, 60, 0, 90, 90)

    assert _find(plan, today=MONDAY, last=600) == []
    (found,) = _find(plan, today=MONDAY, last=270)
    assert found.week_hours == (5.0, 4.5)
    assert "To keep to the week before's 270 min" in found.statement


def test_the_writer_reads_the_sum_before_it_writes():
    found = _find(_week(0, 60, 0, 90, 0, 180, 180))

    assert "To keep to the target's 330 min" in plan_priors.plan_priors_section(found)


# --- The writers nobody watches -----------------------------------------------

CHECK = partial(plan_priors.find_prior_departures, today=TODAY, recovery_weeks=TARGETS)
LONG = [*BEFORE, *_week(0, 60, 0, 90, 0, 180, 180)]
LIGHT = [*BEFORE, *_week(0, 60, 0, 60, 0, 90, 60)]
PROFILE = {"name": "Rider", "currentFTP": 250}


def _model(*replies):
    calls: list[str] = []

    async def chat(provider, system_prompt, user_msg, json_mode=False, **kwargs):
        calls.append(user_msg)
        return json.dumps(replies[len(calls) - 1])

    return chat, calls


async def _generated(*replies):
    chat, calls = _model(*({"plan": plan} for plan in replies))
    with (
        patch.object(ai_service, "_chat", side_effect=chat),
        patch.object(
            ai_service, "app_today_iso", lambda timezone_name=None: TODAY.isoformat()
        ),
    ):
        plan = await ai_service.generate_training_plan(
            PROFILE, prior_check=plan_pipeline.full_plan_prior_check(CHECK)
        )
    return [d["durationMinutes"] for d in plan], calls


@pytest.mark.asyncio
async def test_a_new_plan_is_written_once_more_with_the_target_in_the_order():
    minutes, calls = await _generated(LONG, LIGHT)

    assert minutes == [d["durationMinutes"] for d in LIGHT]
    assert len(calls) == 2
    assert "is a recovery week with a target of 4-5.5 h" in calls[1]


@pytest.mark.asyncio
async def test_a_new_plan_that_fits_costs_one_call():
    minutes, calls = await _generated(LIGHT)

    assert minutes == [d["durationMinutes"] for d in LIGHT]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_a_rewrite_still_over_the_target_is_kept():
    """The writer is asked once. What is still over is shortened by the commit
    (``recovery_week_limit``, ai-trainer-ops#445)."""
    minutes, calls = await _generated(LONG, LONG)

    assert minutes == [d["durationMinutes"] for d in LONG]
    assert len(calls) == 2


def test_a_nightly_write_is_held_on_the_days_it_changes_or_adds():
    check = plan_pipeline.update_prior_check(CHECK, LIGHT[:-1])
    sunday = LONG[-1]

    # The fill's last day takes the week over.
    assert [d.prior for d in check([sunday])] == [PRIOR_RECOVERY_WEEK]
    assert check([LIGHT[-1]]) == []
    # A change in the week before is not held to it.
    over = plan_pipeline.update_prior_check(CHECK, LONG)
    assert over([_day(TODAY, 45)]) == []


# --- The chat -----------------------------------------------------------------


def _chat_check(plan):
    return plan_pipeline.update_prior_check(CHECK, plan, today=TODAY)


def test_a_reply_hears_of_the_week_only_when_it_makes_it_longer():
    saturday = MONDAY + timedelta(days=5)

    assert [d.week_hours for d in _chat_check(LIGHT)([_day(saturday, 200)])] == [
        (6.3, 5.5)
    ]
    assert _chat_check(LIGHT)([_day(saturday, 100)]) == []
    # Over before: longer still is said, shorter or only moved is not.
    assert _chat_check(LONG)([_day(saturday, 240)])
    assert _chat_check(LONG)([_day(saturday, 120)]) == []
    assert _chat_check(LONG)([]) == []
    # Less in both weeks: the recovery week is now the longer one, and shorter
    # than it was.
    tired = [_day(date.fromisoformat(d["date"]), 45) for d in BEFORE]
    assert _chat_check(LIGHT)([*tired, _day(saturday, 85)]) == []


async def _asked(monkeypatch, question: str, updates: list[dict]):
    calls = []

    async def chat(provider, system_prompt, messages, *args, **kwargs):
        calls.append(messages)
        reply = {"response": REPLIES[question], "planUpdates": updates}
        return json.dumps(reply)

    monkeypatch.setattr(ai_service, "_chat_history", chat)
    monkeypatch.setattr(ai_service, "app_today", lambda **_kwargs: TODAY)
    result = await ai_service.ask_trainer(
        question, LIGHT, PROFILE, prior_check=_chat_check(LIGHT)
    )
    return result, calls


REPLIES = {
    "Kann ich am Samstag 200 Minuten fahren?": "Ja, der Samstag ist jetzt länger.",
    "Can I ride 200 minutes on Saturday?": "Yes, Saturday is longer now.",
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "note"),
    [
        (
            "Kann ich am Samstag 200 Minuten fahren?",
            "Mit dieser Änderung hat die Erholungswoche ab 20.4. etwa 6,3 h; "
            "vorgesehen sind höchstens 5,5 h.",
        ),
        (
            "Can I ride 200 minutes on Saturday?",
            "With this change the recovery week of 2026-04-20 holds about 6.3 h; "
            "it should hold 5.5 h at most.",
        ),
    ],
)
async def test_a_change_the_athlete_asked_for_stays_and_the_note_says_so(
    monkeypatch, question, note
):
    longer = _day(MONDAY + timedelta(days=5), 200)
    result, calls = await _asked(monkeypatch, question, [longer])

    assert len(calls) == 1
    assert [u["durationMinutes"] for u in result["plan_updates"]] == [200]
    assert result["notes"] == [{"kind": "recovery_week", "text": note}]


# --- With the database: the inputs and the note on the day --------------------


@pytest.mark.asyncio
async def test_the_stored_sessions_of_a_week_still_over_carry_the_note(monkeypatch):
    today = app_today()
    monday = today + timedelta(days=7 - today.weekday())
    recovery = season_plan.season_weeks(today, [], [], weekly_hours=6)[1]
    recovery = SimpleNamespace(
        start=recovery.start,
        phase=recovery.phase,
        recovery=True,
        hours=(3.0, 4.0),
        long_sessions=(),
        return_share=None,
        weeks_to_race=None,
        light=True,
    )

    async def weeks(*_args, **_kwargs):
        return [recovery]

    monkeypatch.setattr(plan_context, "season_weeks_for_user", weeks)
    async with TestSessionLocal() as db:
        user = models.User(
            email="recovery-week@example.com",
            name="Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            current_ftp=250,
        )
        db.add(user)
        await db.flush()
        commit = await plan_pipeline.commit_plan(
            db,
            user,
            _week(0, 60, 0, 90, 0, 120, 0, monday=monday),
            base_plan=[],
            # A writer of a whole plan would have shortened them (#445).
            source="nightly_maintenance",
        )
        await db.commit()
        stored = (await crud.get_training_plan(db, user.id)).plan

    assert recovery.start == monday
    noted = {
        d["date"] for d in stored if PRIOR_RECOVERY_WEEK in d.get("priorNotes", [])
    }
    assert noted == {(monday + timedelta(days=n)).isoformat() for n in (1, 3, 5)}
    assert commit.applied_changes


@pytest.mark.asyncio
async def test_the_inputs_hold_the_targets_and_last_calendar_weeks_minutes():
    """Read from the stored rides: three load weeks behind, so this week is the
    recovery week, and last week counts from Monday to Sunday."""
    today = app_today()
    monday = today - timedelta(days=today.weekday())
    async with TestSessionLocal() as db:
        user = models.User(
            email="recovery-inputs@example.com",
            name="Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            weekly_hours=8,
        )
        db.add(user)
        await db.flush()
        for back, minutes in enumerate((420, 400, 380, 120, 360, 350, 340, 120)):
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=90_000 + back,
                    activity_date=(monday - timedelta(days=7 * back + 1)).isoformat(),
                    sport_type="Ride",
                    duration_seconds=minutes * 60,
                )
            )
        await db.flush()
        rows = await plan_context.athlete_activity_history(db, user.id)
        inputs = await plan_context.prior_inputs(db, user.id, today, rows)

    assert inputs["last_week_minutes"] == 420
    assert monday in inputs["recovery_weeks"]
    low, high = inputs["recovery_weeks"][monday]
    # The half hours may leave one value (ai-trainer-ops#452).
    assert 0 < low <= high < 8
