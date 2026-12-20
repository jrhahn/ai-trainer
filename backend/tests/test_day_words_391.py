"""Relative day words resolved to dates by the app (ai-trainer-ops#391, C9).

The athlete wrote "Montag geh ich vermutlich bouldern" on a Saturday and the
nightly run planned a ride "before you go bouldering on Tuesday". The model is
no longer left to count: each day word gets the date it names appended, counted
from the day the message was written.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from domain.day_words import (
    DAY_ANNOTATION_RULE,
    annotate_day_words,
    has_day_annotation,
)
from services import ai_service, chat_context
from services.prompts import athlete_words_section

SAT = date(2026, 12, 19)
WED = date(2026, 12, 16)
MON = date(2026, 12, 21)


@pytest.mark.parametrize(
    ("text", "written", "expected"),
    [
        # The case from the coach review: Saturday's "Montag" is the 21st.
        (
            "Montag geh ich vermutlich bouldern",
            SAT,
            "Montag [Mo 2026-12-21] geh ich vermutlich bouldern",
        ),
        ("morgen fahre ich", SAT, "morgen [So 2026-12-20] fahre ich"),
        ("übermorgen", SAT, "übermorgen [Mo 2026-12-21]"),
        ("heute frei", SAT, "heute [Sa 2026-12-19] frei"),
        ("gestern Kraft", SAT, "gestern [Fr 2026-12-18] Kraft"),
        ("vorgestern lange Tour", SAT, "vorgestern [Do 2026-12-17] lange Tour"),
        (
            "nächste Woche Dienstag hab ich Zeit",
            SAT,
            "nächste Woche Dienstag [Di 2026-12-22] hab ich Zeit",
        ),
        ("Dienstag nächste Woche", WED, "Dienstag nächste Woche [Di 2026-12-22]"),
        (
            "übernächste Woche Freitag",
            WED,
            "übernächste Woche Freitag [Fr 2027-01-01]",
        ),
        (
            "am Wochenende fahre ich lang",
            WED,
            "am Wochenende [Sa 2026-12-19 – So 2026-12-20] fahre ich lang",
        ),
        (
            "am Wochenende war ich weg",
            WED,
            "am Wochenende [Sa 2026-12-12 – So 2026-12-13] war ich weg",
        ),
        # Said on the weekend, it is this one.
        (
            "am Wochenende bin ich weg",
            SAT,
            "am Wochenende [Sa 2026-12-19 – So 2026-12-20] bin ich weg",
        ),
        (
            "nächstes Wochenende",
            SAT,
            "nächstes Wochenende [Sa 2026-12-26 – So 2026-12-27]",
        ),
        (
            "letztes Wochenende",
            WED,
            "letztes Wochenende [Sa 2026-12-12 – So 2026-12-13]",
        ),
        (
            "nächste Woche bin ich weg",
            WED,
            "nächste Woche [Mo 2026-12-21 – So 2026-12-27] bin ich weg",
        ),
        ("letzte Woche", WED, "letzte Woche [Mo 2026-12-07 – So 2026-12-13]"),
        # A clause about the past names the day behind.
        (
            "am Montag war ich bouldern",
            SAT,
            "am Montag [Mo 2026-12-14] war ich bouldern",
        ),
        (
            "Was hast du am Freitag gemacht?",
            SAT,
            "Was hast du am Freitag [Fr 2026-12-18] gemacht?",
        ),
        ("seit Montag krank", SAT, "seit Montag [Mo 2026-12-14] krank"),
        (
            "Montag, Dienstag und Mittwoch war ich krank",
            SAT,
            "Montag [Mo 2026-12-14], Dienstag [Di 2026-12-15] und Mittwoch "
            "[Mi 2026-12-16] war ich krank",
        ),
        (
            "Montag war ich bouldern, aber Freitag fahre ich",
            SAT,
            "Montag [Mo 2026-12-14] war ich bouldern, aber Freitag "
            "[Fr 2026-12-25] fahre ich",
        ),
        # The booking is past, the Monday ahead.
        (
            "Ich habe für Montag einen Kurs gebucht",
            SAT,
            "Ich habe für Montag [Mo 2026-12-21] einen Kurs gebucht",
        ),
        # "bin ... eingeladen" is no past.
        (
            "Sonntag bin ich eingeladen",
            WED,
            "Sonntag [So 2026-12-20] bin ich eingeladen",
        ),
        ("Montagabend Kraft", SAT, "Montagabend [Mo 2026-12-21] Kraft"),
        (
            "Sonntag morgen fahr ich",
            SAT,
            "Sonntag [So 2026-12-20] morgen fahr ich",
        ),
        ("nächsten Montag", SAT, "nächsten Montag [Mo 2026-12-21]"),
        ("letzten Freitag", SAT, "letzten Freitag [Fr 2026-12-18]"),
    ],
)
def test_german_day_words(text, written, expected):
    assert annotate_day_words(text, written) == expected


@pytest.mark.parametrize(
    ("text", "written", "expected"),
    [
        ("Monday I go climbing", SAT, "Monday [Mon 2026-12-21] I go climbing"),
        ("I rode on Monday", SAT, "I rode on Monday [Mon 2026-12-14]"),
        ("On Tuesday I will ride", SAT, "On Tuesday [Tue 2026-12-22] I will ride"),
        ("tomorrow is free", SAT, "tomorrow [Sun 2026-12-20] is free"),
        ("today", SAT, "today [Sat 2026-12-19]"),
        ("tonight", SAT, "tonight [Sat 2026-12-19]"),
        ("yesterday was hard", SAT, "yesterday [Fri 2026-12-18] was hard"),
        (
            "the day after tomorrow",
            SAT,
            "the day after tomorrow [Mon 2026-12-21]",
        ),
        (
            "the day before yesterday",
            SAT,
            "the day before yesterday [Thu 2026-12-17]",
        ),
        ("next Friday", SAT, "next Friday [Fri 2026-12-25]"),
        ("last Friday", SAT, "last Friday [Fri 2026-12-18]"),
        ("next week Tuesday", WED, "next week Tuesday [Tue 2026-12-22]"),
        ("Tuesday next week", WED, "Tuesday next week [Tue 2026-12-22]"),
        (
            "this weekend I ride long",
            WED,
            "this weekend [Sat 2026-12-19 – Sun 2026-12-20] I ride long",
        ),
        (
            "next week I'm away",
            WED,
            "next week [Mon 2026-12-21 – Sun 2026-12-27] I'm away",
        ),
        ("sick since Monday", SAT, "sick since Monday [Mon 2026-12-14]"),
    ],
)
def test_english_day_words(text, written, expected):
    assert annotate_day_words(text, written) == expected


@pytest.mark.parametrize(
    ("text", "written", "expected"),
    [
        # Over the year's end: Tuesday 29.12's "Montag" is in the next year.
        ("Montag?", date(2026, 12, 29), "Montag [Mo 2027-01-04]?"),
        (
            "nächste Woche Dienstag",
            date(2026, 12, 29),
            "nächste Woche Dienstag [Di 2027-01-05]",
        ),
        ("übermorgen", date(2026, 12, 31), "übermorgen [Sa 2027-01-02]"),
        ("gestern", date(2027, 1, 1), "gestern [Do 2026-12-31]"),
        ("last Monday", date(2027, 1, 1), "last Monday [Mon 2026-12-28]"),
        # The same weekday: a bare one is today, "nächsten" a week away.
        ("Montag", MON, "Montag [Mo 2026-12-21]"),
        ("nächsten Montag", MON, "nächsten Montag [Mo 2026-12-28]"),
        ("letzten Montag", MON, "letzten Montag [Mo 2026-12-14]"),
        # A Sunday's weekend is this one; "nächstes" the one after.
        (
            "nächstes Wochenende",
            date(2026, 12, 20),
            "nächstes Wochenende [Sa 2026-12-26 – So 2026-12-27]",
        ),
    ],
)
def test_the_calendar_edges(text, written, expected):
    assert annotate_day_words(text, written) == expected


def test_on_the_day_itself_both_readings_are_one_date():
    assert annotate_day_words("Montag war ich müde und werde fahren", MON) == (
        "Montag [Mo 2026-12-21] war ich müde und werde fahren"
    )


def test_a_clause_read_both_ways_gets_both_dates():
    """Past and ahead in one clause: both dates, so the coach can ask."""
    assert annotate_day_words("Freitag hatte ich frei und werde fahren", WED) == (
        "Freitag [Fr 2026-12-11 oder Fr 2026-12-18] hatte ich frei und werde fahren"
    )
    assert annotate_day_words("Friday I was off and will ride", WED) == (
        "Friday [Fri 2026-12-11 or Fri 2026-12-18] I was off and will ride"
    )
    assert annotate_day_words(
        "am Wochenende war ich weg, werde aber am Wochenende fahren", WED
    ).startswith("am Wochenende [Sa 2026-12-12 – So 2026-12-13] war ich weg")
    assert annotate_day_words("das Wochenende war und wird nass", WED) == (
        "das Wochenende [Sa 2026-12-12 – So 2026-12-13 oder Sa 2026-12-19 – "
        "So 2026-12-20] war und wird nass"
    )


@pytest.mark.parametrize(
    "text",
    [
        "montags trainiere ich",
        "On Mondays I train",
        "Guten Morgen!",
        "jeden Morgen dehnen",
        "am Morgen müde",
        "morgens früh raus",
        "Montag 21.12. fahre ich",
        "Montag, den 21.12.",
        "Monday 2026-12-21",
        "Morgenstund hat Gold im Mund",
        "",
    ],
)
def test_words_that_name_no_single_day_stay_as_they_are(text):
    assert annotate_day_words(text, SAT) == text


def test_heute_morgen_is_today_not_tomorrow():
    assert annotate_day_words("heute Morgen müde, morgen früh fahre ich", SAT) == (
        "heute [Sa 2026-12-19] Morgen müde, morgen [So 2026-12-20] früh fahre ich"
    )


def test_annotating_twice_changes_nothing():
    once = annotate_day_words("Montag und morgen", SAT)
    assert annotate_day_words(once, SAT) == once


def test_has_day_annotation():
    assert has_day_annotation("Montag [Mo 2026-12-21]")
    assert has_day_annotation("Monday [Mon 2026-12-21]")
    assert not has_day_annotation("Montag")
    assert not has_day_annotation("[Written on Monday, December 21, 2026]")
    assert not has_day_annotation(None)


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        # The night the clocks go back: 22:30 UTC is already Sunday in Berlin.
        (datetime(2026, 10, 24, 22, 30, tzinfo=timezone.utc), "morgen [Mo 2026-10-26]"),
        (datetime(2026, 10, 24, 21, 30, tzinfo=timezone.utc), "morgen [So 2026-10-25]"),
        # The night they go forward: 22:30 UTC is 23:30, still Saturday.
        (datetime(2026, 3, 28, 22, 30, tzinfo=timezone.utc), "morgen [So 2026-03-29]"),
        (datetime(2026, 3, 28, 23, 30, tzinfo=timezone.utc), "morgen [Mo 2026-03-30]"),
        # A naive stored time is UTC.
        (datetime(2026, 3, 28, 23, 30), "morgen [Mo 2026-03-30]"),
    ],
)
def test_the_nightly_run_reads_the_athletes_local_day(at, expected):
    section = athlete_words_section([(at, "morgen frei")], "Europe/Berlin")
    assert f"{expected} frei" in section
    assert DAY_ANNOTATION_RULE in section


def test_the_nightly_rule_only_comes_with_a_date():
    at = datetime(2026, 12, 19, 17, 0, tzinfo=timezone.utc)
    section = athlete_words_section([(at, "Beine schwer")], "Europe/Berlin")

    assert "Beine schwer" in section
    assert DAY_ANNOTATION_RULE not in section


def test_the_dates_cost_none_of_the_athletes_words():
    """The clamp comes first: a long message keeps as many of its own words,
    and its day words still get their dates."""
    from domain import untrusted_text
    from services.prompts import ATHLETE_WORDS_CHARS

    at = datetime(2026, 12, 19, 17, 0, tzinfo=timezone.utc)
    text = "Montag frei, morgen lang. " + "x" * (2 * ATHLETE_WORDS_CHARS)
    section = athlete_words_section([(at, text)], "Europe/Berlin")
    clamped = untrusted_text.mark(text, limit=ATHLETE_WORDS_CHARS)

    assert annotate_day_words(clamped, SAT) in section
    assert "Montag [Mo 2026-12-21] frei, morgen [So 2026-12-20] lang." in section


async def _say(db, user, role: str, content: str, at: datetime) -> None:
    import crud

    message = await crud.create_chat_message(
        db, user.id, role=role, content=content, timestamp=at.isoformat()
    )
    message.created_at = at
    await db.flush()


@pytest.mark.asyncio
async def test_the_history_is_annotated_but_the_stored_message_is_not(db, user):
    import crud

    # Saturday 2026-12-19, 18:00 in Berlin.
    written = datetime(2026, 12, 19, 17, 0, tzinfo=timezone.utc)
    await _say(db, user, "user", "Montag geh ich vermutlich bouldern", written)
    await _say(
        db, user, "assistant", "Viel Spaß am Montag!", written + timedelta(seconds=1)
    )

    conversation = await chat_context.load_conversation(
        db,
        user.id,
        "ok",
        fallback_language="German",
        timezone_name="Europe/Berlin",
        now=datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc),
    )

    assert conversation.model_history[0]["content"].endswith(
        "\nMontag [Mo 2026-12-21] geh ich vermutlich bouldern"
    )
    # The coach's own words are not annotated.
    assert conversation.model_history[1]["content"] == "Viel Spaß am Montag!"
    # Neither the plain history nor the stored row.
    assert conversation.history[0]["content"] == "Montag geh ich vermutlich bouldern"
    stored = await crud.get_chat_messages(db, user.id)
    assert stored[0].content == "Montag geh ich vermutlich bouldern"


async def _ask(question: str, history: list[dict] | None = None):
    captured: list = []

    async def fake_chat_history(
        provider, system_prompt, messages, json_mode=False, **kwargs
    ):
        captured.append((system_prompt, messages))
        return json.dumps({"response": "Ok.", "planUpdates": []})

    with (
        patch.object(ai_service, "_chat_history", side_effect=fake_chat_history),
        patch.object(ai_service, "app_today", return_value=SAT),
    ):
        await ai_service.ask_trainer(
            question=question,
            plan=[],
            profile={"name": "R"},
            conversation_history=history,
        )
    return captured[0]


@pytest.mark.asyncio
async def test_the_question_is_annotated_and_the_rule_is_given():
    system_prompt, messages = await _ask("Montag geh ich bouldern, passt das?")

    assert messages[-1]["content"].endswith(
        "\nMontag [Mo 2026-12-21] geh ich bouldern, passt das?"
    )
    assert DAY_ANNOTATION_RULE in system_prompt
    # Outside the cached prefix.
    static = system_prompt.split("Athlete data for this conversation")[0]
    assert DAY_ANNOTATION_RULE not in static


@pytest.mark.asyncio
async def test_an_annotated_history_alone_brings_the_rule():
    system_prompt, _ = await _ask(
        "ok", [{"role": "user", "content": "Montag [Mo 2026-12-21] bouldern"}]
    )
    assert DAY_ANNOTATION_RULE in system_prompt


@pytest.mark.asyncio
async def test_no_day_word_no_rule():
    system_prompt, messages = await _ask("Wie war meine Fahrt?")

    assert DAY_ANNOTATION_RULE not in system_prompt
    assert messages[-1]["content"].endswith("\nWie war meine Fahrt?")
