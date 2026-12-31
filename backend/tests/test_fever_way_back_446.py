"""After a fever the first sessions are short and easy, and the reply says until
when the plan rests and what follows (ai-trainer-ops#446).

A made-up athlete with a fever got ten rest days, then a two-hour ride and a
tempo session, and was told neither the last rest day nor what came after.
"""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

import crud
from auth import decode_token
from domain.athlete_states import (
    KIND_CLEARANCE,
    KIND_FEVER,
    KIND_ILL,
    KIND_MONO,
    LONG_RETURN_DAYS,
    OPEN_ILLNESS_DAYS,
    StatedState,
    return_window,
)
from domain.plan_day import INTENSITY_TYPES, planned_minutes
from services import (
    ai_service,
    fever_plan,
    illness_guard,
    plan_pipeline,
    plan_priors,
    plan_translations,
    reply_notes,
    rest_days,
)
from services.coach_chat import _fever_plan_note
from services.dates import app_today
from services.prompts import _later_days_note
from tests.conftest import TestSessionLocal
from tests.factories import create_planned_user

ASK = "/api/v1/ai/ask-trainer"
START = date(2026, 12, 31)
FEVER = "Seit heute Mittag habe ich Halsweh und 38,2 Fieber."


def _day(start: date, offset: int, kind: str, minutes: int, **fields) -> dict:
    return {
        "date": (start + timedelta(days=offset)).isoformat(),
        "workoutType": kind,
        "title": f"The {kind} day",
        "description": f"A {kind} day of {minutes} min.",
        "durationMinutes": minutes,
        **fields,
    }


def _plan(start: date) -> list[dict]:
    """The issue's fortnight: rides in the fever, then a long one and a tempo."""
    return [
        _day(start, 0, "rest", 0),
        _day(start, 3, "endurance", 135),
        _day(start, 9, "endurance", 82),
        _day(
            start,
            10,
            "endurance",
            105,
            durationMinMinutes=90,
            durationMaxMinutes=120,
            targetPower={"min": 130, "max": 180},
        ),
        _day(
            start,
            12,
            "tempo",
            75,
            intervals=[{"duration": 900, "power": 200, "rest": 300}] * 2,
        ),
        _day(start, 13, "tempo", 75),
    ]


def _fever(start: date, end: date | None = None, said: date | None = None):
    return StatedState(KIND_FEVER, start, end, said_on=said or start)


def _guarded(plan, states, *, today=START, done=frozenset()):
    return illness_guard.guard(plan, states, today=today, done=set(done))


# --- The plan ----------------------------------------------------------------


def test_the_first_sessions_after_a_fever_are_short_and_easy():
    plan = _plan(START)

    guarded, reasons = _guarded(plan, [_fever(START)])

    assert [planned_minutes(d) for d in guarded] == [0, 0, 0, 45, 45, 75]
    for day in guarded[3:5]:
        assert day["workoutType"] == "recovery"
        assert day["description"] == illness_guard.PROVISIONAL_DESCRIPTION
        assert day["durationMaxMinutes"] is None
        assert "intervals" not in day and "targetPower" not in day
        assert reasons[(day["date"], 0)] == illness_guard.PROVISIONAL_DESCRIPTION
    # The easy days are over: the session stays as it was.
    assert guarded[5] == plan[5]


def test_a_second_write_changes_nothing_more():
    guarded, _ = _guarded(_plan(START), [_fever(START)])

    again, reasons = _guarded(guarded, [_fever(START)])

    assert again == guarded and reasons == {}


def test_a_short_easy_session_while_the_fever_lasts_says_it_depends():
    plan = [_day(START, 10, "endurance", 30)]

    guarded, _ = _guarded(plan, [_fever(START)])

    assert planned_minutes(guarded[0]) == 30
    assert guarded[0]["description"] == illness_guard.PROVISIONAL_DESCRIPTION


def test_after_a_fever_that_is_over_only_the_first_sessions_are_short():
    """Nine days of fever: a build-up of a fortnight, easy to its end, but not
    capped to its end."""
    today = START + timedelta(days=9)
    state = _fever(START, today - timedelta(days=1))
    plan = [_day(today, i, "endurance", 90) for i in (0, 2, 4, 6)]
    plan += [_day(today, 8, "tempo", 75), _day(today, LONG_RETURN_DAYS, "tempo", 75)]

    guarded, _ = _guarded(plan, [state], today=today)

    assert [planned_minutes(d) for d in guarded] == [45, 45, 45, 90, 75, 75]
    assert guarded[0]["description"] == illness_guard.RETURN_DESCRIPTION
    assert guarded[3] == plan[3]
    assert guarded[4]["workoutType"] == "recovery"
    assert guarded[5] == plan[5]


