"""A leaner learning layer (ai-trainer-ops#391, C12).

Facts and hypotheses are matched by meaning, contradictions supersede, model
speculation stays a hypothesis, nothing about health becomes a trait, every item
ends, answered questions close, the prompts frame tendencies as preferences,
and a one-off cleanup applies the same rules to the stored rows.
"""

from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import select

import crud
import models
from domain import learning_cleanup, learning_hygiene as hygiene
from domain.passwords import hash_password
from services import (
    hypothesis_generation,
    insight_generation,
    open_question_generation,
    prompts,
    workout_curiosity,
)
from tests.conftest import TestSessionLocal

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)


# --- the rules ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Strength sessions take 40 min", "Strength takes 40–47 minutes"),
        ("Strength takes 40 min", "Gym session lasts 47 min"),
        ("FTP is 285 W", "Functional threshold power around 300 watts"),
        (
            "Does the athlete ride with a power meter?",
            "Has a powermeter on the road bike?",
        ),
        ("Unavailable on Tuesdays", "Can't ride on tuesdays because of work"),
        ("Handles cold well", "Copes fine with cold winter rides"),
    ],
)
def test_near_duplicates_are_the_same_item(a, b):
    assert hygiene.relation(a, b) == hygiene.SAME


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Unavailable on Tuesdays", "Unavailable on Thursdays"),
        ("Handles cold well", "Handles heat well"),
        ("Strength takes 40 min", "FTP is 285 W"),
        ("Prefers long rides on gravel", "Likes interval sessions indoors"),
    ],
)
def test_distinct_items_stay_apart(a, b):
    assert hygiene.relation(a, b) is None


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Handles cold well", "Noticeably sluggish in the cold"),
        (
            "Strength under 45 min leads to longer rides",
            "Strength over 45 min leads to longer rides",
        ),
        ("Available on Tuesdays", "Unavailable on Tuesdays"),
        ("Verträgt Hitze gut", "Leidet bei Hitze"),
    ],
)
def test_opposite_leanings_on_one_slot_contradict(a, b):
    assert hygiene.relation(a, b) == hygiene.CONTRADICTS


@pytest.mark.parametrize(
    "text", ["40-47", "285", "40–47 min", "Strength", "n/a", "ok", "-", "  "]
)
def test_bare_numbers_and_nonsense_are_junk(text):
    assert hygiene.rejection(text) == hygiene.JUNK


@pytest.mark.parametrize(
    "text",
    ["FTP 285 W", "Prefers long rides on Sundays", "Handles cold well"],
)
def test_short_real_facts_are_not_junk(text):
    assert hygiene.rejection(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Comes back from illness quickly",
        "I'm ill, fever",
        "Ich bin krank und habe Fieber",
        "Knee pain after long rides",
        "Caught a cold last week",
    ],
)
def test_health_statements_are_not_traits(text):
    assert hygiene.rejection(text) == hygiene.HEALTH


def test_weather_cold_is_not_an_illness():
    assert hygiene.rejection("Noticeably sluggish in the cold") is None


@pytest.mark.parametrize(
    ("kind", "category", "text", "days"),
    [
        ("fact", "general", "Has a power meter on the road bike", 365),
        ("observation", "general", "Prefers long rides", 120),
        ("observation", "schedule_constraints", "Rides early", 56),
        ("fact", "general", "Unavailable on Tuesdays", 56),
        ("fact", "goals_motivation", "Preparing for a gran fondo", 120),
        ("observation", "general", "Away on holiday with the family", 21),
    ],
)
def test_every_kind_has_its_time_to_live(kind, category, text, days):
    end = hygiene.expires_at(text, kind=kind, category=category, evidence_at=NOW)
    assert end == NOW + timedelta(days=days)


def test_a_confirmed_item_has_no_time_to_live():
    assert (
        hygiene.expires_at(
            "Has a power meter",
            kind="fact",
            category="general",
            evidence_at=NOW,
            vetted=True,
        )
        is None
    )


@pytest.mark.parametrize(
    ("text", "end"),
    [
        ("Race on 2026-12-20", datetime(2026, 12, 21, tzinfo=timezone.utc)),
        ("Urlaub vom 18.12. bis 27.12.", datetime(2026, 12, 28, tzinfo=timezone.utc)),
        ("Away until 3 January", datetime(2027, 1, 4, tzinfo=timezone.utc)),
        ("Target event on Dec 19, 2026", datetime(2026, 12, 20, tzinfo=timezone.utc)),
        ("Cannot ride this week", NOW + timedelta(days=hygiene.TTL_RELATIVE_DAYS)),
    ],
)
def test_a_date_bound_item_ends_after_its_date(text, end):
    got = hygiene.expires_at(text, kind="fact", category="general", evidence_at=NOW)
    assert got == end
    vetted = hygiene.expires_at(
        text, kind="fact", category="general", evidence_at=NOW, vetted=True
    )
    assert vetted == end


