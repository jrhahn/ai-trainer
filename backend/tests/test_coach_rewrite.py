"""A coach reply held to the checks rather than only reported (ai-trainer-ops#87).

The owner's yes to #81 Q26: a reply stating a number the context cannot explain,
or a plan change that breaks a hard planning prior, is written once more with the
finding in the prompt. What survives the rewrite reaches the athlete with a note.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from functools import partial
from unittest.mock import patch

import pytest

from services import ai_service, plan_pipeline, plan_priors
from domain import athlete_states, untrusted_text
from services.llm import AIProviderError, AIRateLimitError
from tests.conftest import notes_text

PROFILE = {"name": "Test Rider", "weeklyHours": 8, "fitnessLevel": "intermediate"}
PLAN = [
    {
        "date": "2026-04-16",
        "workoutType": "endurance",
        "title": "Endurance Ride",
        "description": "Steady ride",
        "durationMinutes": 60,
    }
]
# No context holds this number, and none composes to it.
INVENTED = "98765"
BACK_TO_BACK = plan_priors.PriorDeparture(
    plan_priors.PRIOR_BACK_TO_BACK,
    plan_priors.EVIDENCE_HEURISTIC,
    "Intensity on consecutive days: 2026-04-16 and 2026-04-17.",
    (date(2026, 4, 16), date(2026, 4, 17)),
)
INTERVALS = {
    "date": "2026-04-16",
    "workoutType": "intervals",
    "title": "VO2",
    "description": "5x4",
}
EASY = {
    "date": "2026-04-16",
    "workoutType": "endurance",
    "title": "Easy",
    "description": "Z2",
}


def _coach(*replies):
    """A coach that gives ``replies`` in turn; records the messages of each call."""
    calls: list[list[dict]] = []

    async def chat(provider, system_prompt, messages, json_mode=False, **kwargs):
        calls.append(messages)
        reply = replies[len(calls) - 1]
        if isinstance(reply, Exception):
            raise reply
        return json.dumps(reply)

    return chat, calls


def _breaks_on_intervals(updates):
    return (
        [BACK_TO_BACK]
        if any(u.get("workoutType") == "intervals" for u in updates)
        else []
    )


async def _ask(chat, question="How does my week look?", **kwargs):
    with patch.object(ai_service, "_chat_history", side_effect=chat):
        return await ai_service.ask_trainer(question, PLAN, PROFILE, **kwargs)


@pytest.mark.asyncio
async def test_a_clean_reply_is_not_written_twice():
    chat, calls = _coach({"response": "Ride steady today.", "planUpdates": []})

    result = await _ask(chat, prior_check=_breaks_on_intervals)

    assert len(calls) == 1
    assert "rewritten" not in result


@pytest.mark.asyncio
async def test_an_invented_number_costs_one_rewrite():
    chat, calls = _coach(
        {"response": f"Your threshold is {INVENTED} W.", "planUpdates": []},
        {"response": "Your threshold looks steady.", "planUpdates": []},
    )

    result = await _ask(chat)

    assert len(calls) == 2
    assert INVENTED in calls[1][-1]["content"]
    assert result["response"] == "Your threshold looks steady."
    assert result["rewritten"] is True


@pytest.mark.asyncio
async def test_a_number_that_survives_the_rewrite_reaches_the_athlete_with_a_note():
    chat, _calls = _coach(
        {"response": f"Your threshold is {INVENTED} W.", "planUpdates": []},
        {"response": f"Still {INVENTED} W.", "planUpdates": []},
    )

    result = await _ask(chat, question="Wie ist meine Schwelle gerade?")

    assert result["response"].startswith(f"Still {INVENTED} W.")
    assert notes_text(result).endswith(
        f"{INVENTED} in dieser Antwort ließ sich nicht aus deinen Daten ableiten."
    )


@pytest.mark.asyncio
async def test_a_duration_the_reply_s_own_plan_change_sets_is_explained():
    """A prescription, not an invention (ai-trainer-ops#103 Q31, the owner's (a)).
    The scenario run of 2026-10-16 got "Hinweis: 75 …" for exactly this."""
    found = []
    real = ai_service.output_audit.report

    def report(text, context=None, *, surface):
        findings = real(text, context, surface=surface)
        found.extend(findings)
        return findings

    chat, calls = _coach(
        {
            "response": "Heute 75 Minuten locker, also 1,25 Stunden.",
            "planUpdates": [{**EASY, "durationMinutes": 75}],
        }
    )

    with patch.object(ai_service.output_audit, "report", report):
        result = await _ask(chat, question="Passt der Plan heute?")

    assert len(calls) == 1
    assert result["notes"] == []
    assert found == []


@pytest.mark.asyncio
async def test_the_same_duration_without_a_plan_change_is_still_a_finding():
    reply = {"response": "Fahr heute 75 Minuten locker.", "planUpdates": []}
    chat, calls = _coach(reply, reply)

    result = await _ask(chat, question="Passt der Plan heute?")

    assert len(calls) == 2
    assert notes_text(result).endswith(
        "75 in dieser Antwort ließ sich nicht aus deinen Daten ableiten."
    )


@pytest.mark.asyncio
async def test_a_plan_change_breaking_a_hard_prior_costs_one_rewrite():
    chat, calls = _coach(
        {"response": "Intervals today.", "planUpdates": [INTERVALS]},
        {"response": "An easy ride today.", "planUpdates": [EASY]},
    )

    result = await _ask(chat, prior_check=_breaks_on_intervals)

    assert len(calls) == 2
    assert BACK_TO_BACK.statement in calls[1][-1]["content"]
    assert result["plan_updates"] == [EASY]
    assert result["notes"] == []


@pytest.mark.asyncio
async def test_a_departure_that_survives_is_named_in_the_athletes_language():
    chat, _calls = _coach(
        {"response": "Intervalle heute.", "planUpdates": [INTERVALS]},
        {"response": "Bleibt bei Intervallen.", "planUpdates": [INTERVALS]},
    )

    result = await _ask(
        chat,
        question="Kann ich heute Intervalle fahren?",
        prior_check=_breaks_on_intervals,
    )

    assert notes_text(result).endswith(
        "Diese Planänderung weicht von einer Planungsregel ab: "
        "zwei harte Tage hintereinander."
    )


@pytest.mark.asyncio
async def test_a_failed_rewrite_keeps_the_first_reply_and_says_what_is_wrong():
    chat, _calls = _coach(
        {"response": "Intervals today.", "planUpdates": [INTERVALS]},
        AIRateLimitError("busy"),
    )

    result = await _ask(chat, prior_check=_breaks_on_intervals)

    assert result["plan_updates"] == [INTERVALS]
    assert notes_text(result).endswith(
        "This plan change departs from a planning rule: two hard days in a row."
    )


@pytest.mark.asyncio
async def test_an_unreadable_rewrite_keeps_the_first_reply_too():
    chat, _calls = _coach(
        {"response": f"Your threshold is {INVENTED} W.", "planUpdates": []},
        ai_service.AIResponseFormatError("no reply"),
    )

    result = await _ask(chat)

    assert result["response"].startswith(f"Your threshold is {INVENTED} W.")
    assert notes_text(result).endswith("could not be traced to your data.")


@pytest.mark.asyncio
async def test_a_rewrite_the_provider_fails_keeps_the_first_reply_too():
    """A 5xx or a timeout on the rewrite ended in a 502 after two billed calls
    (ai-trainer-ops#120)."""
    chat, calls = _coach(
        {"response": f"Your threshold is {INVENTED} W.", "planUpdates": []},
        AIProviderError(key_refused=False, provider="gemini"),
    )

    result = await _ask(chat)

    assert len(calls) == 2
    assert result["response"].startswith(f"Your threshold is {INVENTED} W.")
    assert notes_text(result).endswith("could not be traced to your data.")


@pytest.mark.asyncio
async def test_a_rewrite_is_counted_with_everything_that_caused_it():
    chat, _calls = _coach(
        {"response": f"Intervals at {INVENTED} W.", "planUpdates": [INTERVALS]},
        {"response": "An easy ride today.", "planUpdates": [EASY]},
    )
    counter = ai_service.metrics.COACH_REWRITES.labels(
        surface="ask_trainer", reason="numbers+priors"
    )
    before = counter._value.get()

    await _ask(chat, prior_check=_breaks_on_intervals)

    assert counter._value.get() == before + 1


def _check(plan):
    return plan_pipeline.update_prior_check(
        partial(plan_priors.find_prior_departures, today=date(2026, 4, 13)), plan
    )


def _day(day: str, workout_type: str) -> dict:
    return {
        "date": day,
        "workoutType": workout_type,
        "title": workout_type,
        "description": "",
        "durationMinutes": 60,
    }


def test_an_update_is_held_to_the_departure_it_creates():
    plan = [_day("2026-04-14", "intervals"), _day("2026-04-15", "endurance")]

    found = _check(plan)([{"date": "2026-04-15", "workoutType": "intervals"}])

    assert [d.prior for d in found] == [plan_priors.PRIOR_BACK_TO_BACK]


def test_an_update_is_not_held_to_a_departure_on_days_it_left_alone():
    plan = [
        _day("2026-04-14", "intervals"),
        _day("2026-04-15", "intervals"),
        _day("2026-04-18", "endurance"),
    ]

    assert _check(plan)([{"date": "2026-04-18", "workoutType": "recovery"}]) == []


# --- a race prior left standing, a change claimed but not carried -------------
# ai-trainer-ops#103 Q33, the owner's (a). Run 1478 named the long ride the day
# before the race, asked "Wollen wir …?" and changed nothing. It also answered
# "Das machen wir" to "Bitte mach Freitag zum Ruhetag" and changed nothing.

RACE = date(2026, 4, 17)
LONG_EVE = {**_day("2026-04-16", "endurance"), "durationMinutes": 240}
SHORT_EVE = {
    "date": "2026-04-16",
    "workoutType": "recovery",
    "title": "Spin",
    "description": "",
    "durationMinutes": 45,
}
REST_FRIDAY = {
    "date": "2026-04-17",
    "workoutType": "rest",
    "title": "Rest day",
    "description": "",
}


def _race_check(plan, race=RACE):
    return plan_pipeline.update_prior_check(
        partial(
            plan_priors.find_prior_departures,
            today=date(2026, 4, 13),
            race_dates=[race],
        ),
        plan,
        today=date(2026, 4, 13),
    )


def test_with_today_a_race_eve_is_held_with_no_update_at_all():
    found = _race_check([LONG_EVE])([])

    assert [d.prior for d in found] == [plan_priors.PRIOR_RACE_EVE]


def test_without_today_no_update_is_held_to_anything():
    check = plan_pipeline.update_prior_check(
        partial(
            plan_priors.find_prior_departures,
            today=date(2026, 4, 13),
            race_dates=[RACE],
        ),
        [LONG_EVE],
    )

    assert check([]) == []


def test_a_race_more_than_a_week_away_is_not_held_on_days_left_alone():
    plan = [{**_day("2026-04-24", "endurance"), "durationMinutes": 240}]

    assert _race_check(plan, race=date(2026, 4, 25))([]) == []


def test_a_long_ride_in_the_race_week_is_held_with_no_update_at_all():
    # ai-trainer-ops#103 Q35: three days before the race, outside race eve.
    plan = [{**_day("2026-04-14", "endurance"), "durationMinutes": 210}]

    assert [d.prior for d in _race_check(plan)([])] == [plan_priors.PRIOR_RACE_WEEK]


def test_every_prior_a_reply_is_held_to_has_a_note_for_the_athlete():
    held = plan_priors.REPLY_PRIORS | plan_priors.STANDING_PRIORS
    assert held <= set(ai_service._PRIOR_NOTE_LABELS)


def test_only_the_race_and_state_priors_are_held_on_days_left_alone():
    plan = [_day("2026-04-14", "intervals"), _day("2026-04-15", "intervals")]

    assert _race_check(plan)([]) == []


@pytest.mark.asyncio
async def test_a_race_prior_the_reply_leaves_standing_costs_one_rewrite():
    chat, calls = _coach(
        {"response": "Thursday stays your long ride.", "planUpdates": []},
        {"response": "I've cut Thursday to an easy spin.", "planUpdates": [SHORT_EVE]},
    )

    result = await _ask(chat, prior_check=_race_check([LONG_EVE]))

    assert len(calls) == 2
    request = calls[1][-1]["content"]
    assert "in the 2 days before the race on 2026-04-17" in request
    assert "This is a protective change" in request
    assert result["plan_updates"] == [SHORT_EVE]
    assert result["notes"] == []


@pytest.mark.asyncio
async def test_a_race_prior_still_standing_after_the_rewrite_gets_its_own_note():
    reply = {"response": "Donnerstag bleibt die lange Ausfahrt.", "planUpdates": []}
    chat, _calls = _coach(reply, reply)

    result = await _ask(
        chat, question="Wie sieht meine Woche aus?", prior_check=_race_check([LONG_EVE])
    )

    assert notes_text(result).endswith(
        "Dein Plan für die nächsten Tage weicht von einer Planungsregel ab: "
        "eine lange Einheit kurz vor dem Rennen."
    )


# --- a state and the stated hours ---------------------------------------------
# ai-trainer-ops#103 Q37, the owner's (c). Run 1594 made today easy after an
# illness and left tomorrow's threshold. Run 1593 cut a 3-hour week to 3.75
# hours and said that fits.

MONDAY = date(2026, 4, 13)
# Ill until yesterday, so easy until Thursday.
WAS_ILL = athlete_states.StatedState(
    athlete_states.KIND_ILL, date(2026, 4, 6), date(2026, 4, 12)
)
EASY_TODAY = {
    "date": "2026-04-13",
    "workoutType": "endurance",
    "title": "Easy",
    "description": "Z2",
}
EASY_WEDNESDAY = {**EASY_TODAY, "date": "2026-04-15"}
BACK = [_day("2026-04-13", "threshold"), _day("2026-04-15", "intervals")]
# Seven hours against three.
WEEK = [_day(f"2026-04-{day}", "endurance") for day in range(13, 20)]
SHORTER = {"date": "2026-04-13", "durationMinutes": 30}


def _state_check(plan, today=MONDAY, **inputs):
    return plan_pipeline.update_prior_check(
        partial(plan_priors.find_prior_departures, today=MONDAY, **inputs),
        plan,
        today=today,
    )


def test_intensity_left_in_an_illness_is_held_on_days_left_alone():
    found = _state_check(BACK, states=[WAS_ILL])([EASY_TODAY])

    assert [d.prior for d in found] == [plan_priors.PRIOR_ILLNESS]
    assert found[0].dates == (date(2026, 4, 15),)


def test_the_other_writers_are_held_to_a_state_too():
    """Reversed by ai-trainer-ops#112: a writer nobody watches heard no reason.

    The nightly job, an adaptation and a ride review used to keep a state as
    advice. They have no athlete's words behind a departure, and the nightly
    job put a missed VO2 session into a stated illness with no note.
    """
    check = _state_check(BACK, today=None, states=[WAS_ILL])

    found = check([{"date": "2026-04-15", "workoutType": "vo2max"}])

    assert [d.prior for d in found] == [plan_priors.PRIOR_ILLNESS]


def test_a_week_left_over_the_stated_hours_is_held_on_a_change_in_it():
    found = _state_check(WEEK, weekly_hours=3)([SHORTER])

    assert [d.prior for d in found] == [plan_priors.PRIOR_STATED_HOURS]


def test_a_week_over_the_stated_hours_is_not_held_on_a_reply_that_leaves_it_alone():
    assert _state_check(WEEK, weekly_hours=3)([]) == []


def test_a_writer_nobody_watches_is_held_to_the_stated_hours_too():
    # Advice for them until ai-trainer-ops#321.
    found = _state_check(WEEK, today=None, weekly_hours=3)([SHORTER])

    assert [d.prior for d in found] == [plan_priors.PRIOR_STATED_HOURS]


@pytest.mark.asyncio
async def test_an_illness_the_reply_leaves_standing_costs_one_rewrite():
    chat, calls = _coach(
        {"response": "Today stays easy.", "planUpdates": [EASY_TODAY]},
        {
            "response": "Today and Wednesday are easy now.",
            "planUpdates": [EASY_TODAY, EASY_WEDNESDAY],
        },
    )

    result = await _ask(chat, prior_check=_state_check(BACK, states=[WAS_ILL]))

    assert len(calls) == 2
    request = calls[1][-1]["content"]
    assert "in the coming days, on days your reply does not change" in request
    assert "the athlete is ill" in request
    assert result["plan_updates"] == [EASY_TODAY, EASY_WEDNESDAY]
    assert result["notes"] == []


@pytest.mark.asyncio
async def test_an_illness_still_standing_after_the_rewrite_gets_a_note():
    reply = {"response": "Today stays easy.", "planUpdates": [EASY_TODAY]}
    chat, _calls = _coach(reply, reply)

    result = await _ask(chat, prior_check=_state_check(BACK, states=[WAS_ILL]))

    assert notes_text(result).endswith(
        "Your plan for the coming days departs from a planning rule: "
        "intensity while you are ill or just after."
    )


@pytest.mark.asyncio
async def test_a_week_still_over_the_hours_after_the_rewrite_gets_a_note():
    reply = {
        "response": "Ich habe heute auf 30 Minuten gekürzt.",
        "planUpdates": [SHORTER],
    }
    chat, calls = _coach(reply, reply)

    result = await _ask(
        chat,
        question="Wie sieht meine Woche aus?",
        prior_check=_state_check(WEEK, weekly_hours=3),
    )

    assert "the athlete said they can give 3 h a week" in calls[1][-1]["content"]
    # Seven hours with Monday cut to 30 minutes: the sum the reply should have done.
    assert notes_text(result).endswith(
        "Diese Planänderung weicht von einer Planungsregel ab: mehr Stunden "
        "in einer Woche, als du angegeben hast (Woche ab 13.4.: 6,5 h statt 3 h)."
    )


def test_the_note_gives_each_week_s_hours_in_the_reply_s_language():
    """ "Exactly three hours" above "more hours than you said" left the athlete
    to do the sum the coach got wrong (scenario beginner-three-hours)."""

    def week(monday, held):
        return plan_priors.PriorDeparture(
            plan_priors.PRIOR_STATED_HOURS, "", "", (monday,), (held, 3.5)
        )

    weeks = [week(date(2026, 10, 26), 5.8), week(date(2026, 11, 2), 4.0)]
    ill = plan_priors.PriorDeparture(plan_priors.PRIOR_ILLNESS, "", "", (MONDAY,))

    assert ai_service._prior_note_labels([*weeks, ill], german=True) == [
        "mehr Stunden in einer Woche, als du angegeben hast (Woche ab 26.10.: "
        "5,8 h statt 3,5 h; Woche ab 2.11.: 4,0 h statt 3,5 h)",
        "Intensität während oder kurz nach deiner Krankheit",
    ]
    assert ai_service._prior_note_labels(weeks, german=False) == [
        "more hours in a week than you said you have (week of 2026-10-26: "
        "5.8 h, not 3.5 h; week of 2026-11-02: 4.0 h, not 3.5 h)"
    ]
    # A departure built without its hours keeps the plain label.
    plain = plan_priors.PriorDeparture(plan_priors.PRIOR_STATED_HOURS, "", "")
    assert ai_service._prior_note_labels([plain], german=False) == [
        "more hours in a week than you said you have"
    ]


# --- A plan change the reply claims and does not carry (#103 Q33, #266) -------
#
# The reply's ``claims.planChanged`` says whether it claims a change; it
# replaced a regex over the prose that in 45 days of production first drafts
# never found what the field did not. The prose regex lives on as the scenario
# judge (scripts/plan_claim_prose).

_SAYS_PLAN_CHANGED = {"planChanged": True, "ftpChanged": False}
_SAYS_PLAN_KEPT = {"planChanged": False, "ftpChanged": False}


@pytest.mark.asyncio
async def test_a_change_the_reply_claims_but_does_not_carry_costs_one_rewrite():
    chat, calls = _coach(
        {
            "response": "Das machen wir — Freitag halten wir komplett frei.",
            "planUpdates": [],
            "claims": _SAYS_PLAN_CHANGED,
        },
        {
            "response": "Freitag ist jetzt ein Ruhetag.",
            "planUpdates": [REST_FRIDAY],
            "claims": _SAYS_PLAN_CHANGED,
        },
    )

    result = await _ask(chat, question="Bitte mach Freitag zum Ruhetag.")

    assert len(calls) == 2
    request = calls[1][-1]["content"]
    assert "your reply says the plan changed (claims.planChanged)" in request
    assert "planChanged reports what the reply says" in request
    assert result["plan_updates"] == [REST_FRIDAY]
    assert result["rewrite_reasons"] == ["claim"]
    assert result["notes"] == []


@pytest.mark.parametrize(
    ("claims", "found"),
    [
        (_SAYS_PLAN_CHANGED, True),
        (_SAYS_PLAN_KEPT, False),
        # Left out, or not a boolean: no claim (the schema requires it for Gemini).
        ({}, False),
        ({"planChanged": "yes"}, False),
    ],
)
def test_the_plan_claim_is_the_replys_own_field(claims, found):
    # Prose the regex would have read as a claim: only the field counts now.
    result = {
        "response": "Ich habe den Freitag auf einen Ruhetag geändert.",
        "claims": ai_service._claims_of({"claims": claims}),
    }

    findings = ai_service._reply_findings(result, [], None)

    assert findings.claim is found
    assert bool(findings) is found
    assert ("claim" in findings.reasons()) is found


@pytest.mark.parametrize(
    "carry",
    [
        {"planUpdates": [REST_FRIDAY]},
        {"ride_label_update": {"activity_date": "2026-04-16", "label": "OK"}},
        {"ride_note_update": {"activity_date": "2026-04-16", "note": "Windy."}},
    ],
)
def test_a_claimed_change_the_reply_carries_is_no_finding(carry):
    result = {
        "response": "Freitag ist jetzt ein Ruhetag.",
        "plan_updates": carry.get("planUpdates", []),
        "ride_label_update": carry.get("ride_label_update"),
        "ride_note_update": carry.get("ride_note_update"),
        "claims": ai_service._claims_of({"claims": _SAYS_PLAN_CHANGED}),
    }

    findings = ai_service._reply_findings(result, [], None)

    assert findings.claim is False
    assert findings.carried is True


@pytest.mark.asyncio
async def test_a_change_carried_and_claimed_as_none_is_not_written_again():
    """ "Understated" is counted beside the check, not rewritten: the regex
    never looked for it either (ai-trainer-ops#266)."""
    chat, calls = _coach(
        {
            "response": "Freitag ist jetzt ein Ruhetag.",
            "planUpdates": [REST_FRIDAY],
            "claims": _SAYS_PLAN_KEPT,
        }
    )

    result = await _ask(chat, question="Bitte mach Freitag zum Ruhetag.")

    assert len(calls) == 1
    assert result["plan_updates"] == [REST_FRIDAY]


@pytest.mark.asyncio
async def test_a_claim_that_survives_the_rewrite_gets_a_note():
    reply = {
        "response": "Ich habe den Freitag auf einen Ruhetag geändert.",
        "planUpdates": [],
        "claims": _SAYS_PLAN_CHANGED,
    }
    chat, _calls = _coach(reply, reply)

    result = await _ask(chat, question="Bitte mach Freitag zum Ruhetag.")

    assert notes_text(result).endswith(
        "Diese Antwort nennt eine Planänderung, die dein Plan nicht enthält."
    )


@pytest.mark.asyncio
async def test_a_ride_label_update_carries_the_change_it_claims():
    chat, calls = _coach(
        {
            "response": "I've marked today's ride as OK.",
            "planUpdates": [],
            "ride_label_update": {"activity_date": "2026-04-16", "label": "OK"},
            "claims": _SAYS_PLAN_CHANGED,
        }
    )

    await _ask(chat, question="Set today's ride to OK.")

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_a_claim_is_counted_as_a_reason_of_its_own():
    chat, _calls = _coach(
        {
            "response": "Ich habe den Freitag auf einen Ruhetag geändert.",
            "planUpdates": [],
            "claims": _SAYS_PLAN_CHANGED,
        },
        {
            "response": "Freitag bleibt, wie er ist.",
            "planUpdates": [],
            "claims": _SAYS_PLAN_KEPT,
        },
    )
    counter = ai_service.metrics.COACH_REWRITES.labels(
        surface="ask_trainer", reason="claim"
    )
    before = counter._value.get()

    await _ask(chat, question="Bitte mach Freitag zum Ruhetag.")

    assert counter._value.get() == before + 1


# --- An FTP the reply says it set (ai-trainer-ops#129, #266) ------------------
#
# Nothing in a chat turn sets the FTP: a stated FTP is offered under the reply
# and changes when the athlete confirms it. The reply's ``claims.ftpChanged``
# says whether it claims a change; it replaced a regex over the prose that in 45
# days of production first drafts never found what the field did not.

_SAYS_FTP_SET = {"planChanged": False, "ftpChanged": True}
_SAYS_NOTHING_SET = {"planChanged": False, "ftpChanged": False}


@pytest.mark.parametrize(
    ("claims", "found"),
    [
        (_SAYS_FTP_SET, True),
        (_SAYS_NOTHING_SET, False),
        # Left out, or not a boolean: no claim (the schema requires it for Gemini).
        ({}, False),
        ({"ftpChanged": "yes"}, False),
    ],
)
def test_the_ftp_claim_is_the_replys_own_field(claims, found):
    result = {
        "response": "Deine FTP bleibt, wie sie ist.",
        "claims": ai_service._claims_of({"claims": claims}),
    }

    findings = ai_service._reply_findings(result, [], None, 250)

    assert findings.ftp_claim is found
    assert bool(findings) is found
    assert ("ftp" in findings.reasons()) is found


@pytest.mark.asyncio
async def test_a_reply_saying_it_set_an_ftp_nobody_set_is_written_again():
    """A hedged FTP is not stored, so "I've updated your FTP" became untrue."""
    chat, calls = _coach(
        {
            "response": "Ich habe deine FTP auf 300 W aktualisiert.",
            "planUpdates": [],
            "claims": _SAYS_FTP_SET,
        },
        {
            "response": "Deine FTP steht bei 250 W.",
            "planUpdates": [],
            "claims": _SAYS_NOTHING_SET,
        },
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Ich glaube, meine FTP ist 300 W.", PLAN, {**PROFILE, "currentFTP": 250}
        )

    assert len(calls) == 2
    assert "nothing in this turn changed the athlete's FTP" in calls[1][-1]["content"]
    assert "does not say the FTP changed" in calls[1][-1]["content"]
    # An FTP stated in the chat waits for the athlete's tap (ai-trainer-ops#129).
    assert "changes only when they confirm it" in calls[1][-1]["content"]
    assert result["response"] == "Deine FTP steht bei 250 W."
    assert result["rewrite_reasons"] == ["ftp"]
    assert result["notes"] == []


@pytest.mark.asyncio
async def test_a_kept_ftp_claim_carries_a_note():
    claimed = {
        "response": "I've updated your FTP to 300 W.",
        "planUpdates": [],
        "claims": _SAYS_FTP_SET,
    }
    chat, _calls = _coach(claimed, claimed)

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "I think my FTP is 300 W.", PLAN, {**PROFILE, "currentFTP": 250}
        )

    assert notes_text(result).endswith(
        "This reply says your FTP was changed. It was not; you can set it in Settings."
    )


@pytest.mark.asyncio
async def test_a_reply_that_does_not_claim_an_ftp_change_is_not_written_again():
    """The prose is not searched for the claim any more: the field is the check."""
    chat, calls = _coach(
        {
            "response": "Deine FTP von 250 W ist gesetzt.",
            "planUpdates": [],
            "claims": _SAYS_NOTHING_SET,
        }
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        await ai_service.ask_trainer(
            "Meine FTP ist 250 W.", PLAN, {**PROFILE, "currentFTP": 250}
        )

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_a_set_claim_naming_another_ftp_is_still_found_as_that_figure():
    """Without the regex, "I set your FTP to 320 W" is held to the profile's
    figure like any other sentence naming another FTP (#147)."""
    chat, calls = _coach(
        {
            "response": "Ich habe deine FTP auf 320 W aktualisiert.",
            "planUpdates": [],
            "claims": _SAYS_NOTHING_SET,
        },
        {
            "response": "Deine FTP steht bei 250 W.",
            "planUpdates": [],
            "claims": _SAYS_NOTHING_SET,
        },
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Welche Zonen habe ich?", PLAN, {**PROFILE, "currentFTP": 250}
        )

    assert len(calls) == 2
    assert result["rewrite_reasons"] == ["ftp_stated"]


# --- An FTP the reply gives that the profile does not hold (ai-trainer-ops#147) ---


@pytest.mark.parametrize(
    ("text", "stated"),
    [
        ("Die Zonen basieren auf deiner FTP von 320 W.", True),
        ("Based on your 320 W FTP, Z2 is 179 to 240 W.", True),
        ("Deine FTP von 300 W gibt Z2 mit 168 bis 225 W.", False),  # the profile's
        ("Z2 liegt bei 56 bis 75 % deiner FTP.", False),  # no figure
        # A set-claim names a figure too, now that no regex looks for it (#266).
        ("Ich habe deine FTP auf 320 W aktualisiert.", True),
        ("Soll ich mit einer FTP von 320 W rechnen?", False),  # a question
        ("I can use an FTP of 320 W if you confirm it.", False),  # an offer
        # A past, a target or a hypothetical FTP (reviews of #968).
        ("Your FTP was 250 W in March.", False),
        ("Nach dem Ramp-Test könnte deine FTP bei 320 W liegen.", False),
        ("With an FTP of 320 W, Z2 would be 179 to 240 W.", False),
        ("Mit einer FTP von 320 W läge Z2 bei 179 bis 240 W.", False),
        # A target zone is not a target FTP (third review of #968).
        ("Your target zones come from your FTP of 320 W.", True),
    ],
)
def test_an_ftp_figure_the_profile_does_not_hold_is_found(text, stated):
    assert (ai_service._stated_other_ftp(text, 300) is not None) is stated


def test_an_ftp_figure_the_athlete_gave_is_theirs_to_discuss():
    text = "Bei deiner FTP von 320 W liegt Z2 bei 179 bis 240 W."

    assert ai_service._stated_other_ftp(text, 300, "Was wäre mit 320 W FTP?") is None
    assert ai_service._stated_other_ftp(text, 300, "Welche Zonen habe ich?") is not None
    assert ai_service._stated_other_ftp(text, None) is None


@pytest.mark.asyncio
async def test_a_reply_naming_another_ftp_is_written_again():
    chat, calls = _coach(
        {"response": "Die Zonen basieren auf deiner FTP von 320 W.", "planUpdates": []},
        {"response": "Die Zonen basieren auf deiner FTP von 250 W.", "planUpdates": []},
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Welche Zonen habe ich?", PLAN, {**PROFILE, "currentFTP": 250}
        )

    assert len(calls) == 2
    assert "Their FTP is 250 W" in calls[1][-1]["content"]
    assert result["response"] == "Die Zonen basieren auf deiner FTP von 250 W."


@pytest.mark.asyncio
async def test_a_kept_other_ftp_carries_a_note():
    chat, _calls = _coach(
        {"response": "Your zones come from your FTP of 320 W.", "planUpdates": []},
        {"response": "Your zones come from your FTP of 320 W.", "planUpdates": []},
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "What are my zones?", PLAN, {**PROFILE, "currentFTP": 250}
        )

    assert notes_text(result).endswith(
        "This reply names an FTP other than yours; your targets are computed "
        "from 250 W."
    )


# --- A reply in the other language than the athlete's (ai-trainer-ops#149) -----


GERMAN_QUESTION = "Das Wetter war gut und ich habe mich gut gefühlt, ich möchte morgen noch einmal fahren."
ENGLISH_REPLY = (
    "That is fair, and we will adjust the plan from there if you let me know."
)
GERMAN_REPLY = "Das passt, und wir passen den Plan an, wenn du mir Bescheid gibst."


def _translator(reply):
    """The translation call: gives ``reply``, records system prompt and text."""
    calls: list[tuple[str, str]] = []

    async def chat(provider, system_prompt, user_msg, json_mode=False, **kwargs):
        calls.append((system_prompt, user_msg))
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)

    return chat, calls


@pytest.mark.asyncio
async def test_a_reply_only_in_the_wrong_language_is_translated_not_written_again():
    update = {**EASY, "date": "2026-04-16"}
    chat, calls = _coach(
        {
            "response": ENGLISH_REPLY,
            "contextRationale": "You felt good.",
            "planUpdates": [update],
        },
    )
    translate, translations = _translator(
        {"response": GERMAN_REPLY, "context_rationale": "Du hast dich gut gefühlt."}
    )

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, PLAN, PROFILE)

    assert len(calls) == 1
    assert len(translations) == 1
    system_prompt, text = translations[0]
    assert "into German" in system_prompt
    # The translator gets the prose only, not the whole coach prompt.
    assert ENGLISH_REPLY in text and "You felt good." in text
    assert "Automatic check" not in text and "Test Rider" not in text
    assert result["response"] == GERMAN_REPLY
    assert result["context_rationale"] == "Du hast dich gut gefühlt."
    assert result["rewritten"] is True
    assert notes_text(result) == ""
    assert [day["date"] for day in result["plan_updates"]] == [update["date"]]


