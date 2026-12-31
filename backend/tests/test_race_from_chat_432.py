"""A race day said in the chat reaches the calendar or a question (ai-trainer-ops#432).

A day said for "the event" was confirmed in the reply and offered to nobody: the
words the app knows for a race did not include "event", and the coach had no way
to say it had heard one.
"""

from datetime import date, timedelta

import models
import pytest
from services import ai_service, race_intent
from services.dates import app_today
from sqlalchemy import select

from tests.conftest import TestSessionLocal

TODAY = date(2026, 12, 30)
ASK = "/api/v1/ai/ask-trainer"


def _in(days: int) -> date:
    return app_today() + timedelta(days=days)


def _said(day: date) -> str:
    return f"{day.day}.{day.month}.{day.year}"


# --- the words ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Das Event ist am 12. Juni, 1800hm", "2027-06-12"),
        ("die veranstaltung ist am 12. juni, 1800hm", "2027-06-12"),
        ("The event is on 12 June, 120 km", "2027-06-12"),
        ("Ich fahre am 12. Juni den Giro Sonnental", "2027-06-12"),
        ("Ich fahre an Karfreitag den Giro Sonnental", "2027-03-26"),
        ("Rennen an Fronleichnam", "2027-05-27"),
        ("My race is on Good Friday", "2027-03-26"),
        ("Rennen am Pfingstmontag 2028", "2028-06-05"),
    ],
)
def test_a_race_day_is_read(message, expected):
    assert race_intent.stated_race_date(message, TODAY) == date.fromisoformat(expected)


def test_an_event_alone_is_one_only_with_a_goal_on_record():
    message = "Das Event ist am 12. Juni"

    assert race_intent.stated_race_date(message, TODAY) is None
    assert race_intent.stated_race_date(message, TODAY, has_goal=True) == date(
        2027, 6, 12
    )


@pytest.mark.parametrize(
    "message",
    [
        "Rennen an Pfingsten",  # two days
        "Rennen an Mariä Himmelfahrt",  # in August, and not one the app knows
        "Am 12. Juni ist ein Event in der Firma",
    ],
)
def test_a_day_that_is_not_certain_is_not_guessed(message):
    assert race_intent.stated_race_date(message, TODAY) is None


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("Hill Six an Fronleichnam", (True, date(2027, 5, 27))),
        ("Hill Six an Pfingsten", (True, None)),
        ("Über Ostern weg, Hill Six ist am 6. Juni", (False, None)),
        ("Hill Six im Mai", (False, None)),
        ("Über Ostern bin ich weg, Hill Six ist in 3 Wochen", (False, None)),
    ],
)
def test_a_holiday_is_the_apps_to_work_out(message, expected):
    assert race_intent.holiday_day(message, TODAY) == expected


@pytest.mark.parametrize("year", range(2026, 2032))
def test_easter(year):
    known = {
        2026: (4, 5),
        2027: (3, 28),
        2028: (4, 16),
        2029: (4, 1),
        2030: (4, 21),
        2031: (4, 13),
    }
    assert race_intent._easter(year) == date(year, *known[year])


@pytest.mark.parametrize(
    ("message", "past"),
    [
        ("Mein Rennen ist am 12. Juni 2026", date(2026, 6, 12)),
        ("My race is on 2026-06-12", date(2026, 6, 12)),
        ("Mein Rennen am 12. Juni 2026 war hart", None),
        ("Die Datei vom Rennen am 12.6.2026 fehlt", None),
        ("Mein Rennen ist am 12. Juni", None),  # the next one
    ],
)
def test_a_day_already_gone(message, past):
    assert race_intent.past_race_date(message, TODAY) == past
    if past:
        assert race_intent.stated_race_date(message, TODAY) is None


def test_a_past_race_before_the_coming_one_does_not_hide_it():
    message = "Mein Rennen am 3.5.2025 lief gut. Mein Rennen ist jetzt am 5. Juli."

    assert race_intent.stated_race_date(message, TODAY) == date(2027, 7, 5)
    assert race_intent.stated_race_move(message, TODAY)
    assert race_intent.past_race_date(message, TODAY) is None


