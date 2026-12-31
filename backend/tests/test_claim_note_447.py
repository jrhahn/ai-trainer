"""The note "this reply names a plan change that your plan does not contain" is
only under a reply whose change is really missing (ai-trainer-ops#447).

It was under a fever's reply that rested the week, because the app had rested the
same days before the coach was asked, and under "the ride is down to 60 minutes",
because the turn before had cut it to 60 already.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest

import crud
from auth import decode_token
from domain import change_mode
from domain.plan_day import planned_minutes
from services import ai_service, plan_pipeline
from services.dates import app_today
from services.reply_notes import FEVER_PLAN, UNCARRIED_CLAIM
from tests.conftest import TestSessionLocal

ASK = "/api/v1/ai/ask-trainer"
CLAIMED = {"planChanged": True, "ftpChanged": False}
TODAY = date(2026, 4, 15)  # a Wednesday
SATURDAY = date(2026, 4, 18)
SUNDAY = date(2026, 4, 19)


def _ride(day: date, minutes: int = 90, **fields) -> dict:
    return {
        "date": day.isoformat(),
        "workoutType": "endurance",
        "title": "Endurance Ride",
        "description": "Steady.",
        "durationMinutes": minutes,
        **fields,
    }


def _rest(day: date, words: str = "Rest.") -> dict:
    return {
        "date": day.isoformat(),
        "workoutType": "rest",
        "title": "Rest Day",
        "description": words,
        "durationMinutes": 0,
    }


def _holds(response, updates, plan, before=None) -> bool:
    result = {"response": response, "plan_updates": updates}
    return ai_service.claim_holds(result, before=before, plan=plan, today=TODAY)


# --- A state the plan already holds --------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        "Ich habe die Fahrt am Samstag auf 60 Minuten gekürzt.",
        "Ich habe die Fahrt am Samstag von 100 auf 60 Minuten gekürzt.",
        "Samstag ist jetzt eine Stunde lang, statt 100 Minuten.",
        "Ich habe den Plan im Blick. Am Samstag sind es nun 60 Minuten.",
        "I've shortened Saturday's ride to 60 minutes.",
        "Saturday is now 1 h.",
    ],
)
def test_a_length_the_day_already_has_is_no_missing_change(response):
    plan = [_ride(SATURDAY, 60), _ride(SUNDAY, 120)]
    assert _holds(response, [_ride(SATURDAY, 60, description="Easy.")], plan)


@pytest.mark.parametrize(
    "response",
    [
        # Another length than the plan holds.
        "Ich habe die Fahrt am Samstag auf 45 Minuten gekürzt.",
        "Ich habe die Fahrt am Samstag von 60 auf 45 Minuten gekürzt.",
        "Ich habe die Fahrt am Samstag um 60 Minuten gekürzt.",
        # Nothing that could be compared.
        "Ich habe den Plan jetzt direkt angepasst.",
        "Ich habe die Fahrt am Samstag härter gemacht.",
        "Samstag ist jetzt ein Ruhetag.",
        # One day holds, the other does not.
        "Samstag ist jetzt 60 Minuten lang. Den Sonntag habe ich auf 90 Minuten gekürzt.",
        # A question states nothing.
        "Soll ich Samstag auf 60 Minuten gekürzt lassen?",
        "",
    ],
)
def test_a_change_the_plan_does_not_hold_is_still_missing(response):
    plan = [_ride(SATURDAY, 60), _ride(SUNDAY, 120)]
    assert not _holds(response, list(plan), plan)


def test_a_rest_day_the_plan_already_has_is_no_missing_change():
    plan = [_rest(SATURDAY), _ride(SUNDAY)]
    update = [_rest(SATURDAY, "Feet up.")]

    assert _holds("Samstag ist jetzt ein Ruhetag.", update, plan)
    assert _holds("I've made Saturday a rest day.", update, plan)
    assert not _holds("Samstag ist jetzt 60 Minuten lang.", update, plan)
    # Sunday is claimed, and the update for it still holds a ride.
    assert not _holds("Sonntag ist jetzt ein Ruhetag.", [_ride(SUNDAY)], plan)


def test_a_reply_without_updates_is_not_confirmed_by_the_plan_alone():
    """Nothing says which of the plan's Saturdays it means."""
    plan = [_ride(SATURDAY, 60)]
    assert not _holds("Samstag ist jetzt 60 Minuten lang.", [], plan)


# --- What the app changed for this message -------------------------------------