@pytest.mark.asyncio
async def test_a_translation_comes_back_without_data_markers():
    translate, _calls = _translator({"response": untrusted_text.mark(GERMAN_REPLY)})

    with patch.object(ai_service, "_chat", side_effect=translate):
        result = await ai_service._reply_translated(
            "gemini", {"response": ENGLISH_REPLY}, "German"
        )

    assert result["response"] == GERMAN_REPLY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("opening", "closing"),
    [('"', '"'), ("\u201c", "\u201d"), ("\u201e", "\u201c"), ("\u201e", "\u201d")],
    ids=["straight", "english", "german", "german-closing-right"],
)
async def test_a_translation_wrapped_in_quotes_is_stored_without_them(opening, closing):
    # The weekly coach review (ai-trainer-ops#143): a translated reply and its
    # three rationales were stored as "…".
    rationale = "Du hast dich gut gefühlt."
    translate, calls = _translator(
        {
            "response": f"{opening}{GERMAN_REPLY}{closing}",
            "physiology_rationale": f" {opening}{rationale}{closing} ",
            "context_rationale": untrusted_text.mark(f"{opening}{rationale}{closing}"),
            "objective_rationale": f'"{rationale}" oder "{GERMAN_REPLY}"',
        }
    )

    with patch.object(ai_service, "_chat", side_effect=translate):
        result = await ai_service._reply_translated(
            "gemini",
            {
                "response": ENGLISH_REPLY,
                "physiology_rationale": "You felt good.",
                "context_rationale": "You felt good.",
                "objective_rationale": '"You felt good." or "That is fair."',
            },
            "German",
        )

    assert len(calls) == 1  # the stub, no model
    assert result["response"] == GERMAN_REPLY
    assert result["physiology_rationale"] == rationale
    assert result["context_rationale"] == rationale
    # Two quotations are not one pair around the whole text.
    assert result["objective_rationale"] == f'"{rationale}" oder "{GERMAN_REPLY}"'


