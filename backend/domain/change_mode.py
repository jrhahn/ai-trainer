"""Entered or offered: what a coach reply does with the plan (ai-trainer-ops#391, C8).

The coach asked "Soll ich das so eintragen?" under a change the app had already
saved, and the athlete read it as nothing having happened. Each reply that
changes the plan now says which it does, in the field ``changeMode``:

- ``applied``: the change is saved with the reply. A question in the reply
  that asks leave to make that change is taken out here, in code, and the
  reply says that it is entered.
- ``proposed``: nothing is saved. The app shows the change under the reply
  with a button, and only the athlete's tap enters it.

Pure: no database, no model call. The chat applies it in
``services.coach_chat``.
"""

from __future__ import annotations

import re
from datetime import date

APPLIED = "applied"
PROPOSED = "proposed"
CHANGE_MODES = (APPLIED, PROPOSED)


def change_mode_of(value: object) -> str | None:
    """``applied`` or ``proposed``, or ``None`` for anything else."""
    if isinstance(value, str) and value.strip().lower() in CHANGE_MODES:
        return value.strip().lower()
    return None


def proposes(mode: str | None, plan_changed_claim: bool | None) -> bool:
    """Whether the reply's plan updates are offered rather than entered.

    Only a reply that says ``proposed`` offers them. One that left the field
    out is entered, as every reply was before the field existed. A reply
    that says ``proposed`` and also claims the plan changed (``claims.
    planChanged``) has told the athlete it is entered: it is entered, so the
    reply's words hold, and no button under "Hab ich eingetragen" offers to
    enter it a second time.
    """
    return mode == PROPOSED and plan_changed_claim is not True


# Who asks leave: "Soll ich ...", "Möchtest du, dass ich ...", "Shall I ...".
_ASKS_LEAVE = re.compile(
    r"\b(?:soll(?:en)?\s+(?:ich|wir)|möchtest\s+du,?\s+dass\s+ich"
    r"|willst\s+du,?\s+dass\s+ich|magst\s+du,?\s+dass\s+ich"
    r"|shall\s+(?:i|we)|should\s+(?:i|we)|do\s+you\s+want\s+me\s+to"
    r"|would\s+you\s+like\s+me\s+to|want\s+me\s+to)\b",
    re.IGNORECASE,
)
# What it asks leave for: to enter, take over or change something.
_ENTER_VERB = re.compile(
    r"\b(?:ein(?:tragen|planen|bauen)|übernehmen|ändern|anpassen|umstellen"
    r"|verschieben|umbauen|tauschen|speichern|festhalten|eintrage|übernehme"
    r"|ändere|anpasse|umstelle|verschiebe|add|enter|put|update|change|save"
    r"|apply|schedule|move|swap|adjust|make)\b",
    re.IGNORECASE,
)
# ...about the change just made: "das", "es", "so", "den Plan", "this", "it".
_THIS_CHANGE = re.compile(
    r"\b(?:das|es|dies(?:e|en)?|so|den\s+plan|deinen\s+plan|im\s+plan"
    r"|in\s+(?:den|deinen)\s+plan|this|that|it|these|those|the\s+plan"
    r"|your\s+plan|the\s+change|these\s+changes)\b",
    re.IGNORECASE,
)

_GERMAN_WEEKDAYS = (
    "montag",
    "dienstag",
    "mittwoch",
    "donnerstag",
    "freitag",
    "samstag",
    "sonntag",
)
_ENGLISH_WEEKDAYS = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
_ALL_DAY_WORDS = (
    *_GERMAN_WEEKDAYS,
    *_ENGLISH_WEEKDAYS,
    "heute",
    "morgen",
    "übermorgen",
    "today",
    "tomorrow",
)
_RELATIVE = {
    0: ("heute", "today"),
    1: ("morgen", "tomorrow"),
    2: ("übermorgen",),
}


def _day_words(day: date, today: date | None) -> tuple[str, ...]:
    """How a reply names ``day``: its weekday, and "heute", "morgen" or
    "übermorgen" where it is one of those."""
    words = (_GERMAN_WEEKDAYS[day.weekday()], _ENGLISH_WEEKDAYS[day.weekday()])
    if today is not None:
        words += _RELATIVE.get((day - today).days, ())
    return words