@pytest.mark.parametrize(
    "text", ["W/kg is 4.5.", "may need 2 rest days", "FTP 3.5 W/kg"]
)
def test_a_decimal_or_the_verb_may_is_no_date(text):
    assert hygiene.dates_in(text, NOW.date()) == []


def test_only_a_measured_value_is_a_fact():
    assert hygiene.is_measured_fact("FTP is 285 W", "fact")
    assert not hygiene.is_measured_fact("Recovers fast", "fact")
    assert not hygiene.is_measured_fact("Rides 3 times a week", "observation")


# --- the prompts -------------------------------------------------------------

_MISTAKE_FRAMING = (
    "training mistakes",
    "overtraining bias",
    "execution issues",
    "recurring execution",
    "doing too much when fresh",
    "too much when feeling fresh",
    "undertraining bias",
    "over-pacing",
    "strengths and weaknesses",
)


@pytest.mark.parametrize(
    "system",
    [
        prompts.extract_athlete_facts_system(),
        prompts.generate_athlete_insights_system(),
        prompts.generate_athlete_hypotheses_system(),
        prompts.generate_open_questions_system(),
        prompts.update_memory_system(),
    ],
)
def test_the_learning_prompts_carry_no_mistake_framing(system):
    lowered = system.casefold()
    for phrase in _MISTAKE_FRAMING:
        assert phrase not in lowered


@pytest.mark.parametrize(
    "system",
    [
        prompts.extract_athlete_facts_system(),
        prompts.generate_athlete_insights_system(),
        prompts.generate_athlete_hypotheses_system(),
    ],
)
def test_the_learning_prompts_frame_tendencies_as_preferences(system):
    assert prompts.LEARNING_PREFERENCE_RULE in system


def test_the_coach_notes_drop_what_has_passed():
    system = prompts.update_memory_system()
    assert "Drop an absence once it has passed" in system
    assert "Drop an event once it has passed" in system


def test_the_generators_ask_for_the_line_they_restate():
    for system in (
        prompts.generate_athlete_insights_system(),
        prompts.generate_athlete_hypotheses_system(),
    ):
        assert prompts.SAME_AS_RULE in system
        assert '"sameAs": str' in system
    assert "matched by their exact" not in prompts.generate_athlete_hypotheses_system()


# --- facts -------------------------------------------------------------------


async def _user(db, email: str = "lean@example.com") -> str:
    user = models.User(
        email=email,
        name="Rider",
        hashed_password=hash_password("Str0ng!Pass"),
        bike_type="road",
        is_onboarded=True,
        ai_provider="gemini",
        current_ftp=250,
    )
    db.add(user)
    await db.flush()
    return user.id


async def _facts(db, user_id: str) -> list[models.AthleteMemoryFact]:
    return list(
        await db.scalars(
            select(models.AthleteMemoryFact)
            .where(models.AthleteMemoryFact.user_id == user_id)
            .order_by(models.AthleteMemoryFact.first_observed_at)
        )
    )


@pytest.mark.asyncio
async def test_a_new_figure_on_one_slot_updates_the_fact_instead_of_adding_one():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        for minutes in (40, 45, 47, 42):
            await crud.observe_athlete_memory_fact(
                db,
                user_id,
                fact=f"Strength sessions take {minutes} min",
                observed_at=NOW + timedelta(minutes=minutes),
            )
        rows = await _facts(db, user_id)
        assert len(rows) == 1
        assert rows[0].observation_count == 4
        assert rows[0].fact == "Strength sessions take 42 min"


@pytest.mark.asyncio
async def test_distinct_facts_stay_separate_rows():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        for text in (
            "Unavailable on Tuesdays",
            "Unavailable on Thursdays",
            "Handles heat well",
        ):
            await crud.observe_athlete_memory_fact(
                db, user_id, fact=text, observed_at=NOW
            )
        assert len(await _facts(db, user_id)) == 3


@pytest.mark.asyncio
async def test_a_contradicting_fact_supersedes_the_older_one():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        old = await crud.observe_athlete_memory_fact(
            db, user_id, fact="Handles cold well", observed_at=NOW
        )
        new = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Noticeably sluggish in the cold",
            observed_at=NOW + timedelta(days=1),
        )
        assert new.id != old.id
        assert old.status == "archived"
        assert old.retired_reason == "superseded"
        assert new.status == "active"
        # Said again later, the first wording comes back and the other goes.
        again = await crud.observe_athlete_memory_fact(
            db, user_id, fact="Handles cold well", observed_at=NOW + timedelta(days=2)
        )
        assert again.id == old.id
        assert again.status == "active"
        assert again.retired_reason is None
        assert new.status == "archived"
        assert new.retired_reason == "superseded"


@pytest.mark.asyncio
async def test_an_untrusted_contradiction_asks_about_a_confirmed_fact():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        confirmed = await crud.observe_athlete_memory_fact(
            db, user_id, fact="Handles cold well", observed_at=NOW
        )
        await crud.update_athlete_memory_fact(
            db, user_id, confirmed.id, status="user_confirmed"
        )
        result = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Sluggish in the cold",
            observed_at=NOW + timedelta(days=1),
        )
        assert result.id == confirmed.id
        assert confirmed.status == "needs_validation"
        assert "Sluggish in the cold" in (confirmed.contradiction_note or "")
        assert len(await _facts(db, user_id)) == 1


