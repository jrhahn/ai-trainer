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