def test_the_app_s_own_change_of_the_turn_carries_the_claim():
    before = [_ride(SATURDAY), _ride(SUNDAY), _ride(date(2026, 4, 25))]
    plan = [_rest(SATURDAY), _rest(SUNDAY), _ride(date(2026, 4, 25))]
    said = "Ich habe deinen Plan auf Ruhe umgestellt."

    assert _holds(said, [_rest(SATURDAY, "Fieber.")], plan, before)
    assert _holds(said, [], plan, before)
    assert _holds("Samstag habe ich gestrichen.", [], plan, before)
    # Nothing changed for this message.
    assert not _holds(said, [_rest(SATURDAY, "Fieber.")], plan, plan)
    assert not _holds(said, [], plan, None)
    # A day the app left alone.
    other = _ride(date(2026, 4, 25), description="Easy.")
    assert not _holds("Den 25.4. habe ich leichter gemacht.", [other], plan, before)


def test_a_past_day_is_no_change_of_the_turn():
    yesterday = TODAY - timedelta(days=1)
    before, plan = [_ride(yesterday)], [_ride(yesterday, completed=True)]
    assert not _holds("Ich habe den Plan angepasst.", [], plan, before)


# --- Through the chat ----------------------------------------------------------


async def _chat(client, auth_headers, plan, question, *replies):
    """One question through the app with the model's ``replies``: the answer, the
    number of coach calls, and the stored plan."""
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await plan_pipeline.commit_plan(db, user, plan, base_plan=[], source="generate")
        await db.commit()
    asked = []

    async def model(provider, system_prompt, messages, **kwargs):
        asked.append(messages)
        return json.dumps(replies[min(len(asked), len(replies)) - 1])

    with patch.object(ai_service, "_chat_history", side_effect=model):
        response = await client.post(
            ASK,
            headers={**auth_headers, "X-App-Language": "de"},
            json={"question": question},
        )
    assert response.status_code == 200, response.text
    async with TestSessionLocal() as db:
        stored = (await crud.get_training_plan(db, user_id)).plan
    return response.json(), len(asked), stored


def _kinds(body: dict) -> list[str]:
    return [note["kind"] for note in body.get("notes") or []]


@pytest.mark.asyncio
async def test_a_fever_s_rest_days_carry_the_reply_that_names_them(
    client, auth_headers
):
    today = app_today()
    week = [_ride(today + timedelta(days=n)) for n in range(1, 6)]
    reply = {
        "response": "Mit Fieber wird nicht trainiert. "
        "Ich habe deinen Plan für die kommenden Tage auf Ruhe umgestellt.",
        "claims": CLAIMED,
        "changeMode": "applied",
        "affectedUntil": week[-1]["date"],
        "reportedState": {"kind": "fever"},
        "planUpdates": [
            {**_rest(date.fromisoformat(d["date"]), "Fieber."), "summary": "Ruhe."}
            for d in week
        ],
    }

    body, asked, stored = await _chat(
        client,
        auth_headers,
        week,
        "Seit heute habe ich Halsweh und 38,5 Fieber.",
        reply,
    )

    # The fever's own note says what the plan holds now (ai-trainer-ops#446).
    assert FEVER_PLAN in _kinds(body)
    assert UNCARRIED_CLAIM not in _kinds(body)
    assert asked == 1
    assert [planned_minutes(day) for day in stored] == [0] * 5
    # The screen gets the rest days.
    assert [planned_minutes(day) for day in body["updatedPlan"]] == [0] * 5


@pytest.mark.asyncio
async def test_a_claim_about_a_day_the_fever_left_alone_keeps_both_notes(
    client, auth_headers
):
    """That the app moved the plan excuses only a claim about what it moved."""
    today = app_today()
    late = today + timedelta(days=25)
    week = [_ride(today + timedelta(days=1)), _ride(late)]
    reply = {
        "response": "Mit Fieber wird nicht trainiert. "
        f"Den {late.day}.{late.month}. habe ich gekürzt.",
        "claims": CLAIMED,
        "planUpdates": [],
    }

    body, _asked, stored = await _chat(
        client,
        auth_headers,
        week,
        "Seit heute habe ich Halsweh und 38,5 Fieber.",
        reply,
    )

    assert {FEVER_PLAN, UNCARRIED_CLAIM} <= set(_kinds(body))
    assert planned_minutes(stored[-1]) == 90


