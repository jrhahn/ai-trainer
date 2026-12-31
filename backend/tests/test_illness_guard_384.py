"""An illness limits the plan by code while it lasts (ai-trainer-ops#384; the
owner's decision of 2026-12-15, "(a) ja, krank kann locker sein oder eben auch
pause").

A fever turns every session into rest, like a warning sign's hold. An illness
without fever takes the intensity out: a hard session becomes easy, and an easy
session or a rest day stays as it is, so the coach may choose easy or rest.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

import crud
from auth import decode_token
from domain.athlete_states import (
    KIND_CLEARANCE,
    KIND_FEVER,
    KIND_ILL,
    KIND_TIRED,
    OPEN_ILLNESS_DAYS,
    StatedState,
)
from domain import medical_line
from domain.plan_day import planned_minutes
from services import illness_guard, illness_return, plan_pipeline, plan_translations
from services.dates import app_today
from tests.conftest import TestSessionLocal
from tests.factories import create_planned_user

ASK = "/api/v1/ai/ask-trainer"
MONDAY = date(2026, 10, 12)


def _hard(start: date, offset: int, **fields) -> dict:
    return {
        "date": (start + timedelta(days=offset)).isoformat(),
        "workoutType": "vo2max",
        "title": "VO2 max 5x4",
        "description": "5x4 min hard.",
        "durationMinutes": 75,
        "intervals": [{"duration": 240, "power": 300, "rest": 240}],
        "targetPower": {"min": 280, "max": 320},
        "workoutPurpose": "Raise your ceiling.",
        "keyFocusPoints": ["Go hard on every rep"],
        **fields,
    }


def _easy_ride(start: date, offset: int) -> dict:
    return {
        "date": (start + timedelta(days=offset)).isoformat(),
        "workoutType": "endurance",
        "title": "Steady Z2",
        "description": "Easy and steady.",
        "durationMinutes": 90,
    }


def _rest(start: date, offset: int) -> dict:
    return {
        "date": (start + timedelta(days=offset)).isoformat(),
        "workoutType": "rest",
        "title": "Rest",
        "description": "Off.",
        "durationMinutes": 0,
    }


def _state(kind: str, start: date, end: date | None = None) -> StatedState:
    return StatedState(kind, start, end, said_on=start)


# --- Fever: every session becomes rest ---------------------------------------


def test_a_fever_turns_every_session_into_rest_with_the_reason():
    plan = [_hard(MONDAY, 0), _easy_ride(MONDAY, 1), _hard(MONDAY, 12)]

    guarded, reasons = illness_guard.guard(
        plan, [_state(KIND_FEVER, MONDAY)], today=MONDAY, done=set()
    )

    # An open fever holds ten days from its last mention (OPEN_ILLNESS_DAYS);
    # the first session after it is short (ai-trainer-ops#446).
    assert [planned_minutes(d) for d in guarded] == [
        0,
        0,
        illness_guard.SHORT_MINUTES,
    ]
    assert guarded[0]["description"] == illness_guard.FEVER_REASON
    assert guarded[0]["workoutPurpose"] == illness_guard.FEVER_PURPOSE
    assert guarded[0]["keyFocusPoints"] == list(illness_guard.FEVER_FOCUS)
    assert guarded[0]["intervals"] is None and guarded[0]["targetPower"] is None
    assert reasons == {
        (plan[0]["date"], 0): illness_guard.FEVER_REASON,
        (plan[1]["date"], 0): illness_guard.FEVER_REASON,
        (plan[2]["date"], 0): illness_guard.PROVISIONAL_DESCRIPTION,
    }


def test_a_fever_leaves_days_done_ridden_or_before_today_alone():
    plan = [
        _hard(MONDAY, -1),
        _hard(MONDAY, 0, completed=True),
        _hard(MONDAY, 1),
        _hard(MONDAY, 2),
    ]

    guarded, _ = illness_guard.guard(
        plan,
        [_state(KIND_FEVER, MONDAY - timedelta(days=2))],
        today=MONDAY,
        done={plan[2]["date"]},
    )

    assert [planned_minutes(d) for d in guarded] == [75, 75, 75, 0]


def test_a_fever_never_turns_rest_into_anything_else():
    plan = [_rest(MONDAY, 0)]

    assert illness_guard.guard(
        plan, [_state(KIND_FEVER, MONDAY)], today=MONDAY, done=set()
    ) == (plan, {})


# --- Ill without fever: intensity out, nothing else --------------------------


def test_ill_without_fever_turns_a_hard_session_easy_and_no_longer():
    plan = [_hard(MONDAY, 0), _hard(MONDAY, 1, sport="running")]

    guarded, reasons = illness_guard.guard(
        plan, [_state(KIND_ILL, MONDAY)], today=MONDAY, done=set()
    )

    ride, run = guarded
    assert ride["workoutType"] == "recovery"
    assert ride["title"] == "Easy ride"
    assert run["title"] == "Easy run"
    assert ride["description"] == illness_guard.EASY_DESCRIPTION
    assert ride["durationMinutes"] == 75
    for key in ("intervals", "targetPower", "targetHeartRate", "workoutPurpose"):
        assert key not in ride
    # The hard session's focus points go; the not-a-doctor line comes
    # (ai-trainer-ops#387).
    assert ride["keyFocusPoints"] == [medical_line.FOCUS]
    assert reasons == {
        (plan[0]["date"], 0): illness_guard.EASY_DESCRIPTION,
        (plan[1]["date"], 0): illness_guard.EASY_DESCRIPTION,
    }


def test_ill_without_fever_leaves_easy_sessions_and_rest_days_alone():
    """The coach may plan easy or rest; the guard forces neither and never
    creates a session."""
    plan = [_easy_ride(MONDAY, 0), _rest(MONDAY, 1)]

    guarded, reasons = illness_guard.guard(
        plan, [_state(KIND_ILL, MONDAY)], today=MONDAY, done=set()
    )

    assert guarded == plan
    assert reasons == {}
    assert [planned_minutes(d) for d in guarded] == [90, 0]


def test_ill_without_fever_never_adds_a_day():
    plan = [_hard(MONDAY, 0)]

    guarded, _ = illness_guard.guard(
        plan, [_state(KIND_ILL, MONDAY)], today=MONDAY, done=set()
    )

    assert [d["date"] for d in guarded] == [plan[0]["date"]]


def test_ill_without_fever_leaves_a_day_already_ridden_alone():
    plan = [_hard(MONDAY, 0), _hard(MONDAY, 1)]

    guarded, _ = illness_guard.guard(
        plan, [_state(KIND_ILL, MONDAY)], today=MONDAY, done={plan[0]["date"]}
    )

    assert [d["workoutType"] for d in guarded] == ["vo2max", "recovery"]


def test_fever_wins_over_an_illness_on_the_same_day():
    plan = [_easy_ride(MONDAY, 0)]

    guarded, _ = illness_guard.guard(
        plan,
        [_state(KIND_ILL, MONDAY), _state(KIND_FEVER, MONDAY)],
        today=MONDAY,
        done=set(),
    )

    assert planned_minutes(guarded[0]) == 0


# --- The guard ends with the illness -----------------------------------------


def test_the_guard_ends_when_an_illness_without_fever_ends():
    """Well again yesterday: today's sessions are the athlete's, and the easy
    days after stay a prior, not a guard. After a fever they are one
    (``test_fever_way_back_446``)."""
    plan = [_hard(MONDAY, 0), _hard(MONDAY, 1)]
    over = _state(KIND_ILL, MONDAY - timedelta(days=4), MONDAY - timedelta(days=1))

    assert illness_guard.guard(plan, [over], today=MONDAY, done=set()) == (plan, {})


def test_the_guard_holds_up_to_a_stated_end_and_not_after():
    # Three days of fever, three easy days after, then the plan as it was.
    plan = [_hard(MONDAY, 0), _hard(MONDAY, 2), _hard(MONDAY, 3), _hard(MONDAY, 6)]
    until = _state(KIND_FEVER, MONDAY, MONDAY + timedelta(days=2))

    guarded, _ = illness_guard.guard(plan, [until], today=MONDAY, done=set())

    assert [planned_minutes(d) for d in guarded] == [
        0,
        0,
        illness_guard.SHORT_MINUTES,
        75,
    ]


@pytest.mark.parametrize("kind", [KIND_TIRED, KIND_CLEARANCE])
def test_other_states_are_no_business_of_this_guard(kind):
    plan = [_hard(MONDAY, 0)]

    assert illness_guard.guard(
        plan, [_state(kind, MONDAY)], today=MONDAY, done=set()
    ) == (plan, {})


def test_the_fixed_texts_have_their_german():
    texts = {
        illness_guard.FEVER_REASON,
        illness_guard.FEVER_PURPOSE,
        *illness_guard.FEVER_FOCUS,
        illness_guard.EASY_DESCRIPTION,
        illness_guard.EASY_TITLE,
        *illness_guard.EASY_TITLES.values(),
    }

    assert texts <= plan_translations.FIXED["de"].keys()


def test_the_guard_cites_its_source_in_the_code():
    """The consensus the guard rests on is named where it is built, and is one
    the method page lists."""
    code = Path(illness_guard.__file__).read_text(encoding="utf-8")
    sources = (
        Path(__file__).resolve().parent.parent / "knowledge" / "sources.md"
    ).read_text(encoding="utf-8")
    dois = re.findall(r"doi:(10\.\S+?)\)", code)

    assert "10.1136/bjsports-2016-096572" in dois
    assert all(doi in sources for doi in dois)


# --- In every write but the athlete's own ------------------------------------


async def _guarded_plan(email: str, kind: str, source: str) -> list[dict]:
    today = app_today()
    user_id = await create_planned_user(
        email,
        [_hard(today, 1), _easy_ride(today, 2), _rest(today, 3), _hard(today, 20)],
    )
    async with TestSessionLocal() as db:
        await crud.record_state(db, user_id, _state(kind, today), today)
        await db.commit()
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        current = (await crud.get_training_plan(db, user_id)).plan
        await plan_pipeline.commit_plan(
            db, user, current, base_plan=current, source=source
        )
        await db.commit()
        return (await crud.get_training_plan(db, user_id)).plan


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["nightly_maintenance", "coach_chat", "generate"])
async def test_every_writer_rests_a_fever(client, source):
    hard, easy, rest, later = await _guarded_plan(
        f"fever-{source}@example.com", KIND_FEVER, source
    )

    assert [planned_minutes(d) for d in (hard, easy, rest, later)] == [0, 0, 0, 75]
    assert hard["description"] == illness_guard.FEVER_REASON


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["nightly_maintenance", "coach_chat"])
async def test_every_writer_takes_the_intensity_out_of_an_illness(client, source):
    hard, easy, rest, later = await _guarded_plan(
        f"ill-{source}@example.com", KIND_ILL, source
    )

    assert hard["workoutType"] == "recovery"
    assert hard["description"] == illness_guard.EASY_DESCRIPTION
    assert planned_minutes(hard) == 75
    assert (easy["workoutType"], planned_minutes(easy)) == ("endurance", 90)
    assert planned_minutes(rest) == 0
    assert later["workoutType"] == "vo2max"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", [KIND_FEVER, KIND_ILL])
async def test_the_athlete_s_own_edit_is_not_guarded(client, kind):
    hard, easy, _rest_day, _later = await _guarded_plan(
        f"edit-{kind}@example.com", kind, "user_edit"
    )

    assert (hard["workoutType"], planned_minutes(hard)) == ("vo2max", 75)
    assert planned_minutes(easy) == 90


@pytest.mark.asyncio
async def test_a_fever_said_in_chat_rests_the_plan_the_coach_left(
    client, auth_headers, mock_ai_service
):
    today = app_today()
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(
            db, user_id, [_hard(today, 1), _easy_ride(today, 2), _hard(today, 20)]
        )
        await db.commit()

    response = await client.post(
        ASK,
        headers=auth_headers,
        json={"question": "Ich bin krank und habe Fieber."},
    )

    assert response.status_code == 200
    async with TestSessionLocal() as db:
        plan = (await crud.get_training_plan(db, user_id)).plan
    assert [planned_minutes(d) for d in plan] == [0, 0, 75]


@pytest.mark.asyncio
async def test_a_cold_said_in_chat_eases_the_plan_the_coach_left(
    client, auth_headers, mock_ai_service
):
    today = app_today()
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(
            db, user_id, [_hard(today, 1), _easy_ride(today, 2), _rest(today, 3)]
        )
        await db.commit()

    await client.post(
        ASK, headers=auth_headers, json={"question": "Ich bin erkältet, nur Schnupfen."}
    )

    async with TestSessionLocal() as db:
        hard, easy, rest = (await crud.get_training_plan(db, user_id)).plan
    assert hard["workoutType"] == "recovery"
    assert (easy["workoutType"], planned_minutes(easy)) == ("endurance", 90)
    assert planned_minutes(rest) == 0


@pytest.mark.asyncio
async def test_an_ordinary_message_guards_nothing(
    client, auth_headers, mock_ai_service
):
    today = app_today()
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [_hard(today, 1)])
        await db.commit()

    await client.post(
        ASK, headers=auth_headers, json={"question": "Schöne Runde heute."}
    )

    async with TestSessionLocal() as db:
        [day] = (await crud.get_training_plan(db, user_id)).plan
    assert day["workoutType"] == "vo2max"


@pytest.mark.asyncio
async def test_a_failed_guard_write_costs_the_write_not_the_reply(
    client, auth_headers, mock_ai_service, monkeypatch
):
    today = app_today()
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [_hard(today, 1)])
        await db.commit()
    real = plan_pipeline.commit_plan

    async def commit_plan(*args, source, **kwargs):
        if source == "illness_hold":
            raise RuntimeError("database gone")
        return await real(*args, source=source, **kwargs)

    monkeypatch.setattr(plan_pipeline, "commit_plan", commit_plan)

    response = await client.post(
        ASK, headers=auth_headers, json={"question": "Ich habe Fieber."}
    )

    assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("said", "soon_text"),
    [
        # The fever's rest day comes back easy, and short as one of the first
        # sessions after it (ai-trainer-ops#446).
        ("Ich habe Fieber.", illness_guard.RETURN_DESCRIPTION),
        # The cold's easy session is easy already: it stays.
        ("Ich bin erkältet.", illness_guard.EASY_DESCRIPTION),
    ],
)
async def test_well_again_gives_back_what_the_guard_took(
    client, auth_headers, mock_ai_service, said, soon_text
):
    """The guard's rest days and easy days come back with ``illness_return``:
    easy inside the easy days, as they were after them."""
    today = app_today()
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        user.training_days = [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ]
        await crud.upsert_training_plan(db, user_id, [_hard(today, 1), _hard(today, 8)])
        await db.commit()
    mock_ai_service["ask_trainer"].return_value = {
        "response": "Ok.",
        "plan_updates": None,
    }
    await client.post(ASK, headers=auth_headers, json={"question": said})
    async with TestSessionLocal() as db:
        guarded = (await crud.get_training_plan(db, user_id)).plan
    assert guarded[1]["workoutType"] != "vo2max"

    await client.post(
        ASK, headers=auth_headers, json={"question": "Bin wieder gesund."}
    )

    async with TestSessionLocal() as db:
        soon, later = (await crud.get_training_plan(db, user_id)).plan
    assert soon["workoutType"] == "recovery"
    assert soon["description"] == soon_text
    fever = soon_text == illness_guard.RETURN_DESCRIPTION
    assert planned_minutes(soon) == (illness_guard.SHORT_MINUTES if fever else 75)
    assert (later["workoutType"], later["title"]) == ("vo2max", "VO2 max 5x4")


@pytest.mark.asyncio
async def test_a_day_given_something_else_since_stays_the_athlete_s(
    client, auth_headers, mock_ai_service
):
    """A session the guard made easy that the coach then turned into a trip's
    rest day is no longer the guard's: it stays (review of #1057)."""
    today = app_today()
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, [_hard(today, 8)])
        await db.commit()
    mock_ai_service["ask_trainer"].return_value = {
        "response": "Ok.",
        "plan_updates": None,
    }
    await client.post(ASK, headers=auth_headers, json={"question": "Ich bin erkältet."})
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        current = (await crud.get_training_plan(db, user_id)).plan
        await plan_pipeline.commit_plan_updates(
            db,
            user,
            [{**_rest(today, 8), "title": "Rest Day - Travel", "description": "Away."}],
            base_plan=current,
            source="coach_chat",
        )
        await db.commit()

    await client.post(
        ASK, headers=auth_headers, json={"question": "Bin wieder gesund."}
    )

    async with TestSessionLocal() as db:
        [day] = (await crud.get_training_plan(db, user_id)).plan
    assert day["title"] == "Rest Day - Travel"