@pytest.mark.asyncio
async def test_a_pass_over_the_same_history_refreshes_nothing():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        row = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="FTP is 285 W",
            kind="fact",
            observed_at=NOW,
            evidence_at=NOW - timedelta(days=1),
        )
        expiry = row.expires_at
        again = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="FTP is 285 W",
            kind="fact",
            observed_at=NOW + timedelta(days=7),
            evidence_at=NOW - timedelta(days=1),
        )
        assert again.observation_count == 1
        assert again.expires_at == expiry
        fresh = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="FTP is 285 W",
            kind="fact",
            observed_at=NOW + timedelta(days=8),
            evidence_at=NOW + timedelta(days=8),
        )
        assert fresh.observation_count == 2
        assert fresh.expires_at > expiry


@pytest.mark.asyncio
async def test_a_date_bound_fact_expires_and_never_reaches_a_prompt():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        row = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Away on holiday until 2026-12-20",
            kind="fact",
            observed_at=NOW,
            trusted=True,
            confidence=0.9,
        )
        assert row.expires_at == datetime(2026, 12, 21, tzinfo=timezone.utc)
        before = await crud.get_prompt_athlete_memory_facts(db, user_id, now=NOW)
        assert [fact.id for fact in before] == [row.id]
        after = await crud.get_prompt_athlete_memory_facts(
            db, user_id, now=datetime(2026, 12, 21, 1, tzinfo=timezone.utc)
        )
        assert after == []
        assert row.status == "archived"
        assert row.retired_reason == "expired"


@pytest.mark.asyncio
async def test_an_athlete_edit_dates_the_fact_again():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        row = await crud.observe_athlete_memory_fact(
            db, user_id, fact="Prefers long rides", observed_at=NOW
        )
        await crud.update_athlete_memory_fact(
            db, user_id, row.id, fact="Race on 2026-12-30"
        )
        assert row.expires_at == datetime(2026, 12, 31, tzinfo=timezone.utc)
        await crud.update_athlete_memory_fact(
            db, user_id, row.id, status="user_confirmed"
        )
        assert row.expires_at == datetime(2026, 12, 31, tzinfo=timezone.utc)


# --- hypotheses ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_reworded_hypothesis_gains_evidence_instead_of_a_row():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        first = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Strength sessions take 45 min", observed_at=NOW
        )
        again = await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="The gym session lasts about 45 minutes",
            observed_at=NOW + timedelta(days=1),
        )
        assert again.id == first.id
        assert first.evidence_count == 2


@pytest.mark.asyncio
async def test_the_line_the_model_names_is_the_one_strengthened():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        first = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Rides harder after a rest day", observed_at=NOW
        )
        again = await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Fresh legs follow a day off the bike",
            observed_at=NOW + timedelta(days=1),
            same_as="rides harder after a rest day",
        )
        assert again.id == first.id


@pytest.mark.asyncio
async def test_a_contradicting_hypothesis_supersedes_an_open_one():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        old = await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Strength under 45 min leads to longer rides",
            observed_at=NOW,
        )
        new = await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Strength over 45 min leads to longer rides",
            observed_at=NOW + timedelta(days=1),
        )
        assert new.id != old.id
        assert old.status == "expired"
        assert old.retired_reason == "superseded"
        prompt = await crud.get_prompt_athlete_hypotheses(
            db, user_id, now=NOW + timedelta(days=1)
        )
        assert [row.id for row in prompt] == [new.id]


@pytest.mark.asyncio
async def test_a_confirmed_hypothesis_is_not_contradicted_by_the_model():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        kept = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Handles heat well", observed_at=NOW
        )
        await crud.update_athlete_hypothesis(db, user_id, kept.id, status="confirmed")
        declined = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Struggles in the heat", observed_at=NOW
        )
        assert declined is None
        assert kept.status == "confirmed"


@pytest.mark.asyncio
@pytest.mark.parametrize("statement", ["285", "Recovers quickly from illness"])
async def test_junk_and_health_hypotheses_are_declined(statement):
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        assert (
            await crud.propose_athlete_hypothesis(db, user_id, statement=statement)
            is None
        )


@pytest.mark.asyncio
async def test_a_deterministic_hypothesis_is_matched_by_its_words_only():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        a = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Handles heat well", category="weather_preference"
        )
        b = await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Struggles in the heat",
            category="weather_preference",
        )
        assert a.id != b.id
        assert a.status == b.status == "proposed"


@pytest.mark.asyncio
async def test_a_hypothesis_read_from_the_same_rides_is_not_refreshed():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        await crud.propose_athlete_hypothesis(
            db, user_id, statement="Rides longer on Sundays", observed_at=NOW
        )
        again = await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Rides longer on Sundays",
            observed_at=NOW + timedelta(days=3),
            evidence_at=NOW - timedelta(hours=2),
        )
        assert again.evidence_count == 1
        assert again.updated_at.replace(tzinfo=timezone.utc) == NOW