@pytest.mark.asyncio
async def test_a_reply_the_coach_wrote_in_quotes_keeps_them_in_translation():
    translate, _calls = _translator({"response": f'"{GERMAN_REPLY}"'})

    with patch.object(ai_service, "_chat", side_effect=translate):
        result = await ai_service._reply_translated(
            "gemini", {"response": f'"{ENGLISH_REPLY}"'}, "German"
        )

    assert result["response"] == f'"{GERMAN_REPLY}"'


@pytest.mark.asyncio
async def test_a_rationale_the_translation_dropped_stays_rather_than_losing_the_reply():
    translate, _calls = _translator({"response": GERMAN_REPLY})

    with patch.object(ai_service, "_chat", side_effect=translate):
        result = await ai_service._reply_translated(
            "gemini",
            {"response": ENGLISH_REPLY, "context_rationale": "You felt good."},
            "German",
        )

    assert result["response"] == GERMAN_REPLY
    assert result["context_rationale"] == "You felt good."


@pytest.mark.asyncio
async def test_a_wrong_language_beside_another_finding_is_written_again():
    chat, calls = _coach(
        {
            "response": f"{ENGLISH_REPLY} Your record is {INVENTED} watts.",
            "planUpdates": [],
        },
        {"response": GERMAN_REPLY, "planUpdates": []},
    )
    translate, translations = _translator({"response": "unused"})

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, PLAN, PROFILE)

    assert len(calls) == 2
    assert "Write the whole reply in German." in calls[1][-1]["content"]
    assert translations == []
    assert result["response"] == GERMAN_REPLY


