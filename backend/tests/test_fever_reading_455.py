"""A fever is read however it is usually said (ai-trainer-ops#455).

"Halsweh und 38,2 Fieber" was read and "Ich habe seit heute 38,5 Fieber" was not:
the rest days then depended on the model. Both directions: the common ways in
German and English, and what only sounds like one.
"""

from __future__ import annotations

import time
from datetime import date, timedelta

import pytest

from domain import fever_words
from domain.athlete_states import (
    KIND_FEVER,
    KIND_ILL,
    extract_states,
    says_not_ill,
    says_recovered,
)

MONDAY = date(2026, 10, 12)

STATED = [
    "Ich habe seit heute 38,5 Fieber.",
    "Ich habe 38,5 Fieber.",
    "Ich habe 38.5 Fieber.",
    "Ich habe 38,5 Grad Fieber.",
    "Ich habe 38,5° Fieber",
    "Ich habe 38,5 °C Fieber.",
    "Ich habe Fieber, 38,5 Grad.",
    "Ich habe Fieber (38,5).",
    "Ich habe Fieber von 38,5.",
    "Ich habe Fieber: 39.",
    "Ich habe seit gestern Abend Fieber, etwa 38,5.",
    "Ich habe seit heute Morgen wieder hohes Fieber.",
    "Seit heute habe ich 38,5 Fieber.",
    "Heute Morgen habe ich 39 Fieber.",
    "Hab 38,7 Fieber.",
    "Hab leider 38,7 Fieber",
    "38,5 Fieber seit heute",
    "Seit heute 38,5 Fieber.",
    "Seit gestern Fieber",
    "Fieber seit gestern.",
    "Leider Fieber.",
    "Mir geht es schlecht, 38,5 Fieber.",
    "Halsweh und 38,2 Fieber",
    "Ich habe Halsschmerzen und 38,2 Fieber.",
    "Ich habe Kopfschmerzen, Husten und Fieber.",
    "Ich liege mit 38,5 Fieber im Bett.",
    "Ich bin mit 39 Fieber aufgewacht.",
    "Ich liege im Bett mit 39 Grad Fieber.",
    "Ich kann nicht fahren, weil ich 38,5 Fieber habe.",
    "Fieber habe ich auch.",
    "Meine Temperatur ist 38,5.",
    "Meine Körpertemperatur liegt bei 38,9 Grad.",
    "Ich habe 38,5 Grad Temperatur.",
    "Ich habe eine Temperatur von 38,5.",
    "Ich habe 38,5 Grad.",
    "Ich habe seit heute 39 °C.",
    "Ich habe 38 bis 39 Fieber.",
    "Ich habe 38-39 Grad Fieber.",
    "Ich habe über 39 Fieber.",
    "Ich habe 37,9 Fieber.",
    "Ich fiebere seit gestern.",
    "Ich habe immer noch Fieber.",
    "I have a fever of 38.5.",
    "I have a 38.5 fever.",
    "I have 38.5 fever since today.",
    "I've had a fever since yesterday.",
    "I have a high fever.",
    "I've got a fever, 101.3 F.",
    "I have a fever of 102°F.",
    "My temperature is 38.5.",
    "My temperature is 101.3°F",
    "I'm running a fever.",
    "I'm running a temperature.",
    "I have a temperature of 38.7.",
    "38.5 fever since this morning",
    "Fever since yesterday.",
    "Ich habe leider seit gestern Abend immer noch 39,1 Fieber und Husten.",
    "Ich bin krank. 38,5 Fieber.",
    "Hallo Coach, ich habe Fieber 38,5!",
    "I can't ride because I have a fever.",
    "I'm in bed with a fever.",
    "I still have a fever.",
    "I have had a 38.5 degree fever since last night.",
    "I have a sore throat and a fever.",
    "I have 38.5 degrees.",
    "I have a temperature of 101°F.",
    "Moin, hab seit gestern Nacht 39,2 Fieber, fühl mich mies.",
    "Ich hab heute 38,3 Grad Fieber",
    "Ich habe Schüttelfrost und 39 Fieber.",
    "Bin krank, 38,9 Fieber",
    "Bin mit 38,5 Grad Fieber im Bett.",
    "Ich habe jetzt doch 38.2 Fieber",
    "Habe Fieber 38,4 und Gliederschmerzen.",
    "Ich habe seit Montag Fieber.",
    "Ich habe seit zwei Tagen 38,5 Fieber.",
    "Seit drei Tagen habe ich Fieber.",
    "Fieber 38,5",
    "38,5°C Fieber",
    "Ich habe heute Morgen 38,6 Fieber gemessen.",
    "Ich habe gerade 38,6 Fieber gemessen.",
    "Heute kein Training, ich habe 38,5 Fieber.",
    "I've got a 39 degree fever",
    "I have a slight fever today.",
    "Got a fever of 38.4.",
    "I'm sick, 38.5 fever.",
    "I have been running a fever since Monday.",
    "Woke up with a fever of 38.5.",
    "Sorry coach, 38.6 fever, no ride today.",
    "I feel awful, I have a 102 degree fever.",
    "My temp is 38.5.",
    "Letzte Nacht schlecht geschlafen, seit heute 38,5 Fieber.",
    "Ich habe 37,8 Fieber, sagt das Thermometer.",
]
NOT_STATED = [
    "Ich habe kein Fieber.",
    "Ich habe kein Fieber mehr.",
    "Ich habe zum Glück kein Fieber, nur 37,2.",
    "Fieber habe ich nicht.",
    "Fieber habe ich zum Glück nicht.",
    "Ich hatte letzte Woche 38,5 Fieber.",
    "Ich hatte 39 Fieber.",
    "Ich habe gestern 38,5 Fieber gehabt.",
    "Letzte Woche habe ich Fieber gehabt.",
    "Meine Tochter hat 38,5 Fieber.",
    "Meine Tochter ist krank, 38,5 Fieber.",
    "Ich habe eine Tochter mit 39 Fieber.",
    "Mein Mann hat 39 Fieber und ich passe auf ihn auf.",
    "Wenn ich 38,5 Fieber habe, trainiere ich nicht.",
    "Falls ich Fieber habe, pausiere ich.",
    "Hoffentlich habe ich kein Fieber.",
    "Ich habe vielleicht Fieber.",
    "Ab 38,5 Fieber trainiere ich nicht.",
    "Fieber ist ein Warnsignal.",
    "Ich habe Angst vor Fieber.",
    "Ich habe ein Mittel gegen Fieber.",
    "Ich habe mit 38,5 Fieber mal ein Rennen gefahren.",
    "Ich bin mit Fieber gefahren.",
    "Bei 38 Grad bin ich gefahren.",
    "Wir hatten 38 Grad im Schatten.",
    "Ich habe 38 Grad auf der Tour gemessen.",
    "Ich habe 38,5 km geschafft.",
    "Ich habe 38,5.",
    "Ich habe erhöhte Temperatur.",
    "Ich habe Temperatur.",
    "Ich bin fieberfrei.",
    "Ich bekomme Fieber.",
    "Ich fiebere dem Rennen entgegen.",
    "Ich fühle mich fiebrig.",
    "Ich habe Rennfieber.",
    "Das Reisefieber hat mich gepackt.",
    "Heute sind es 38 Grad.",
    "I don't have a fever.",
    "I have no fever.",
    "I had a fever last week.",
    "I had a 38.5 fever.",
    "My son has a 38.5 fever.",
    "My wife is ill, 38.5 fever.",
    "If I have a fever I will rest.",
    "I might have a fever.",
    "I have a fever dream of a race.",
    "It was 38 degrees on the ride.",
    "I rode in 38 degrees.",
    "The temperature was 38.5.",
    "My temperature is 36.8.",
    "My temperature was 38.5 last week.",
    "I'm fever-free.",
    "I have a son with a fever.",
    "I have race fever.",
    "Water temperature of 38 degrees.",
    "Temperatur 38 Grad, trotzdem gefahren.",
    "Temperatur: 38 Grad.",
    "Heute 38 Grad Temperatur.",
    "No fever today.",
    "Ich bin erkältet, aber habe kein Fieber.",
    "Kein Fieber heute.",
    "Bin wieder gesund, kein Fieber.",
    "Nie wieder Fieber.",
    "Habe ich Fieber?",
    "Do I have a fever of 38.5?",
    "Mein Sohn hat 38,5 Fieber. Seit gestern Fieber, der Arme.",
    "Sollte ich 38,5 Fieber haben, pausiere ich.",
    "Ich habe meiner Tochter Fieber gemessen.",
    "Mein Sohn hat Fieber und ich habe schlecht geschlafen.",
    "Ich habe seit Montag kein Fieber.",
    "Ich habe gestern noch Fieber gehabt, heute nicht mehr.",
    "Ich hatte gestern 38,5 Fieber, heute nichts mehr.",
    "Soll ich bei 38,5 Fieber trainieren?",
    "Ab wann ist es Fieber?",
    "Ich habe nur 37,5, kein Fieber.",
    "Ich habe gelesen, dass man mit Fieber nicht fahren soll.",
    "Ich habe das Fieber gepackt",
    "Ich habe 38 Grad im Keller.",
    "Heute 38 Grad, ich habe Hitze satt.",
    "We had 38 degrees.",
    "I have ridden with a fever before.",
    "I have never had a fever.",
    "I have a friend with a fever.",
    "I've had no fever since yesterday.",
    "My daughter has a fever and I have a race.",
    "I have 38 degrees on my Garmin.",
    "What if I have a fever?",
    "Ich habe seit gestern 38 Grad im Büro.",
    "Fieber vom Kleinen, ich bin fit.",
    "Das Fieber ist weg.",
    "Fieber weg.",
    "Fieber seit gestern weg.",
    "Kein Fieber seit gestern.",
    "Ich habe seit gestern Fieber beim Kind.",
    "Er hat Fieber.",
    "Letzte Woche seit Montag 38,5 Fieber.",
    # "Sie" may be anybody: without a verb it is left to the model.
    "Sie liegt flach, seit heute 38,5 Fieber.",
]


