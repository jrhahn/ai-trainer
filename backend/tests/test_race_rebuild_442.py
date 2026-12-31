"""The coach says which race the plan was rebuilt for, and what changed most
(ai-trainer-ops#442)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import delete, select

import models
from services import plan_generation, plan_inputs, race_rebuild
from services.dates import app_today
from services.plan_pipeline import PlanCommitResult
from services.race_rebuild import ADDED, CHANGED, MOVED, REMOVED, RaceChange
from tests.conftest import TestSessionLocal
from tests.test_auto_rebuild_206 import REBUILD, _first_plan, _nightly, _row, _user

RACES = "/api/v1/users/me/race-events"
TODAY = date(2027, 4, 30)  # a Friday
TOUR = RaceChange(ADDED, date(2027, 6, 20), "Alpentour")
REST = ("rest", 0)


def _day(iso: str, kind: str, minutes: int | tuple[int, int], sport="cycling") -> dict:
    day = {"date": iso, "sport": sport, "workoutType": kind, "title": kind}
    if isinstance(minutes, tuple):
        low, high = minutes
        return {
            **day,
            "durationMinMinutes": low,
            "durationMaxMinutes": high,
            "durationMinutes": round((low + high) / 2),
        }
    return {**day, "durationMinutes": minutes}


def _change(iso: str, old: tuple | None, new: tuple | None, slot: int = 0) -> dict:
    return {
        "date": iso,
        "slot": slot,
        "old_day": _day(iso, *old) if old else None,
        "new_day": _day(iso, *new) if new else None,
        "applied": True,
    }


def _commit(*changes: dict, last: str = "2027-05-13") -> PlanCommitResult:
    plan = [c["new_day"] for c in changes if c["new_day"]]
    return PlanCommitResult([*plan, _day(last, *REST)], "batch", list(changes))


def _said(*changes: dict, language: str | None = "German", races=(TOUR,), **kw):
    return race_rebuild.message(list(races), _commit(*changes, **kw), TODAY, language)


# --- the text ---------------------------------------------------------------------


WEEK = [
    _change("2027-05-01", ("endurance", 105), ("endurance", (180, 210))),
    _change("2027-05-02", ("endurance", 60), ("endurance", 70)),
    _change("2027-05-04", ("strength", 40), REST),
    _change("2027-05-05", ("intervals", 60), ("endurance", 75)),
]


def test_the_race_and_the_largest_changes_in_german():
    assert _said(*WEEK) == (
        "Dein Rennen „Alpentour“ am 20. Juni ist dazugekommen. Ich habe deinen Plan "
        "daraufhin neu aufgebaut. Das ändert sich vor allem:\n\n"
        "- Samstag, 1.5.: Ausdauer, 3 h bis 3 h 30 min statt 1 h 45 min\n"
        "- Mittwoch, 5.5.: Ausdauer, 1 h 15 min, statt Intervalle\n\n"
        "Nicht mehr im Plan, ohne Ersatz: Krafttraining am Dienstag, 4.5."
    )


def test_the_same_in_english():
    assert _said(*WEEK, language="English") == (
        "Your race “Alpentour” on 20 June is new. I've rebuilt your plan to match. "
        "The main changes:\n\n"
        "- Saturday, 1 May: endurance, 3 h to 3 h 30 min instead of 1 h 45 min\n"
        "- Wednesday, 5 May: endurance, 1 h 15 min, instead of intervals\n\n"
        "No longer in the plan, without a replacement: strength on Tuesday, 4 May."
    )
    # Any other language is written to in English.
    assert _said(*WEEK, language=None) == _said(*WEEK, language="English")


def test_each_thing_that_can_become_of_a_race():
    day, old = date(2027, 7, 4), date(2028, 6, 20)

    def line(change: RaceChange, language: str) -> str:
        return race_rebuild._race_line(change, language, TODAY)

    moved = RaceChange(MOVED, day, None, old)
    assert line(moved, "German") == (
        "Dein Rennen ist jetzt am 4. Juli statt am 20. Juni 2028."
    )
    assert line(moved, "English") == (
        "Your race is now on 4 July instead of 20 June 2028."
    )
    changed = RaceChange(CHANGED, day, "Alpentour")
    assert line(changed, "German") == (
        "Die Angaben zu deinem Rennen „Alpentour“ am 4. Juli haben sich geändert."
    )
    assert line(changed, "English") == (
        "The details of your race “Alpentour” on 4 July have changed."
    )
    gone = RaceChange(REMOVED, day, "Alpentour\n2")
    assert (
        line(gone, "German") == "Dein Rennen „Alpentour 2“ am 4. Juli ist gestrichen."
    )
    assert line(gone, "English") == "Your race “Alpentour 2” on 4 July is off."


def test_many_races_at_once_are_not_listed():
    assert _said(*WEEK, races=[TOUR] * 4).startswith(
        "Deine Rennen haben sich geändert. Ich habe"
    )


def test_nothing_notable_is_no_message():
    assert _said(WEEK[1]) is None
    assert _said() is None
    assert _said(*WEEK, races=[]) is None


def test_a_day_only_one_plan_reaches_was_not_changed_for_the_race():
    further = _change("2027-05-13", None, ("endurance", 180))
    assert _said(further) is None
    assert "13.5." not in _said(WEEK[0], further)
    # The new plan ends earlier: the night plans the days behind it again.
    behind = _change("2027-05-20", ("intervals", 60), None)
    assert "20.5." not in _said(WEEK[0], behind)


def test_only_the_largest_changes_are_named_in_the_order_of_the_days():
    changes = [
        _change(f"2027-05-0{day}", ("endurance", 60), ("endurance", 60 + minutes))
        for day, minutes in ((1, 20), (2, 90), (3, 30), (4, 50), (5, 40))
    ]
    lines = [row for row in _said(*changes).splitlines() if row.startswith("- ")]
    assert [row.split(":")[0] for row in lines] == [
        "- Sonntag, 2.5.",
        "- Montag, 3.5.",
        "- Dienstag, 4.5.",
        "- Mittwoch, 5.5.",
    ]


def test_a_session_that_moved_is_free_there_and_new_here():
    text = _said(
        _change("2027-05-04", ("strength", 40), REST),
        _change("2027-05-06", REST, ("strength", 40)),
    )
    assert "- Dienstag, 4.5.: frei, statt Krafttraining\n" in text
    assert text.endswith("- Donnerstag, 6.5.: neu: Krafttraining, 40 min")
    english = _said(
        _change("2027-05-04", ("strength", 40), REST),
        _change("2027-05-06", REST, ("strength", 40)),
        language="English",
    )
    assert "- Tuesday, 4 May: free, instead of strength\n" in english
    assert english.endswith("- Thursday, 6 May: new: strength, 40 min")


def test_a_day_that_keeps_its_other_session_is_not_called_free():
    text = _said(
        WEEK[0],
        _change("2027-05-04", ("strength", 40), None, slot=1),
        _change("2027-05-06", REST, ("strength", 40)),
    )
    assert "4.5." not in text


def test_a_ride_that_moved_up_a_slot_is_the_same_ride():
    text = _said(
        _change("2027-05-04", ("strength", 40), ("endurance", 90)),
        _change("2027-05-04", ("endurance", 90), None, slot=1),
    )
    # Only the strength went, and there is no line about the ride, which still
    # fills the day (ai-trainer-ops#448).
    assert text.endswith(
        "Ich habe deinen Plan daraufhin neu aufgebaut.\n\n"
        "Nicht mehr im Plan: Krafttraining am Dienstag, 4.5."
    )


def test_the_race_day_itself_is_no_loss_even_without_a_length():
    text = _said(_change("2027-05-08", ("intervals", 60), ("race", 0)))
    assert text.endswith("- Samstag, 8.5.: Rennen, statt Intervalle")


def test_a_run_is_called_a_run():
    text = _said(
        _change("2027-05-04", ("endurance", 60), ("endurance", 45, "running")),
        language="English",
    )
    assert "endurance (running), 45 min, instead of endurance" in text


# --- which race -------------------------------------------------------------------


def _inputs(*races: tuple, profile: str | None = None, names: bool = True) -> dict:
    """A record; a race is ``(id, name, date, km)``."""
    inputs = {
        "trainingDays": [],
        "ftp": 250,
        "activities": 0,
        "race": profile,
        "assumptions": [],
        "hours": None,
        "raceEvents": [[day, km, None] for _id, _name, day, km in races],
        "sports": [],
        "level": None,
        "goal": "race",
    }
    if names:
        inputs["races"] = [
            {"id": id_, "name": name, "input": [day, km, None]}
            for id_, name, day, km in races
        ]
    return inputs


A = ("a", "Alpentour", "2027-06-20", 180)
B = ("b", "Seerunde", "2027-09-05", 90)


def _became(before: dict | None, now: dict) -> list[tuple]:
    return [
        (c.what, c.on.isoformat(), c.name, c.was_on and c.was_on.isoformat())
        for c in race_rebuild.race_changes(before, now)
    ]


def test_races_that_came_went_moved_and_changed():
    later = ("a", "Alpentour", "2027-07-04", 180)
    longer = ("a", "Alpentour", "2027-06-20", 200)
    day, name = "2027-06-20", "Alpentour"
    assert _became(_inputs(), _inputs(A)) == [(ADDED, day, name, None)]
    assert _became(_inputs(A), _inputs()) == [(REMOVED, day, name, None)]
    assert _became(_inputs(A), _inputs(later)) == [(MOVED, "2027-07-04", name, day)]
    assert _became(_inputs(A), _inputs(longer)) == [(CHANGED, day, name, None)]
    assert _became(_inputs(A), _inputs(B)) == [
        (REMOVED, day, name, None),
        (ADDED, "2027-09-05", "Seerunde", None),
    ]


def test_no_race_changed_or_no_record_is_no_race():
    assert _became(_inputs(A), {**_inputs(A), "ftp": 300}) == []
    assert _became(None, _inputs(A)) == []


def test_a_record_from_before_the_names_were_kept():
    old = _inputs(A, names=False)
    later = ("a", "Alpentour", "2027-07-04", 180)
    assert _became(old, _inputs()) == [(REMOVED, "2027-06-20", None, None)]
    assert _became(old, _inputs(A, B)) == [(ADDED, "2027-09-05", "Seerunde", None)]
    # The same course on another day is the same race.
    assert _became(old, _inputs(later)) == [
        (MOVED, "2027-07-04", "Alpentour", "2027-06-20")
    ]


def test_the_profiles_race_is_one_only_without_the_calendars():
    june, july = "2027-06-20", "2027-07-04"
    assert _became(_inputs(), _inputs(profile=june)) == [(ADDED, june, None, None)]
    assert _became(_inputs(profile=june), _inputs(profile=july)) == [
        (MOVED, july, None, june)
    ]
    assert _became(_inputs(), _inputs(A, profile=june)) == [
        (ADDED, june, "Alpentour", None)
    ]
    # A calendar race takes the profile's place; the athlete removed nothing.
    assert _became(_inputs(profile=july), _inputs(A, profile=june)) == [
        (ADDED, june, "Alpentour", None)
    ]


# --- from the calendar to the chat ------------------------------------------------


def _iso(days: int) -> str:
    return (app_today() + timedelta(days=days)).isoformat()


def _coming(minutes: int) -> list[dict]:
    """Three days, the second a tempo session: a long endurance ride at the weekend
    keeps its length, and the test must not depend on today's weekday."""
    return [
        _day(_iso(i), *(("tempo", minutes) if i == 2 else ("endurance", 60)))
        for i in range(1, 4)
    ]


