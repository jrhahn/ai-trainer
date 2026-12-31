"""The coach's first message to an athlete who connected their rides first.

The opening message was written for an account with nothing on record. Someone
who connects intervals.icu in the onboarding has weeks of rides stored by the
time it is written, and read "there are no rides to measure yet" and a question
about how many hours a week they ride.
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

import models
from services import opening_message, prompts, starting_hypotheses
from services.dates import app_today
from tests.conftest import TestSessionLocal
from tests.test_opening_message_153 import (  # noqa: F401 - fixtures
    MODEL_HYPOTHESES,
    _coach_messages,
    _onboard,
    model_reply,
    one_date_for_the_test_and_the_server,
)

TODAY = date(2026, 12, 30)


def _rows(days_back, minutes=120):
    return [
        SimpleNamespace(
            activity_date=(TODAY - timedelta(days=n)).isoformat(),
            duration_seconds=minutes * 60,
        )
        for n in days_back
    ]


def test_four_weeks_of_rides_say_the_hours_a_week():
    # Sixteen rides of two hours over the four weeks: eight hours a week.
    facts = opening_message.ridden_facts(_rows([*range(0, 15), 27]), TODAY)
    assert facts == {
        "sessions": 16,
        "inTheLastDays": 28,
        "longestMinutes": 120,
        "hoursPerWeek": 8.0,
        "trainedTodayMinutes": 120,
    }


def test_a_few_days_of_rides_are_known_but_say_no_weekly_hours():
    facts = opening_message.ridden_facts(_rows([1, 3, 5]), TODAY)
    assert facts is not None
    assert facts["sessions"] == 3
    assert "hoursPerWeek" not in facts


@pytest.mark.parametrize(
    ("language", "offer", "done"),
    [
        ("German", "gleich loslegen", "Trainiert hast du heute ja schon."),
        ("English", "start right away", "You have trained today already."),
    ],
)
def test_no_offer_to_start_today_to_someone_who_trained_today(language, offer, done):
    """The rest day of the sign-up day came with an offer to start right away, to
    an athlete with that day's ride on record (ai-trainer-ops#438)."""
    rest = {"first_day_is_rest": True, "first_day_reason": "eases_in"}
    trained = opening_message.ridden_facts(_rows([0, 2]), TODAY)
    text = opening_message.fixed_message({**rest, "ridden": trained}, language)
    assert done in text and offer not in text
    system = prompts.opening_message_system(language, "cycling", trained)
    assert "never offer to start today" in system

    before = opening_message.ridden_facts(_rows([1, 2]), TODAY)
    text = opening_message.fixed_message({**rest, "ridden": before}, language)
    assert offer in text and done not in text
    system = prompts.opening_message_system(language, "cycling", before)
    assert "if they want to start right away" in system


def test_the_summaries_keep_to_the_plan_below_them():
    for system in (
        prompts.refresh_login_summary_system(),
        prompts.process_pending_feedbacks_system(),
    ):
        assert prompts.SUMMARY_PLAN_RULE in system


def test_no_ride_or_only_old_or_later_ones_are_no_facts():
    assert opening_message.ridden_facts([], TODAY) is None
    assert opening_message.ridden_facts(_rows([28, 60, -1]), TODAY) is None


@pytest.mark.parametrize(
    ("language", "known", "unknown"),
    [
        ("German", "deinen Fahrten der letzten Wochen", "keine einzige Fahrt"),
        ("English", "your rides of the last few weeks", "not seen a single ride"),
    ],
)
@pytest.mark.parametrize("rest", [False, True])
def test_the_fixed_message_names_the_rides_only_when_there_are_some(
    language, known, unknown, rest
):
    facts = {
        "answers": {},
        "first_day_is_rest": rest,
        "first_day_reason": "eases_in" if rest else None,
    }
    without = opening_message.fixed_message(facts, language)
    assert unknown in without and known not in without
    with_rides = opening_message.fixed_message(
        {**facts, "ridden": {"sessions": 20}}, language
    )
    assert known in with_rides and unknown not in with_rides
    # The rest day is no consequence of missing rides then.
    assert "Heute ist deshalb" not in with_rides
    assert "That is why today" not in with_rides