def _fever_now(message: str) -> bool:
    return any(
        state.kind == KIND_FEVER and (state.ends_on is None or state.ends_on >= MONDAY)
        for state in extract_states(message, MONDAY)
    )


@pytest.mark.parametrize("message", STATED)
def test_a_fever_the_athlete_has(message):
    assert _fever_now(message)


@pytest.mark.parametrize("message", NOT_STATED)
def test_what_is_no_fever_of_theirs_now(message):
    """Past, denied, an "if", somebody else's, the weather, or uncertain."""
    assert not _fever_now(message)


@pytest.mark.parametrize(
    ("message", "back"),
    [
        ("Ich habe seit heute 38,5 Fieber.", 0),
        ("Ich habe seit gestern 38,5 Fieber.", 1),
        ("38.5 fever since yesterday.", 1),
        ("Ich habe seit vorgestern 39 Grad Fieber.", 2),
    ],
)
def test_the_fever_starts_when_they_say(message, back):
    (state,) = extract_states(message, MONDAY)

    assert state.starts_on == MONDAY - timedelta(days=back)


@pytest.mark.parametrize(
    "message", ["Ich hatte letzte Woche 38,5 Fieber.", "I had a 38.5 fever."]
)
def test_a_past_fever_with_a_number_is_a_past_fever(message):
    (state,) = extract_states(message, MONDAY)

    assert (state.kind, state.ends_on) == (KIND_FEVER, MONDAY - timedelta(days=1))


