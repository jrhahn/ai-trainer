"""A planned session says what to do, and the race it names is the athlete's
(ai-trainer-ops#451). Made-up plans; the phrasings are the ones a writer uses."""

from __future__ import annotations

import json
from datetime import date, timedelta
from unittest.mock import patch

import pytest

import schemas
from domain.plan_day import planned_minutes
from services import (
    ai_service,
    illness_guard,
    plan_translations,
    race_wording,
    recovery_week_limit,
    session_structure,
)

TODAY = date(2026, 10, 19)
PROFILE = {"name": "Rider", "currentFTP": 200}


def _day(kind="endurance", description="Easy ride.", minutes=60, **fields) -> dict:
    return {
        "date": TODAY.isoformat(),
        "workoutType": kind,
        "title": "Session",
        "description": description,
        "durationMinutes": minutes,
        **fields,
    }


def _fortnight(*first: dict) -> list[dict]:
    days = [*first, *[_day() for _ in range(14 - len(first))]]
    return [
        {**day, "date": (TODAY + timedelta(days=n)).isoformat()}
        for n, day in enumerate(days)
    ]


BARE = _day("threshold", "Ride for 60 minutes with threshold intervals at 180–210 W.")
CLEAR = _day("threshold", "Warm up, then ride 3 x 8 minutes at 180–210 W.")
SILENT = _day(description="", minutes=90)


# --- What counts as missing -------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Ride for 60 minutes, including 3x10 min at 176–188 W.",
        "Warm up, then two 15-minute blocks at 176–188 W.",
        "Complete 3 blocks of ten minutes at 176–188 W.",
        "Warm up for 15 minutes, then ride 30 minutes at 150–180 W.",
        "Spend 45 minutes riding at 150–180 W.",
        "10 x 30 seconds all out with 30 seconds easy between.",
        "Erst einfahren, dann 2 Blöcke zu je 12 Minuten knapp unter der Schwelle.",
    ],
)
def test_a_hard_session_whose_words_name_its_blocks_lacks_nothing(text):
    assert session_structure.missing(_day("sweet_spot", text)) is None


@pytest.mark.parametrize(
    "text",
    [
        "",
        "Ride for 60 minutes total, featuring sweet spot intervals at 176–188 W.",
        "Ride for 60 minutes with a sustained block at 176–188 W.",
        "Warm up for 15 minutes, then ride a solid block with 5 minutes of easy spinning.",
        "Blocks at 176–188 W with 4 minutes between them. Cool down for 10 minutes.",
        "Hard blocks. Drink every 15 minutes, 2 x 500 ml in all.",
        "Eine Stunde mit Blöcken knapp unter der Schwelle, 15 Minuten einfahren.",
        "A ride of 25 km with hard blocks.",
    ],
)
def test_a_hard_session_without_count_or_length_lacks_its_blocks(text):
    assert (
        session_structure.missing(_day("sweet_spot", text))
        == session_structure.NO_BLOCKS
    )


def test_blocks_in_the_fields_or_the_title_count():
    words = "Sweet spot blocks."
    steps = [{"duration": 600, "rest": 300}]
    assert session_structure.missing(_day("sweet_spot", words, intervals=steps)) is None
    assert session_structure.missing(_day("sweet_spot", words, title="3x10")) is None


def test_a_description_that_is_no_text_names_nothing():
    assert session_structure.missing(_day("tempo", None)) == session_structure.NO_BLOCKS


def test_a_tempo_ride_at_one_effort_is_its_own_block():
    text = "Ride for 60 minutes at 150–180 W."
    assert session_structure.missing(_day("tempo", text)) is None
    assert session_structure.missing(_day("vo2max", text)) == (
        session_structure.NO_BLOCKS
    )


def test_a_run_is_set_by_its_distance():
    text = "Run 5 km at threshold pace."
    run = _day("threshold", text, sport="running")
    assert session_structure.missing(run) is None


@pytest.mark.parametrize(
    "day",
    [
        _day("race", "Race day."),
        _day("tempo", "Hard on the climbs.", title="MTB tempo"),
        _day("tempo", "Walk briskly.", sport="walking"),
        _day("strength", "Core work.", sport="strength"),
        _day("tempo", "Short and brisk.", minutes=20),
        _day("rest", "", minutes=0),
    ],
)
def test_sessions_that_take_no_blocks_are_left_alone(day):
    assert session_structure.missing(day) is None
    assert session_structure.completed(day, 200) is day