def test_a_session_done_counts_as_one_of_the_first_and_a_missed_one_does_not():
    end = START + timedelta(days=5)
    state = _fever(START, end)
    today = end + timedelta(days=4)
    plan = [_day(end, i, "endurance", 90) for i in (1, 2, 3, 4, 5)]
    done = {plan[0]["date"], plan[1]["date"]}

    guarded, _ = _guarded(plan, [state], today=today, done=done)

    # Two done, one missed: today's is the third, and the next is free.
    assert [planned_minutes(d) for d in guarded] == [90, 90, 90, 45, 90]


def test_gym_work_waits_until_the_first_sessions_are_over():
    today = START + timedelta(days=9)
    state = _fever(START, today - timedelta(days=1))
    plan = [
        _day(today, 0, "strength", 40, sport="strength"),
        *(_day(today, i, "endurance", 40) for i in (1, 2, 3)),
        _day(today, 5, "strength", 40, sport="strength"),
    ]

    guarded, _ = _guarded(plan, [state], today=today)

    assert rest_days.is_rest(guarded[0])
    assert guarded[0]["description"] == illness_guard.GYM_WAITS
    assert guarded[4] == plan[4]


def test_a_rest_day_and_an_illness_without_fever_have_no_way_back_here():
    rest = [_day(START, 11, "rest", 0)]
    assert _guarded(rest, [_fever(START)]) == (rest, {})
    cold = StatedState(KIND_ILL, START, None, said_on=START)
    assert _guarded(_plan(START)[3:], [cold]) == (_plan(START)[3:], {})


def test_glandular_fever_keeps_its_own_words_on_a_short_day():
    mono = StatedState(KIND_MONO, START, None, said_on=START)

    guarded, _ = _guarded([_plan(START)[4]], [mono, _fever(START)])

    assert planned_minutes(guarded[0]) == 45
    assert guarded[0]["description"] == illness_guard.MONO_DESCRIPTION


def test_a_new_fever_rests_the_days_an_earlier_one_eased():
    earlier = _fever(START - timedelta(days=5), START - timedelta(days=1))
    plan = [_day(START, 1, "endurance", 90)]

    guarded, _ = _guarded(plan, [earlier, _fever(START)])

    assert guarded[0]["description"] == illness_guard.FEVER_REASON


def test_the_plan_the_guard_leaves_breaks_no_illness_prior():
    guarded, _ = _guarded(_plan(START), [_fever(START)])
    first, last = return_window(_fever(START))

    assert first == START + timedelta(days=OPEN_ILLNESS_DAYS)
    assert not [
        d
        for d in guarded
        if d["workoutType"] in INTENSITY_TYPES and d["date"] <= last.isoformat()
    ]


def test_the_way_back_has_its_german():
    for text in illness_guard.RETURN_TEXTS | {illness_guard.RETURN_FOCUS[0]}:
        assert plan_translations.FIXED["de"][text] != text


def test_the_coach_hears_the_dates_and_to_promise_nothing():
    section = plan_priors.athlete_states_section([_fever(START)], START)

    assert "rest until 2027-01-09" in section
    assert "no intensity until 2027-01-12" in section
    assert "never promise" in section


# --- The note ----------------------------------------------------------------


def _facts(plan, states=None, *, today=START, done=frozenset()):
    return fever_plan.read(plan, states or [_fever(START)], today=today, done=set(done))


def test_the_note_names_the_last_rest_day_and_what_follows():
    guarded, _ = _guarded(_plan(START), [_fever(START)])

    facts = _facts(guarded)
    german = _fever_plan_note(facts, True)
    english = _fever_plan_note(facts, False)

    assert facts.rest_until == date(2027, 1, 9)
    assert "bis einschließlich Samstag 9.1. Danach" in german
    assert "Sonntag 10.1. (45 Min., locker), Dienstag 12.1. (45" in german
    assert "frühestens am Mittwoch 13.1. Das" in german
    assert "keine Zusage" in german and "ärztlichen Rat" in german
    assert "including Saturday Jan 9." in english
    assert "Sunday Jan 10 (45 min, easy), Tuesday Jan 12 (45" in english
    assert "not a promise" in english and "medical advice" in english