@pytest.mark.parametrize(
    ("message", "off"),
    [
        ("Das Rennen wurde abgesagt.", True),
        ("Das Event am 12. Juni fällt leider aus", True),
        ("The race this weekend has been cancelled.", True),
        ("Der Radmarathon findet nicht statt.", True),
        ("Das Rennen findet leider nicht statt.", True),
        ("Das Rennen wurde nicht abgesagt.", False),
        ("Wurde das Rennen abgesagt?", False),
        ("Das Training am Dienstag fällt aus.", False),
    ],
)
def test_a_race_called_off(message, off):
    assert race_intent.says_no_race(message) is off
    assert race_intent.one_race_off(message) is off


def test_having_no_race_is_not_one_race_called_off():
    assert race_intent.says_no_race("Ich habe kein Rennen mehr.")
    assert not race_intent.one_race_off("Ich habe kein Rennen mehr.")


@pytest.mark.parametrize(
    ("reply", "claims"),
    [
        ("Super, das Rennen am 12. Juni ist eingetragen.", True),
        ("Ich habe mir den 12. Juni als Zieltermin notiert.", True),
        ("Your race is now in your calendar.", True),
        ("I've saved the race for you.", True),
        ("Der 12. Juni ist ein guter Stichtag für das Rennen.", False),
        ("Soll das Rennen eingetragen werden?", False),
        ("Sobald das Rennen eingetragen ist, richtet sich der Plan danach.", False),
        ("Das Rennen ist noch nicht eingetragen.", False),
        ("Deine Einheit ist eingetragen.", False),
        ("Ich trage dir das Event ein, wie sieht deine Woche aus?", False),
        ("Ich trage dir das Event ein. Wie sieht deine Woche aus?", True),
        ("Ich trage dir das Event ein — wie sieht deine Woche aus?", True),
        ("I'll add the race to your calendar.", True),
        ("I'm not sure about the race.", False),
        ("I'll note that your race has long climbs.", False),
    ],
)
def test_a_reply_that_calls_a_race_entered(reply, claims):
    assert race_intent.claims_race_entered(reply) is claims


def test_a_day_entered_for_something_else_is_no_race():
    reply = "Ich habe mir den 12. Juni für die Firmenfeier eingetragen."

    assert not race_intent.claims_race_entered(reply)
    assert race_intent.claims_race_entered(reply, race_spoken_of=True)


# --- the reply's own field ----------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ({}, None),
        ({"date": "soon", "hours": -1, "discipline": "unicycle"}, None),
        ({"date": "2027-06-12"}, {"date": date(2027, 6, 12), "facts": {}}),
        (
            {
                "date": "2027-06-12",
                "name": ' Hill\n"Six" ',
                "climbM": 1800,
                "hours": 6,
                "fixedTime": True,
                "discipline": "mtb",
                "distanceKm": True,
            },
            {
                "date": date(2027, 6, 12),
                "facts": {
                    "name": "Hill 'Six'",
                    "elevation_m": 1800,
                    "duration_minutes": 360,
                    "fixed_time": True,
                    "discipline": "mtb",
                },
            },
        ),
        ({"name": "Hill Six"}, {"date": None, "facts": {"name": "Hill Six"}}),
    ],
)
def test_the_reported_race_is_read(value, expected):
    assert ai_service._reported_race_of({"reportedRace": value}) == expected


# --- the chat -----------------------------------------------------------------


async def _with(*events: models.RaceEvent, goal: bool = False) -> list[str]:
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        user.training_goal, user.race_date = "general_fitness", None
        for event in events:
            event.user_id = user.id
        db.add_all(events)
        if goal:
            db.add(
                models.AthleteGoal(
                    user_id=user.id,
                    metric="elevation_gain_m",
                    target=1800,
                    scope="ride",
                    statement="1800 hm",
                )
            )
        await db.commit()
        return [event.id for event in events]