@pytest.mark.asyncio
async def test_a_hold_only_the_reply_set_off_carries_its_claim(client, auth_headers):
    """The model heard the fever, the app's words list did not: the days are
    rested after the reply was judged."""
    today = app_today()
    week = [_ride(today + timedelta(days=n)) for n in range(1, 4)]
    reply = {
        "response": "Dann wird jetzt nicht trainiert. "
        "Ich habe deinen Plan auf Ruhe umgestellt.",
        "claims": CLAIMED,
        "reportedState": {"kind": "fever"},
        "planUpdates": [],
    }

    body, _asked, stored = await _chat(
        client,
        auth_headers,
        week,
        "Mir geht's heute irgendwie nicht so gut, alles zäh.",
        reply,
    )

    assert planned_minutes(stored[0]) == 0
    assert UNCARRIED_CLAIM not in _kinds(body)


@pytest.mark.asyncio
async def test_a_ride_cut_the_turn_before_needs_no_second_change(client, auth_headers):
    day = app_today() + timedelta(days=3)
    name = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag")
    said = [*name, "Sonntag"][day.weekday()]
    reply = {
        "response": f"Gern, die Ausfahrt am {said} habe ich auf 60 Minuten gekürzt.",
        "claims": CLAIMED,
        "changeMode": "applied",
        "planUpdates": [
            {**_ride(day, 60, description="Locker."), "summary": "Kürzer."}
        ],
    }

    body, asked, _stored = await _chat(
        client,
        auth_headers,
        [_ride(day, 60)],
        f"Am {said} habe ich nur eine Stunde. Kürzt du die Fahrt?",
        reply,
    )

    assert UNCARRIED_CLAIM not in _kinds(body)
    assert asked == 1


@pytest.mark.asyncio
async def test_a_change_that_reached_no_plan_keeps_its_note(client, auth_headers):
    day = app_today() + timedelta(days=3)
    reply = {
        "response": "Ich habe deinen Plan angepasst.",
        "claims": CLAIMED,
        "planUpdates": [],
    }

    body, asked, stored = await _chat(
        client, auth_headers, [_ride(day)], "Mach es bitte kürzer.", reply, reply
    )

    assert asked == 2
    assert _kinds(body) == [UNCARRIED_CLAIM]
    assert planned_minutes(stored[0]) == 90


# --- A reply that only offers --------------------------------------------------


@pytest.mark.parametrize(
    ("reply", "offers"),
    [
        (
            "Lass uns die Fahrt am Samstag auf 60 Minuten kürzen, falls du noch müde "
            "bist. Wie klingt das?",
            True,
        ),
        ("Ich würde Samstag kürzen. Passt das für dich?", True),
        ("Soll ich Samstag kürzen?", True),
        ("Let's cut Saturday to 60 minutes. Does that work for you?", True),
        ("I'd suggest an easy hour on Saturday.", True),
        # It says that it is done: entered, whatever it asks after that.
        ("Ich habe Samstag auf 60 Minuten gekürzt. Passt das für dich?", False),
        ("Samstag ist jetzt eine lockere Stunde. Wie klingt das?", False),
        ("I've cut Saturday to 60 minutes. Does that work for you?", False),
        ("Saturday is now an easy hour. How does that sound?", False),
        ("Erledigt! Passt das für dich?", False),
        # A change of the athlete's own named beside it: not sure, so entered.
        ("Let's cut Saturday. Does that fit how you've changed your week?", False),
        # Neither offered nor said to be done: entered, as before.
        ("Am Samstag reicht eine lockere Stunde.", False),
    ],
)
def test_the_words_decide_when_a_proposal_also_claims_the_change(reply, offers):
    assert change_mode.proposes("proposed", True, reply) is offers
    # Entered by the reply's own mode: the words do not take it back.
    assert change_mode.proposes("applied", True, reply) is False


@pytest.mark.asyncio
async def test_a_change_only_put_to_the_athlete_is_not_saved(client, auth_headers):
    day = app_today() + timedelta(days=3)
    reply = {
        "response": "Lass uns die nächste Ausfahrt auf 60 Minuten kürzen, wenn du dann "
        "noch müde bist. Wie klingt das für dich?",
        "claims": CLAIMED,
        "changeMode": "proposed",
        "planUpdates": [{**_ride(day, 60), "summary": "Nur 60 Minuten."}],
    }

    body, _asked, stored = await _chat(
        client, auth_headers, [_ride(day)], "Ich bin heute müde.", reply
    )

    assert planned_minutes(stored[0]) == 90
    assert body["planProposal"]["updates"][0]["durationMinutes"] == 60
    assert not body.get("planUpdates")
    assert UNCARRIED_CLAIM not in _kinds(body)