@pytest.mark.asyncio
async def test_a_kept_wrong_language_carries_a_note():
    chat, _calls = _coach({"response": ENGLISH_REPLY, "planUpdates": []})
    translate, _translations = _translator({"response": ENGLISH_REPLY})

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, PLAN, PROFILE)

    assert notes_text(result).endswith(
        "Diese Antwort ist nicht auf Deutsch geschrieben, obwohl du Deutsch schreibst."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reply",
    [
        AIProviderError(key_refused=False, provider="gemini"),
        AIRateLimitError("busy"),
        "not json",
        {"response": "  "},
    ],
)
async def test_a_failed_translation_keeps_the_reply_with_its_note(reply):
    chat, _calls = _coach({"response": ENGLISH_REPLY, "planUpdates": []})
    translate, _translations = _translator(reply)

    with (
        patch.object(ai_service, "_chat_history", side_effect=chat),
        patch.object(ai_service, "_chat", side_effect=translate),
    ):
        result = await ai_service.ask_trainer(GERMAN_QUESTION, PLAN, PROFILE)

    assert result["response"] == ENGLISH_REPLY
    assert "nicht auf Deutsch" in notes_text(result)


@pytest.mark.asyncio
async def test_a_reply_in_the_athletes_language_is_not_written_again():
    chat, calls = _coach(
        {
            "response": "Das passt, und wir passen den Plan an, wenn du mir Bescheid gibst.",
            "planUpdates": [],
        }
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        await ai_service.ask_trainer(
            "Das Wetter war gut und ich habe mich gut gefühlt, ich möchte morgen noch einmal fahren.",
            PLAN,
            PROFILE,
        )

    assert len(calls) == 1


# --- An update that only rewords a day carries no change (ai-trainer-ops#150) ---


@pytest.mark.parametrize(
    ("update", "changes"),
    [
        ({"date": "2026-04-16", "description": "Steady ride, keep it smooth"}, False),
        ({"date": "2026-04-16", "title": "Endurance", "durationMinutes": 60}, False),
        ({"date": "2026-04-16", "durationMinutes": 75}, True),
        ({"date": "2026-04-16", "workoutType": "rest"}, True),
        ({"date": "2026-04-17", "workoutType": "endurance"}, True),  # a new day
        ({"date": "2026-04-16", "slot": 1, "description": "Second ride"}, True),
        # Review of #973: an unreadable slot, and "not done" against no flag.
        ({"date": "2026-04-16", "slot": "a", "description": "Steady"}, True),
        ({"date": "2026-04-16", "completed": False, "description": "Steady"}, False),
        # A new activity in the title is a new session (ai-trainer-ops#179).
        (
            {
                "date": "2026-04-16",
                "title": "Easy Walk",
                "description": "A gentle walk",
            },
            True,
        ),
        ({"date": "2026-04-16", "title": "Lockerer Spaziergang"}, True),
        ({"date": "2026-04-16", "title": "Rest day"}, True),
        # The same activity, said another way, is still a rewording.
        ({"date": "2026-04-16", "title": "Easy Ride"}, False),
        ({"date": "2026-04-16", "title": "Steady spin"}, False),
        # A cue without a figure is wording; a rule for how to ride is not, and
        # the plan has no field for one (ai-trainer-ops#427).
        ({"date": "2026-04-16", "description": "Steady, smooth cadence"}, False),
        ({"date": "2026-04-16", "description": "Steady ride above 85 rpm"}, True),
        ({"date": "2026-04-16", "title": "Endurance Ride (flach)"}, True),
        ({"date": "2026-04-16", "keyFocusPoints": ["Kein Wiegetritt"]}, True),
        ({"date": "2026-04-16", "keyFocusPoints": None}, False),
    ],
)
def test_an_update_changes_the_ride_only_through_what_is_ridden(update, changes):
    assert ai_service._changes_the_ride(update, PLAN) is changes
    assert ai_service._changes_the_ride(update, None) is True


@pytest.mark.asyncio
async def test_a_claim_carried_only_by_rewording_is_written_again():
    reworded = {**PLAN[0], "description": "Steady ride, now with a cadence cue"}
    chat, calls = _coach(
        {
            "response": "Ich habe den Plan jetzt direkt angepasst.",
            "planUpdates": [reworded],
            "claims": _SAYS_PLAN_CHANGED,
        },
        {
            "response": "Der Plan steht schon so, wie wir es besprochen haben.",
            "planUpdates": [],
            "claims": _SAYS_PLAN_KEPT,
        },
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Hast du den Wochenplan noch nicht aktualisiert?", PLAN, PROFILE
        )

    assert len(calls) == 2
    assert "an update that only rewords a day is none" in calls[1][-1]["content"]
    assert result["response"] == "Der Plan steht schon so, wie wir es besprochen haben."


@pytest.mark.asyncio
async def test_a_claim_carried_by_a_real_change_stands():
    longer = {**PLAN[0], "durationMinutes": 75}
    chat, calls = _coach(
        {
            "response": "Ich habe den Plan angepasst: heute 75 Minuten.",
            "planUpdates": [longer],
        }
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        await ai_service.ask_trainer(
            "Kannst du heute etwas länger planen?", PLAN, PROFILE
        )

    assert len(calls) == 1


RUN_PLAN = [
    {
        "date": "2026-10-23",
        "sport": "running",
        "workoutType": "recovery",
        "title": "Friday Easy Run",
        "description": "Easy run, conversational pace",
        "durationMinutes": 30,
    }
]


@pytest.mark.asyncio
async def test_a_run_changed_into_a_walk_carries_its_claim():
    """ai-trainer-ops#179: the change was saved and the reply was still told it was not."""
    walk = {
        **RUN_PLAN[0],
        "title": "Friday Easy Walk",
        "description": "A gentle 30-minute walk",
    }
    chat, calls = _coach(
        {
            "response": "I have updated your Friday session to a gentle walk.",
            "planUpdates": [walk],
        }
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "I am tired, can Friday be lighter?", RUN_PLAN, PROFILE
        )

    assert len(calls) == 1
    assert (
        "names a plan change that your plan does not contain" not in result["response"]
    )


@pytest.mark.asyncio
async def test_a_walk_claimed_without_the_change_is_still_noted():
    reworded = {**RUN_PLAN[0], "description": "Easy run, keep it very easy"}
    reply = {
        "response": "I have updated your Friday session to a gentle walk.",
        "planUpdates": [reworded],
        "claims": _SAYS_PLAN_CHANGED,
    }
    chat, calls = _coach(reply, reply)

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "I am tired, can Friday be lighter?", RUN_PLAN, PROFILE
        )

    assert len(calls) == 2
    assert notes_text(result).endswith(
        "This reply names a plan change that your plan does not contain."
    )


# --- A ridden change the reply never names (ai-trainer-ops#150, #266) ----------

# Their own names: MONDAY above belongs to the state tests.
NAMED_WEDNESDAY = date(2026, 10, 7)
NAMED_FROM_MONDAY = date(2026, 10, 5)


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("Den Mittwoch habe ich auf 105 Minuten gekürzt.", True),
        ("I shortened Wednesday's ride to 105 minutes.", True),
        ("Übermorgen fährst du nur 105 Minuten.", True),  # 2026-10-07 from Monday
        ("Am 7.10. fährst du nur 105 Minuten.", True),
        ("Am 07.10. fährst du nur 105 Minuten.", True),
        ("On 2026-10-07 you ride 105 minutes.", True),
        ("Am 7. Oktober fährst du nur 105 Minuten.", True),
        ("On October 7 you ride 105 minutes.", True),
        ("Morgen fährst du nur 105 Minuten.", False),  # that is Tuesday
        ("Kürz die Fahrt einfach, wenn du müde bist.", False),
    ],
)
def test_a_reply_names_a_day_by_weekday_word_or_date(text, named):
    assert ai_service._mentions_day(text, NAMED_WEDNESDAY, NAMED_FROM_MONDAY) is named