@pytest.mark.asyncio
async def test_a_dated_hypothesis_expires_after_its_date():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        row = await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Tapers well before the race on 2026-12-16",
            observed_at=NOW,
        )
        assert row.expires_at == datetime(2026, 12, 17, tzinfo=timezone.utc)
        later = datetime(2026, 12, 17, 6, tzinfo=timezone.utc)
        assert await crud.get_prompt_athlete_hypotheses(db, user_id, now=later) == []
        expired = await crud.expire_stale_uncertainties(db, user_id, now=later)
        assert expired.get("hypothesis") == 1
        assert row.status == "expired"
        assert row.retired_reason == "dated"


# --- open questions --------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_reworded_question_is_the_same_question():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        first = await crud.record_athlete_open_question(
            db, user_id, question="Does the athlete use a power meter?"
        )
        for wording in (
            "Is there a powermeter on the bike?",
            "Which power meter does the athlete ride with?",
        ):
            again = await crud.record_athlete_open_question(
                db, user_id, question=wording
            )
            assert again.id == first.id
        rows = await crud.list_athlete_open_questions(
            db, user_id, include_resolved=True
        )
        assert len(rows) == 1


@pytest.mark.asyncio
async def test_an_answered_question_is_never_asked_again():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        first = await crud.record_athlete_open_question(
            db, user_id, question="Does the athlete use a power meter?"
        )
        await crud.update_athlete_open_question(
            db,
            user_id,
            first.id,
            status="answered",
            resolution="Yes, on the road bike.",
        )
        again = await crud.record_athlete_open_question(
            db, user_id, question="Is a power meter fitted?"
        )
        assert again.id == first.id
        assert again.status == "answered"
        assert again.evidence_count == 1
        assert await crud.count_open_athlete_open_questions(db, user_id) == 0


@pytest.mark.asyncio
async def test_an_answer_in_chat_closes_the_question():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        question = await crud.record_athlete_open_question(
            db, user_id, question="Does the athlete use a power meter?", observed_at=NOW
        )
        # Said before the question was raised: not an answer to it.
        early = [("My power meter is a Favero pedal", NOW - timedelta(days=1))]
        assert (
            await crud.close_answered_open_questions(db, user_id, chat_messages=early)
            == 0
        )
        said = [("Yes, I have a power meter on both bikes", NOW + timedelta(hours=1))]
        assert (
            await crud.close_answered_open_questions(db, user_id, chat_messages=said)
            == 1
        )
        assert question.status == "answered"
        assert "power meter on both bikes" in question.resolution


@pytest.mark.asyncio
async def test_an_answered_inquiry_closes_the_question():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        question = await crud.record_athlete_open_question(
            db, user_id, question="Is the athlete free on Tuesdays?"
        )
        unrelated = await crud.record_athlete_open_question(
            db, user_id, question="How long do strength sessions take?"
        )
        db.add(
            models.AthleteInquiry(
                user_id=user_id,
                question="Can you ride on Tuesdays?",
                question_key="can you ride on tuesdays?",
                status="answered",
                answer="No, I work late on Tuesdays",
            )
        )
        await db.flush()
        assert await crud.close_answered_open_questions(db, user_id) == 1
        assert question.status == "answered"
        assert unrelated.status == "open"


@pytest.mark.asyncio
async def test_a_fact_given_as_an_answer_closes_the_question_and_a_measured_one_does_not():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        question = await crud.record_athlete_open_question(
            db, user_id, question="Is the FTP underestimated?"
        )
        await crud.observe_athlete_memory_fact(
            db, user_id, fact="FTP is 300 W", kind="fact", observed_at=NOW
        )
        assert await crud.close_answered_open_questions(db, user_id) == 0
        await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Tested FTP at 310 W last month",
            kind="fact",
            source_snippet="Answered when asked: what is your FTP?",
            trusted=True,
            confidence=0.9,
            observed_at=NOW + timedelta(days=1),
        )
        assert await crud.close_answered_open_questions(db, user_id) == 1
        assert question.status == "answered"


# --- the writers -------------------------------------------------------------------


async def _athlete_with_rides(email: str, count: int = 10) -> str:
    async with TestSessionLocal() as db:
        user_id = await _user(db, email)
        await crud.upsert_training_plan(
            db,
            user_id,
            [
                {
                    "date": "2026-12-15",
                    "workoutType": "endurance",
                    "title": "E",
                    "durationMinutes": 60,
                }
            ],
        )
        for i in range(count):
            db.add(
                models.RideMetric(
                    user_id=user_id,
                    strava_activity_id=91000 + i,
                    activity_source="strava",
                    external_activity_id=str(91000 + i),
                    activity_date=f"2026-11-{i + 1:02d}",
                    activity_start_datetime=f"2026-11-{i + 1:02d}T08:00:00",
                    activity_name=f"Ride {i}",
                    sport_type="Ride",
                    duration_seconds=3600,
                    tss=60.0,
                )
            )
        await db.commit()
        return user_id