@pytest.mark.asyncio
async def test_a_warning_sign_and_a_fever_both_hold(client):
    today = app_today()
    user_id = await create_planned_user(
        "both@example.com", [_hard(today, 1), _hard(today, 20)]
    )
    async with TestSessionLocal() as db:
        await crud.record_state(db, user_id, _state(KIND_CLEARANCE, today), today)
        await crud.record_state(db, user_id, _state(KIND_FEVER, today), today)
        await db.commit()
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        current = (await crud.get_training_plan(db, user_id)).plan
        await plan_pipeline.commit_plan(
            db, user, current, base_plan=current, source="nightly_maintenance"
        )
        await db.commit()
        tomorrow, later = (await crud.get_training_plan(db, user_id)).plan

    assert planned_minutes(tomorrow) == 0
    assert planned_minutes(later) == 75


def test_an_open_fever_rests_ten_days_from_its_last_mention_and_no_more():
    """No end said: the fever holds OPEN_ILLNESS_DAYS from its last mention,
    and the reason asks the athlete to say when they are well again."""
    plan = [_hard(MONDAY, offset) for offset in range(OPEN_ILLNESS_DAYS + 1)]

    guarded, _ = illness_guard.guard(
        plan, [_state(KIND_FEVER, MONDAY)], today=MONDAY, done=set()
    )

    assert [planned_minutes(d) for d in guarded] == [0] * OPEN_ILLNESS_DAYS + [
        illness_guard.SHORT_MINUTES
    ]
    assert "well again" in illness_guard.FEVER_REASON


def test_easy_leaves_a_session_that_is_easy_already():
    day = _easy_ride(MONDAY, 0)

    assert illness_guard.easy(day) is day


def test_only_what_the_guard_wrote_counts_as_taken_by_it():
    hard, rest = _hard(MONDAY, 0), _rest(MONDAY, 0)
    fever_rest = {**rest, "description": illness_guard.FEVER_REASON}
    eased = illness_guard.easy(hard)

    assert illness_return._taken_by_the_guard(hard, fever_rest)
    assert not illness_return._taken_by_the_guard(rest, fever_rest)
    assert illness_return._taken_by_the_guard(hard, eased)
    assert not illness_return._taken_by_the_guard(_easy_ride(MONDAY, 0), eased)
    assert not illness_return._taken_by_the_guard(hard, rest)
    # What the guard left, or a rest day for the illness; not a trip's rest day.
    assert illness_return._left_by_the_guard(eased)
    assert illness_return._left_by_the_guard(fever_rest)
    assert not illness_return._left_by_the_guard({**rest, "description": "Away."})