TOMORROW_FROM_MONDAY = date(2026, 10, 6)
SEVENTH_OF_MAY = date(2026, 5, 7)


@pytest.mark.parametrize(
    ("text", "day", "named"),
    [
        # The morning is no tomorrow (reviews of #975). From Monday, Tuesday is tomorrow.
        ("Morgen fährst du locker.", TOMORROW_FROM_MONDAY, True),
        (
            "Morgen früh fährst du 105 Minuten.",
            TOMORROW_FROM_MONDAY,
            True,
        ),  # tomorrow morning
        ("Die morgige Einheit wird kürzer.", TOMORROW_FROM_MONDAY, True),
        ("Heute Morgen warst du müde.", TOMORROW_FROM_MONDAY, False),
        ("Am Morgen ist es kalt.", TOMORROW_FROM_MONDAY, False),
        ("Morgens fährst du am liebsten.", TOMORROW_FROM_MONDAY, False),
        # "may" names a date only month-first (review of #975).
        ("On May 7 you ride.", SEVENTH_OF_MAY, True),
        ("7 may be too much.", SEVENTH_OF_MAY, False),
    ],
)
def test_the_morning_and_may_are_not_days(text, day, named):
    assert ai_service._mentions_day(text, day, NAMED_FROM_MONDAY) is named