@pytest.mark.asyncio
async def test_insights_measured_values_are_facts_and_patterns_are_hypotheses(
    monkeypatch,
):
    user_id = await _athlete_with_rides("insight-routing@example.com")

    async def fake_insights(metrics_section, *, existing_facts, provider):
        return [
            {
                "fact": "FTP is about 280 W",
                "kind": "fact",
                "category": "general",
                "confidence": 0.7,
                "source_snippet": "20-min power",
            },
            {
                "fact": "Recovers fast after hard days",
                "kind": "observation",
                "category": "fatigue_response",
                "confidence": 0.8,
                "source_snippet": "three blocks",
            },
            {
                "fact": "Comes back quickly after illness",
                "kind": "observation",
                "category": "general",
                "confidence": 0.6,
                "source_snippet": "flu in May",
            },
            {
                "fact": "Strong climber",
                "kind": "fact",
                "category": "general",
                "confidence": 0.6,
                "source_snippet": "hills",
            },
        ]

    async def no_model(*_args, **_kwargs):
        return None

    monkeypatch.setattr(
        insight_generation.ai_service, "generate_athlete_insights", fake_insights
    )
    monkeypatch.setattr(insight_generation.ai_service, "derive_athlete_model", no_model)
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        stored = await insight_generation.generate_user_insights(db, user, now=NOW)
        facts = await _facts(db, user_id)
        hypotheses = await crud.list_athlete_hypotheses(db, user_id)
    assert stored == 3
    assert [fact.fact for fact in facts] == ["FTP is about 280 W"]
    assert {row.statement for row in hypotheses} == {
        "Recovers fast after hard days",
        "Strong climber",
    }
    assert all(
        row.confidence <= insight_generation.INSIGHT_HYPOTHESIS_MAX_CONFIDENCE
        for row in hypotheses
    )


@pytest.mark.asyncio
async def test_the_hypothesis_prompt_gets_no_expired_hypotheses(monkeypatch):
    user_id = await _athlete_with_rides("hyp-prompt@example.com")
    async with TestSessionLocal() as db:
        live = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Rides longer on Sundays", observed_at=NOW
        )
        gone = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Prefers gravel to road", observed_at=NOW
        )
        gone.status = "expired"
        await db.commit()
    seen: dict = {}

    async def fake_hypotheses(
        metrics_section, *, existing_facts, existing_hypotheses, provider
    ):
        seen["existing"] = existing_hypotheses
        return []

    monkeypatch.setattr(
        hypothesis_generation.ai_service, "generate_athlete_hypotheses", fake_hypotheses
    )
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await hypothesis_generation.generate_user_hypotheses(db, user, now=NOW)
    assert seen["existing"] == [live.statement]


@pytest.mark.asyncio
async def test_open_question_generation_closes_what_chat_answered(monkeypatch):
    user_id = await _athlete_with_rides("oq-chat@example.com")
    async with TestSessionLocal() as db:
        question = await crud.record_athlete_open_question(
            db,
            user_id,
            question="Does the athlete ride with a power meter?",
            observed_at=NOW - timedelta(days=3),
        )
        await crud.create_chat_message(
            db,
            user_id,
            role="user",
            content="Ja, ich habe einen Powermeter am Rennrad.",
            timestamp=NOW.isoformat(),
        )
        await db.commit()
    seen: dict = {}

    async def fake_questions(
        metrics_section, *, existing_facts, existing_questions, provider
    ):
        seen["existing"] = existing_questions
        return []

    monkeypatch.setattr(
        open_question_generation.ai_service, "generate_open_questions", fake_questions
    )
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await open_question_generation.generate_user_open_questions(
            db, user, now=datetime.now(timezone.utc)
        )
        row = await crud.get_athlete_open_question(db, user_id, question.id)
    assert row.status == "answered"
    assert "Powermeter" in row.resolution


@pytest.mark.asyncio
async def test_a_health_remark_in_chat_stores_no_trait():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        await workout_curiosity.curiosity_for_message(
            db, user_id, "Ich bin krank, Fieber seit gestern, aber kurz gefahren."
        )
        await workout_curiosity.curiosity_for_message(
            db, user_id, "I chased a rider up the road and caught him."
        )
        facts = await _facts(db, user_id)
    assert facts  # the other rules still remember what they noticed
    assert all(hygiene.rejection(fact.fact) is None for fact in facts)
    assert all("illness" not in fact.fact for fact in facts)


# --- the cleanup ---------------------------------------------------------------------


def _fact(
    fact_id,
    text,
    *,
    status="active",
    kind="observation",
    category="general",
    days_ago=1,
    snippet="",
):
    when = NOW - timedelta(days=days_ago)
    return {
        "id": fact_id,
        "user_id": "u",
        "fact": text,
        "kind": kind,
        "category": category,
        "source_snippet": snippet,
        "status": status,
        "first_observed_at": when,
        "last_confirmed_at": when,
        "expires_at": None,
        "retired_reason": None,
    }