async def _chat() -> list[models.ChatMessage]:
    async with TestSessionLocal() as db:
        return list(
            await db.scalars(
                select(models.ChatMessage).order_by(models.ChatMessage.timestamp)
            )
        )


async def _rebuild(client, auth_headers, mock_ai_service, minutes: int) -> dict:
    mock_ai_service["generate_training_plan"].return_value = _coming(minutes)
    response = await client.post(REBUILD, headers=auth_headers, json={})
    assert response.status_code == 200, response.text
    return response.json()


async def _planned(client, auth_headers, mock_ai_service) -> None:
    """An onboarded athlete with a plan, and the opening message out of the way."""
    await _first_plan(client, auth_headers, mock_ai_service)
    async with TestSessionLocal() as db:
        await db.execute(delete(models.ChatMessage))
        (await db.scalar(select(models.TrainingPlan))).plan = _coming(60)
        await db.commit()


def _race(days: int = 200, **fields) -> dict:
    return {"date": _iso(days), "name": "Alpentour", "distanceKm": 180, **fields}


@pytest.mark.asyncio
async def test_a_race_added_moved_and_deleted_is_told_once_each(
    client, auth_headers, mock_ai_service
):
    await _planned(client, auth_headers, mock_ai_service)
    event = (await client.post(RACES, headers=auth_headers, json=_race())).json()

    body = await _rebuild(client, auth_headers, mock_ai_service, 100)

    [added] = await _chat()
    assert "“Alpentour”" in added.content and "is new." in added.content
    assert "1 h 40 min instead of 1 h" in added.content
    assert added.role == "assistant"
    # The app shows it at once, with the days saved to the plan.
    assert body["message"]["id"] == added.id
    assert body["message"]["content"] == added.content
    changed = body["message"]["planUpdateCount"]
    assert changed == added.plan_update_count >= 1

    # The chat's line about the changed days does not say it again.
    history = (
        await client.get("/api/v1/users/me/plan-history", headers=auth_headers)
    ).json()["entries"]
    told = [e for e in history if e["narrated"]]
    assert len({e["batchId"] for e in told}) == 1

    # Asked again after a lost answer: nothing to rebuild and nothing to say.
    again = await _rebuild(client, auth_headers, mock_ai_service, 100)
    assert again["rebuilt"] is False and again["message"] is None
    assert len(await _chat()) == 1

    url = f"{RACES}/{event['id']}"
    await client.put(url, headers=auth_headers, json=_race(days=220))
    await _rebuild(client, auth_headers, mock_ai_service, 60)
    moved = (await _chat())[-1].content
    assert "“Alpentour” is now on" in moved and "instead of 1 h 40 min" in moved

    await client.delete(url, headers=auth_headers)
    await _rebuild(client, auth_headers, mock_ai_service, 90)
    assert "“Alpentour”" in (await _chat())[-1].content
    assert "is off." in (await _chat())[-1].content
    assert len(await _chat()) == 3