def _coming_day(offset: int = 3) -> dict:
    """A plan day ``offset`` days from the app's today, so the check sees it as coming."""
    from services.dates import app_today

    day = app_today() + timedelta(days=offset)
    return {
        "date": day.isoformat(),
        "workoutType": "endurance",
        "title": "Endurance Ride",
        "description": "Steady ride",
        "durationMinutes": 60,
    }


GERMAN_DAY = (
    "Montag",
    "Dienstag",
    "Mittwoch",
    "Donnerstag",
    "Freitag",
    "Samstag",
    "Sonntag",
)


# A changed day is named by its summary under the reply (ai-trainer-ops#266):
# the field replaced a regex over the prose, which in 45 days of production
# first drafts never found a day the summaries did not name. Only a reply the
# schema held has summaries, so these ask as Gemini.
_GEMINI = {"provider": "gemini"}


def _summarised(day: dict, text: str = "Die Fahrt wird 75 Minuten lang.") -> dict:
    return {**day, "summary": text}


@pytest.mark.asyncio
async def test_a_change_without_its_summary_is_written_again():
    coming = _coming_day()
    day = date.fromisoformat(coming["date"])
    weekday = GERMAN_DAY[day.weekday()]
    longer = {**coming, "durationMinutes": 75}
    chat, calls = _coach(
        # The prose names the day; the athlete still sees no summary under it.
        {
            "response": f"Ich habe den {weekday} auf 75 Minuten gesetzt.",
            "planUpdates": [longer],
        },
        {
            "response": f"Ich habe den {weekday} auf 75 Minuten gesetzt.",
            "planUpdates": [_summarised(longer)],
        },
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Was mache ich, wenn ich müde bin?", [coming], PROFILE, **_GEMINI
        )

    assert len(calls) == 2
    request = calls[1][-1]["content"]
    assert f"{coming['date']}, and give no summary for it" in request
    assert "the app shows it under your reply" in request
    assert result["rewrite_reasons"] == ["unmentioned"]
    assert result["day_summaries"] == [
        {"date": coming["date"], "summary": "Die Fahrt wird 75 Minuten lang."}
    ]