# --- What the code fills in -------------------------------------------------------


@pytest.mark.parametrize(
    "kind", ["tempo", "sweet_spot", "sweetspot", "threshold", "vo2max", "intervals"]
)
@pytest.mark.parametrize("minutes", [30, 45, 60, 75, 90, 180])
def test_the_filled_in_blocks_fit_the_session_and_have_german_words(kind, minutes):
    done = session_structure.completed(_day(kind, "Hard.", minutes), 200)
    seconds = sum(step["duration"] + step["rest"] for step in done["intervals"])
    assert seconds <= (minutes - 10) * 60
    assert done["intervals"][-1]["rest"] == 0
    assert all(step["power"] % 5 == 0 for step in done["intervals"])
    assert done["description"] in plan_translations.FIXED["de"]
    assert session_structure.missing(done) is None
    stored = schemas.PlanDay.model_validate(done)
    assert stored.description == done["description"]
    assert planned_minutes(done) == minutes


def test_longer_sessions_get_more_work():
    work = [
        sum(
            step["duration"]
            for step in session_structure.completed(
                _day("threshold", "Hard.", minutes), 200
            )["intervals"]
        )
        for minutes in (30, 60, 75, 90)
    ]
    assert work == sorted(work) and work[0] < work[-1]


def test_a_window_does_not_change_the_fixed_words():
    day = _day("tempo", "Brisk.", 60, durationMinMinutes=50, durationMaxMinutes=70)
    done = session_structure.completed(day, 200)
    assert schemas.PlanDay.model_validate(done).description == done["description"]


def test_a_cue_about_other_blocks_goes_and_the_others_stay():
    points = ["Keep each 20-minute block even", "Hold 176–188 W", "Do 4x5 well"]
    done = session_structure.completed({**BARE, "keyFocusPoints": points}, 200)
    assert done["keyFocusPoints"] == ["Hold 176–188 W"]


def test_without_an_ftp_the_blocks_carry_the_heart_rate_or_no_target():
    heart = {"low": 150, "high": 160}
    done = session_structure.completed({**BARE, "targetHeartRate": heart}, None)
    assert {step["heartRate"] for step in done["intervals"]} == {155}
    plain = session_structure.completed(BARE, None)
    assert plain["intervals"][0].keys() == {"duration", "rest"}
    broken = {**BARE, "targetHeartRate": {"low": None}}
    assert session_structure.completed(broken, None)["intervals"] == plain["intervals"]
    run = session_structure.completed({**BARE, "sport": "running"}, 200)
    assert "power" not in run["intervals"][0] and "targetPower" not in run


@pytest.mark.parametrize(
    ("day", "words"),
    [
        (_day("endurance", "  ", 60), session_structure.EASY),
        (_day("endurance", "", 150), session_structure.EASY_LONG),
        (_day("recovery", "", 45), session_structure.RECOVERY),
        (_day("strength", "", 45, sport="strength"), session_structure.STRENGTH),
        (_day("race", "", 240), session_structure.RACE),
        (_day("tempo", "", 20), session_structure.HARD_SHORT),
        (_day("tempo", "", 90, title="Gravel tempo"), session_structure.OFFROAD),
        (
            _day("tempo", "", 60, intervals=[{"duration": 600, "rest": 0}]),
            session_structure.STEPS,
        ),
    ],
)
def test_an_empty_description_gets_the_words_of_its_type(day, words):
    assert session_structure.missing(day) == session_structure.NO_WORDS
    assert session_structure.completed(day, 200) == {**day, "description": words}
    assert words in plan_translations.FIXED["de"]


# --- The writer of a new plan -----------------------------------------------------