def test_somebody_else_s_fever_leaves_the_athlete_s_cold_a_cold():
    (state,) = extract_states(
        "Ich bin erkältet. Meine Tochter hat 38,5 Fieber.", MONDAY
    )

    assert state.kind == KIND_ILL


def test_a_fever_beside_a_take_back_or_a_recovery():
    assert not says_not_ill("Ich bin nicht krank, habe aber seit heute 38,5 Fieber.")
    assert says_not_ill("Ich war nicht krank, das war ein Missverständnis.")
    assert says_recovered("Ich habe kein Fieber mehr.")


@pytest.mark.parametrize(
    ("message", "plain"),
    [
        ("Ich habe 38.5 Fieber. Was nun?", "Ich habe Fieber. Was nun?"),
        ("Fieber: 38,5 °C.", "Fieber."),
        ("I’m ill, fever of 102°F.", "I'm ill, fever."),
        ("My temperature is 38.7 now", "I have a fever now"),
        # No body temperature, or none of theirs: as written.
        ("40 km, 38,5 km/h", "40 km, 38,5 km/h"),
        ("Bei 38 Grad gefahren", "Bei 38 Grad gefahren"),
        ("138,5 Fieber", "138,5 Fieber"),
    ],
)
def test_the_number_is_taken_out(message, plain):
    assert fever_words.plain(message) == plain


def test_a_long_message_is_read_in_no_time():
    """Nested repeats over spaces: 8,000 characters took minutes at first."""
    for piece in ("ich habe und ein bisschen ", "38,5 ", "heute und, ", "i have a "):
        started = time.perf_counter()
        extract_states("ich habe " + piece * (8000 // len(piece)), MONDAY)
        assert time.perf_counter() - started < 5
