"""A local complaint is told apart from general fatigue (ai-trainer-ops#342).

A sore knee changes the sessions that load it and leaves the rest of the plan;
tiredness makes the whole plan lighter; "I don't feel right" is asked about.
The message is read by code, the coach gets one rule for the reply, the plan
prior names the efforts a local complaint changes, and the not-a-doctor line
for pain says when to get it seen.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select

import models
import services.ai_service as ai_service
from domain import complaint, medical_line
from domain.athlete_states import (
    KIND_INJURY,
    StatedState,
    denies_pain,
    extract_states,
    says_pain,
)
from services import plan_priors, reply_notes
from services.chat_capture import reported_pain
from services.dates import app_today
from services.prompts import coach_static_prefix
from tests.conftest import TestSessionLocal

from tests.test_illness_returns_387 import _ask, _fresh_reply, _kinds  # noqa: F401

MONDAY = date(2026, 11, 2)


# --- pain in one place, in the words people use -------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "Das Knie tut seit gestern weh.",
        "Meine Wade ist verhärtet.",
        "Die Wade zwickt.",
        "Wade zwickt seit gestern.",
        "Es zwickt im Knie.",
        "Es tut weh im Knie.",
        "Mein Rücken ist verspannt.",
        "Der Rücken schmerzt.",
        "Knie macht Probleme.",
        "Ich habe Probleme mit dem Knie.",
        "Meine Achillessehne ist gereizt.",
        "Meine Schulter tut weh.",
        "Der Fuß tut weh.",
        "Ich habe Wadenschmerzen.",
        "my calf is tight",
        "I have a tight calf.",
        "sore knee after the hike",
        "I have trouble with my knee.",
        "My ankle hurts.",
        # Small talk before it denies nothing (review of #1460).
        "No problem, my knee hurts.",
        "Keine Probleme, aber das Knie tut weh.",
        "No issues but my knee hurts.",
        "No problem with the plan, my knee hurts.",
        "No pain but my knee hurts.",
        "Der Plan passt, kein Problem, aber das Knie zwickt.",
        "My knee hurts no more than usual.",
    ],
)
def test_pain_in_one_place_is_captured(message):
    assert says_pain(message)
    assert extract_states(message, MONDAY) == [StatedState(KIND_INJURY, MONDAY, None)]


@pytest.mark.parametrize(
    "message",
    [
        "Meine Beine sind schwer.",
        "Die Beine tun weh.",
        "Die Wade ist nicht mehr verhärtet.",
        "Keine Probleme mit dem Knie.",
        "Ich gehe zu Fuß zur Arbeit.",
        "Die Kette macht Probleme.",
        "Mein Fuß ist eingeschlafen.",
        "Meine Schultern sind entspannt.",
        "Falls das Knie wehtut, was dann.",
        "My wife has a tight calf.",
        "Symptome oberhalb des Halses, the neck check.",
        # "back" as no body part (review of #1460).
        "I'm back from holiday, the legs are tight.",
        "Back to back sessions, the plan is tight.",
        "No problems with my knee anymore.",
        "My knee hurts no more.",
    ],
)
def test_no_local_pain_where_none_is_said(message):
    assert not says_pain(message)
    assert not any(s.kind == KIND_INJURY for s in extract_states(message, MONDAY))


@pytest.mark.parametrize(
    ("message", "denied"),
    [
        ("Das Knie tut nicht mehr weh.", True),
        ("No knee pain today.", True),
        ("Die Wade ist nicht mehr verhärtet.", True),
        ("Das Knie tut weh.", False),
        ("Alles gut.", False),
    ],
)
def test_a_pain_said_gone_is_denied(message, denied):
    assert denies_pain(message) is denied


# --- local, general or unclear ------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Mein Knie tut seit gestern weh, sonst fühle ich mich fit.", {"local"}),
        ("Meine Wade ist verhärtet.", {"local"}),
        ("Ich bin heute total müde.", {"general"}),
        ("Schwere Beine heute.", {"general"}),
        ("Ich hab schlecht geschlafen.", {"general"}),
        ("Null Motivation heute.", {"general"}),
        ("Seit einer Woche bin ich ständig müde.", {"general"}),
        ("My legs feel heavy and I slept badly.", {"general"}),
        ("I'm exhausted.", {"general"}),
        ("Muskelkater vom Wochenende.", {"general"}),
        ("Mein Rücken ist verspannt und ich bin müde.", {"local", "general"}),
        ("Ich fühl mich heute irgendwie nicht so.", {"unclear"}),
        ("Mir geht's heute irgendwie nicht so gut, alles zäh.", {"unclear"}),
        ("Bin heute neben der Spur.", {"unclear"}),
        # "Angeschlagen" is an illness already, with its own rules.
        ("Bin etwas angeschlagen.", set()),
        ("Irgendwas zwickt beim Treten.", {"unclear"}),
        ("Not feeling great today.", {"unclear"}),
        ("I feel a bit off.", {"unclear"}),
        # Nothing to classify.
        ("Was steht morgen an?", set()),
        ("Ich bin nicht müde, alles gut.", set()),
        ("Keine schweren Beine heute.", set()),
        ("Falls ich müde bin, was dann?", set()),
        # An illness or a warning sign has its own rules.
        ("Ich bin erkältet und müde.", set()),
        ("Ich habe Fieber.", set()),
        ("Mir ist schwindelig und ich habe Brustschmerzen.", set()),
        ("Ich habe Pfeiffer und fühle mich nicht so.", set()),
    ],
)
def test_the_message_is_read_as_local_general_or_unclear(message, expected):
    assert complaint.kinds(message, MONDAY) == frozenset(expected)


def test_a_local_rule_keeps_the_rest_of_the_plan():
    rule = complaint.prompt_rule(frozenset({complaint.LOCAL}))
    assert "local complaint" in rule
    assert "do not make the whole plan lighter" in rule
    assert "standing" in rule and "climbing" in rule
    assert "ask once" in rule
    assert "name no cause" in rule


def test_a_general_rule_makes_the_plan_lighter():
    rule = complaint.prompt_rule(frozenset({complaint.GENERAL}))
    assert "general fatigue" in rule
    assert "lighter overall" in rule
    assert "local complaint" not in rule


def test_both_say_which_does_what():
    rule = complaint.prompt_rule(frozenset({complaint.LOCAL, complaint.GENERAL}))
    assert "local complaint" in rule
    assert "lighter overall" in rule
    assert rule.endswith("the fatigue makes the whole plan lighter.")


def test_an_unclear_one_is_asked_about_not_guessed():
    rule = complaint.prompt_rule(frozenset({complaint.UNCLEAR}))
    assert "Do not guess" in rule
    assert "ask one short question" in rule
    assert "do not change the plan yet" in rule


def test_no_complaint_no_rule():
    assert complaint.prompt_rule(frozenset()) == ""


# --- the rule reaches the coach for this reply --------------------------------


async def _system_prompt(question: str) -> str:
    captured: list[str] = []

    async def fake_chat_history(provider, system_prompt, messages, **kwargs):
        captured.append(system_prompt)
        return json.dumps(
            {
                "response": "Ok.",
                "claims": {"planChanged": False, "ftpChanged": False},
            }
        )

    with patch.object(ai_service, "_chat_history", side_effect=fake_chat_history):
        await ai_service.ask_trainer(
            question=question,
            plan=[],
            profile={"name": "Test Rider", "currentFTP": 250},
            provider="gemini",
        )
    return captured[0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("question", "found"),
    [
        ("Mein Knie tut weh.", {complaint.LOCAL}),
        ("Ich bin heute total müde.", {complaint.GENERAL}),
        ("Ich fühl mich heute irgendwie nicht so.", {complaint.UNCLEAR}),
    ],
)
async def test_the_rule_is_in_the_prompt_outside_the_cached_prefix(question, found):
    prompt = await _system_prompt(question)
    rule = complaint.prompt_rule(frozenset(found))

    assert prompt.count(rule) == 1
    assert prompt.index(rule) >= len(coach_static_prefix())
    assert rule not in coach_static_prefix()


@pytest.mark.asyncio
async def test_a_plain_question_gets_no_complaint_rule():
    prompt = await _system_prompt("Was steht morgen an?")

    for found in ({complaint.LOCAL}, {complaint.GENERAL}, {complaint.UNCLEAR}):
        assert complaint.prompt_rule(frozenset(found)) not in prompt


# --- the plan prior: what a local complaint changes ---------------------------


def _day(offset: int, title: str, workout: str = "endurance", **fields) -> dict:
    return {
        "date": (MONDAY + timedelta(days=offset)).isoformat(),
        "workoutType": workout,
        "title": title,
        "durationMinutes": 60,
        **fields,
    }


def test_standing_and_hill_efforts_are_what_a_local_complaint_changes():
    pain = StatedState(KIND_INJURY, MONDAY, None, said_on=MONDAY)
    plan = [
        _day(1, "Hill repeats 6x3", "intervals"),
        _day(2, "Bergintervalle 5x4", "intervals"),
        _day(3, "Endurance", description="Sprints im Wiegetritt."),
        _day(4, "Endurance", keyFocusPoints=["Standing efforts on the climbs"]),
        # Seated threshold on the flat, and a denial: both stay.
        _day(5, "Threshold 3x12", "threshold"),
        _day(6, "Endurance", description="No standing efforts, stay seated."),
    ]

    [found] = [
        d
        for d in plan_priors.find_prior_departures(plan, MONDAY, states=[pain])
        if d.prior == plan_priors.PRIOR_INJURY
    ]

    assert [d.isoformat() for d in found.dates] == [
        "2026-11-03",
        "2026-11-04",
        "2026-11-05",
        "2026-11-06",
    ]
    assert "the other sessions stay as planned" in found.statement


@pytest.mark.parametrize(
    "title",
    [
        "Z2 endurance (replacing SFR)",
        "Grundlage, ersetzt die SFR",
        "Endurance rather than hill repeats",
        "Locker anstelle der Bergintervalle",
    ],
)
def test_a_session_that_replaces_the_efforts_is_none(title):
    """The coach's own replacement named what it replaced, and the prior read
    the name as the work (the runs of ai-trainer-ops#342)."""
    assert not plan_priors._torque_in(title)


@pytest.mark.parametrize(
    "title", ["SFR, replacing the easy ride", "Bergintervalle ersetzen die Grundlage"]
)
def test_a_replace_word_after_the_efforts_leaves_them(title):
    """The denial looks back from the work, never forward (review of #1460)."""
    assert plan_priors._torque_in(title)


def test_the_writer_hears_a_local_complaint_keeps_the_other_sessions():
    pain = StatedState(KIND_INJURY, MONDAY, None, said_on=MONDAY)

    section = plan_priors.athlete_states_section([pain], MONDAY)

    assert "local complaint, not general fatigue" in section
    assert "the other sessions stay as planned, intensity included" in section
    assert "name no cause" in section
    # Still no day made easy for it.
    assert plan_priors._covered_by_states([pain], MONDAY) == set()


def test_the_note_names_the_efforts():
    english, german = ai_service._PRIOR_NOTE_LABELS[plan_priors.PRIOR_INJURY]
    assert "standing or hill efforts" in english
    assert "Wiegetritt oder Bergintervalle" in german


# --- the not-a-doctor line for pain -------------------------------------------


@pytest.mark.parametrize("german", [True, False])
def test_the_pain_line_says_when_to_get_it_seen(german):
    line = medical_line.not_a_doctor(german, pain=True)
    general = medical_line.not_a_doctor(german)

    assert line != general
    # The same opening as every not-a-doctor line.
    assert line.startswith(general.split(":")[0])
    if german:
        for word in (
            "Hält der Schmerz an",
            "stechend",
            "schwillt",
            "schlimmer",
            "ärztlichen Rat",
        ):
            assert word in line
    else:
        for word in ("lasts", "sharp", "swells", "worse", "medical advice"):
            assert word in line


@pytest.mark.asyncio
async def test_pain_in_chat_gets_the_pain_line_once(
    client, auth_headers, mock_ai_service
):
    first = await _ask(client, auth_headers, "Mein Knie tut weh.", german=True)
    [note] = [n for n in first["notes"] if n["kind"] == reply_notes.NOT_A_DOCTOR_INJURY]
    assert note["text"] == medical_line.not_a_doctor(True, pain=True)

    again = await _ask(client, auth_headers, "Das Knie tut immer noch weh.")
    assert reply_notes.NOT_A_DOCTOR_INJURY not in _kinds(again)


@pytest.mark.asyncio
async def test_an_illness_keeps_the_general_line(client, auth_headers, mock_ai_service):
    body = await _ask(client, auth_headers, "Ich bin erkältet.", german=True)
    [note] = [n for n in body["notes"] if n["kind"] == reply_notes.NOT_A_DOCTOR_ILLNESS]
    assert note["text"] == medical_line.not_a_doctor(True)


# --- pain only the model heard ------------------------------------------------

# Words no pattern lists, on purpose: the model's reading is the only one.
UNKNOWN_PAIN = "Die Wade ist seit dem Lauf ganz zu."


def _reported(kind: str) -> dict:
    return {"kind": kind, "since": None, "until": None}


def test_the_model_s_pain_is_the_state_when_the_regex_found_none():
    assert reported_pain(_reported("pain"), UNKNOWN_PAIN, MONDAY) == StatedState(
        KIND_INJURY, MONDAY, None
    )


@pytest.mark.parametrize(
    ("reported", "message"),
    [
        (_reported("none"), UNKNOWN_PAIN),
        (_reported("ill"), UNKNOWN_PAIN),
        (None, UNKNOWN_PAIN),
        # The regex captured the pain already: its reading stands.
        (_reported("pain"), "Mein Knie tut weh."),
        # Gone, someone else's, an illness or a warning sign.
        (_reported("pain"), "Das Knie tut nicht mehr weh."),
        (_reported("pain"), "Meine Frau hat es im Rücken."),
        (_reported("pain"), "Falls es wieder zwickt, was dann?"),
        (_reported("pain"), "Ich bin erkältet."),
        (_reported("pain"), "Ich habe Brustschmerzen beim Anstieg."),
    ],
)
def test_no_pain_from_the_model_where_the_message_decides(reported, message):
    assert reported_pain(reported, message, MONDAY) is None


@pytest.mark.asyncio
async def test_pain_only_the_model_heard_is_stored_with_its_line_and_no_hold(
    client, auth_headers, mock_ai_service
):
    mock_ai_service["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Dann lassen wir die Bergintervalle weg.",
        "plan_updates": None,
        "reported_state": _reported("pain"),
    }

    body = await _ask(client, auth_headers, UNKNOWN_PAIN, german=True)

    today = app_today().isoformat()
    [chip] = body["capturedStates"]
    assert chip["label"] == f"Pain since {today}: no big-gear or low-cadence work"
    [note] = [n for n in body["notes"] if n["kind"] == reply_notes.NOT_A_DOCTOR_INJURY]
    assert note["text"] == medical_line.not_a_doctor(True, pain=True)
    # A prior, not a hold: nothing in the plan was written for it.
    assert body.get("updatedPlan") is None
    async with TestSessionLocal() as db:
        [row] = (await db.scalars(select(models.AthleteState))).all()
    assert (row.kind, row.starts_on, row.ends_on) == (KIND_INJURY, today, None)


@pytest.mark.asyncio
async def test_a_failed_pain_write_costs_the_state_not_the_reply(
    client, auth_headers, mock_ai_service, monkeypatch
):
    import crud

    async def record_state(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(crud, "record_state", record_state)
    mock_ai_service["ask_trainer"].side_effect = lambda *args, **kwargs: {
        "response": "Ok.",
        "plan_updates": None,
        "reported_state": _reported("pain"),
    }

    body = await _ask(client, auth_headers, UNKNOWN_PAIN)

    assert body["capturedStates"] == []
    assert reply_notes.NOT_A_DOCTOR_INJURY not in _kinds(body)