def _model(*replies: object):
    calls: list[str] = []

    async def chat(provider, system_prompt, user_msg, json_mode=False, **kwargs):
        calls.append(user_msg)
        reply = replies[len(calls) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps(reply)

    return chat, calls


async def _generate(*replies, races=None, prior_check=None):
    chat, calls = _model(*replies)
    with (
        patch.object(ai_service, "_chat", side_effect=chat),
        patch.object(
            ai_service, "app_today_iso", lambda timezone_name=None: TODAY.isoformat()
        ),
    ):
        plan = await ai_service.generate_training_plan(
            PROFILE, race_events=races, prior_check=prior_check
        )
    return plan, calls


@pytest.mark.asyncio
async def test_a_plan_that_says_what_to_do_is_asked_for_once():
    plan, calls = await _generate({"plan": _fortnight(CLEAR)})
    assert len(calls) == 1
    assert plan[0]["description"] == CLEAR["description"]


@pytest.mark.asyncio
async def test_unclear_sessions_are_named_and_asked_for_once_more():
    plan, calls = await _generate(
        {"plan": _fortnight(BARE, SILENT)}, {"plan": _fortnight(CLEAR)}
    )
    assert len(calls) == 2
    assert "2026-10-19 (threshold): the description names no blocks" in calls[1]
    assert "2026-10-20 (endurance): no description" in calls[1]
    assert plan[0]["description"] == CLEAR["description"]


@pytest.mark.asyncio
async def test_what_the_rewrite_leaves_unclear_is_filled_in():
    unclear = {"plan": _fortnight(BARE, SILENT)}
    plan, calls = await _generate(unclear, unclear)
    assert len(calls) == 2
    assert [step["duration"] for step in plan[0]["intervals"]] == [480, 480]
    assert plan[0]["targetPower"] == {"low": 180, "high": 210}
    assert plan[1]["description"] == session_structure.EASY


@pytest.mark.asyncio
async def test_a_usable_plan_survives_a_failed_rewrite():
    cut_off = ai_service.AIResponseFormatError("cut off")
    plan, calls = await _generate({"plan": _fortnight(SILENT)}, cut_off, "no plan")
    assert len(calls) == 3
    assert plan[0]["description"] == session_structure.EASY


@pytest.mark.asyncio
async def test_a_provider_that_fails_costs_the_rewrite_and_not_the_plan():
    down = RuntimeError("provider down")
    plan, calls = await _generate({"plan": _fortnight(SILENT)}, down)
    assert len(calls) == 2
    assert plan[0]["description"] == session_structure.EASY
    with pytest.raises(RuntimeError):
        await _generate(down)


@pytest.mark.asyncio
async def test_the_last_attempt_is_filled_in_without_a_further_call():
    plan, calls = await _generate("no", "plan", {"plan": _fortnight(SILENT)})
    assert len(calls) == 3
    assert plan[0]["description"] == session_structure.EASY


@pytest.mark.asyncio
async def test_a_broken_prior_and_an_unclear_session_share_one_rewrite():
    departure = ai_service.PriorDeparture(
        "back_to_back", "heuristic", "Two hard days in a row.", (TODAY,)
    )
    unclear = {"plan": _fortnight(SILENT)}
    plan, calls = await _generate(unclear, unclear, prior_check=lambda _: [departure])
    assert len(calls) == 2
    assert departure.statement in calls[1] and "no description" in calls[1]
    assert plan[0]["description"] == session_structure.EASY


# --- The writer of changes --------------------------------------------------------


async def _adapt(plan, *replies, races=None, fill=None):
    chat, calls = _model(*replies)
    with patch.object(ai_service, "_chat", side_effect=chat):
        if fill:
            days = await ai_service.fill_training_plan(
                plan, PROFILE, fill, race_events=races
            )
        else:
            days = await ai_service.adapt_training_plan(
                plan, [], PROFILE, race_events=races
            )
    return days, calls


@pytest.mark.asyncio
async def test_an_unclear_change_is_asked_for_once_more_and_then_filled_in():
    unclear = {"updatedDays": [BARE]}
    days, calls = await _adapt([], unclear, unclear)
    assert len(calls) == 2
    assert len(days[0]["intervals"]) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["not json at all", RuntimeError("down")])
async def test_a_failed_rewrite_leaves_the_first_changes_filled_in(failure):
    days, calls = await _adapt([], {"updatedDays": [SILENT]}, failure)
    assert len(calls) == 2
    assert days == [{**SILENT, "description": session_structure.EASY}]


