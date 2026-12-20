"""A cold said in the words people use for one is captured (ai-trainer-ops#391,
item 3, C7).

The patterns knew "ich bin krank/erkältet" and "ich habe Erkältung/Fieber". A
sore throat with a runny nose, a stuffy nose, a cold that did not get better
overnight and a scratchy throat each captured nothing: no illness hold, no
return window, no chip. A symptom without fever is the mildest illness, never a
fever, and a fear of getting ill is no illness at all.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from domain.athlete_states import (
    KIND_FEVER,
    KIND_ILL,
    StatedState,
    extract_states,
    says_not_ill,
)

MONDAY = date(2026, 11, 2)


@pytest.mark.parametrize(
    "message",
    [
        # A fear of getting ill, with the symptoms already there.
        "Ich habe Angst, dass ich krank werde: Halsschmerzen und laufende Nase.",
        "Ich fürchte, ich werde krank. Halsschmerzen und eine laufende Nase.",
        "Hoffentlich werde ich nicht krank, Halsschmerzen und laufende Nase.",
        "Ich hoffe, ich werde nicht krank, der Hals kratzt schon.",
        # A stuffy nose, not quite fit.
        "Nase noch verstopft, noch nicht ganz fit.",
        "Meine Nase ist noch verstopft.",
        "Die Nase läuft seit heute morgen.",
        # A cold that did not get better overnight.
        "Die Erkältung ist über Nacht nicht besser geworden.",
        "Ist über Nacht nicht besser geworden, die Erkältung.",
        "Meine Erkältung ist schlimmer geworden.",
        # A scratchy throat.
        "Kratzen im Hals.",
        "Halskratzen seit heute.",
        "Es kratzt im Hals.",
        # More of the usual words.
        "Halsschmerzen seit heute morgen.",
        "Schnupfen und ein bisschen Husten.",
        "Leicht erkältet, Training heute?",
        "Fühle mich etwas angeschlagen.",
        "Ich bin etwas angeschlagen.",
        "Ich kränkle seit ein paar Tagen.",
        "Ich glaube, da bahnt sich was an.",
        "Bei mir bahnt sich eine Erkältung an.",
        # German "was" is "what", no past (review of #1439).
        "Ich habe Halsschmerzen und weiß nicht was ich tun soll.",
        "Schnupfen und keine Ahnung was ich heute fahren soll.",
        # A "nicht" two words before is about something else.
        "Leider nicht fit wegen Schnupfen.",
        # English.
        "Sore throat since this morning.",
        "Runny nose and a bit of a cough.",
        "Stuffy nose today, not sure about the intervals.",
        "I think I'm coming down with something.",
        "I'm coming down with a cold.",
        "I feel a cold coming on.",
        "Feeling a cold coming, should I skip today?",
        "My nose is running and my throat is scratchy.",
    ],
)
def test_a_cold_in_everyday_words_is_the_mildest_illness(message):
    assert extract_states(message, MONDAY) == [StatedState(KIND_ILL, MONDAY, None)]


@pytest.mark.parametrize(
    "message",
    [
        "Kratzen im Hals und 38,5 Grad Fieber.",
        "Halsschmerzen, und Fieber habe ich auch.",
        "Sore throat and body aches.",
    ],
)
def test_a_symptom_with_fever_is_a_fever(message):
    assert extract_states(message, MONDAY) == [StatedState(KIND_FEVER, MONDAY, None)]


@pytest.mark.parametrize(
    "message",
    [
        # No illness before ai-trainer-ops#391; a scratchy throat is a cold's
        # first sign now, and the fever denied stays no fever.
        "Ich habe kein Fieber, nur ein bisschen Halskratzen.",
        "No fever, just a sore throat.",
    ],
)
def test_a_symptom_with_fever_denied_is_the_mildest_illness(message):
    assert extract_states(message, MONDAY) == [StatedState(KIND_ILL, MONDAY, None)]


@pytest.mark.parametrize(
    "message",
    [
        # "Flug" began with "flu", and a cold before a flight was a fever.
        "Leichtes Kratzen im Hals... am Samstag ist der Flug.",
        "Ich bin erkältet, morgen geht der Flug.",
        "Sore throat, and my flight is on Friday.",
    ],
)
def test_a_word_that_starts_with_flu_is_no_fever(message):
    assert extract_states(message, MONDAY) == [StatedState(KIND_ILL, MONDAY, None)]


@pytest.mark.parametrize(
    ("message", "start"),
    [
        ("Seit gestern Halsschmerzen.", MONDAY - timedelta(days=1)),
        ("Seit vorgestern Schnupfen.", MONDAY - timedelta(days=2)),
        ("Runny nose since yesterday.", MONDAY - timedelta(days=1)),
        ("Seit gestern ein Kratzen im Hals.", MONDAY - timedelta(days=1)),
    ],
)
def test_a_symptom_since_a_day_starts_then(message, start):
    assert extract_states(message, MONDAY) == [StatedState(KIND_ILL, start, None)]


@pytest.mark.parametrize(
    "message",
    [
        # A fear, a hope or a plan: nothing there yet.
        "Ich hoffe, ich werde nicht krank.",
        "Hoffentlich werde ich nicht krank.",
        "Ich habe Angst, krank zu werden.",
        "I hope I'm not getting sick.",
        "I hope I don't catch a cold.",
        "Falls ich Halsschmerzen bekomme, mache ich Pause.",
        "Wenn die Nase läuft, fahre ich locker.",
        "If I get a sore throat, I'll rest.",
        # Denied.
        "Keine Halsschmerzen, kein Schnupfen, alles gut.",
        "Kein Kratzen im Hals mehr.",
        "Die Nase ist nicht mehr verstopft.",
        "No sore throat, no runny nose.",
        "Ich bin nicht angeschlagen.",
        # Gone.
        "Die Halsschmerzen sind weg.",
        "Meine Erkältung ist vorbei.",
        "The sore throat is gone.",
        # Someone else's.
        "Meine Frau hat Schnupfen.",
        "Mein Sohn hat Halsschmerzen und eine laufende Nase.",
        "My wife has a sore throat.",
        "Meine Frau hat Schnupfen, ich hoffe, ich stecke mich nicht an.",
        # Past.
        "Ich hatte letzte Woche Halsschmerzen.",
        "I had a runny nose in 2024.",
        "My sore throat was bad, today it's fine.",
        "I think it was a runny nose, nothing more.",
        "Letztes Jahr hatte ich ständig Schnupfen.",
        "Vor zwei Jahren ständig Halsschmerzen.",
        # A question, or a tip asked for.
        "Was hilft gegen Halsschmerzen",
        "Hast du Tipps gegen Schnupfen?",
        "Ich nehme Vitamin C gegen Schnupfen.",
        "Darf ich mit Schnupfen fahren?",
        "Can I ride with a runny nose?",
        # Not the athlete's health.
        "Der Rahmen ist an der Kettenstrebe angeschlagen.",
        "Bei der Arbeit bahnt sich ein Projekt an.",
    ],
)
def test_no_illness_without_one(message):
    # A past illness may leave its return; none is open now.
    assert [
        state
        for state in extract_states(message, MONDAY)
        if state.kind in (KIND_ILL, KIND_FEVER)
        and (state.ends_on is None or state.ends_on >= MONDAY)
    ] == []


def test_a_symptom_beside_not_ill_is_no_take_back():
    """ "Nicht krank, nur Schnupfen" keeps the cold: deleting it would delete a
    symptom the athlete just said."""
    message = "Ich bin gar nicht krank, nur Schnupfen."

    assert not says_not_ill(message)
    assert extract_states(message, MONDAY) == [StatedState(KIND_ILL, MONDAY, None)]
