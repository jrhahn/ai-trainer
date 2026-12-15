"""Indoor sessions are shorter and denser, and the writer knows whether the
athlete rides on a trainer at all (#1382)."""

from datetime import date, timedelta
from types import SimpleNamespace

import models
from domain.passwords import hash_password
from services import plan_context, prompts
from services import training_phase as tp
from tests.conftest import TestSessionLocal

TODAY = date(2026, 12, 13)


def _ride(days_ago: int, sport: str):
    return SimpleNamespace(
        activity_date=(TODAY - timedelta(days=days_ago)).isoformat(), sport_type=sport
    )


def test_the_indoor_line_counts_trainer_rides_of_the_last_8_weeks():
    rows = [
        _ride(1, "VirtualRide"),
        _ride(3, "IndoorRide"),
        _ride(5, "Ride"),
        _ride(9, "GravelRide"),
        _ride(10, "Run"),
        _ride(70, "VirtualRide"),  # older than 8 weeks
        _ride(0, "VirtualRide"),  # today is not counted
    ]
    assert tp.indoor_rides_line(rows, TODAY) == (
        "- Indoor: 2 of the 4 rides in the last 8 weeks were on a trainer "
        "(VirtualRide/IndoorRide)."
    )


def test_no_rides_no_line():
    assert tp.indoor_rides_line([_ride(2, "Run")], TODAY) == ""
    assert tp.indoor_rides_line([], TODAY) == ""


def test_the_plan_principles_make_indoor_sessions_short_and_structured():
    rules = prompts.TRAINING_PLAN_PRINCIPLES
    assert "Indoor sessions (#1382)" in rules
    assert "about 45-90 minutes" in rules
    assert "Keep the long zone-2 ride outdoors" in rules
    assert "do not assume the athlete has one" in rules
    assert rules in prompts.generate_plan_system()


async def test_the_phase_block_carries_the_indoor_line():
    async with TestSessionLocal() as db:
        user = models.User(
            email="indoor-line@example.com",
            name="Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            is_onboarded=True,
            ai_provider="gemini",
        )
        db.add(user)
        await db.commit()
        section = await plan_context.training_phase_section_for_user(
            db, user.id, TODAY, [_ride(1, "VirtualRide"), _ride(4, "Ride")]
        )

    assert section.startswith("Training phase")
    assert section.endswith(
        "- Indoor: 1 of the 2 rides in the last 8 weeks were on a trainer "
        "(VirtualRide/IndoorRide)."
    )


def test_the_chat_coach_gets_the_indoor_rule_beside_the_indoor_line():
    """The chat coach saw "6 of 8 rides on a trainer" but not what to do with it,
    and kept a two-hour zone-2 ride on the trainer (ai-trainer-ops#382)."""
    rows = [_ride(days, "VirtualRide") for days in (2, 4, 9)] + [_ride(6, "Ride")]
    indoor = tp.indoor_rides_line(rows, TODAY)
    system = prompts.ask_trainer_system(
        profile={"name": "Alice"},
        today=TODAY.isoformat(),
        last_7_days=[],
        next_n_days=[
            {
                "date": TODAY.isoformat(),
                "workoutType": "endurance",
                "title": "Long Z2 ride",
                "durationMinutes": 150,
            }
        ],
        assessment_section="",
        memory_section="",
        workout_section="",
        plan_updates_rule=prompts.ask_trainer_plan_updates_rule(None),
        plan_coherence_warnings=f"Training phase: base\n{indoor}",
    )

    assert indoor in system
    assert prompts.INDOOR_SESSION_RULE in system
    assert "about 45-90 minutes" in system
    # After the indoor line it explains.
    assert system.index(indoor) < system.index(prompts.INDOOR_SESSION_RULE)


def test_no_indoor_line_no_indoor_rule_in_the_chat():
    """Without rides on record there is no line, and the static prefix stays
    within its size (ai-trainer-ops#382)."""
    assert prompts.indoor_rule_section("") == ""
    assert prompts.indoor_rule_section("Training phase: base") == ""
    assert prompts.INDOOR_SESSION_RULE not in prompts.coach_static_prefix()
    assert prompts.indoor_rule_section(
        "Training phase: base\n- Indoor: 0 of the 3 rides in the last 8 weeks were "
        "on a trainer (VirtualRide/IndoorRide)."
    ).endswith(prompts.INDOOR_SESSION_RULE)


def test_the_writer_and_the_chat_share_one_indoor_rule():
    assert f"- {prompts.INDOOR_SESSION_RULE}\n" in prompts.TRAINING_PLAN_PRINCIPLES
    assert "{indoor_rule}" not in prompts.TRAINING_PLAN_PRINCIPLES


# The phrases that make an indoor session structured, and keep an ill or tired
# athlete off intervals (ai-trainer-ops#382, #384).
_STRUCTURE_PHRASES = (
    '"3x10 min sweet spot, 5 min easy between"',
    "named as concrete blocks",
    "A steady zone-2 ride alone is not an indoor session.",
    "When the athlete is ill, tired or due a recovery day, no intervals or blocks",
    "a short easy spin of 60 minutes at most, or rest (fever always means rest)",
)


def test_the_indoor_rule_asks_for_named_blocks_and_spares_the_tired_athlete():
    """With the rule the coach kept one steady upper zone-2 block on the trainer
    in 4 of 5 runs (ai-trainer-ops#382): the rule names the blocks, and when
    the athlete is ill or tired it asks for an easy spin, not intervals."""
    for phrase in _STRUCTURE_PHRASES:
        assert phrase in prompts.INDOOR_SESSION_RULE, phrase
    # The old base-phase exception that let the coach answer with steady zone 2.
    assert "upper zone 2" not in prompts.INDOOR_SESSION_RULE


def test_the_structure_phrases_reach_the_writer_and_the_chat():
    chat = prompts.indoor_rule_section(
        "Training phase: base\n- Indoor: 3 of the 4 rides in the last 8 weeks were "
        "on a trainer (VirtualRide/IndoorRide)."
    )
    writer = prompts.generate_plan_system()
    for phrase in _STRUCTURE_PHRASES:
        assert phrase in chat, phrase
        assert phrase in writer, phrase