@pytest.mark.asyncio
async def test_a_partial_change_is_read_with_the_day_it_changes():
    stored = _day("threshold", CLEAR["description"])
    # Only the length: nothing of the session's words changes.
    shorter = {"date": stored["date"], "durationMinutes": 50}
    days, calls = await _adapt([stored], {"updatedDays": [shorter]})
    assert (days, len(calls)) == ([shorter], 1)
    # Its type, with words the stored day still has.
    softer = {"date": stored["date"], "workoutType": "sweet_spot"}
    days, calls = await _adapt([stored], {"updatedDays": [softer]})
    assert (days, len(calls)) == ([softer], 1)
    # An easy day made hard keeps words that name no blocks.
    harder = {"date": stored["date"], "workoutType": "threshold"}
    reply = {"updatedDays": [harder]}
    days, calls = await _adapt([_day()], reply, reply)
    assert len(calls) == 2
    assert days[0].keys() == harder.keys() | {"description", "intervals", "targetPower"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "words",
    [
        recovery_week_limit.EASY_INSTEAD_DESCRIPTION,
        recovery_week_limit.EASY_DESCRIPTION,
        illness_guard.PROVISIONAL_DESCRIPTION,
        illness_guard.RETURN_DESCRIPTION,
    ],
)
async def test_a_change_to_a_session_made_easy_brings_no_blocks(words):
    """A recovery week (#445) or a fever (#446) made it easy, in words of its own."""
    stored = _day("endurance", words)
    assert session_structure.completed(stored, 200) is stored
    change = {"date": stored["date"], "workoutType": "recovery", "intervals": None}
    days, calls = await _adapt([stored], {"updatedDays": [change]})
    assert (days, len(calls)) == ([change], 1)


@pytest.mark.asyncio
async def test_a_new_day_with_only_a_window_or_broken_blocks_is_checked_too():
    window = {**SILENT, "durationMinMinutes": 60, "durationMaxMinutes": 90}
    del window["durationMinutes"]
    broken = {**BARE, "date": "2026-10-20", "intervals": 5}
    reply = {"updatedDays": [window, broken]}
    fill = ["2026-10-19", "2026-10-20"]
    days, calls = await _adapt([], reply, reply, fill=fill)
    assert len(calls) == 2
    assert days[0]["description"] == session_structure.EASY
    assert len(days[1]["intervals"]) == 2


# --- Exercises --------------------------------------------------------------------


def test_every_plan_writer_is_told_of_the_exercises_field():
    from services import prompts

    for system in (
        prompts.generate_plan_system(),
        prompts.adapt_plan_system(),
        prompts.fill_plan_system(),
    ):
        assert system.count('"strengthExercises"') == 1


# --- The race the words name ------------------------------------------------------

RACE = {"date": "2026-10-25", "durationMinutes": 300}  # a Sunday


def _said(text: str, *races: dict) -> str:
    return race_wording.agreeing([_day(description=text)], races)[0]["description"]


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("Fresh for Saturday's event.", "Fresh for Sunday's event."),
        ("Fresh for Saturday’s race.", "Fresh for Sunday’s race."),
        ("For your 180–210 min target event.", "For your target event."),
        ("For your 3-hour race.", "For your race."),
    ],
)
def test_a_wrong_weekday_or_length_of_the_race_is_corrected(text, right):
    assert _said(text, RACE) == right


@pytest.mark.parametrize(
    "text",
    [
        "Fresh for Sunday's event.",
        "For your 5-hour target event.",
        "For your 280 min race.",
        "Your 60 min race simulation.",
        "Your 20 min race-pace block.",
        "Saturday's ride is easy.",
    ],
)
def test_words_that_agree_or_name_something_else_stay(text):
    assert _said(text, RACE) == text


def test_only_the_one_race_ahead_is_certain():
    text = "Fresh for Saturday's event, your 3-hour race."
    assert _said(text) == text
    assert _said(text, RACE, {"date": "2026-11-08"}) == text
    assert _said(text, {"date": "2026-10-11"}) == text
    assert _said(text, {"date": "soon"}) == text
    # Weeks away, the weekday may mean another day; the length is still the race's.
    far = {**RACE, "date": "2026-11-29"}
    assert _said(text, far) == "Fresh for Saturday's event, your race."
    # A race without a length says nothing about one.
    assert _said("Your 3-hour race.", {"date": RACE["date"]}) == "Your 3-hour race."


@pytest.mark.asyncio
async def test_both_writers_correct_the_race():
    day = _day(description="Easy.", keyFocusPoints=["Rest for Saturday's event"])
    plan, _ = await _generate({"plan": _fortnight(day)}, races=[RACE])
    assert plan[0]["keyFocusPoints"] == ["Rest for Sunday's event"]
    days, _ = await _adapt([], {"updatedDays": [day]}, races=[RACE])
    assert days[0]["keyFocusPoints"] == ["Rest for Sunday's event"]