@pytest.mark.asyncio
async def test_a_plan_that_hardly_changed_is_not_told(
    client, auth_headers, mock_ai_service
):
    await _planned(client, auth_headers, mock_ai_service)
    await client.post(RACES, headers=auth_headers, json=_race())

    body = await _rebuild(client, auth_headers, mock_ai_service, 70)

    assert body["rebuilt"] is True and body["message"] is None
    assert await _chat() == []


@pytest.mark.asyncio
async def test_another_change_is_not_told_as_a_race(
    client, auth_headers, mock_ai_service
):
    await _planned(client, auth_headers, mock_ai_service)
    await client.put("/api/v1/users/me", headers=auth_headers, json={"currentFTP": 280})

    body = await _rebuild(client, auth_headers, mock_ai_service, 100)

    assert body["rebuilt"] is True and body["message"] is None
    assert await _chat() == []


@pytest.mark.asyncio
async def test_the_night_tells_a_race_that_waited_in_the_athletes_language(
    client, auth_headers, mock_ai_service
):
    await _planned(client, auth_headers, mock_ai_service)
    await client.post(RACES, headers=auth_headers, json=_race())
    async with TestSessionLocal() as db:
        (await _user(db)).interface_language = "German"
        await db.commit()
    mock_ai_service["generate_training_plan"].return_value = _coming(100)

    assert await _nightly() is True
    assert await _nightly() is False

    [told] = await _chat()
    assert told.content.startswith("Dein Rennen „Alpentour“ am ")
    assert "1 h 40 min statt 1 h" in told.content