@pytest.mark.asyncio
async def test_a_kept_unsummarised_change_carries_no_note():
    # The owner, 2026-10-24 (ai-trainer-ops#239): the app's "Hinweis: Diese
    # Antwort ändert auch …, ohne es zu nennen." can go. The rewrite still asks.
    coming = _coming_day()
    longer = {**coming, "durationMinutes": 75}
    reply = {
        "response": "Kürz die Fahrt einfach, wenn du müde bist.",
        "planUpdates": [longer],
    }
    chat, calls = _coach(reply, reply)

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Was mache ich, wenn ich müde bin?", [coming], PROFILE, **_GEMINI
        )

    assert len(calls) == 2
    assert result["response"] == "Kürz die Fahrt einfach, wenn du müde bist."
    assert result["notes"] == []


@pytest.mark.asyncio
async def test_a_summarised_change_needs_no_name_in_the_reply():
    # "fahre ich heute Rennrad oder MTB?" answered with "ich habe die geplante
    # Ausfahrt auf dem MTB eingetragen" (ai-trainer-ops#239): the summary under
    # the reply names the day, whatever the prose says.
    coming = _coming_day(0)
    on_the_mtb = {**coming, "title": "MTB-Ausfahrt", "durationMinutes": 75}
    reply = (
        "Nimm das Mountainbike, ich habe die geplante Ausfahrt auf dem MTB eingetragen."
    )
    chat, calls = _coach(
        {
            "response": reply,
            "planUpdates": [_summarised(on_the_mtb, "MTB statt Rennrad, 75 Minuten.")],
        }
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        result = await ai_service.ask_trainer(
            "Fahre ich heute Rennrad oder MTB?", [coming], PROFILE, **_GEMINI
        )

    assert len(calls) == 1
    assert result["response"] == reply


@pytest.mark.parametrize(
    ("summarised", "missed"),
    [
        # Every changed day summarised: nothing missed.
        ((1, 2), ()),
        # One of two left without: that one.
        ((1,), (2,)),
        # None: both, in the order of the updates.
        ((), (1, 2)),
    ],
)
def test_each_changed_day_needs_its_own_summary(summarised, missed):
    coming = {offset: _coming_day(offset) for offset in (1, 2)}
    plan = list(coming.values())
    updates = [{**day, "durationMinutes": 90} for day in plan]
    result = {
        # Prose that names neither day and both: the prose is not read.
        "response": "Montag Dienstag Mittwoch Donnerstag Freitag Samstag Sonntag.",
        "plan_updates": updates,
        "day_summaries": [
            {"date": coming[offset]["date"], "summary": "Länger."}
            for offset in summarised
        ],
    }

    today = date.fromisoformat(_coming_day(0)["date"])
    findings = ai_service._reply_findings(result, [], None, plan=plan, today=today)

    assert findings.unmentioned == tuple(
        date.fromisoformat(coming[offset]["date"]) for offset in missed
    )
    assert ("unmentioned" in findings.reasons()) is bool(missed)


@pytest.mark.asyncio
async def test_a_reply_the_schema_did_not_hold_is_not_asked_for_summaries():
    # The OpenAI provider ignores the response schema (services.llm): its
    # replies carry no summaries, and their absence says nothing.
    coming = _coming_day()
    longer = {**coming, "durationMinutes": 75}
    chat, calls = _coach(
        {"response": "Kürz die Fahrt, wenn du müde bist.", "planUpdates": [longer]}
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        await ai_service.ask_trainer(
            "Was mache ich, wenn ich müde bin?", [coming], PROFILE, provider="openai"
        )

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_a_past_day_needs_no_summary():
    # PLAN's day is in April 2026, long before the app's today.
    longer = {**PLAN[0], "durationMinutes": 75}
    chat, calls = _coach(
        {"response": "Kürz die Fahrt, wenn du müde bist.", "planUpdates": [longer]}
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        await ai_service.ask_trainer(
            "Was mache ich, wenn ich müde bin?", PLAN, PROFILE, **_GEMINI
        )

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_a_reworded_day_needs_no_summary():
    reworded = {**PLAN[0], "description": "Steady ride, keep it smooth"}
    chat, calls = _coach(
        {"response": "Passt so, viel Spaß.", "planUpdates": [reworded]}
    )

    with patch.object(ai_service, "_chat_history", side_effect=chat):
        await ai_service.ask_trainer("Wie sieht es aus?", PLAN, PROFILE, **_GEMINI)

    assert len(calls) == 1