def test_the_cleanup_rules_for_facts():
    facts = [
        _fact("junk", "40-47"),
        _fact("health", "Comes back from illness quickly"),
        _fact(
            "health-answer",
            "Had knee surgery in 2025",
            kind="fact",
            snippet="Answered when asked: injuries?",
        ),
        _fact("stale", "Prefers indoor rides", days_ago=200),
        _fact("dated", "Away on holiday until 2026-12-01", kind="fact"),
        _fact("strength-new", "Strength sessions take 47 min", days_ago=1),
        _fact("strength-old", "Strength takes 40 min", days_ago=5),
        _fact("cold-new", "Noticeably sluggish in the cold", days_ago=2),
        _fact("cold-old", "Handles cold well", days_ago=10),
        _fact(
            "confirmed", "Unavailable on Tuesdays", status="user_confirmed", days_ago=30
        ),
        _fact("tuesday-new", "Available on Tuesdays now", days_ago=1),
        _fact("rejected", "285", status="rejected"),
        _fact("kept", "Likes group rides with the club", days_ago=3),
    ]
    changes = learning_cleanup.plan_facts(facts, NOW)
    reason = {key: value.get("retired_reason") for key, value in changes.items()}
    assert reason["junk"] == "junk"
    assert reason["health"] == "health"
    assert reason["health-answer"] is None
    assert reason["stale"] == "expired"
    assert reason["dated"] == "expired"
    assert reason["strength-old"] == "duplicate"
    assert reason["strength-new"] is None
    assert reason["cold-old"] == "superseded"
    assert reason["cold-new"] is None
    assert (
        reason["tuesday-new"] == "superseded"
    )  # the athlete's confirmed word ranks first
    assert reason["confirmed"] is None
    assert "rejected" not in changes
    assert reason["kept"] is None
    assert changes["kept"]["expires_at"] == NOW - timedelta(days=3) + timedelta(
        days=120
    )
    assert changes["confirmed"]["expires_at"] is None
    assert all(
        value["status"] == "archived"
        for value in changes.values()
        if value.get("retired_reason")
    )


def _hypothesis(row_id, text, *, status="proposed", category="general", days_ago=1):
    when = NOW - timedelta(days=days_ago)
    return {
        "id": row_id,
        "user_id": "u",
        "statement": text,
        "category": category,
        "status": status,
        "first_proposed_at": when,
        "updated_at": when,
        "expires_at": None,
        "retired_reason": None,
    }


def test_the_cleanup_rules_for_hypotheses():
    rows = [
        _hypothesis("under", "Strength under 45 min leads to longer rides", days_ago=5),
        _hypothesis("over", "Strength over 45 min leads to longer rides", days_ago=1),
        _hypothesis("dup-a", "Rides longer on Sundays", days_ago=2),
        _hypothesis("dup-b", "Sundays the rides are longer", days_ago=9),
        _hypothesis("dated", "Peaks for the race on 2026-12-01"),
        _hypothesis("health", "Bounces back from flu quickly"),
        _hypothesis("refuted", "Handles heat well", status="refuted", days_ago=20),
        _hypothesis("agrees", "Struggles in the heat", days_ago=1),
        _hypothesis("model", "Handles heat well", category="weather_preference"),
    ]
    changes = learning_cleanup.plan_hypotheses(rows, NOW)
    reason = {key: value.get("retired_reason") for key, value in changes.items()}
    assert reason.get("under") == "superseded"
    assert "over" not in reason or reason["over"] is None
    assert reason.get("dup-b") == "duplicate"
    assert "dup-a" not in changes
    assert reason["dated"] == "dated"
    assert reason["health"] == "health"
    assert "agrees" not in changes
    assert "refuted" not in changes
    assert "model" not in changes


