"""Returns after illness, and the not-a-doctor line (ai-trainer-ops#387).

The owner's yes of 2026-12-20 to three proposals of the evidence review, and
one rule of his own:

1. Glandular fever (Pfeiffer, mononucleosis, EBV) is its own state: no hard
   training for about a month from the first symptoms, and a doctor's OK
   before it comes back (AMSSM 2023).
2. After a fever of 7 days or more, a graded build-up of at least two weeks,
   labelled as the heuristic it is (``test_fever_no_riding_338`` holds the
   windows).
3. Back from a fever, the warning signs to stop and see a doctor for.
4. On every health topic, one short line: the coach is no doctor, health
   questions go to one. Once per topic, not in every message.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import update

import crud
import models
from auth import decode_token
from domain import athlete_states, medical_line
from domain.athlete_states import (
    KIND_FEVER,
    KIND_ILL,
    KIND_MONO,
    KIND_TIRED,
    MONO_HOLD_DAYS,
    StatedState,
    effective_end,
    extract_states,
    return_days,
)
from domain.plan_day import planned_minutes
from services import (
    chat_capture,
    clearance_hold,
    illness_guard,
    plan_priors,
    plan_translations,
    reply_notes,
)
from services.dates import app_today
from services.plan_priors import (
    PRIOR_MONO,
    PRIOR_REDUCED_DAY,
    athlete_states_section,
    find_prior_departures,
)
from tests.conftest import TestSessionLocal

ASK = "/api/v1/ai/ask-trainer"
MONDAY = date(2026, 10, 12)


def _hard(start: date, offset: int) -> dict:
    return {
        "date": (start + timedelta(days=offset)).isoformat(),
        "workoutType": "vo2max",
        "title": "VO2 max 5x4",
        "description": "5x4 min hard.",
        "durationMinutes": 75,
        "intervals": [{"duration": 240, "power": 300, "rest": 240}],
        "keyFocusPoints": ["Go hard on every rep"],
    }


def _easy(start: date, offset: int) -> dict:
    return {
        "date": (start + timedelta(days=offset)).isoformat(),
        "workoutType": "endurance",
        "title": "Steady Z2",
        "description": "Easy and steady.",
        "durationMinutes": 90,
    }


def _mono(start: date = MONDAY, end: date | None = None) -> StatedState:
    return StatedState(KIND_MONO, start, end, said_on=start)


# --- Glandular fever: recognised by its names, and only as the athlete's own --


@pytest.mark.parametrize(
    "message",
    [
        "Ich habe Pfeiffer.",
        "Ich habe Pfeiffersches Drüsenfieber.",
        "Mein Arzt sagt, ich habe Pfeiffer.",
        "Der Arzt vermutet Pfeiffer.",
        "Verdacht auf Pfeiffer, ich bin total platt.",
        "Ich habe eine Mononukleose.",
        "I have glandular fever.",
        "I've got mono.",
        "Diagnosed with mononucleosis.",
        "EBV positiv, sagt die Ärztin.",
        "Ich habe eine EBV-Infektion.",
        # A negative test in another clause is not this one (review of #1434).
        "Ich habe Pfeiffer, mein Bruder war negativ.",
    ],
)
def test_glandular_fever_is_recognised_by_its_names(message):
    kinds = [state.kind for state in extract_states(message, MONDAY)]

    assert KIND_MONO in kinds


@pytest.mark.parametrize(
    "message",
    [
        # Pfeiffer is a surname, mono is sound.
        "Ich habe Pfeiffer angerufen.",
        "Ich habe heute Pfeiffer getroffen.",
        "Ich habe mit Pfeiffer eine Runde gedreht.",
        "Michelle Pfeiffer ist toll.",
        "I have mono speakers in the garage.",
        # Denied, ruled out, someone else's, hypothetical, long ago, a test.
        "Ich habe kein Pfeiffer.",
        "Der Pfeiffer-Test war negativ.",
        "Mono was ruled out.",
        "Meine Tochter hat Pfeiffer.",
        "Mein Freund hat Pfeiffer, ich hoffe ich bekomme es nicht.",
        "Falls ich Pfeiffer habe, was dann?",
        "Ich hatte 2015 Pfeiffer.",
        "I had mono last year.",
        "EBV-Test morgen.",
        # A question is no statement.
        "Habe ich Pfeiffer?",
        "Kann man mit Pfeiffer Rad fahren?",
    ],
)
def test_glandular_fever_is_not_read_where_it_is_not_the_athlete_s(message):
    kinds = [state.kind for state in extract_states(message, MONDAY)]

    assert KIND_MONO not in kinds


def test_glandular_fever_starts_when_the_athlete_says():
    [state] = extract_states("Ich habe seit einer Woche Pfeiffer.", MONDAY)
    assert state.starts_on == MONDAY - timedelta(days=7)
    [state] = extract_states("Ich habe seit gestern Pfeiffer.", MONDAY)
    assert state.starts_on == MONDAY - timedelta(days=1)
    [state] = extract_states("Ich habe Pfeiffer.", MONDAY)
    assert (state.starts_on, state.ends_on) == (MONDAY, None)


def test_glandular_fever_and_a_fever_are_two_states():
    kinds = [s.kind for s in extract_states("Ich habe Pfeiffer und Fieber.", MONDAY)]

    assert sorted(kinds) == [KIND_FEVER, KIND_MONO]


def test_the_month_runs_from_the_first_symptoms_not_the_last_mention():
    said_later = StatedState(KIND_MONO, MONDAY, None, said_on=MONDAY + timedelta(20))

    assert MONO_HOLD_DAYS == 28
    assert effective_end(said_later) == MONDAY + timedelta(days=27)
    # A doctor's OK ends it on its day.
    cleared = _mono(MONDAY, MONDAY + timedelta(days=9))
    assert effective_end(cleared) == MONDAY + timedelta(days=9)
    assert return_days(KIND_MONO, MONDAY, None) == 0
    assert not athlete_states.is_ill(KIND_MONO)


def test_the_chip_names_the_month_and_the_doctor_s_ok():
    label = athlete_states.label(KIND_MONO, MONDAY, None)

    assert label == (
        "Glandular fever since 2026-10-12: no hard training until 2026-11-08 "
        "and a doctor's OK"
    )


# --- The guard: hard sessions become easy for the month ------------------------


def test_glandular_fever_turns_hard_sessions_easy_for_the_month():
    plan = [_hard(MONDAY, 0), _easy(MONDAY, 1), _hard(MONDAY, 27), _hard(MONDAY, 28)]

    guarded, reasons = illness_guard.guard(plan, [_mono()], today=MONDAY, done=set())

    first, steady, last_held, after = guarded
    assert first["workoutType"] == "recovery"
    assert first["description"] == illness_guard.MONO_DESCRIPTION
    assert first["keyFocusPoints"] == list(illness_guard.MONO_FOCUS)
    assert "doctor's OK" in illness_guard.MONO_DESCRIPTION
    assert planned_minutes(first) == 75 and not first.get("intervals")
    # Easy stays, and so does the day after the month.
    assert steady is plan[1]
    assert last_held["workoutType"] == "recovery"
    assert after is plan[3]
    assert set(reasons.values()) == {illness_guard.MONO_DESCRIPTION}


def test_a_fever_in_glandular_fever_still_rests_the_day():
    guarded, _ = illness_guard.guard(
        [_hard(MONDAY, 0)],
        [_mono(), StatedState(KIND_FEVER, MONDAY, None, said_on=MONDAY)],
        today=MONDAY,
        done=set(),
    )

    assert planned_minutes(guarded[0]) == 0
    assert guarded[0]["description"] == illness_guard.FEVER_REASON


def test_a_doctor_s_ok_ends_the_guard():
    cleared = _mono(MONDAY - timedelta(days=10), MONDAY - timedelta(days=1))

    guarded, reasons = illness_guard.guard(
        [_hard(MONDAY, 0)], [cleared], today=MONDAY, done=set()
    )

    assert guarded[0]["workoutType"] == "vo2max" and reasons == {}


# --- The prior: its own label, consensus --------------------------------------


def test_glandular_fever_is_a_prior_of_its_own_and_no_bad_day():
    findings = find_prior_departures(
        [_hard(MONDAY, 3), _hard(MONDAY, 30)], MONDAY, states=[_mono()]
    )

    assert [f.prior for f in findings] == [PRIOR_MONO]
    assert findings[0].evidence == "expert consensus"
    assert findings[0].dates == (MONDAY + timedelta(days=3),)
    assert "doctor" in findings[0].statement
    assert PRIOR_REDUCED_DAY not in {f.prior for f in findings}
    assert PRIOR_MONO in plan_priors.STATE_PRIORS


def test_the_writer_hears_the_month_and_the_doctor_s_ok():
    section = athlete_states_section([_mono()], MONDAY)

    assert "Glandular fever" in section
    assert "2026-11-08" in section
    assert "doctor's OK" in section
    assert "you are not a doctor" in section


# --- The writer's words on health ---------------------------------------------


@pytest.mark.parametrize("kind", [KIND_ILL, KIND_FEVER, KIND_MONO, "clearance"])
def test_every_health_state_tells_the_coach_it_is_no_doctor(kind):
    section = athlete_states_section([StatedState(kind, MONDAY, None, MONDAY)], MONDAY)

    assert "you are not a doctor" in section
    assert "never as a diagnosis or a treatment" in section


def test_a_tired_athlete_hears_nothing_about_doctors():
    section = athlete_states_section(
        [StatedState(KIND_TIRED, MONDAY, MONDAY + timedelta(days=2), MONDAY)], MONDAY
    )

    assert section and "doctor" not in section


def test_the_warning_signs_are_named_back_from_a_fever_not_during_it():
    over = StatedState(
        KIND_FEVER, MONDAY - timedelta(days=3), MONDAY - timedelta(days=1), MONDAY
    )
    still = StatedState(KIND_FEVER, MONDAY, None, MONDAY)
    cold_over = StatedState(
        KIND_ILL, MONDAY - timedelta(days=3), MONDAY - timedelta(days=1), MONDAY
    )

    back = athlete_states_section([over], MONDAY)
    assert "chest pain" in back and "irregular heartbeat" in back
    assert "breathlessness" in back
    assert "irregular heartbeat" not in athlete_states_section([still], MONDAY)
    assert "irregular heartbeat" not in athlete_states_section([cold_over], MONDAY)


# --- Fixed words on the held days ---------------------------------------------


def test_every_held_day_carries_the_not_a_doctor_line():
    assert medical_line.FOCUS in illness_guard.FEVER_FOCUS
    assert medical_line.FOCUS in illness_guard.EASY_FOCUS
    assert medical_line.FOCUS in illness_guard.MONO_FOCUS
    assert medical_line.FOCUS in clearance_hold.FOCUS


def test_the_new_fixed_words_have_their_german():
    german = plan_translations.FIXED["de"]

    for text in (
        medical_line.FOCUS,
        illness_guard.MONO_DESCRIPTION,
        *illness_guard.MONO_FOCUS,
        *illness_guard.FEVER_FOCUS,
        *clearance_hold.FOCUS,
    ):
        assert german.get(text), text
    assert german[medical_line.FOCUS].startswith("Kein ärztlicher Rat")


def test_the_line_is_short_and_says_what_it_must_in_both_languages():
    for german in (True, False):
        line = medical_line.not_a_doctor(german)
        assert len(line) <= 170
    assert medical_line.not_a_doctor(True).startswith("Ich bin kein Arzt")
    assert "ärztlichen Rat" in medical_line.not_a_doctor(True)
    assert "keine Diagnose" in medical_line.not_a_doctor(True)
    assert medical_line.not_a_doctor(False).startswith("I'm not a doctor")
    assert "medical advice" in medical_line.not_a_doctor(False)
    for german in (True, False):
        signs = medical_line.fever_return(german)
        assert ("Brustschmerz" if german else "chest pain") in signs
        assert ("Herzstolpern" if german else "irregular heartbeat") in signs
        assert ("Atemnot" if german else "breathlessness") in signs


# --- Which message raises which topic -----------------------------------------


@pytest.mark.parametrize(
    ("message", "kind"),
    [
        ("Ich habe Brustschmerzen beim Bergauffahren.", "not_a_doctor_warning"),
        ("Mein Arzt hat grünes Licht gegeben.", "not_a_doctor_warning"),
        ("Ich bin erkältet.", "not_a_doctor_illness"),
        ("Ich habe Fieber.", "not_a_doctor_illness"),
        ("Ich habe Pfeiffer.", "not_a_doctor_illness"),
        ("Ich hatte letzte Woche Grippe.", "not_a_doctor_illness"),
        ("Mein Knie tut weh.", "not_a_doctor_injury"),
        # A warning sign outranks the illness it comes with.
        ("Ich habe Fieber und Herzrasen.", "not_a_doctor_warning"),
        ("Können wir die Intervalle auf Donnerstag legen?", None),
        ("Ich bin seit einer Woche müde.", None),
    ],
)
def test_the_topic_of_a_message(message, kind):
    assert chat_capture.health_topic(message, MONDAY) == kind
    if kind:
        assert kind in reply_notes.NOT_A_DOCTOR_KINDS


# --- In the chat --------------------------------------------------------------


def _user_id(auth_headers) -> str:
    return decode_token(auth_headers["Authorization"].split(" ", 1)[1])


@pytest.fixture(autouse=True)
def _fresh_reply(request):
    """A new reply per call: the route writes its notes into the reply it is
    handed, and a shared one carried them into the next answer."""
    if "mock_ai_service" not in request.fixturenames:
        return
    mock = request.getfixturevalue("mock_ai_service")
    mock["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Ok.",
        "plan_updates": None,
    }


async def _ask(client, auth_headers, question: str, german: bool = False) -> dict:
    headers = {**auth_headers, "X-App-Language": "de"} if german else auth_headers
    response = await client.post(ASK, headers=headers, json={"question": question})
    assert response.status_code == 200
    return response.json()


def _kinds(body: dict) -> list[str]:
    return [note["kind"] for note in body.get("notes") or []]


def _text(body: dict, kind: str) -> str:
    [text] = [note["text"] for note in body["notes"] if note["kind"] == kind]
    return text


@pytest.mark.asyncio
async def test_glandular_fever_in_chat_eases_the_plan_and_says_why(
    client, auth_headers, mock_ai_service
):
    today = app_today()
    user_id = _user_id(auth_headers)
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(
            db, user_id, [_hard(today, 2), _hard(today, 40)]
        )
        await db.commit()

    body = await _ask(client, auth_headers, "Ich habe Pfeiffer.", german=True)

    assert _kinds(body)[:2] == [reply_notes.MONO_DOCTOR, "not_a_doctor_illness"]
    assert "etwa einen Monat" in _text(body, reply_notes.MONO_DOCTOR)
    assert "Okay deiner Ärztin oder deines Arztes" in _text(
        body, reply_notes.MONO_DOCTOR
    )
    assert _text(body, "not_a_doctor_illness") == medical_line.not_a_doctor(True)
    [chip] = body["capturedStates"]
    assert chip["label"].startswith("Glandular fever since")
    async with TestSessionLocal() as db:
        soon, later = (await crud.get_training_plan(db, user_id)).plan
    assert soon["workoutType"] == "recovery"
    assert soon["description"] == illness_guard.MONO_DESCRIPTION
    assert later["workoutType"] == "vo2max"

    # Said again: one state, and neither note again.
    again = await _ask(client, auth_headers, "Ich habe immer noch Pfeiffer.")
    assert reply_notes.MONO_DOCTOR not in _kinds(again)
    assert "not_a_doctor_illness" not in _kinds(again)
    async with TestSessionLocal() as db:
        states = await crud.list_relevant_states(db, user_id, today)
    assert [s.kind for s in states] == [KIND_MONO]


@pytest.mark.asyncio
async def test_well_again_does_not_end_glandular_fever_a_doctor_s_ok_does(
    client, auth_headers, mock_ai_service
):
    today = app_today()
    user_id = _user_id(auth_headers)
    await _ask(client, auth_headers, "Ich habe Pfeiffer.")

    await _ask(client, auth_headers, "Bin wieder gesund.")
    async with TestSessionLocal() as db:
        [state] = await crud.list_relevant_states(db, user_id, today)
    assert (state.kind, state.ends_on) == (KIND_MONO, None)

    body = await _ask(client, auth_headers, "Mein Arzt hat grünes Licht gegeben.")
    assert {chip["label"] for chip in body["capturedStates"]} == {
        athlete_states.mono_cleared_label()
    }
    async with TestSessionLocal() as db:
        [state] = await crud.list_relevant_states(db, user_id, today)
    # Ended: the guard and the prior release it at once.
    assert state.kind == KIND_MONO and state.ends_on is not None
    assert illness_guard.mono_dates([state], today) == set()


@pytest.mark.asyncio
async def test_back_from_a_fever_the_reply_names_the_warning_signs(
    client, auth_headers, mock_ai_service
):
    body = await _ask(
        client,
        auth_headers,
        "Ich hatte letzte Woche Grippe, jetzt geht es wieder.",
        german=True,
    )

    assert reply_notes.FEVER_RETURN_SIGNS in _kinds(body)
    assert _text(body, reply_notes.FEVER_RETURN_SIGNS) == medical_line.fever_return(
        True
    )
    assert "not_a_doctor_illness" in _kinds(body)
    # The line comes after the health note it frames.
    kinds = _kinds(body)
    assert kinds.index("not_a_doctor_illness") > kinds.index(
        reply_notes.FEVER_RETURN_SIGNS
    )


@pytest.mark.asyncio
async def test_well_again_after_a_fever_names_the_warning_signs(
    client, auth_headers, mock_ai_service
):
    await _ask(client, auth_headers, "I have a fever.")

    body = await _ask(client, auth_headers, "I'm fever-free since yesterday.")

    assert reply_notes.FEVER_RETURN_SIGNS in _kinds(body)


@pytest.mark.asyncio
async def test_a_cold_that_is_over_names_no_heart_signs(
    client, auth_headers, mock_ai_service
):
    await _ask(client, auth_headers, "Ich bin erkältet.")

    body = await _ask(client, auth_headers, "Bin wieder gesund.")

    assert reply_notes.FEVER_RETURN_SIGNS not in _kinds(body)


@pytest.mark.asyncio
async def test_the_line_comes_once_per_topic_and_again_for_a_new_one(
    client, auth_headers, mock_ai_service
):
    first = await _ask(client, auth_headers, "Ich bin erkältet.", german=True)
    again = await _ask(client, auth_headers, "Immer noch erkältet, ich bin krank.")
    knee = await _ask(client, auth_headers, "Mein Knie tut weh.")
    warning = await _ask(client, auth_headers, "Ich habe Herzrasen beim Fahren.")
    plain = await _ask(client, auth_headers, "Wie sieht die Woche aus?")

    assert _kinds(first).count("not_a_doctor_illness") == 1
    assert _text(first, "not_a_doctor_illness").startswith("Ich bin kein Arzt")
    assert not set(_kinds(again)) & reply_notes.NOT_A_DOCTOR_KINDS
    assert "not_a_doctor_injury" in _kinds(knee)
    assert "not_a_doctor_warning" in _kinds(warning)
    # The red flag's own notes first, the emergency line leading, then the line.
    assert _kinds(warning)[:2] == ["red_flag_emergency", "red_flag"]
    assert not set(_kinds(plain)) & reply_notes.NOT_A_DOCTOR_KINDS
    # One line per reply at most.
    for body in (first, again, knee, warning, plain):
        assert len(set(_kinds(body)) & reply_notes.NOT_A_DOCTOR_KINDS) <= 1


@pytest.mark.asyncio
async def test_the_line_comes_back_after_a_week(client, auth_headers, mock_ai_service):
    user_id = _user_id(auth_headers)
    await _ask(client, auth_headers, "I have a cold.")
    async with TestSessionLocal() as db:
        await db.execute(
            update(models.ChatMessage)
            .where(models.ChatMessage.user_id == user_id)
            .values(
                created_at=datetime.now(timezone.utc)
                - timedelta(days=chat_capture.NOT_A_DOCTOR_REPEAT_DAYS + 1)
            )
        )
        await db.commit()

    body = await _ask(client, auth_headers, "I have a cold again.")

    assert "not_a_doctor_illness" in _kinds(body)
    assert _text(body, "not_a_doctor_illness") == medical_line.not_a_doctor(False)


def test_after_the_doctor_s_ok_no_finding_and_a_gradual_build_up():
    cleared = _mono(MONDAY - timedelta(days=10), MONDAY - timedelta(days=1))

    assert find_prior_departures([_hard(MONDAY, 0)], MONDAY, states=[cleared]) == []
    section = athlete_states_section([cleared], MONDAY)
    assert "a doctor has cleared them" in section
    assert "Less to give" not in section


@pytest.mark.asyncio
async def test_glandular_fever_said_again_with_an_earlier_start_moves_it_back(
    auth_headers,
):
    user_id = _user_id(auth_headers)
    today = app_today()
    async with TestSessionLocal() as db:
        first = await crud.record_state(db, user_id, _mono(today), today)
        again = await crud.record_state(
            db, user_id, _mono(today - timedelta(days=5)), today
        )
        later = await crud.record_state(
            db, user_id, _mono(today - timedelta(days=1)), today
        )
        await db.commit()

    assert first.id == again.id == later.id
    assert later.starts_on == (today - timedelta(days=5)).isoformat()


@pytest.mark.asyncio
async def test_a_doctor_s_word_on_the_heart_leaves_glandular_fever_held(
    client, auth_headers, mock_ai_service
):
    """Cleared for the warning sign, still the month for glandular fever; a
    doctor's word that names it ends it (review of #1434)."""
    user_id = _user_id(auth_headers)
    today = app_today()
    await _ask(client, auth_headers, "Ich habe Pfeiffer.")
    await _ask(client, auth_headers, "Ich habe Herzrasen beim Fahren.")

    await _ask(
        client,
        auth_headers,
        "Der Kardiologe hat alles abgeklärt, alles in Ordnung.",
    )
    async with TestSessionLocal() as db:
        states = {
            s.kind: s for s in await crud.list_relevant_states(db, user_id, today)
        }
    assert states[KIND_MONO].ends_on is None
    assert states["clearance"].ends_on is not None

    await _ask(
        client,
        auth_headers,
        "Mein Arzt sagt, der Pfeiffer ist durch, alles in Ordnung.",
    )
    async with TestSessionLocal() as db:
        states = {
            s.kind: s for s in await crud.list_relevant_states(db, user_id, today)
        }
    assert states[KIND_MONO].ends_on is not None


@pytest.mark.asyncio
async def test_the_warning_signs_come_once_in_a_week(
    client, auth_headers, mock_ai_service
):
    first = await _ask(client, auth_headers, "Ich hatte letzte Woche Grippe.")
    again = await _ask(client, auth_headers, "Ich hatte letzte Woche Grippe, ja.")

    assert reply_notes.FEVER_RETURN_SIGNS in _kinds(first)
    assert reply_notes.FEVER_RETURN_SIGNS not in _kinds(again)