def _race(day: date, name: str | None = None) -> models.RaceEvent:
    return models.RaceEvent(date=day.isoformat(), name=name, distance_km=100)


async def _ask(client, headers, mock_ai_service, question: str, **reply) -> dict:
    mock_ai_service["ask_trainer"].side_effect = lambda *a, **k: {
        "response": "Ok.",
        "plan_updates": None,
        **reply,
    }
    response = await client.post(ASK, headers=headers, json={"question": question})
    assert response.status_code == 200, response.text
    return response.json()


def _notes(body: dict) -> dict:
    return {note["kind"]: note["text"] for note in body["notes"] or []}


@pytest.mark.asyncio
async def test_the_day_of_the_event_after_the_goal_is_offered(
    client, auth_headers, mock_ai_service
):
    """The two messages of the report, by the app's own words alone."""
    await _with(goal=True)
    day = _in(120)

    body = await _ask(
        client, auth_headers, mock_ai_service, f"Das Event ist am {_said(day)}"
    )

    assert body["raceOffer"]["date"] == day.isoformat()
    assert body["raceOffer"]["replaces"] is None


@pytest.mark.asyncio
async def test_a_race_only_the_model_heard_is_offered_with_what_was_said(
    client, auth_headers, mock_ai_service
):
    await _with()
    day = _in(120)
    facts = {"name": "Hill Six", "duration_minutes": 360, "fixed_time": True}
    question = f"Am {_said(day)} geht es sechs Stunden den Berg hoch"
    reported = {"date": day, "facts": facts}

    body = await _ask(
        client, auth_headers, mock_ai_service, question, reported_race=reported
    )

    offer = body["raceOffer"]
    assert offer["date"] == day.isoformat()
    assert offer["facts"]["name"] == "Hill Six"
    assert (offer["facts"]["durationMinutes"], offer["facts"]["fixedTime"]) == (
        360,
        True,
    )
    async with TestSessionLocal() as db:
        # Nothing saved, and the offer is kept with the reply.
        assert (await db.scalars(select(models.RaceEvent))).all() == []
        stored = [
            m.offers_json
            for m in (await db.scalars(select(models.ChatMessage))).all()
            if m.offers_json
        ]
    assert stored[0]["raceOffer"]["facts"]["name"] == "Hill Six"

    # Heard again in the next message: not offered a second time.
    again = await _ask(
        client, auth_headers, mock_ai_service, "Und wie?", reported_race=reported
    )
    assert again["raceOffer"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("said", "offered"),
    [
        ("Hill Six an Fronleichnam", True),
        ("Hill Six an Pfingsten", False),
        ("Ich fahre an Fronleichnam die große Runde", True),
    ],
)
async def test_the_app_works_out_a_holiday_not_the_model(
    client, auth_headers, mock_ai_service, said, offered
):
    """The model put a movable holiday a week off."""
    await _with()
    right = race_intent.stated_race_date("Rennen an Fronleichnam", app_today())

    offer = (
        await _ask(
            client,
            auth_headers,
            mock_ai_service,
            said,
            reported_race={
                "date": right + timedelta(days=7),
                "facts": {"name": "Hill Six"},
            },
        )
    )["raceOffer"]

    assert (offer or {}).get("date") == (right.isoformat() if offered else None)


@pytest.mark.asyncio
async def test_a_race_without_a_day_is_asked_for_once(
    client, auth_headers, mock_ai_service
):
    await _with()
    race = {"date": None, "facts": {"name": "Hill Six"}}
    headers = {**auth_headers, "X-App-Language": "de"}

    body = await _ask(
        client, headers, mock_ai_service, "Ich will Hill Six", reported_race=race
    )
    asked = await _ask(
        client,
        headers,
        mock_ai_service,
        "Ich will Hill Six",
        reported_race=race,
        response="An welchem Tag ist es?",
    )

    assert "An welchem Tag" in _notes(body)["race_date"]
    assert body["raceOffer"] is None
    # The coach asked already.
    assert "race_date" not in _notes(asked)


