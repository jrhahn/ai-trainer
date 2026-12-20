"""The plan covers the coming fortnight, every day of it (ai-trainer-ops#391 C4).

The plan is promised to cover the next 14 days. A plan ended after a week,
with two days inside that week missing: the nightly run counted rows, ran its
adaptation every night because the count was low, and the adaptation, told to
return only what it changes, did not append. Coverage is now the calendar,
filling is a step of its own, and a rest day is a row.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

import models
from services import ai_service, plan_maintenance, plan_pipeline, prompts, rest_days
from tests.conftest import TestSessionLocal
from tests.test_plan_maintenance import _create_user_with_plan, _get_plan

# 02:05 in Berlin on the night of a Sunday, the year about to turn.
NOW = datetime(2026, 12, 20, 1, 5, tzinfo=timezone.utc)
TODAY = "2026-12-20"


def _ride(iso: str, minutes: int = 60) -> dict:
    return {
        "date": iso,
        "workoutType": "endurance",
        "title": f"Ride {iso}",
        "description": "Endurance ride",
        "durationMinutes": minutes,
    }


def _dates(start: str, days: int) -> list[str]:
    first = date.fromisoformat(start)
    return [(first + timedelta(days=i)).isoformat() for i in range(days)]


# A plan as the review found it: it ends a week out and leaves two days out.
def _short_plan() -> list[dict]:
    return [
        _ride(iso)
        for iso in _dates(TODAY, 7)
        if iso not in ("2026-12-23", "2026-12-25")
    ]


async def _chat_messages(user_id: str) -> int:
    async with TestSessionLocal() as db:
        return await db.scalar(
            select(func.count())
            .select_from(models.ChatMessage)
            .where(models.ChatMessage.user_id == user_id)
        )


@pytest.fixture
def writer(monkeypatch):
    """The plan writer, answering each fill with an easy ride on every other
    date asked for, and recording what it was asked."""
    calls: list[dict] = []

    async def fill(plan, profile, fill_dates, **kwargs):
        calls.append({"plan": plan, "fill_dates": fill_dates, **kwargs})
        return [_ride(iso, 45) for iso in fill_dates[::2]]

    async def adapt(plan, feedback, profile, **kwargs):
        calls.append({"plan": plan, "fill_dates": None, **kwargs})
        return []

    async def no_weather(*args, **kwargs):
        return ""

    monkeypatch.setattr(ai_service, "fill_training_plan", fill)
    monkeypatch.setattr(ai_service, "adapt_training_plan", adapt)
    monkeypatch.setattr(
        plan_maintenance, "training_weather_context_for_user", no_weather
    )
    return calls


# ---------------------------------------------------------------------------
# Coverage is the calendar
# ---------------------------------------------------------------------------


def test_missing_dates_are_the_calendar_days_without_a_row():
    missing = plan_maintenance.missing_window_dates(_short_plan(), TODAY)
    assert missing[:2] == ["2026-12-23", "2026-12-25"]
    # Over the turn of the year, fourteen days from today.
    assert missing[2:] == _dates("2026-12-27", 7)
    assert missing[-1] == "2027-01-02"


def test_a_plan_with_many_rows_on_few_days_is_still_short():
    """Two sessions on each of seven days are fourteen rows and one week."""
    plan = [{**_ride(iso), "slot": slot} for iso in _dates(TODAY, 7) for slot in (0, 1)]
    assert plan_maintenance.missing_window_dates(plan, TODAY) == _dates("2026-12-27", 7)


def test_a_full_fortnight_misses_nothing_and_a_bad_today_reads_nothing():
    plan = [_ride(iso) for iso in _dates(TODAY, 14)]
    assert plan_maintenance.missing_window_dates(plan, TODAY) == []
    assert plan_maintenance.missing_window_dates(plan, "") == []
    # Past days do not count towards the coming fortnight.
    past = [_ride(iso) for iso in _dates("2026-12-01", 19)]
    assert plan_maintenance.missing_window_dates(past, TODAY) == _dates(TODAY, 14)


def test_a_short_plan_is_no_reason_to_adapt():
    """Adapting was what ran every night on a short plan and appended nothing."""
    assert plan_maintenance.maintenance_reasons(_short_plan(), TODAY) == []


def test_a_rest_row_is_a_rest_day_in_both_languages():
    row = rest_days.free_day("2026-12-23")
    assert row["date"] == "2026-12-23"
    assert rest_days.is_rest(row)
    assert row["durationMinutes"] == 0
    assert "targetPower" not in row
    for text in (row["title"], row["description"], row["workoutPurpose"]):
        assert text in rest_days.GERMAN
    for text in row["keyFocusPoints"]:
        assert text in rest_days.GERMAN


# ---------------------------------------------------------------------------
# The night fills the window
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_night_fills_the_fortnight_and_says_nothing(writer):
    user_id = await _create_user_with_plan(email="fill@example.com", plan=_short_plan())

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW, timezone_name="Europe/Berlin"
    )

    assert result.updated == 1
    plan = await _get_plan(user_id)
    by_date = {day["date"]: day for day in plan}
    assert set(_dates(TODAY, 14)) <= set(by_date)
    # The days left out inside the plan are rest days, written without the
    # model; it is asked only for the days after the plan's last one.
    assert [call["fill_dates"] for call in writer] == [_dates("2026-12-27", 7)]
    for iso in ("2026-12-23", "2026-12-25"):
        assert by_date[iso]["workoutType"] == "rest"
        assert by_date[iso]["description"] == rest_days.FREE_DAY_REASON
    # What it planned is in, what it left out is a rest day as well.
    assert by_date["2026-12-27"]["title"] == "Ride 2026-12-27"
    assert by_date["2026-12-28"]["workoutType"] == "rest"
    # Days the plan had are as they were.
    assert by_date["2026-12-21"]["title"] == "Ride 2026-12-21"
    assert await _chat_messages(user_id) == 0


@pytest.mark.asyncio
async def test_the_next_night_asks_the_model_once_more_for_one_day(writer):
    user_id = await _create_user_with_plan(email="next@example.com", plan=_short_plan())
    await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW, timezone_name="Europe/Berlin"
    )
    written = await _get_plan(user_id)

    # The same night again: covered, nothing asked, nothing written.
    again = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW, timezone_name="Europe/Berlin"
    )
    assert again.updated == 0
    assert len(writer) == 1
    assert await _get_plan(user_id) == written

    # A day later the window has moved by one day, and that day is asked for.
    await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW + timedelta(days=1), timezone_name="Europe/Berlin"
    )
    fills = [call["fill_dates"] for call in writer if call["fill_dates"]]
    assert fills[-1] == ["2027-01-03"]
    assert await _chat_messages(user_id) == 0


@pytest.mark.asyncio
async def test_the_window_starts_on_the_athletes_own_today(writer):
    """01:05 UTC on the 21st is still the evening of the 20th in Los Angeles."""
    plan = [_ride(iso) for iso in _dates(TODAY, 13)]
    await _create_user_with_plan(email="la@example.com", plan=plan)

    await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal,
        now=NOW + timedelta(days=1),
        timezone_name="America/Los_Angeles",
    )
    # In Berlin it would be the 21st and two days would be missing.
    assert [call["fill_dates"] for call in writer] == [["2027-01-02"]]


@pytest.mark.asyncio
async def test_a_failed_fill_writes_the_rest_days_and_asks_again(monkeypatch, writer):
    async def broken(*args, **kwargs):
        raise RuntimeError("provider down")

    monkeypatch.setattr(ai_service, "fill_training_plan", broken)
    user_id = await _create_user_with_plan(email="down@example.com", plan=_short_plan())

    await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW, timezone_name="Europe/Berlin"
    )

    by_date = {day["date"]: day for day in await _get_plan(user_id)}
    assert by_date["2026-12-23"]["workoutType"] == "rest"
    # The days the model was to plan are not made rest days by a failure.
    assert "2026-12-27" not in by_date
    assert plan_maintenance.missing_window_dates(
        list(by_date.values()), TODAY
    ) == _dates("2026-12-27", 7)


@pytest.mark.asyncio
async def test_the_fill_changes_no_day_the_plan_had(monkeypatch, writer):
    """A fill run that sends back a planned day as well changes nothing there."""

    async def overreaching(plan, profile, fill_dates, **kwargs):
        return [_ride("2026-12-21", 200), _ride("2026-12-27", 45)]

    monkeypatch.setattr(ai_service, "fill_training_plan", overreaching)
    user_id = await _create_user_with_plan(email="over@example.com", plan=_short_plan())

    await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW, timezone_name="Europe/Berlin"
    )

    by_date = {day["date"]: day for day in await _get_plan(user_id)}
    assert by_date["2026-12-21"]["durationMinutes"] == 60
    assert by_date["2026-12-27"]["durationMinutes"] == 45


@pytest.mark.asyncio
async def test_a_covered_plan_with_a_reason_adapts_without_a_fill(writer):
    plan = [_ride("2026-12-19"), *(_ride(iso) for iso in _dates(TODAY, 14))]
    await _create_user_with_plan(email="adapt@example.com", plan=plan)

    await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW, timezone_name="Europe/Berlin"
    )

    # The missed ride yesterday is the adaptation's; nothing is missing.
    assert [call.get("fill_dates") for call in writer] == [None]


# ---------------------------------------------------------------------------
# The two runs' prompts no longer pull against each other
# ---------------------------------------------------------------------------


def test_the_adaptation_is_not_asked_to_append():
    system = prompts.adapt_plan_system()
    assert "return only what you are actually changing" in system
    assert "add days" not in system
    user = prompts.adapt_plan_user({}, TODAY, [], [])
    assert "extend the end of the plan" not in user


def test_the_fill_is_asked_for_exactly_its_dates():
    system = prompts.fill_plan_system()
    assert "Return exactly one entry for each date listed" in system
    assert "return only what you are actually changing" not in system
    # The rules every written day follows are the same as the adaptation's.
    assert prompts.TRAINING_PLAN_PRINCIPLES in system
    user = prompts.adapt_plan_user(
        {},
        TODAY,
        [],
        [{**_ride("2026-12-18"), "completed": False}],
        fill_dates=["2026-12-31", "2027-01-01"],
    )
    assert "- 2026-12-31 (Thursday)\n- 2027-01-01 (Friday)" in user
    # Moving a missed session is the adaptation's, not the fill's.
    assert "past their scheduled date" not in user
    assert "Adapt the remaining days" not in user
    assert "Days to plan" not in prompts.adapt_plan_user({}, TODAY, [], [])


@pytest.mark.asyncio
async def test_the_fill_call_keeps_only_its_dates(monkeypatch):
    asked: list[str] = []

    async def chat(provider, system, prompt, **kwargs):
        asked.append(system)
        return json.dumps(
            {"updatedDays": [_ride("2026-12-21", 200), _ride("2026-12-27", 45)]}
        )

    monkeypatch.setattr(ai_service, "_chat", chat)
    days = await ai_service.fill_training_plan(
        _short_plan(), {}, ["2026-12-27"], provider="gemini"
    )

    assert [day["date"] for day in days] == ["2026-12-27"]
    assert asked == [prompts.fill_plan_system()]
    # Nothing to fill asks nothing.
    assert await ai_service.fill_training_plan(_short_plan(), {}, []) == []
    assert len(asked) == 1


def test_a_new_day_is_held_to_the_priors():
    """The fill writes only days the plan did not hold; a check that read only
    patched days saw none of them."""
    seen: list[list[str]] = []

    def prior_check(plan):
        seen.append(sorted(day["date"] for day in plan))
        return []

    check = plan_pipeline.update_prior_check(prior_check, _short_plan())
    assert check([_ride("2026-12-27")]) == []
    assert "2026-12-27" in seen[-1]
    # No update at all still checks nothing.
    assert check([]) == []
    assert len(seen) == 1


@pytest.mark.asyncio
async def test_a_failed_fill_write_leaves_the_adaptation_to_run(monkeypatch, writer):
    """The fill's write in a savepoint of its own (#281): the night goes on."""
    real = plan_pipeline.commit_plan
    writes: list[int] = []

    async def first_fails(*args, **kwargs):
        writes.append(1)
        if len(writes) == 1:
            raise RuntimeError("write failed")
        return await real(*args, **kwargs)

    async def recovery(plan, feedback, profile, **kwargs):
        writer.append({"fill_dates": None})
        return [{**_ride("2026-12-21"), "workoutType": "recovery"}]

    monkeypatch.setattr(plan_pipeline, "commit_plan", first_fails)
    monkeypatch.setattr(ai_service, "adapt_training_plan", recovery)
    # Yesterday missed: the adaptation has its own reason to run.
    plan = [_ride("2026-12-19"), *_short_plan()]
    user_id = await _create_user_with_plan(email="savepoint@example.com", plan=plan)

    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=NOW, timezone_name="Europe/Berlin"
    )

    assert result.failed == 0
    by_date = {day["date"]: day for day in await _get_plan(user_id)}
    assert by_date["2026-12-21"]["workoutType"] == "recovery"
    # Nothing of the failed fill was stored.
    assert "2026-12-23" not in by_date


@pytest.mark.asyncio
async def test_the_adaptation_refuses_fill_dates():
    with pytest.raises(TypeError):
        await ai_service.adapt_training_plan(
            _short_plan(), [], {}, fill_dates=["2026-12-27"]
        )