def asks_leave_for(sentence: str, days: list[date], today: date | None) -> bool:
    """Whether ``sentence`` is a question asking leave to make a change to
    ``days``, or to "this" change: "Soll ich das so eintragen?", "Soll ich dir
    morgen einen Ruhetag eintragen?" when tomorrow is one of ``days``.

    An offer of something else stays: "Soll ich dir am Samstag eine längere
    Einheit eintragen?" when Saturday was not changed is a new offer.
    """
    if not sentence.rstrip().endswith("?"):
        return False
    lead = _ASKS_LEAVE.search(sentence)
    if lead is None:
        return False
    asked = sentence[lead.end() :].lower()
    names_a_changed_day = any(
        re.search(rf"\b{word}\b", asked)
        for day in days
        for word in _day_words(day, today)
    )
    if names_a_changed_day:
        return True
    # A question about another day is another offer.
    if any(re.search(rf"\b{word}\b", asked) for word in _ALL_DAY_WORDS):
        return False
    return bool(_ENTER_VERB.search(asked)) and bool(_THIS_CHANGE.search(asked))


# A sentence ends at ".", "!" or "?" followed by a space, or at a line break.
_SENTENCE_GAP = re.compile(r"((?<=[.!?])[ \t]+|\n+)")
# A clause before the question that leads into it: "..., oder soll ich ...".
_LEAD_IN_TAIL = re.compile(r"[\s,;:–—-]*(?:\b(?:oder|und|or|and)\b)?[\s,;:–—-]*$")
_KEEP_CLAUSE_WORDS = 4

_ENTERED = {
    "German": "Ich habe es so in deinen Plan eingetragen.",
    "English": "I've added it to your plan.",
}
# The reply already says the change is made.
_SAYS_ENTERED = re.compile(
    r"\b(?:eingetragen|angepasst|geändert|umgestellt|verschoben|getauscht"
    r"|gestrichen|ersetzt|gemacht|eingeplant|ist\s+jetzt|steht\s+jetzt|added"
    r"|updated|changed|moved|made|set"
    r"|swapped|replaced|entered|is\s+now)\b",
    re.IGNORECASE,
)


def without_leave_question(
    reply: str,
    days: list[date],
    *,
    today: date | None,
    german: bool,
) -> tuple[str, bool]:
    """``reply`` without the questions that ask leave for a change already
    entered on ``days``, and whether there was one.

    A clause before such a question that says something of its own stays,
    as a sentence: "Ich habe Montag frei gemacht, oder soll ich es anders
    eintragen?" keeps "Ich habe Montag frei gemacht." When the reply then
    no longer says that anything is entered, it says so in fixed words,
    where the first question stood.
    """
    parts = _SENTENCE_GAP.split(reply) + [""]
    # (sentence, the gap after it); a dropped question is None.
    units: list[tuple[str | None, str]] = []
    for index in range(0, len(parts) - 1, 2):
        sentence, gap = parts[index], parts[index + 1]
        if not asks_leave_for(sentence, days, today):
            units.append((sentence, gap))
            continue
        lead = _ASKS_LEAVE.search(sentence)
        clause = _LEAD_IN_TAIL.sub("", sentence[: lead.start()] if lead else "")
        clause = clause.strip()
        if len(re.findall(r"[^\W\d_]{2,}", clause)) >= _KEEP_CLAUSE_WORDS:
            units.append((clause + ".", " "))
        units.append((None, gap))
    if all(sentence is not None for sentence, _ in units):
        return reply, False
    said = " ".join(sentence for sentence, _ in units if sentence is not None)
    confirmation = (
        None
        if _SAYS_ENTERED.search(said)
        else _ENTERED["German" if german else "English"]
    )
    text = ""
    for sentence, gap in units:
        if sentence is None:
            if confirmation is None:
                # Keep the paragraph break the dropped question ended on.
                if "\n" in gap and text:
                    text = text.rstrip(" \t") + gap
                continue
            sentence, confirmation = confirmation, None
        text += sentence + gap
    return text.strip(), True
