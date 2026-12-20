"""The coach's question about a ride, after review finding C13 (ai-trainer-ops#391).

The ride review told the coach to say it was unsure how to rate a ride and ask
what it was whenever the classification was low or medium. ``mixed`` is always
medium and almost every outdoor ride is mixed, so the same question came after
every ride, unanswered five times in a row, and the note's language changed from
ride to ride. Three rules now hold:

- after two unanswered questions the coach asks no more, until the athlete
  answers one or says something about a ride;
- a ``mixed`` ride outdoors is no reason to ask;
- the note is written in the athlete's interface language.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from unittest.mock import patch

import pytest

import crud
import models
import services.ai_service as ai_service
from domain.ride_purpose_question import (
    ATHLETE_STATED_CONFIDENCE,
    QUESTION_ANSWERED,
    QUESTION_SKIPPED,
    classification_unclear,
    may_ask_about_classification,
    unanswered_classification_questions,
    without_questions,
)
from services import ride_matching
from services.prompts import rate_workout_system, rate_workout_user
from tests.conftest import TestSessionLocal


@dataclass
class Ride:
    ride_purpose: str | None = "unknown"
    classification_confidence: str | None = "low"
    purpose_question_status: str | None = None
    sport_type: str | None = "Ride"
    coach_note: str | None = (
        "Ich bin mir nicht sicher, wie ich die Fahrt einordnen soll."
    )
    user_note: str | None = None


# --- mixed outdoors is no reason to ask -----------------------------------


@pytest.mark.parametrize(
    "sport_type", ["Ride", "MountainBikeRide", "GravelRide", "EMountainBikeRide"]
)
def test_a_mixed_ride_outdoors_is_not_unclear(sport_type):
    assert not classification_unclear(
        ride_purpose="mixed", classification_confidence="medium", sport_type=sport_type
    )


def test_a_mixed_ride_indoors_is_still_unclear():
    assert classification_unclear(
        ride_purpose="mixed",
        classification_confidence="medium",
        sport_type="VirtualRide",
    )


@pytest.mark.parametrize(
    ("purpose", "confidence"),
    [
        ("unknown", "low"),
        (None, None),
        ("short_hard_effort", "low"),
        ("tempo", "medium"),
    ],
)
def test_an_unclear_ride_outdoors_is_still_unclear(purpose, confidence):
    assert classification_unclear(
        ride_purpose=purpose, classification_confidence=confidence, sport_type="Ride"
    )


def test_a_clear_or_named_ride_is_not_unclear():
    assert not classification_unclear(
        ride_purpose="endurance", classification_confidence="high", sport_type="Ride"
    )
    assert not classification_unclear(
        ride_purpose="unknown",
        classification_confidence=ATHLETE_STATED_CONFIDENCE,
        sport_type="Ride",
    )


# --- the cap after two unanswered questions -------------------------------


def test_two_unanswered_questions_stop_the_next_one():
    earlier = [Ride(), Ride()]
    assert unanswered_classification_questions(earlier) == 2
    assert not may_ask_about_classification(earlier)


def test_one_unanswered_question_still_allows_the_next():
    assert may_ask_about_classification([Ride()])
    assert may_ask_about_classification([])


@pytest.mark.parametrize(
    "answered",
    [
        Ride(purpose_question_status=QUESTION_ANSWERED),
        Ride(purpose_question_status=QUESTION_SKIPPED),
        Ride(classification_confidence=ATHLETE_STATED_CONFIDENCE),
        Ride(user_note="Das waren 3x10 min am Berg."),
    ],
)
def test_an_answer_resets_the_count(answered):
    """Newest first: an answer on the latest ride clears the older questions."""
    assert may_ask_about_classification([answered, Ride(), Ride(), Ride()])
    # One more unanswered question after the answer still leaves room.
    assert may_ask_about_classification([Ride(), answered, Ride(), Ride()])
    # Two after it stop it again.
    assert not may_ask_about_classification([Ride(), Ride(), answered, Ride()])


def test_rides_with_nothing_asked_neither_count_nor_reset():
    clear = Ride(ride_purpose="endurance", classification_confidence="high")
    unreviewed = Ride(coach_note=None)
    outdoor_mixed = Ride(ride_purpose="mixed", classification_confidence="medium")
    earlier = [clear, Ride(), unreviewed, outdoor_mixed, Ride()]
    assert unanswered_classification_questions(earlier) == 2


def test_without_questions_drops_only_the_questions():
    assert (
        without_questions(
            "Gute Fahrt, 1.5 h am Stück. Was war das für eine Einheit? Bleib morgen locker."
        )
        == "Gute Fahrt, 1.5 h am Stück. Bleib morgen locker."
    )
    assert without_questions("What was this ride?") == ""
    assert without_questions("Solid ride. Keep it easy") == "Solid ride. Keep it easy"


# --- the prompt ------------------------------------------------------------

_DAY = {"workoutType": "endurance", "title": "Endurance", "durationMinutes": 120}
_MIXED = {
    "ride_category": "mixed",
    "classification_confidence": "medium",
    "classification_reason": "Multiple interval types detected.",
    "avg_power_w": 190,
    "intervals_detected": [],
}


def test_the_prompt_asks_only_when_allowed():
    asking = rate_workout_user(_DAY, feedback={}, actual_ride_analysis=_MIXED)
    assert "ask them what they actually did" in asking
    assert "Do NOT ask the athlete" not in asking

    quiet = rate_workout_user(
        _DAY, feedback={}, actual_ride_analysis=_MIXED, ask_about_classification=False
    )
    assert "ask them what they actually did" not in quiet
    assert "Do NOT ask the athlete what kind of session" in quiet
    # The category is still not to be stated as fact.
    assert "not certain" in quiet


@pytest.mark.parametrize("language", ["German", "English"])
def test_the_system_prompt_names_the_interface_language(language):
    assert f"in {language}" in rate_workout_system(language)


def test_without_a_language_the_system_prompt_names_none():
    assert rate_workout_system() == rate_workout_system(None)
    assert "in German" not in rate_workout_system()


# --- the language of the note ---------------------------------------------

_RATED_DAY = {**_DAY, "feedback": {"actualDurationMinutes": 120}}
_GERMAN = {
    "feedback": "Das war eine ruhige Fahrt und du bist schön gleichmäßig geblieben.",
    "flag_for_adaptation": False,
}
_ENGLISH = {
    "feedback": "That was a calm ride and you stayed nice and steady with it.",
    "flag_for_adaptation": False,
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "wrong", "right"),
    [("German", _ENGLISH, _GERMAN), ("English", _GERMAN, _ENGLISH)],
)
async def test_a_note_in_the_other_language_is_written_again(language, wrong, right):
    replies = [json.dumps(wrong), json.dumps(right)]
    calls = []

    async def fake_chat(provider, system_prompt, user_msg, **kwargs):
        calls.append((system_prompt, user_msg))
        return replies[len(calls) - 1]

    with patch.object(ai_service, "_chat", side_effect=fake_chat):
        result = await ai_service.rate_completed_workout(
            _RATED_DAY, {}, provider="gemini", reply_language=language
        )

    assert result["feedback"] == right["feedback"]
    assert len(calls) == 2
    assert f"in {language}" in calls[0][0]
    assert f"in {language}" in calls[1][1]


@pytest.mark.asyncio
async def test_a_note_in_the_right_language_is_written_once():
    calls = []

    async def fake_chat(provider, system_prompt, user_msg, **kwargs):
        calls.append(user_msg)
        return json.dumps(_GERMAN)

    with patch.object(ai_service, "_chat", side_effect=fake_chat):
        result = await ai_service.rate_completed_workout(
            _RATED_DAY, {}, provider="gemini", reply_language="German"
        )

    assert result["feedback"] == _GERMAN["feedback"]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_a_second_note_no_better_keeps_the_first():
    async def fake_chat(provider, system_prompt, user_msg, **kwargs):
        return json.dumps(_ENGLISH)

    with patch.object(ai_service, "_chat", side_effect=fake_chat):
        result = await ai_service.rate_completed_workout(
            _RATED_DAY, {}, provider="gemini", reply_language="German"
        )

    assert result["feedback"] == _ENGLISH["feedback"]


# --- the review of a matched ride -----------------------------------------

_PLAN_DAY = {
    "date": "2026-12-19",
    "workoutType": "endurance",
    "title": "Endurance",
    "durationMinutes": 120,
}


async def _review(
    monkeypatch,
    *,
    earlier: list[dict],
    sport_type: str = "Ride",
    purpose: str = "unknown",
    confidence: str = "low",
    interface_language: str | None = "German",
    feedback: str = "Ruhige Fahrt. Was war das für eine Einheit?",
    streams: dict | None = None,
    later: int = 0,
) -> tuple[dict, str | None]:
    seen: dict = {}

    async def fake_rate(*args, **kwargs):
        seen.update(kwargs)
        return {"feedback": feedback}

    monkeypatch.setattr(ride_matching.ai_service, "rate_completed_workout", fake_rate)

    async with TestSessionLocal() as db:
        user = models.User(
            email=f"c13-{uuid.uuid4().hex}@example.com",
            name="Rider",
            hashed_password="x" * 20,
            is_onboarded=True,
            bike_type="road",
            training_goal="general_fitness",
            fitness_level="intermediate",
            current_ftp=250,
            ai_provider="gemini",
            interface_language=interface_language,
        )
        db.add(user)
        await db.flush()
        for index, fields in enumerate(earlier):
            row = await crud.upsert_ride_metric(
                db,
                user.id,
                strava_activity_id=391_000 + index,
                activity_date=f"2026-12-{10 + len(earlier) - index:02d}",
                sport_type=fields.get("sport_type", "Ride"),
                ride_purpose=fields.get("ride_purpose", "unknown"),
                classification_confidence=fields.get(
                    "classification_confidence", "low"
                ),
            )
            row.coach_note = fields.get("coach_note", "Was war das für eine Fahrt?")
            row.user_note = fields.get("user_note")
            row.purpose_question_status = fields.get("purpose_question_status")
        for index in range(later):
            row = await crud.upsert_ride_metric(
                db,
                user.id,
                strava_activity_id=392_000 + index,
                activity_date=f"2026-12-{20 + index:02d}",
                sport_type="Ride",
                ride_purpose="unknown",
                classification_confidence="low",
            )
            row.coach_note = "Was war das für eine Fahrt?"
        ride = await crud.upsert_ride_metric(
            db,
            user.id,
            strava_activity_id=391_999,
            activity_date="2026-12-19",
            sport_type=sport_type,
            duration_seconds=7200,
            ride_purpose=purpose,
            classification_confidence=confidence,
        )
        await crud.update_ride_match(
            db,
            ride,
            status=ride_matching.MATCH_AUTO,
            matched_plan_date="2026-12-19",
            matched_plan_slot=0,
            matched_plan_snapshot=_PLAN_DAY,
        )
        await db.commit()

        note, _ = await ride_matching.review_matched_ride_and_adapt(
            db, user, ride, [_PLAN_DAY], provider="gemini", streams=streams
        )
    return seen, note


@pytest.mark.asyncio
async def test_the_review_asks_while_under_the_cap(monkeypatch):
    seen, note = await _review(monkeypatch, earlier=[{}])
    assert seen["ask_about_classification"] is True
    assert note == "Ruhige Fahrt. Was war das für eine Einheit?"


@pytest.mark.asyncio
async def test_the_review_stops_asking_after_two_unanswered_questions(monkeypatch):
    seen, note = await _review(monkeypatch, earlier=[{}, {}])
    assert seen["ask_about_classification"] is False
    # Told not to ask, a question the model writes anyway is taken out.
    assert note == "Ruhige Fahrt."


@pytest.mark.asyncio
async def test_the_review_asks_again_after_an_answer(monkeypatch):
    seen, note = await _review(
        monkeypatch,
        earlier=[{"purpose_question_status": QUESTION_ANSWERED}, {}, {}],
    )
    assert seen["ask_about_classification"] is True
    assert note.endswith("?")


@pytest.mark.asyncio
async def test_the_review_does_not_ask_about_a_mixed_ride_outdoors(monkeypatch):
    seen, _ = await _review(
        monkeypatch, earlier=[], purpose="mixed", confidence="medium"
    )
    assert seen["ask_about_classification"] is False


@pytest.mark.asyncio
async def test_the_review_still_asks_about_a_mixed_ride_indoors(monkeypatch):
    seen, _ = await _review(
        monkeypatch,
        earlier=[],
        sport_type="VirtualRide",
        purpose="mixed",
        confidence="medium",
    )
    assert seen["ask_about_classification"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["German", "English"])
async def test_the_review_writes_in_the_interface_language(monkeypatch, language):
    seen, _ = await _review(monkeypatch, earlier=[], interface_language=language)
    assert seen["reply_language"] == language


@pytest.mark.asyncio
@pytest.mark.parametrize(("header", "language"), [("de", "German"), ("en", "English")])
async def test_rating_a_workout_writes_in_the_interface_language(
    client, auth_headers, mock_ai_service, header, language
):
    response = await client.post(
        "/api/v1/ai/rate-workout",
        headers={**auth_headers, "X-App-Language": header},
        json={
            "day": {
                **_PLAN_DAY,
                "description": "Steady",
                "feedback": {
                    "actualDurationMinutes": 110,
                    "perceivedEffort": 2,
                    "completedAt": "2026-12-19T12:00:00Z",
                },
            }
        },
    )

    assert response.status_code == 200
    kwargs = mock_ai_service["rate_completed_workout"].call_args.kwargs
    assert kwargs["reply_language"] == language


@pytest.mark.asyncio
async def test_the_review_does_not_ask_about_a_ride_the_athlete_named(monkeypatch):
    """The streams read as a ride too short to classify, but the athlete said
    what it was, and that stands."""
    n = 10 * 60
    short = {
        "watts": {"data": [150.0] * n},
        "time": {"data": [float(i) for i in range(n)]},
    }
    seen, _ = await _review(
        monkeypatch,
        earlier=[],
        purpose="endurance",
        confidence=ATHLETE_STATED_CONFIDENCE,
        streams=short,
    )
    assert seen["ask_about_classification"] is False
    seen, _ = await _review(
        monkeypatch, earlier=[], purpose="endurance", confidence="high", streams=short
    )
    assert seen["ask_about_classification"] is True


@pytest.mark.asyncio
async def test_a_ride_reviewed_late_counts_only_the_questions_before_it(monkeypatch):
    """Two unanswered questions on rides after this one do not cap its review."""
    seen, _ = await _review(monkeypatch, earlier=[], later=2)
    assert seen["ask_about_classification"] is True


@pytest.mark.asyncio
async def test_a_failed_second_note_keeps_the_first():
    calls = []

    async def fake_chat(provider, system_prompt, user_msg, **kwargs):
        calls.append(user_msg)
        if len(calls) == 2:
            raise ai_service.AIRateLimitError("busy")
        return json.dumps(_ENGLISH)

    with patch.object(ai_service, "_chat", side_effect=fake_chat):
        result = await ai_service.rate_completed_workout(
            _RATED_DAY, {}, provider="gemini", reply_language="German"
        )

    assert len(calls) == 2
    assert result["feedback"] == _ENGLISH["feedback"]