def test_a_known_volume_is_neither_parsed_nor_asked():
    parsed = starting_hypotheses.parse(MODEL_HYPOTHESES, without=("weekly_volume",))
    assert [h.category for h in parsed] == ["recovery"]
    for language in ("German", "English"):
        fixed = starting_hypotheses.fallback({}, language, volume_known=True)
        assert [h.category for h in fixed] == ["recovery", "experience"]
        assert all(h.statement in starting_hypotheses.GERMAN for h in fixed)
        # They pass the same gate as the model's own.
        as_model = [
            {
                "category": h.category,
                "statement": h.statement,
                "question": h.question,
                "options": h.options,
            }
            for h in fixed
        ]
        assert starting_hypotheses.parse(as_model) == fixed


def test_the_prompt_tells_the_two_cases_apart():
    without = prompts.opening_message_system("German", "cycling")
    assert "no rides to measure yet" in without
    assert "FACTS.ridden" not in without

    few = prompts.opening_message_system("German", "cycling", {"sessions": 3})
    known = prompts.opening_message_system(
        "German", "cycling", {"sessions": 16, "hoursPerWeek": 8.0}
    )
    for system in (few, known):
        assert "no rides to measure yet" not in system
        assert "sessions in FACTS.ridden" in system
        assert "new to this app, not back from a break" in system
    # The hours are asked about until the rides say them.
    assert "None about weekly_volume" not in few
    assert "None about weekly_volume" in known
    # A few minutes a week round to 0.0: known too, as the parser reads it.
    barely = prompts.opening_message_system(
        "German", "cycling", {"sessions": 3, "hoursPerWeek": 0.0}
    )
    assert "None about weekly_volume" in barely


async def _store_rides(days_back) -> None:
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        for n in days_back:
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=7000 + n,
                    activity_date=(app_today() - timedelta(days=n)).isoformat(),
                    sport_type="Ride",
                    duration_seconds=2 * 3600,
                )
            )
        await db.commit()


@pytest.mark.asyncio
async def test_imported_rides_reach_the_first_message(
    client,
    auth_headers,
    model_reply,  # noqa: F811
):
    calls, _ = model_reply
    await _store_rides(range(1, 28, 2))

    assert (await _onboard(client, auth_headers)).status_code == 200

    assert calls[0]["facts"]["ridden"]["hoursPerWeek"] == 7.0
    [message] = await _coach_messages()
    assert "3 bis 6 Stunden" not in message.content
    async with TestSessionLocal() as db:
        questions = (await db.scalars(select(models.AthleteInquiry.category))).all()
    assert sorted(questions) == ["starting_experience", "starting_recovery"]


@pytest.mark.asyncio
async def test_a_failing_model_leaves_a_fixed_message_that_knows_the_rides(
    client,
    auth_headers,
    model_reply,  # noqa: F811
):
    _, reply = model_reply
    reply["text"] = RuntimeError("model down")
    await _store_rides(range(1, 28, 2))

    await _onboard(client, auth_headers)

    [message] = await _coach_messages()
    assert "deinen Fahrten der letzten Wochen" in message.content
    assert "keine einzige Fahrt" not in message.content


@pytest.mark.asyncio
async def test_without_rides_nothing_changes(client, auth_headers, model_reply):  # noqa: F811
    calls, _ = model_reply
    await _onboard(client, auth_headers)
    assert "ridden" not in calls[0]["facts"]
    async with TestSessionLocal() as db:
        questions = (await db.scalars(select(models.AthleteInquiry.category))).all()
    assert "starting_weekly_volume" in questions