@pytest.mark.asyncio
async def test_a_rebuild_with_a_message_of_its_own_gets_no_second_one(
    client, auth_headers, mock_ai_service
):
    # Under another trigger: the import's rebuild is told by the import.
    await _planned(client, auth_headers, mock_ai_service)
    await client.post(RACES, headers=auth_headers, json=_race())
    mock_ai_service["generate_training_plan"].return_value = _coming(100)
    async with TestSessionLocal() as db:
        commit = await plan_generation.rebuild_plan(
            db, await _user(db), "UTC", source="history_rebuild"
        )
        await db.commit()
    assert commit.applied_changes and commit.told is None
    assert await _chat() == []

    # Without a record: that rebuild has said why already.
    async with TestSessionLocal() as db:
        row = await db.scalar(select(models.TrainingPlan))
        row.generated_inputs = None
        await db.commit()
    await _rebuild(client, auth_headers, mock_ai_service, 60)
    assert [m.content for m in await _chat()] == [
        plan_generation.REBUILT_UNRECORDED["English"]
    ]


@pytest.mark.asyncio
async def test_a_message_that_fails_leaves_the_plan(
    client, auth_headers, mock_ai_service, monkeypatch
):
    await _planned(client, auth_headers, mock_ai_service)
    await client.post(RACES, headers=auth_headers, json=_race())

    def fail(*args):
        raise RuntimeError("no text")

    monkeypatch.setattr(race_rebuild, "message", fail)
    body = await _rebuild(client, auth_headers, mock_ai_service, 100)

    assert body["rebuilt"] is True and body["message"] is None
    assert await _chat() == []
    row = await _row()
    assert {d["durationMinutes"] for d in row.plan} >= {100}
    assert plan_inputs.last_rebuild(row)["reasons"] == ["race"]