def test_the_note_reads_the_stored_days_not_the_fever_s_length():
    """The first session comes days after the fever's assumed end."""
    facts = _facts([_day(START, 15, "tempo", 60)])

    assert facts.rest_until == START + timedelta(days=14)
    assert facts.sessions == ((START + timedelta(days=15), 60, False),)
    assert "(60 Min.)" in _fever_plan_note(facts, True)


def test_a_plan_with_nothing_after_the_fever_says_so():
    facts = _facts([_day(START, 1, "rest", 0)])

    assert facts.rest_until == START + timedelta(days=9)
    assert "noch keine Einheit" in _fever_plan_note(facts, True)
    assert "no session yet" in _fever_plan_note(facts, False)


def test_no_note_without_a_running_fever_or_under_a_warning_sign():
    plan = _guarded(_plan(START), [_fever(START)])[0]
    over = _fever(START - timedelta(days=3), START - timedelta(days=1))
    clearance = StatedState(KIND_CLEARANCE, START, None, said_on=START)

    assert _facts(plan, [over]) is None
    assert _facts(plan, [_fever(START), clearance]) is None
    # The athlete's own session today: "rest days until yesterday" is no answer.
    assert _facts([_day(START, 0, "endurance", 30)]) is None


@pytest.mark.parametrize(
    ("message", "asks"),
    [
        ("Wie sieht mein Plan jetzt bis Ende nächster Woche aus?", True),
        ("What does my schedule look like?", True),
        ("Wie lange dauert so ein Fieber?", False),
        ("Der Plan passt so.", False),
    ],
)
def test_a_question_about_the_plan(message, asks):
    assert fever_plan.asks_about_plan(message) is asks


def test_the_later_days_are_named_only_when_there_are_some():
    assert _later_days_note([]) == "" and _later_days_note(None) == ""
    assert "2027-01-10" in _later_days_note([_day(START, 10, "recovery", 45)])


@pytest.mark.asyncio
async def test_the_coach_reads_the_days_after_the_coming_week(monkeypatch):
    """Asked for the end of next week, it had only seven days to answer from."""
    prompts: list[str] = []

    async def fake_chat(_provider, system_prompt, _messages, **_kwargs):
        prompts.append(system_prompt)
        return json.dumps({"response": "Ok.", "sources": []})

    monkeypatch.setattr(ai_service, "app_today", lambda timezone_name=None: START)
    monkeypatch.setattr(ai_service, "_chat_history", fake_chat)
    plan = [_day(START, offset, "endurance", 60) for offset in range(12)]

    await ai_service.ask_trainer("Und nächste Woche?", plan=plan, profile={})

    upcoming, later = prompts[0].split("After those, in outline", 1)
    assert "2027-01-06" in upcoming and "2027-01-07" not in upcoming
    assert "2027-01-07" in later and "2027-01-11" in later


# --- In the chat -------------------------------------------------------------


async def _athlete(client, auth_headers) -> str:
    user_id = decode_token(auth_headers["Authorization"].split()[1])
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
        await crud.upsert_training_plan(db, user_id, _plan(app_today()))
        await db.commit()
    return user_id


def _reply(mock_ai_service, *notes) -> None:
    """A reply that changes no day, built anew for every message."""
    mock_ai_service["ask_trainer"].side_effect = lambda *_a, **_k: {
        "response": "Ok.",
        "notes": list(notes),
    }


