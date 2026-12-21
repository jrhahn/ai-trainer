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
# What it asks leave for: to enter "this" into the plan ("Soll ich das so
# eintragen?", "Shall I add it?"), or to change the plan itself ("Soll ich den
# Plan anpassen?"). A verb that offers something new ("Want me to make it
# easier next week?") is no leave for the change already saved (review of
# #1457).
_PRONOUN = r"\b(?:das|es|dies(?:e|en)?|so|this|that|it|these|those)\b"
_ENTRY_VERB = (
    r"(?:ein(?:tragen|trage|planen|plane)|übernehmen|übernehme|speichern"
    r"|festhalten|so\s+lassen|add|enter|save|apply|put\s+(?:it|this|that)\s+in)\b"
)
# "Soll ich das so eintragen?", "Shall I add this?": the pronoun and the verb
# a few words apart, with no "and" between them, which would start another
# offer ("make it easier and add a rest day"; review of #1457).
_ENTER_THIS = re.compile(
    rf"{_PRONOUN}(?:\W+(?!(?:und|and|oder|or)\b)\w+){{0,2}}\W+{_ENTRY_VERB}"
    # "Shall I add it?", "… add this to your plan?"; not "add it to next week".
    rf"|\b{_ENTRY_VERB}\W+(?:it|this|that|these|those)"
    r"(?:\s+(?:so|like\s+that|(?:to|in|into)\s+(?:your|the)\s+plan))?"
    r"(?:,?\s+(?:too|as\s+well|also|auch))?\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_CHANGE_PLAN = re.compile(
    r"\b(?:den|deinen|im|in\s+(?:den|deinen)|the|your)\s+plan\b"
    r"|\bplan\s+(?:an|um)\b",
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
    return bool(_ENTER_THIS.search(asked) or _CHANGE_PLAN.search(asked))


# A sentence ends at ".", "!" or "?" followed by a space, or at a line break.
_SENTENCE_GAP = re.compile(r"((?<=[.!?])[ \t]+|\n+)")
# A clause before the question that leads into it: "..., oder soll ich ...".
_LEAD_IN_TAIL = re.compile(r"[\s,;:–—-]*(?:\b(?:oder|und|or|and)\b)?[\s,;:–—-]*$")
_KEEP_CLAUSE_WORDS = 4

_ENTERED = {
    "German": "Ich habe es so in deinen Plan eingetragen.",
    "English": "I've added it to your plan.",
}
# The reply already says the change is entered, in the coach's own voice or
# with the plan named: "Ich habe Montag frei gemacht", "I've moved it", "ist
# eingetragen". A bare "is now" or "changed" says no such thing ("The long ride
# is now harder"; review of #1457).
_SAYS_ENTERED = re.compile(
    r"\beingetragen\b|\b(?:added|entered|saved)\s+(?:it\s+|this\s+|that\s+)?"
    r"(?:to|in|into)\s+your\s+plan\b"
    r"|\b(?:ich|wir)\s+(?:habe|haben|hab)\b[^.!?\n]{0,80}?\b(?:angepasst|geändert"
    r"|umgestellt|verschoben|getauscht|gestrichen|ersetzt|gemacht|eingeplant)\b"
    r"|\b(?:habe|hab)\s+ich\b[^.!?\n]{0,80}?\b(?:angepasst|geändert|umgestellt"
    r"|verschoben|getauscht|gestrichen|ersetzt|gemacht|eingeplant)\b"
    # "I've (now) moved …": a few words may stand between; "I added …" only
    # with the verb right after the pronoun, and not "set" or "made", which
    # say other things ("I will set a reminder"; review of #1457).
    r"|\b(?:i|we)(?:['’]ve|\s+have)\s+(?:\w+\s+){0,3}?(?:added|updated|changed"
    r"|moved|swapped|replaced|entered|made|set|put|switched|cleared)\b"
    r"|\b(?:i|we)\s+(?:added|updated|changed|moved|swapped|replaced|entered"
    r"|switched|cleared)\b",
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
