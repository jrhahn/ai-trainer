"""Entered or offered: ``changeMode`` on a coach reply (ai-trainer-ops#391, C8).

The coach asked "Soll ich das so eintragen?" under a change the app had already
saved, and the athlete read it as nothing done. A reply now says whether its
plan updates are entered (``applied``) or only offered (``proposed``), and the
code holds it to that: an entered change is not asked about, and an offered one
is saved only when the athlete taps its button.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select

import crud
import models
from domain import change_mode
from domain.athlete_states import KIND_FEVER, StatedState
from services import chat_capture, coach_chat, plan_pipeline
from services.coach_schema import COACH_REPLY_SCHEMA
from services.dates import app_today
from domain.plan_day import planned_minutes
from services.prompts import ask_trainer_plan_updates_rule
from tests.conftest import TestSessionLocal
from tests.prompt_fixtures import BUILDERS

ASK = "/api/v1/ai/ask-trainer"
CHAT = "/api/v1/users/me/chat"

# A Saturday, and the Monday after it: the day of the review's case.
SATURDAY = date(2026, 12, 19)
MONDAY = date(2026, 12, 21)


def _strip(reply: str, days=(MONDAY,), *, german: bool = True) -> tuple[str, bool]:
    return change_mode.without_leave_question(
        reply, list(days), today=SATURDAY, german=german
    )


# --- The field ----------------------------------------------------------------


def test_the_schema_offers_the_two_modes_before_the_updates():
    spec = COACH_REPLY_SCHEMA["properties"]["changeMode"]
    order = COACH_REPLY_SCHEMA["propertyOrdering"]

    assert spec["enum"] == ["applied", "proposed"]
    assert order.index("changeMode") == order.index("planUpdates") - 1
    # Not required: a reply that changes nothing has no mode.
    assert "changeMode" not in COACH_REPLY_SCHEMA["required"]


@pytest.mark.parametrize("builder", ["ask_trainer_minimal", "ask_trainer_rich"])
def test_the_chat_prompt_says_what_each_mode_does(builder):
    prompt = BUILDERS[builder]()
    line = prompt[prompt.index('- "changeMode":') :].split("\n")[0]

    assert '"applied"' in line and '"proposed"' in line
    assert "never ask whether to enter it" in line
    assert "never that it is entered" in line
    # A plan stated with a maybe is offered, with a question (ai-trainer-ops#391 C8).
    assert "a plan they state with a maybe" in line


def test_a_plain_plan_counts_as_asking_and_a_maybe_is_never_let_pass():
    for workout in (None, {"date": "2026-12-21", "title": "Ride"}):
        rule = ask_trainer_plan_updates_rule(workout)
        assert "Monday I go bouldering" in rule
        assert "propose it or ask, never let it pass" in rule


@pytest.mark.parametrize(
    ("value", "mode"),
    [
        ("applied", "applied"),
        ("proposed", "proposed"),
        (" Proposed ", "proposed"),
        ("maybe", None),
        (None, None),
        (1, None),
    ],
)
def test_only_the_two_modes_are_read(value, mode):
    assert change_mode.change_mode_of(value) == mode


@pytest.mark.parametrize(
    ("mode", "claim", "offered"),
    [
        ("proposed", None, True),
        ("proposed", False, True),
        # Said "Hab ich eingetragen": entered, so the words hold.
        ("proposed", True, False),
        ("applied", None, False),
        ("applied", False, False),
        # Left out: entered, as before the field existed.
        (None, None, False),
    ],
)
def test_only_a_proposal_that_does_not_claim_a_change_is_offered(mode, claim, offered):
    said = "Hab ich eingetragen: Montag ist Bouldertag."
    assert change_mode.proposes(mode, claim, said) is offered


# --- The question taken out of an entered change --------------------------------


@pytest.mark.parametrize(
    ("reply", "kept"),
    [
        (
            "Montag ist jetzt Bouldern statt der Ausfahrt. Soll ich das so eintragen?",
            "Montag ist jetzt Bouldern statt der Ausfahrt. "
            "Ich habe es so in deinen Plan eingetragen.",
        ),
        (
            "Montag ist eingetragen: Bouldern. Soll ich das so übernehmen?",
            "Montag ist eingetragen: Bouldern.",
        ),
        (
            "Klar. Soll ich dir am Montag Bouldern eintragen?",
            "Klar. Ich habe es so in deinen Plan eingetragen.",
        ),
        (
            "Ich habe Montag zum Ruhetag gemacht, oder soll ich es anders eintragen?",
            "Ich habe Montag zum Ruhetag gemacht.",
        ),
        (
            "Gute Idee.\n\nMöchtest du, dass ich das so übernehme?\n\nViel Spaß!",
            "Gute Idee.\n\nIch habe es so in deinen Plan eingetragen.\n\nViel Spaß!",
        ),
        (
            "Soll ich es so eintragen? Viel Spaß beim Bouldern.",
            "Ich habe es so in deinen Plan eingetragen. Viel Spaß beim Bouldern.",
        ),
        (
            "Passt das so, oder soll ich den Plan anpassen?",
            "Ich habe es so in deinen Plan eingetragen.",
        ),
    ],
)
def test_a_question_asking_leave_for_the_entered_change_is_taken_out(reply, kept):
    assert _strip(reply) == (kept, True)


def test_in_english_the_confirmation_is_english():
    assert _strip("Good call. Shall I add this to your plan?", german=False) == (
        "Good call. I've added it to your plan.",
        True,
    )
    assert _strip(
        "I've made Monday a rest day. Do you want me to update Monday?", german=False
    ) == ("I've made Monday a rest day.", True)
    assert _strip("Monday is off. Shall I add it?", german=False) == (
        "Monday is off. I've added it to your plan.",
        True,
    )
    assert _strip(
        "I saved the long ride from your plan for Sunday. Shall I add this?",
        german=False,
    )[0].endswith("I've added it to your plan.")
    # A short tail is still leave (review of #1457).
    for asked in ("Shall I add it, too?", "Shall I add it to your plan as well?"):
        assert _strip(f"Monday is off. {asked}", german=False)[1]
    # "I added" says it is entered: no second confirmation.
    assert _strip("I added a rest day on Monday. Shall I add it?", german=False) == (
        "I added a rest day on Monday.",
        True,
    )
    # Neither does a future, a conditional or "set" as a noun (review of #1457).
    for said in (
        "I will set a reminder.",
        "I could have made it easier.",
        "I would have added a day if you asked.",
        "I think the set is fine.",
        "I set a reminder for Friday.",
        "I made a note of it.",
    ):
        assert _strip(f"{said} Shall I add it?", german=False) == (
            f"{said} I've added it to your plan.",
            True,
        )
    # Naming the plan says nothing was entered either (review of #1457).
    assert _strip(
        "Your plan still has the long ride on Saturday. Shall I add this?",
        german=False,
    ) == (
        "Your plan still has the long ride on Saturday. I've added it to your plan.",
        True,
    )
    # "Is now" says nothing was entered (review of #1457): the reply says so.
    assert _strip(
        "Monday is now harder. Shall I add this to your plan?", german=False
    ) == ("Monday is now harder. I've added it to your plan.", True)


@pytest.mark.parametrize(
    "reply",
    [
        # Another day: a new offer, not leave for the change made.
        "Montag ist frei. Soll ich dir am Samstag eine längere Einheit eintragen?",
        "Montag ist frei. Soll ich das am Samstag auch so eintragen?",
        "Monday is off. Should I add a longer ride on Saturday?",
        # A question that asks no leave.
        "Montag ist frei. Wie fühlen sich deine Beine an?",
        # Asks leave, but for nothing to enter.
        "Montag ist frei. Soll ich dir erklären, warum?",
        # Offers something new, with no day named (review of #1457).
        "Monday is off. Want me to make it easier next week?",
        "Montag ist frei. Soll ich es dir nächste Woche leichter machen?",
        "Monday is off. Should I change it if the weather turns?",
        "Monday is off. Want me to make it easier and add a rest day?",
        "Monday is off. Shall I add it to next week too?",
        "Monday is off. Should I save it for later if you're tired?",
        # No question at all.
        "Montag ist frei. Soll ich das so eintragen.",
        "",
    ],
)
def test_any_other_question_stays(reply):
    assert _strip(reply) == (reply, False)


def test_a_question_naming_a_changed_day_by_tomorrow_is_taken_out():
    sunday = SATURDAY + timedelta(days=1)

    assert _strip("Erledigt. Soll ich dir morgen frei geben?", days=[sunday]) == (
        "Erledigt. Ich habe es so in deinen Plan eingetragen.",
        True,
    )


# --- apply_reply -------------------------------------------------------------


def _iso(offset: int) -> str:
    return (app_today() + timedelta(days=offset)).isoformat()


def _week() -> list[dict]:
    return [
        {
            "date": _iso(offset),
            "workoutType": "endurance",
            "title": f"Easy {offset}",
            "description": "Easy aerobic ride",
            "durationMinutes": 60,
        }
        for offset in range(1, 8)
    ]


def _captured(plan: list[dict], **fields) -> chat_capture.Captured:
    values: dict = {
        "plan": plan,
        "profile": {},
        "availability_constraints": [],
        "lifted_constraints": [],
        "captured_constraints": [],
        "new_location": None,
        "captured_goals": [],
        "captured_states": [],
        "illness_restored": {},
        "illness_easy_until": None,
        "heart_rate_stripped": False,
        "red_flag": None,
        "heart_rate_newly_off": False,
        "race_proposal": None,
        "race_offer": None,
        "profile_proposal": None,
        "captured_day_preferences": [],
    }
    values.update(fields)
    return chat_capture.Captured(**values)


def _rest(offset: int) -> dict:
    return {
        "date": _iso(offset),
        "workoutType": "rest",
        "title": "Bouldern",
        "description": "Bouldern statt Ausfahrt",
        "durationMinutes": 0,
    }


async def _apply(db, user, result: dict) -> coach_chat.ReplyOutcome:
    plan = (
        await plan_pipeline.commit_plan(
            db, user, _week(), base_plan=[], source="generate"
        )
    ).plan
    return await coach_chat.apply_reply(
        db,
        user,
        result,
        _captured(plan),
        question="Montag geh ich bouldern.",
        already_in_chat=False,
        notes_in_german=True,
        timezone_name="UTC",
    )


def _day(plan: list[dict], offset: int) -> dict:
    return next(d for d in plan if d["date"] == _iso(offset))


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["applied", None])
async def test_an_entered_change_is_saved_and_not_asked_about(db, user, mode):
    result = {
        "response": "Gute Idee, dann ist das ein Bouldertag. Soll ich das so eintragen?",
        "plan_updates": [_rest(1)],
        "day_summaries": [{"date": _iso(1), "summary": "Bouldern statt Ausfahrt."}],
        "change_mode": mode,
        "claims": {"plan_changed": False},
    }

    outcome = await _apply(db, user, result)

    said = "Gute Idee, dann ist das ein Bouldertag. Ich habe es so in deinen Plan eingetragen."
    assert result["response"] == said
    [reply] = [m for m in await crud.get_chat_messages(db, user.id) if m.role != "user"]
    assert reply.content == said
    assert reply.plan_update_count == 1
    assert outcome.plan_proposal is None
    assert planned_minutes(_day(outcome.updated_plan, 1)) == 0


@pytest.mark.asyncio
async def test_a_proposed_change_saves_nothing_and_is_kept_with_the_reply(db, user):
    result = {
        "response": "Wenn du Montag bouldern gehst, würde ich die Ausfahrt streichen. Soll ich?",
        "plan_updates": [_rest(1)],
        "day_summaries": [
            {"date": _iso(1), "summary": "Bouldern statt Ausfahrt."},
            {"date": _iso(3), "summary": "Not proposed."},
        ],
        "change_mode": "proposed",
        "claims": {"plan_changed": False},
    }

    outcome = await _apply(db, user, result)

    # The question stays: nothing was entered.
    assert result["response"].endswith("Soll ich?")
    assert outcome.updated_plan is None
    assert outcome.plan_updates == []
    assert outcome.day_summaries == []
    stored = (await crud.get_training_plan(db, user.id)).plan
    assert planned_minutes(_day(stored, 1)) == 60
    assert outcome.plan_proposal == {
        "updates": [_rest(1)],
        "daySummaries": [{"date": _iso(1), "summary": "Bouldern statt Ausfahrt."}],
    }
    [reply] = [m for m in await crud.get_chat_messages(db, user.id) if m.role != "user"]
    assert reply.plan_update_count is None
    assert reply.offers_json == {
        "planProposal": outcome.plan_proposal,
        "resolved": {},
    }


@pytest.mark.asyncio
async def test_a_proposal_that_says_it_is_entered_is_entered(db, user):
    result = {
        "response": "Hab ich eingetragen: Montag ist Bouldertag.",
        "plan_updates": [_rest(1)],
        "change_mode": "proposed",
        "claims": {"plan_changed": True},
    }

    outcome = await _apply(db, user, result)

    assert outcome.plan_proposal is None
    assert planned_minutes(_day(outcome.updated_plan, 1)) == 0


@pytest.mark.asyncio
async def test_a_proposal_for_a_day_outside_the_plan_offers_nothing(db, user):
    result = {
        "response": "Soll ich das eintragen?",
        "plan_updates": [{**_rest(1), "date": _iso(40)}],
        "change_mode": "proposed",
        "claims": {"plan_changed": False},
    }

    outcome = await _apply(db, user, result)

    assert outcome.plan_proposal is None
    [reply] = [m for m in await crud.get_chat_messages(db, user.id) if m.role != "user"]
    assert reply.offers_json is None


# --- The tap -----------------------------------------------------------------


async def _seed_plan(days: list[dict] | None = None) -> models.User:
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        await plan_pipeline.commit_plan(
            db, user, days or _week(), base_plan=[], source="generate"
        )
        await db.commit()
        return user


async def _propose(client, auth_headers, mock_ai_service, updates=None) -> dict:
    mock_ai_service["ask_trainer"].return_value = {
        "response": "Dann würde ich Montag die Ausfahrt streichen.",
        "plan_updates": updates or [_rest(1)],
        "day_summaries": [{"date": _iso(1), "summary": "Bouldern statt Ausfahrt."}],
        "change_mode": "proposed",
        "claims": {"plan_changed": False, "ftp_changed": False},
        "sources": [],
    }
    reply = await client.post(
        ASK,
        headers=auth_headers,
        json={"question": "Montag geh ich vermutlich bouldern."},
    )
    assert reply.status_code == 200
    return reply.json()


async def _stored_day(user_id: str, offset: int) -> dict:
    async with TestSessionLocal() as db:
        return _day((await crud.get_training_plan(db, user_id)).plan, offset)


def _tap(message_id: str) -> str:
    return f"{CHAT}/{message_id}/plan-proposal"


@pytest.mark.asyncio
async def test_the_tap_enters_the_offered_change(client, auth_headers, mock_ai_service):
    user = await _seed_plan()
    body = await _propose(client, auth_headers, mock_ai_service)

    assert body["planProposal"]["daySummaries"] == [
        {"date": _iso(1), "summary": "Bouldern statt Ausfahrt."}
    ]
    assert body["planProposal"]["updates"][0]["date"] == _iso(1)
    assert body.get("updatedPlan") is None
    assert planned_minutes(await _stored_day(user.id, 1)) == 60

    tapped = await client.post(_tap(body["messageId"]), headers=auth_headers)

    assert tapped.status_code == 200
    applied = tapped.json()
    assert applied["planUpdateCount"] == 1
    assert applied["offers"]["resolved"] == {"planProposal": "accepted"}
    assert applied["daySummaries"] == body["planProposal"]["daySummaries"]
    assert planned_minutes(_day(applied["plan"], 1)) == 0
    stored = await _stored_day(user.id, 1)
    assert planned_minutes(stored) == 0
    # The athlete's own change: pinned, so no overnight run undoes it.
    assert stored["source"] == "user"

    # After a reload the reply reads as one that changed the plan, without a button.
    history = (await client.get(CHAT, headers=auth_headers)).json()["messages"]
    reply = next(m for m in history if m["id"] == body["messageId"])
    assert reply["planUpdateCount"] == 1
    assert reply["daySummaries"] == body["planProposal"]["daySummaries"]
    assert reply["offers"]["resolved"] == {"planProposal": "accepted"}

    # A second tap enters nothing twice.
    again = await client.post(_tap(body["messageId"]), headers=auth_headers)
    assert again.status_code == 200
    assert again.json()["planUpdateCount"] == 1
    async with TestSessionLocal() as db:
        history_rows = await crud.list_plan_day_history(db, user.id, date=_iso(1))
    assert [row.source for row in history_rows if row.applied].count(
        "coach_proposal"
    ) == 1


@pytest.mark.asyncio
async def test_a_dismissed_offer_is_not_entered(client, auth_headers, mock_ai_service):
    user = await _seed_plan()
    body = await _propose(client, auth_headers, mock_ai_service)
    dismissed = await client.post(
        f"{CHAT}/{body['messageId']}/offers/planProposal/resolve",
        headers=auth_headers,
        json={"outcome": "dismissed"},
    )
    assert dismissed.status_code == 200

    tapped = await client.post(_tap(body["messageId"]), headers=auth_headers)

    assert tapped.status_code == 409
    assert planned_minutes(await _stored_day(user.id, 1)) == 60


@pytest.mark.asyncio
async def test_an_offer_is_not_marked_accepted_without_being_entered(
    client, auth_headers, mock_ai_service
):
    user = await _seed_plan()
    body = await _propose(client, auth_headers, mock_ai_service)

    marked = await client.post(
        f"{CHAT}/{body['messageId']}/offers/planProposal/resolve",
        headers=auth_headers,
        json={"outcome": "accepted"},
    )

    assert marked.status_code == 400
    assert planned_minutes(await _stored_day(user.id, 1)) == 60
    tapped = await client.post(_tap(body["messageId"]), headers=auth_headers)
    assert tapped.status_code == 200


@pytest.mark.asyncio
async def test_an_offer_a_constraint_now_blocks_enters_nothing(
    client, auth_headers, mock_ai_service
):
    user = await _seed_plan()
    intervals = {
        "date": _iso(2),
        "workoutType": "intervals",
        "title": "VO2max",
        "description": "5x4 min",
        "durationMinutes": 75,
    }
    body = await _propose(client, auth_headers, mock_ai_service, [intervals])
    async with TestSessionLocal() as db:
        await crud.upsert_availability_constraint(
            db, user.id, constraint_type="no_training", constraint_date=_iso(2)
        )
        await db.commit()

    async with TestSessionLocal() as db:
        history_before = len(await crud.list_plan_day_history(db, user.id))

    tapped = await client.post(_tap(body["messageId"]), headers=auth_headers)

    assert tapped.status_code == 409
    assert (await _stored_day(user.id, 2))["workoutType"] == "endurance"
    # Nothing of the write stays behind (review of #1457).
    async with TestSessionLocal() as db:
        assert len(await crud.list_plan_day_history(db, user.id)) == history_before
        row = await db.get(models.ChatMessage, body["messageId"])
        assert row.offers_json["resolved"] == {}
        assert row.plan_update_count is None


@pytest.mark.asyncio
async def test_an_offer_for_a_day_now_over_enters_nothing(
    client, auth_headers, mock_ai_service
):
    yesterday = {**_week()[0], "date": _iso(-1), "title": "Yesterday"}
    user = await _seed_plan([yesterday, *_week()])
    assert planned_minutes(await _stored_day(user.id, -1)) == 60
    body = await _propose(client, auth_headers, mock_ai_service)
    async with TestSessionLocal() as db:
        row = await db.get(models.ChatMessage, body["messageId"])
        offers = dict(row.offers_json)
        proposal = dict(offers["planProposal"])
        proposal["updates"] = [{**_rest(1), "date": _iso(-1)}]
        row.offers_json = {**offers, "planProposal": proposal}
        await db.commit()

    tapped = await client.post(_tap(body["messageId"]), headers=auth_headers)

    assert tapped.status_code == 409
    assert planned_minutes(await _stored_day(user.id, -1)) == 60


@pytest.mark.asyncio
async def test_the_health_hold_applies_to_what_the_tap_enters(
    client, auth_headers, mock_ai_service
):
    user = await _seed_plan()
    intervals = {
        "date": _iso(2),
        "workoutType": "vo2max",
        "title": "VO2max",
        "description": "5x4 min",
        "durationMinutes": 75,
    }
    body = await _propose(client, auth_headers, mock_ai_service, [intervals])
    async with TestSessionLocal() as db:
        today = app_today()
        await crud.record_state(
            db, user.id, StatedState(KIND_FEVER, today, None, said_on=today), today
        )
        await db.commit()

    tapped = await client.post(_tap(body["messageId"]), headers=auth_headers)

    # Entered as the athlete's change, and rested by the fever hold all the same.
    assert tapped.status_code == 200
    assert planned_minutes(await _stored_day(user.id, 2)) == 0


@pytest.mark.asyncio
async def test_another_athletes_offer_is_not_found(
    client, auth_headers, mock_ai_service
):
    await _seed_plan()
    body = await _propose(client, auth_headers, mock_ai_service)
    other = await client.post(
        "/api/v1/auth/register",
        json={
            "name": "Other",
            "email": "other@example.com",
            "password": "Str0ng!Pass",
        },
    )
    headers = {"Authorization": f"Bearer {other.json()['access_token']}"}

    tapped = await client.post(_tap(body["messageId"]), headers=headers)

    assert tapped.status_code == 404


@pytest.mark.asyncio
async def test_a_reply_without_an_offer_is_not_found(
    client, auth_headers, mock_ai_service
):
    await _seed_plan()
    mock_ai_service["ask_trainer"].return_value = {
        "response": "Fahr locker.",
        "plan_updates": [],
        "claims": {"plan_changed": False, "ftp_changed": False},
        "sources": [],
    }
    body = (
        await client.post(ASK, headers=auth_headers, json={"question": "Und morgen?"})
    ).json()

    tapped = await client.post(_tap(body["messageId"]), headers=auth_headers)

    assert tapped.status_code == 404