@pytest.mark.asyncio
async def test_a_day_already_gone_is_asked_about(client, auth_headers, mock_ai_service):
    await _with()
    day = _in(-200)

    body = await _ask(
        client, auth_headers, mock_ai_service, f"My race is on {day.isoformat()}"
    )

    assert body["raceOffer"] is None
    assert f"{day.day} {day:%B %Y} has already passed" in _notes(body)["race_date"]


@pytest.mark.asyncio
async def test_a_past_race_the_model_heard_is_history(
    client, auth_headers, mock_ai_service
):
    await _with()

    body = await _ask(
        client,
        auth_headers,
        mock_ai_service,
        "Damals beim Hill Six",
        reported_race={"date": _in(-200), "facts": {"name": "Hill Six"}},
    )

    assert body["raceOffer"] is None
    assert "race_date" not in _notes(body)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("said", "replaces", "unsure"),
    [
        ("Das Rennen ist am {day}", True, True),
        ("Das Rennen ist jetzt am {day}", True, False),
        ("Ich habe noch ein Rennen am {day}", False, False),
    ],
)
async def test_another_day_moves_the_race_or_asks(
    client, auth_headers, mock_ai_service, said, replaces, unsure
):
    [event_id] = await _with(_race(_in(70), "Hill Six"))
    day = _in(90)

    offer = (
        await _ask(client, auth_headers, mock_ai_service, said.format(day=_said(day)))
    )["raceOffer"]

    assert offer["date"] == day.isoformat()
    assert (offer["replaces"] or {}).get("eventId") == (event_id if replaces else None)
    assert offer["unsure"] is unsure


@pytest.mark.asyncio
async def test_moving_the_calendars_next_race_moves_the_race_not_its_copy(
    client, auth_headers, mock_ai_service
):
    """A race added in the calendar is on the profile too. The offer moved that
    copy, and the race stayed in the calendar on its old day."""
    await _with()
    created = await client.post(
        "/api/v1/users/me/race-events",
        headers=auth_headers,
        json={"date": _in(70).isoformat(), "distanceKm": 100, "elevationM": 1000},
    )

    offer = (
        await _ask(
            client,
            auth_headers,
            mock_ai_service,
            f"Das Rennen ist jetzt am {_said(_in(90))}",
        )
    )["raceOffer"]

    assert offer["replaces"] == {
        "date": _in(70).isoformat(),
        "kind": "calendar",
        "eventId": created.json()["id"],
    }


@pytest.mark.asyncio
async def test_of_several_races_the_named_one_moves(
    client, auth_headers, mock_ai_service
):
    _, six = await _with(_race(_in(50), "Club race"), _race(_in(70), "Hill Six"))

    offer = (
        await _ask(
            client,
            auth_headers,
            mock_ai_service,
            f"Das Rennen Hill Six ist jetzt am {_said(_in(90))}",
        )
    )["raceOffer"]

    assert offer["replaces"]["eventId"] == six


@pytest.mark.asyncio
async def test_a_holiday_in_another_sentence_is_not_the_race_day(
    client, auth_headers, mock_ai_service
):
    await _with()

    body = await _ask(
        client,
        auth_headers,
        mock_ai_service,
        "Am Karfreitag bin ich weg. Ich fahre Hill Six.",
        reported_race={"date": None, "facts": {"name": "Hill Six"}},
    )

    assert body["raceOffer"] is None
    assert "race_date" in _notes(body)


@pytest.mark.asyncio
@pytest.mark.parametrize("on_profile", [None, "2024-05-01"])
async def test_the_only_race_in_the_calendar_called_off(
    client, auth_headers, mock_ai_service, on_profile
):
    [event_id] = await _with(_race(_in(50), "Club race"))
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        user.race_date = on_profile
        await db.commit()

    proposal = (
        await _ask(client, auth_headers, mock_ai_service, "Das Rennen fällt aus")
    )["raceProposal"]

    assert proposal["eventId"] == event_id
    assert proposal["raceDate"] == _in(50).isoformat()


