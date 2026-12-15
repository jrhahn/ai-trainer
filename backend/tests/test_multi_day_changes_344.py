"""A report that lasts is answered on every day it affects (ai-trainer-ops#344).

The owner's chats: a scratchy throat before a flight, a cold before a trip to
the mountains, a knee that stabs on twists. The coach changed today and left
the hard days after it, and twice it said "den Rest der Woche" or "die
nächsten Tage" over a one-day change. Two checks hold the reply to it: a span
it announces is carried, and every session up to its own ``affectedUntil`` is
changed or named.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest

from services import ai_service
from services.coach_schema import COACH_REPLY_SCHEMA
from services.dates import app_today
from services.prompts import ask_trainer_system

TODAY = date(2026, 12, 2)  # a Wednesday


def _day(offset: int, kind: str, minutes: int, **extra) -> dict:
    return {
        "date": (TODAY + timedelta(days=offset)).isoformat(),
        "workoutType": kind,
        "title": kind,
        "durationMinutes": minutes,
        **extra,
    }


PLAN = [
    _day(0, "recovery", 45),
    _day(1, "endurance", 90),
    _day(2, "intervals", 75),
    _day(3, "endurance", 150),
    _day(4, "rest", 0),
]


# --- a span announced over a one-day change ---------------------------------


@pytest.mark.parametrize(
    "text",
    [
        # The owner's chats, as the coach wrote them.
        "Damit du fit bist, lassen wir den Rest der Woche ebenfalls komplett "
        "ruhig und streichen die harten Einheiten.",
        "Ruh dich die nächsten Tage gut aus, damit die Nebenhöhlen ganz abheilen.",
        "Ich habe deine Pläne für die nächsten Tage aktualisiert: heute 7 Stunden.",
        "Bei Halsschmerzen solltest du heute und in den nächsten Tagen unbedingt "
        "das Training komplett ruhen lassen.",
        "Let's make sure your next few days are very easy.",
        "I've cleared the rest of the week for your recovery.",
        "Bis Sonntag bleibt alles ruhig.",
    ],
)
def test_a_span_of_rest_or_change_is_announced(text):
    assert ai_service._announced_span(text) == text.strip()[:160]


@pytest.mark.parametrize(
    "text",
    [
        # Found in the owner's replies over a one-day change, and none of them
        # announces one: a day ready for the week, a plan described.
        "Let's swap tomorrow's strength session for a full rest day to make sure "
        "your legs are fully recharged and ready for the rest of the week.",
        "Looking ahead, here's what your next few days shape up to be: Tomorrow, "
        "Friday, is a crucial full rest day.",
        "Eine bis zwei Stunden sind morgen machbar, aber lass uns die Zeit auf "
        "maximal 75 Minuten begrenzen und ganz locker bleiben, damit du den "
        "Schwung für die nächsten Tage behältst.",
        # A question or an offer announces nothing.
        "Soll ich die nächsten Tage ruhig lassen?",
        "Wenn du willst, lasse ich die nächsten Tage ruhig.",
        "Ruh dich heute gut aus.",
        "",
    ],
)
def test_no_span_is_announced(text):
    assert ai_service._announced_span(text) is None


# --- the days up to affectedUntil -------------------------------------------


def test_every_session_up_to_affected_until_is_changed_or_named():
    until = TODAY + timedelta(days=4)
    # Today changed; Thursday named; Friday and Saturday left without a word.
    left = ai_service._left_in_span(
        "Heute Ruhetag, und morgen fährst du höchstens locker.",
        [{"date": TODAY.isoformat()}],
        PLAN,
        TODAY,
        until,
    )
    assert left == (TODAY + timedelta(days=2), TODAY + timedelta(days=3))


def test_a_day_the_reply_names_counts_as_decided():
    left = ai_service._left_in_span(
        "Heute Ruhetag. Am Freitag bleiben die Intervalle, wenn du fieberfrei "
        "bist, und am Samstag entscheiden wir nach Gefühl.",
        [{"date": TODAY.isoformat()}, {"date": (TODAY + timedelta(1)).isoformat()}],
        PLAN,
        TODAY,
        TODAY + timedelta(days=3),
    )
    assert left == ()


def test_rest_done_and_out_of_sight_days_are_skipped():
    plan = [
        _day(1, "rest", 0),
        _day(2, "intervals", 75, completed=True),
        _day(9, "intervals", 75),  # beyond the days the coach can see
        {"date": "someday", "workoutType": "endurance", "durationMinutes": 60},
    ]
    assert ai_service._left_in_span("", [], plan, TODAY, TODAY + timedelta(10)) == ()


@pytest.mark.parametrize(
    "until", [None, TODAY - timedelta(days=1)], ids=["none", "past"]
)
def test_no_span_or_a_past_one_asks_nothing(until):
    assert ai_service._left_in_span("", [], PLAN, TODAY, until) == ()


def test_without_a_plan_or_today_nothing_is_checked():
    until = TODAY + timedelta(days=3)
    assert ai_service._left_in_span("", [], None, TODAY, until) == ()
    assert ai_service._left_in_span("", [], PLAN, None, until) == ()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-05", date(2026, 12, 5)),
        ("2026-12-05T00:00:00", date(2026, 12, 5)),
        ("", None),
        (None, None),
        ("next week", None),
    ],
)
def test_affected_until_is_read_as_a_date_or_none(value, expected):
    assert ai_service._affected_until_of({"affectedUntil": value}) == expected


# --- the contract ------------------------------------------------------------


def test_affected_until_is_stated_after_the_claims_and_before_the_updates():
    order = COACH_REPLY_SCHEMA["propertyOrdering"]
    assert order.index("claims") < order.index("affectedUntil")
    assert order.index("affectedUntil") < order.index("planUpdates")
    assert COACH_REPLY_SCHEMA["properties"]["affectedUntil"]["type"] == "STRING"
    assert "affectedUntil" not in COACH_REPLY_SCHEMA["required"]


def test_the_chat_prompt_asks_for_the_span():
    prompt = ask_trainer_system({}, TODAY.isoformat(), [], [], "", "", "", "")
    assert '"affectedUntil": when the athlete reports' in prompt
    assert "up to that date must fit it" in prompt


def test_the_rewrite_request_names_the_span_and_the_days_left():
    request = ai_service._rewrite_request(
        ai_service._Findings(
            [],
            [],
            [],
            False,
            span_claim="Ruh dich die nächsten Tage aus.",
            left_in_span=(TODAY + timedelta(days=2),),
        )
    )
    assert "announces a change over several days" in request
    assert "Friday 2026-12-04 still hold a session" in request


def test_the_findings_name_their_reasons():
    findings = ai_service._Findings(
        [], [], [], False, span_claim="x", left_in_span=(TODAY,)
    )
    assert findings
    assert findings.reason() == "span+left_in_span"


# --- through the chat --------------------------------------------------------


def _coach(*replies):
    calls: list = []

    async def chat(provider, system_prompt, messages, json_mode=False, **kwargs):
        calls.append(messages)
        return json.dumps(replies[len(calls) - 1])

    return chat, calls


def _rest_days_said(days: list[dict]) -> str:
    """A reply that names every day it changes, by its date."""
    return "Ruhetage jetzt am " + ", ".join(d["date"] for d in days) + "."


def _plan_from(today: date) -> list[dict]:
    return [
        {**day, "date": (today + timedelta(days=i)).isoformat()}
        for i, day in enumerate(PLAN)
    ]


@pytest.mark.asyncio
async def test_a_report_answered_on_one_day_is_written_again():
    today = app_today()
    plan = _plan_from(today)
    rest_today = {
        **plan[0],
        "workoutType": "rest",
        "title": "Ruhetag",
        "durationMinutes": 0,
    }
    first = {
        "response": "Heute ist jetzt ein Ruhetag, damit du dich auskurierst.",
        "claims": {"planChanged": True, "ftpChanged": False},
        "affectedUntil": (today + timedelta(days=3)).isoformat(),
        "planUpdates": [rest_today],
    }
    rest_more = [
        {**plan[i], "workoutType": "rest", "title": "Ruhetag", "durationMinutes": 0}
        for i in range(4)
    ]
    second = {
        **first,
        "response": _rest_days_said(plan[:4]),
        "planUpdates": rest_more,
    }
    chat, calls = _coach(first, second)

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Halskratzen und schlecht geschlafen, ich will nicht krank werden.",
            plan,
            {"name": "A"},
        )

    assert len(calls) == 2
    asked = calls[1][-1]["content"]
    assert "by your own affectedUntil" in asked
    assert "neither changes nor mentions" in asked
    assert {u["date"] for u in result["plan_updates"]} == {d["date"] for d in plan[:4]}


@pytest.mark.asyncio
async def test_a_report_answered_on_every_day_it_affects_is_kept():
    today = app_today()
    plan = _plan_from(today)
    rest = [
        {**plan[i], "workoutType": "rest", "title": "Ruhetag", "durationMinutes": 0}
        for i in range(4)
    ]
    reply = {
        "response": _rest_days_said(plan[:4]),
        "claims": {"planChanged": True, "ftpChanged": False},
        "affectedUntil": (today + timedelta(days=3)).isoformat(),
        "planUpdates": rest,
    }
    chat, calls = _coach(reply)

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        await ai_service.ask_trainer("Halskratzen.", plan, {"name": "A"})

    assert len(calls) == 1