def test_the_cleanup_rules_for_open_questions():
    when = NOW - timedelta(days=10)
    questions = [
        {
            "id": "pm-1",
            "question": "Does the athlete use a power meter?",
            "status": "open",
            "resolution": None,
            "evidence_count": 2,
            "first_asked_at": when,
        },
        {
            "id": "tue",
            "question": "Is the athlete free on Tuesdays?",
            "status": "open",
            "resolution": None,
            "evidence_count": 1,
            "first_asked_at": when,
        },
        {
            "id": "strength-1",
            "question": "How long do strength sessions take?",
            "status": "open",
            "resolution": None,
            "evidence_count": 3,
            "first_asked_at": when,
        },
        {
            "id": "strength-2",
            "question": "What duration do gym sessions have?",
            "status": "open",
            "resolution": None,
            "evidence_count": 1,
            "first_asked_at": when,
        },
        {
            "id": "cold-answered",
            "question": "How does the cold affect the athlete?",
            "status": "answered",
            "resolution": "Fine in the cold.",
            "evidence_count": 1,
            "first_asked_at": when,
        },
        {
            "id": "cold-again",
            "question": "Is the cold a limiter?",
            "status": "open",
            "resolution": None,
            "evidence_count": 1,
            "first_asked_at": when,
        },
    ]
    answers = learning_cleanup.athlete_answers(
        facts=[
            _fact("pm", "Has a power meter on the road bike", status="user_confirmed"),
            _fact("measured", "Unavailable on Tuesdays", kind="fact"),
        ],
        inquiries=[],
    )
    changes = learning_cleanup.plan_questions(questions, answers)
    assert changes["pm-1"]["status"] == "answered"
    assert "power meter" in changes["pm-1"]["resolution"]
    assert "tue" not in changes  # a fact the coach wrote is not the athlete's answer
    assert changes["cold-again"] == {
        "status": "answered",
        "resolution": "Fine in the cold.",
    }
    assert changes["strength-2"]["status"] == "expired"
    assert "How long do strength sessions take?" in changes["strength-2"]["resolution"]
    assert "strength-1" not in changes


MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "20261220_000005_leaner_learning.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("_leaner_learning", MIGRATION_PATH)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_the_migration_applies_the_cleanup_and_is_idempotent(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'learning.db'}")
    tables = [
        models.Base.metadata.tables[name]
        for name in (
            "users",
            "athlete_memory_facts",
            "athlete_hypotheses",
            "athlete_open_questions",
            "athlete_inquiries",
        )
    ]
    models.Base.metadata.create_all(engine, tables=tables)
    old = NOW - timedelta(days=200)
    with engine.begin() as conn:
        conn.execute(
            sa.insert(models.User.__table__).values(
                id="u1", email="m@example.com", name="M", hashed_password="x"
            )
        )
        for fact_id, text, when in (
            ("f1", "40-47", NOW),
            ("f2", "Prefers indoor rides", old),
            ("f3", "Strength takes 40 min", NOW - timedelta(days=3)),
            ("f4", "Strength sessions take 47 min", NOW - timedelta(days=1)),
        ):
            conn.execute(
                sa.insert(models.AthleteMemoryFact.__table__).values(
                    id=fact_id,
                    user_id="u1",
                    fact=text,
                    fact_key=text.casefold(),
                    category="general",
                    kind="observation",
                    status="active",
                    first_observed_at=when,
                    last_confirmed_at=when,
                    updated_at=when,
                    confidence=0.6,
                    observation_count=2,
                    source_snippet="",
                )
            )
        conn.execute(
            sa.insert(models.AthleteHypothesis.__table__).values(
                id="h1",
                user_id="u1",
                statement="Peaks for the race on 2026-12-01",
                statement_key="x",
                category="general",
                status="proposed",
                first_proposed_at=NOW - timedelta(days=20),
                updated_at=NOW - timedelta(days=1),
                confidence=0.4,
                evidence_count=1,
                rationale="",
            )
        )
        conn.execute(
            sa.insert(models.AthleteOpenQuestion.__table__).values(
                id="q1",
                user_id="u1",
                question="Does the athlete use a power meter?",
                question_key="q",
                category="general",
                status="open",
                evidence="",
                needs="",
                evidence_count=1,
                first_asked_at=NOW - timedelta(days=5),
                updated_at=NOW,
            )
        )
        conn.execute(
            sa.insert(models.AthleteInquiry.__table__).values(
                id="i1",
                user_id="u1",
                question="Which power meter do you use?",
                question_key="i",
                category="general",
                status="answered",
                answer="Favero pedals",
                why_asking="",
                settings_hint="",
            )
        )

    migration = _load_migration()
    with engine.begin() as conn:
        tally = migration.clean(conn, now=NOW)
    assert tally["facts:junk"] == 1
    assert tally["facts:expired"] == 1
    assert tally["facts:duplicate"] == 1
    assert tally["hypotheses:dated"] == 1
    assert tally["questions:answered"] == 1

    with engine.begin() as conn:
        facts = {
            row.id: (row.status, row.retired_reason)
            for row in conn.execute(sa.select(models.AthleteMemoryFact.__table__))
        }
        question = conn.execute(sa.select(models.AthleteOpenQuestion.__table__)).one()
    assert facts == {
        "f1": ("archived", "junk"),
        "f2": ("archived", "expired"),
        "f3": ("archived", "duplicate"),
        "f4": ("active", None),
    }
    assert question.status == "answered"
    assert "Favero" in question.resolution

    # A second run changes no status: only the dates are written again.
    with engine.begin() as conn:
        again = migration.clean(conn, now=NOW)
    assert set(again) <= {"facts:expires_at", "hypotheses:expires_at"}