@pytest.mark.asyncio
async def test_a_race_name_inside_another_word_is_not_that_race(
    client, auth_headers, mock_ai_service
):
    await _with(_race(_in(50), "Cup"), _race(_in(70), "Hill Six"))

    body = await _ask(
        client,
        auth_headers,
        mock_ai_service,
        "Das Rennen im Cupertino Park wurde abgesagt",
    )

    assert body["raceProposal"] is None
    assert "race_which" in _notes(body)


@pytest.mark.asyncio
async def test_one_of_two_races_called_off(client, auth_headers, mock_ai_service):
    first, second = await _with(_race(_in(50), "Club race"), _race(_in(70), "Hill Six"))

    by_day = await _ask(
        client,
        auth_headers,
        mock_ai_service,
        f"Das Rennen am {_said(_in(50))} wurde abgesagt",
    )
    by_name = await _ask(
        client, auth_headers, mock_ai_service, "Das Event Hill Six fällt aus"
    )
    unclear = await _ask(
        client, auth_headers, mock_ai_service, "The race was cancelled."
    )
    none_left = await _ask(
        client, auth_headers, mock_ai_service, "I have no race planned"
    )

    assert by_day["raceProposal"]["eventId"] == first
    assert by_name["raceProposal"]["eventId"] == second
    assert unclear["raceProposal"] is None
    assert "Which one is off?" in _notes(unclear)["race_which"]
    assert none_left["raceProposal"]["eventId"] is None
    assert none_left["raceProposal"]["calendarRaces"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("raced", [True, False])
async def test_a_day_called_entered_is_a_race_only_when_one_was_spoken_of(
    client, auth_headers, mock_ai_service, raced
):
    """The works outing on 12 June may well be noted; the race is only offered,
    whatever else stands in the calendar."""
    await _with(_race(_in(200), "Autumn race"))
    day = _in(120)
    question = f"Ich habe noch ein Rennen am {_said(day)}" if raced else "Firmenfeier!"

    body = await _ask(
        client,
        auth_headers,
        mock_ai_service,
        question,
        response=f"Ich habe mir den {_said(day)} eingetragen.",
    )

    assert ("race_claim" in _notes(body)) is raced


@pytest.mark.asyncio
async def test_a_reply_cannot_call_a_race_entered_that_is_not(
    client, auth_headers, mock_ai_service
):
    await _with()
    entered = {"response": "Great, your race is now in your calendar."}

    offered = await _ask(
        client, auth_headers, mock_ai_service, "Race in 3 weeks", **entered
    )
    nothing = await _ask(client, auth_headers, mock_ai_service, "Hm", **entered)
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        db.add(
            models.RaceEvent(
                user_id=user.id, date=_in(21).isoformat(), name="Club race"
            )
        )
        await db.commit()
    stored = await _ask(client, auth_headers, mock_ai_service, "Hm", **entered)

    assert "not in your calendar yet" in _notes(offered)["race_claim"]
    assert "race_claim" in _notes(nothing)
    assert "race_claim" not in _notes(stored)


# --- where a sentence ends


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        (
            "Am 6. Juni ist es.  Nr. 5 startet!",
            ["Am 6. Juni ist es.", "Nr. 5 startet!"],
        ),
        ("Ja!! Wann?\r\n\n  Am 5. Juli\n", ["Ja!", "!", "Wann?", "Am 5. Juli"]),
        (
            "Ich bin weg.\tIch fahre z. B. mit.",
            ["Ich bin weg.", "Ich fahre z. B. mit."],
        ),
        # A second space before the number is a slip and ends nothing either.
        ("My race is on Nov.  12.", ["My race is on Nov.  12."]),
        (" \n ", []),
    ],
)
def test_a_sentence_ends_after_a_word_and_not_at_a_day(text, sentences):
    assert race_intent._sentences(text) == sentences


def test_a_day_after_two_spaces_is_still_the_races():
    assert race_intent.stated_race_date("My race is on Nov.  12.", TODAY) == date(
        2027, 11, 12
    )
