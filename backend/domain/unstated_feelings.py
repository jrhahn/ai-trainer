"""What a coach reply says the athlete feels, or was measured to be, without
anyone having said it (ai-trainer-ops#424).

"I am tired today, should I still train?" was answered with "I understand that
your legs feel heavy", and an athlete with no ride on record read "with a view
to your current recovery values". The number checks (``services.output_audit``)
see neither: there is no figure in them.

Held narrow, because a wrong finding costs a rewrite the reply did not need: a
closed list of symptoms, and only a sentence that puts one on the athlete. A
question, a condition ("if your legs are heavy"), a denial and a sentence about
what may come are left alone. A symptom counts as said when the athlete's words
or the data the coach was given name its subject at all.

Pure: no database, no clock.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HEAVY_LEGS = "heavy legs"
POOR_SLEEP = "poor sleep"
SORE_MUSCLES = "sore muscles"

_FLAGS = re.IGNORECASE
_HEAVY = r"(?:schwer\w*|bleiern\w*|wie\s+blei)"

# symptom: (how a reply names it, what in the athlete's words covers it)
_SYMPTOMS: dict[str, tuple[re.Pattern[str], re.Pattern[str]]] = {
    HEAVY_LEGS: (
        re.compile(
            rf"\b(?:{_HEAVY}\s+beine?n?|beine?n?\s+(?:\w+\s+){{0,4}}{_HEAVY}"
            r"|(?:heavy|dead|leaden)\s+legs"
            r"|legs\s+(?:\w+\s+){0,3}(?:heavy|dead|leaden))\b",
            _FLAGS,
        ),
        re.compile(r"\b(?:beine?n?|oberschenkel|waden?|legs?|quads?|calves)\b", _FLAGS),
    ),
    POOR_SLEEP: (
        re.compile(
            r"\b(?:(?:schlecht|wenig|kaum|unruhig|mies)\s+(?:\w+\s+)?geschlafen"
            r"|(?:schlecht|wenig|unruhig|kurz)\w*\s+(?:schlaf|nacht)|schlafmangel"
            r"|(?:poor|bad|little|short|rough)\s+(?:night|sleep)"
            r"|(?:slept|sleeping)\s+(?:badly|poorly|little)|lack\s+of\s+sleep)\b",
            _FLAGS,
        ),
        re.compile(
            r"schlaf|schläf|schlief|\bnacht|\bnächte|sleep|slept|\bnight|awake|wach\b",
            _FLAGS,
        ),
    ),
    SORE_MUSCLES: (
        re.compile(
            r"\b(?:muskelkater|sore\s+(?:legs|muscles)|muscle\s+soreness)\b", _FLAGS
        ),
        re.compile(
            r"kater\b|\bsore|\bweh\b|schmerz|\bpain|\bach(?:e|es|ing|y)\b", _FLAGS
        ),
    ),
}

# The sentence puts the symptom on the athlete.
_ON_THE_ATHLETE = re.compile(
    r"\b(?:dein\w*|dir|dich|du|ich\s+(?:verstehe|höre|sehe|merke|lese|spüre)"
    r"|verständlich|klingt|your?|you(?:'ve|'re)"
    r"|i\s+(?:understand|hear|see|get|know)|sorry|sounds)\b",
    _FLAGS,
)
# Says nothing about today: a condition, a possibility, a denial, what may come.
_NOT_STATED = re.compile(
    r"\b(?:wenn|falls|sobald|sollte\w*|if|when|whenever|unless|once|should|would"
    r"|could|can|may|might|will|kann|kannst|können|könnte\w*|würde\w*|wird|werden"
    r"|macht|vielleicht|eventuell|maybe|perhaps|ob|whether|oder|or|nicht|kein\w*|nie"
    r"|ohne|not|no|never|without|avoid|vermeid\w*)\b|n't\b",
    _FLAGS,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")

# A recovery value spoken of as the athlete's own. "HRV is a useful measure" is
# general knowledge and stays.
_VALUE = (
    r"(?:(?:erholungs|regenerations|schlaf)(?:werte?n?|daten|metrik\w*|kennzahl\w*"
    r"|scores?)|hrv(?:[- ]\w+)?|herzfrequenzvariabilität"
    r"|heart[- ]rate\s+variability"
    r"|(?:recovery|sleep|readiness)\s+(?:values?|metrics?|data|scores?|numbers?))"
)
_OWN_VALUE = re.compile(rf"\b(?:dein\w*|your)\s+(?:\w+\s+){{0,2}}?{_VALUE}\b", _FLAGS)
_VALUE_SAID = re.compile(
    rf"\b{_VALUE}\b|\b(?:whoop|oura|body\s*battery|readiness)\b", _FLAGS
)


# The leg feel the athlete tapped for a ride, as the ride section writes it.
_LEGS_TAPPED = re.compile(
    r"(?:athlete\s+legs|leg-feel\s+rating[^\n]*?):\s*(?:heavy|dead|tired)", _FLAGS
)


@dataclass(frozen=True, slots=True)
class Unstated:
    symptoms: tuple[str, ...] = ()
    # The words that name a recovery value of the athlete's, or ``None``.
    recovery_value: str | None = None


def _statements(reply: str) -> list[str]:
    return [
        sentence
        for part in _SENTENCE.split((reply or "").replace("\u2019", "'"))
        if (sentence := part.strip())
        and not sentence.rstrip("\"'”“»«)*").endswith("?")
        and not _NOT_STATED.search(sentence)
    ]


def find(reply: str, athlete_words: str, data: str) -> Unstated:
    """What ``reply`` states of the athlete that neither they nor the data say.

    ``athlete_words`` is what they wrote in this conversation; naming the
    subject ("my legs") is enough there. ``data`` is what else the coach was
    given (memory, ride notes); it has to name the symptom or the value itself.
    """
    statements = _statements(reply)
    symptoms = tuple(
        name
        for name, (claimed, covered) in _SYMPTOMS.items()
        if any(claimed.search(s) and _ON_THE_ATHLETE.search(s) for s in statements)
        and not covered.search(athlete_words)
        and not claimed.search(data)
        and not (name == HEAVY_LEGS and _LEGS_TAPPED.search(data))
    )
    value = next((m.group(0) for s in statements if (m := _OWN_VALUE.search(s))), None)
    if value and (_VALUE_SAID.search(athlete_words) or _VALUE_SAID.search(data)):
        value = None
    return Unstated(symptoms, value)