async def _ask(client, auth_headers, question: str) -> dict:
    response = await client.post(ASK, headers=auth_headers, json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()


async def _stored(user_id: str) -> list[dict]:
    async with TestSessionLocal() as db:
        return (await crud.get_training_plan(db, user_id)).plan


def _fever_notes(body: dict) -> list[str]:
    return [
        note["text"]
        for note in body.get("notes") or []
        if note["kind"] == reply_notes.FEVER_PLAN
    ]


@pytest.mark.asyncio
async def test_a_fever_said_in_chat_eases_the_days_after_and_says_so(
    client, auth_headers, mock_ai_service
):
    user_id = await _athlete(client, auth_headers)

    body = await _ask(client, auth_headers, FEVER)

    stored = await _stored(user_id)
    assert [planned_minutes(d) for d in stored] == [0, 0, 0, 45, 45, 75]
    [note] = _fever_notes(body)
    last_rest = app_today() + timedelta(days=9)
    first = app_today() + timedelta(days=10)
    assert f"{last_rest.day}.{last_rest.month}. Danach" in note
    assert f"{first.day}.{first.month}. (45 Min., locker)" in note
    # The screen gets the plan the hold wrote, though the coach changed nothing.
    assert [d["durationMinutes"] for d in body["updatedPlan"]] == [
        d["durationMinutes"] for d in stored
    ]


@pytest.mark.asyncio
async def test_the_note_comes_again_for_a_question_about_the_plan_only(
    client, auth_headers, mock_ai_service
):
    await _athlete(client, auth_headers)
    _reply(mock_ai_service)
    [first] = _fever_notes(await _ask(client, auth_headers, FEVER))

    assert _fever_notes(await _ask(client, auth_headers, "Danke dir.")) == []
    asked = await _ask(
        client, auth_headers, "Wie sieht mein Plan jetzt bis Ende nächster Woche aus?"
    )
    assert _fever_notes(asked) == [first]


@pytest.mark.asyncio
async def test_no_fever_no_note(client, auth_headers, mock_ai_service):
    await _athlete(client, auth_headers)

    body = await _ask(client, auth_headers, "Wie sieht mein Plan nächste Woche aus?")

    assert _fever_notes(body) == []
    assert body.get("updatedPlan") is None


@pytest.mark.asyncio
async def test_a_failed_read_costs_the_note_not_the_reply(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _athlete(client, auth_headers)

    async def broken(*_args, **_kwargs):
        raise RuntimeError("no read")

    monkeypatch.setattr(crud, "last_reply_note", broken)

    assert _fever_notes(await _ask(client, auth_headers, FEVER)) == []


@pytest.mark.asyncio
async def test_well_again_early_gives_the_later_sessions_back_whole(
    client, auth_headers, mock_ai_service
):
    """Well on the first day: three easy days, and what the way back had made
    short after them is as it was."""
    user_id = await _athlete(client, auth_headers)
    _reply(mock_ai_service)
    await _ask(client, auth_headers, FEVER)

    body = await _ask(client, auth_headers, "Ich bin wieder gesund.")

    stored = await _stored(user_id)
    assert [planned_minutes(d) for d in stored] == [0, 45, 82, 105, 75, 75]
    assert stored[1]["description"] == illness_guard.RETURN_DESCRIPTION
    assert stored[4]["workoutType"] == "tempo" and stored[4]["intervals"]
    assert _fever_notes(body) == []


@pytest.mark.asyncio
async def test_a_reply_that_says_the_plan_changed_is_right_when_the_app_changed_it(
    client, auth_headers, mock_ai_service
):
    await _athlete(client, auth_headers)
    _reply(
        mock_ai_service,
        reply_notes.note(reply_notes.UNCARRIED_CLAIM, "The plan has no change."),
    )

    def kinds(body):
        return [note["kind"] for note in body.get("notes") or []]

    assert reply_notes.UNCARRIED_CLAIM not in kinds(
        await _ask(client, auth_headers, FEVER)
    )
    # Nothing moved this time, so the claim is one again.
    assert reply_notes.UNCARRIED_CLAIM in kinds(
        await _ask(client, auth_headers, "Und jetzt?")
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["coach_chat", "nightly_maintenance", "generate"])
async def test_every_writer_keeps_the_way_back(client, source):
    today = app_today()
    user_id = await create_planned_user(f"way-back-{source}@example.com", [])
    async with TestSessionLocal() as db:
        await crud.record_state(db, user_id, _fever(today), today)
        await db.commit()
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        commit = await plan_pipeline.commit_plan(
            db, user, _plan(today), base_plan=[], source=source
        )
        await db.commit()

    after = [d for d in commit.plan if d["date"] >= _plan(today)[3]["date"]]
    window = [d for d in after if d["date"] <= _plan(today)[4]["date"]]
    assert all(planned_minutes(d) <= illness_guard.SHORT_MINUTES for d in window)
    assert not [d for d in window if d["workoutType"] in INTENSITY_TYPES]
