"""The plan writer looks back a week, at sessions only.

Every past day that was not done went into the writer's prompt, with the note to
reschedule them to upcoming dates. On 2026-11-26 the plan still held October's
days off for a sore throat before a Tuesday flight, and the night's run turned
the next four days into rest days "for the cold symptoms and the flight on
Tuesday" (the weekly coach review of 2026-11-30).
"""

from __future__ import annotations

import datetime
import json

import pytest

import services.ai_service as ai_service

TODAY = datetime.date(2026, 11, 26)


def _day(date: str, kind: str, title: str, minutes: int, **extra) -> dict:
    return {
        "date": date,
        "workoutType": kind,
        "title": title,
        "durationMinutes": minutes,
        **extra,
    }


PLAN = [
    _day("2026-10-30", "rest", "Vollständiger Ruhetag (Krankheit)", 0),
    _day("2026-11-02", "rest", "Kein Training am Vortag der Reise", 0),
    _day("2026-11-12", "endurance", "Aerobic Endurance Ride", 90),
    _day("2026-11-19", "endurance", "Steady Ride Last Week", 75),
    _day("2026-11-20", "strength", "Core Strength", 45, completed=True),
    _day("2026-11-24", "rest", "Unavailable", 0),
    _day("2026-11-26", "rest", "Rest Today", 0),
    _day("2026-11-27", "strength", "Core and Upper Body Strength", 45),
]


async def _writer_prompt(monkeypatch, plan: list[dict]) -> str:
    captured: dict[str, str] = {}
    monkeypatch.setattr(ai_service, "app_today", lambda timezone_name=None: TODAY)

    async def fake_chat(provider, system_prompt, user_msg, json_mode=False, task=""):
        captured["user_msg"] = user_msg
        return json.dumps({"updatedDays": []})

    monkeypatch.setattr(ai_service, "_chat", fake_chat)
    await ai_service.adapt_training_plan(
        plan=plan, recent_feedback=[], profile={}, timezone_name="Europe/Berlin"
    )
    return captured["user_msg"]


@pytest.mark.asyncio
async def test_the_writer_sees_last_weeks_sessions_and_nothing_older(monkeypatch):
    prompt = await _writer_prompt(monkeypatch, PLAN)

    for gone in (
        "Vollständiger Ruhetag (Krankheit)",
        "Kein Training am Vortag der Reise",
        "Aerobic Endurance Ride",  # a session, but two weeks old
        "Unavailable",  # a day off two days ago is nothing to make up
        'Core Strength"',  # done
    ):
        assert gone not in prompt
    for kept in ("Steady Ride Last Week", "Rest Today", "Core and Upper Body Strength"):
        assert kept in prompt
    # The note to reschedule counts what the writer was shown.
    assert "NOTE: 1 session(s) are past their scheduled date" in prompt


@pytest.mark.asyncio
async def test_without_a_missed_session_there_is_nothing_to_reschedule(monkeypatch):
    prompt = await _writer_prompt(
        monkeypatch, [d for d in PLAN if d["title"] != "Steady Ride Last Week"]
    )

    assert "past their scheduled date" not in prompt


@pytest.mark.parametrize(
    ("day", "shown"),
    [
        (_day("2026-11-19", "endurance", "Ride", 60), True),  # 7 days back
        (_day("2026-11-18", "endurance", "Ride", 60), False),  # 8 days back
        (_day("2026-11-25", "endurance", "Ride", 0), False),  # 0 minutes: a day off
        (_day("2026-11-25", "off", "Off", 30), False),
        (_day("2026-11-26", "rest", "Rest", 0), True),
        ({"date": "not a date", "title": "Ride"}, True),
        ({"title": "Ride"}, True),
    ],
)
def test_which_days_the_writer_reads(day, shown):
    assert ai_service._writer_reads(day, TODAY) is shown