@pytest.mark.asyncio
async def test_expired_rows_can_be_exported():
    """The memory export lists resolved rows too; an expired one failed its
    schema, and the cleanup expires more of them."""
    import schemas

    async with TestSessionLocal() as db:
        user_id = await _user(db)
        hypothesis = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Rides longer on Sundays", observed_at=NOW
        )
        question = await crud.record_athlete_open_question(
            db, user_id, question="Does the athlete use a power meter?"
        )
        hypothesis.status = "expired"
        question.status = "expired"
        await db.flush()
        assert (
            schemas.AthleteHypothesisSchema.model_validate(hypothesis).status
            == "expired"
        )
        assert (
            schemas.AthleteOpenQuestionSchema.model_validate(question).status
            == "expired"
        )


# --- review of #1450 -----------------------------------------------------------


@pytest.mark.asyncio
async def test_an_expired_hypothesis_comes_back_only_on_newer_rides():
    """The sweep stamps ``updated_at``; a pass over rides older than that is no
    evidence the hypothesis recurred after it ended."""
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        row = await crud.propose_athlete_hypothesis(
            db, user_id, statement="Rides longer on Sundays", observed_at=NOW
        )
        swept = NOW + timedelta(days=30)
        await crud.expire_stale_uncertainties(db, user_id, now=swept)
        assert row.status == "expired"
        await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Rides longer on Sundays",
            observed_at=swept + timedelta(days=1),
            evidence_at=swept - timedelta(days=2),
        )
        assert row.status == "expired"
        assert row.evidence_count == 1
        await crud.propose_athlete_hypothesis(
            db,
            user_id,
            statement="Rides longer on Sundays",
            observed_at=swept + timedelta(days=2),
            evidence_at=swept + timedelta(days=1),
        )
        assert row.status == "proposed"
        assert row.evidence_count == 2


@pytest.mark.asyncio
async def test_a_health_retired_fact_stays_retired_unless_the_athlete_says_it():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        row = await crud.observe_athlete_memory_fact(
            db, user_id, fact="Comes back from illness quickly", observed_at=NOW
        )
        row.status = "archived"
        row.retired_reason = hygiene.HEALTH
        await db.flush()
        again = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Comes back from illness quickly",
            observed_at=NOW + timedelta(days=1),
        )
        assert again.id == row.id
        assert row.status == "archived"
        assert row.observation_count == 1
        await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Comes back from illness quickly",
            observed_at=NOW + timedelta(days=2),
            trusted=True,
            confidence=0.9,
        )
        assert row.status == "active"
        assert row.retired_reason is None


@pytest.mark.asyncio
async def test_a_new_value_another_row_already_holds_carries_on_in_that_row():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        old = await crud.observe_athlete_memory_fact(
            db, user_id, fact="Strength takes 40 min", observed_at=NOW
        )
        holder = models.AthleteMemoryFact(
            user_id=user_id,
            fact="Strength takes 47 min",
            fact_key="strength takes 47 min",
            category="general",
            status="archived",
            retired_reason=hygiene.RETIRED_DUPLICATE,
            first_observed_at=NOW,
            last_confirmed_at=NOW,
            updated_at=NOW,
        )
        db.add(holder)
        await db.flush()
        result = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Strength takes 47 min",
            observed_at=NOW + timedelta(days=1),
        )
        assert result.id == holder.id
        assert holder.status == "active"
        assert holder.observation_count == 2
        assert old.status == "archived"
        assert old.retired_reason == hygiene.RETIRED_DUPLICATE


async def _holder(db, user_id, text, **values) -> models.AthleteMemoryFact:
    row = models.AthleteMemoryFact(
        user_id=user_id,
        fact=text,
        fact_key=text.casefold(),
        category="general",
        first_observed_at=NOW,
        last_confirmed_at=NOW,
        updated_at=NOW,
        **values,
    )
    db.add(row)
    await db.flush()
    return row


@pytest.mark.asyncio
async def test_a_confirmed_holder_keeps_its_kind_against_an_automated_write():
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        await crud.observe_athlete_memory_fact(
            db, user_id, fact="Strength takes 40 min", observed_at=NOW
        )
        holder = await _holder(
            db,
            user_id,
            "Strength takes 47 min",
            status="user_confirmed",
            kind="fact",
            confidence=0.9,
        )
        result = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Strength takes 47 min",
            kind="observation",
            observed_at=NOW + timedelta(days=1),
        )
        assert result.id == holder.id
        assert holder.kind == "fact"
        assert holder.status == "user_confirmed"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "values",
    [{"status": "rejected"}, {"status": "archived", "retired_reason": "junk"}],
)
async def test_a_rejected_or_junk_holder_does_not_carry_on(values):
    async with TestSessionLocal() as db:
        user_id = await _user(db)
        old = await crud.observe_athlete_memory_fact(
            db, user_id, fact="Strength takes 40 min", observed_at=NOW
        )
        holder = await _holder(db, user_id, "Strength takes 47 min", **values)
        result = await crud.observe_athlete_memory_fact(
            db,
            user_id,
            fact="Strength takes 47 min",
            observed_at=NOW + timedelta(days=1),
        )
        assert result.id in (old.id, holder.id)
        assert holder.status == values["status"]
        assert old.status == "active"
        assert old.fact == "Strength takes 40 min"
