"""The sessions a plan write took away for good, said by name (ai-trainer-ops#438).

A rebuild can leave out the strength work, or a session with no day left for it,
and the message after it did not say so: the narration is told to lead with what matters and not
to list every day. So the sessions that went and came back on no other day are
worked out here from the stored change, handed to the narration as facts, and
said by the app when the message leaves them out. "Without a replacement" is said
only of a day that holds no session now: an easy hour where the tempo stood is one
(ai-trainer-ops#448).
"""

from __future__ import annotations

import re
from datetime import date

import schemas
from domain.activity_identity import SPORT_STRENGTH
from domain.plan_day import INTENSITY_TYPES, planned_minutes, workout_type
from services.rest_days import WEEKDAYS_DE, WEEKDAYS_EN

STRENGTH = "strength"
HARD = "hard"
ANY = "any"

_NAMES = {
    "English": {STRENGTH: "strength", HARD: "hard session", ANY: "session"},
    "German": {STRENGTH: "Krafttraining", HARD: "harte Einheit", ANY: "Einheit"},
}
_LINE = {
    # A German date ends in a dot of its own.
    "English": "No longer in the plan, without a replacement: {sessions}.",
    "German": "Nicht mehr im Plan, ohne Ersatz: {sessions}",
}
# The day still holds another session.
_LINE_REPLACED = {
    "English": "No longer in the plan: {sessions}.",
    "German": "Nicht mehr im Plan: {sessions}",
}
_LOSS_WORDS = re.compile(
    # Put off, in the words ``coach_summary`` reads as such.
    r"\b(?:verschoben|verlegt|abgesagt|ausgesetzt|postponed|cancell?ed|skipped|"
    r"pushed\s+back|called\s+off|"
    r"ruhetag\w*|frei|pause|entf(?:ä|ae)ll\w*|f(?:ä|ae)llt|gestrichen|raus|weg|"
    r"statt|ersetz\w*|nicht\s+mehr|locker\w*|rest|free|off|gone|dropped|removed|"
    r"replac\w*|instead|no\s+longer|easy|easier)\b",
    re.IGNORECASE,
)
_STRENGTH_WORDS = re.compile(r"kraft|strength|\bgym\b", re.IGNORECASE)


def kinds(day: dict | None) -> set[str]:
    """What ``day`` is as a session a rebuild can take away; empty for rest."""
    if not day or planned_minutes(day) <= 0:
        return set()
    if workout_type(day) == "strength" or schemas.day_sport(day) == SPORT_STRENGTH:
        return {ANY, STRENGTH}
    return {ANY, HARD} if workout_type(day) in INTENSITY_TYPES else {ANY}


def _gone(changes: list[dict], kind: str) -> list[date]:
    """The days that lost a session of ``kind``, less those it moved to: each day
    that gained one takes back the nearest."""
    lost: list[date] = []
    gained: list[date] = []
    for change in changes:
        before = kind in kinds(change.get("old_day"))
        after = kind in kinds(change.get("new_day"))
        if before != after:
            when = date.fromisoformat(str(change["date"]))
            (lost if before else gained).append(when)
    for when in gained:
        if lost:
            lost.remove(min(lost, key=lambda day: (abs((day - when).days), day)))
    return lost


def dropped(applied_changes: list[dict], today: date) -> list[tuple[date, str]]:
    """The coming days whose session is gone for good, with what it was: strength,
    a hard session, or any other. Each day once."""
    changes = [c for c in applied_changes if str(c.get("date")) >= today.isoformat()]
    found: dict[date, str] = {}
    for kind in (STRENGTH, HARD, ANY):
        for when in _gone(changes, kind):
            found.setdefault(when, kind)
    return sorted(found.items())


def _listed(sessions: list[tuple[date, str]], language: str) -> str:
    german = language == "German"
    days = WEEKDAYS_DE if german else WEEKDAYS_EN
    return ", ".join(
        f"{_NAMES[language][kind]} am {days[when.weekday()]}, {when.day}.{when.month}."
        if german
        else f"{_NAMES[language][kind]} on {days[when.weekday()]}, {when.day} {when:%B}"
        for when, kind in sessions
    )


def prompt_section(sessions: list[tuple[date, str]]) -> str:
    """The dropped sessions as facts for the narration, or ""."""
    if not sessions:
        return ""
    return (
        "\nSessions that left the plan and are on no other day: "
        + _listed(sessions, "English")
        + ". Name each of them in the summary, with its day, and say it is no longer "
        "in the plan. Give a reason only when the data above holds one."
    )


def _said(text: str, when: date, kind: str) -> bool:
    """Whether a clause of ``text`` names the day and says it lost something. A
    weekday named for another reason does not count: then the app's sentence is
    one too many, which is better than a session gone without a word."""
    if kind == STRENGTH and not _STRENGTH_WORDS.search(text):
        return False
    names = (WEEKDAYS_DE[when.weekday()], WEEKDAYS_EN[when.weekday()])
    return any(
        _LOSS_WORDS.search(clause)
        and any(name.casefold() in clause.casefold() for name in names)
        for clause in re.split(r"(?<=[.!?,;:])\s+|\n", text)
    )


def _trained_days(plan: list[dict]) -> set[str]:
    # A race may stand in the plan without a length.
    return {
        str(day.get("date"))
        for day in plan
        if kinds(day) or workout_type(day) == "race"
    }


def with_the_dropped(
    text: str,
    sessions: list[tuple[date, str]],
    language: str | None,
    *,
    plan: list[dict],
) -> str:
    """``text``, with a sentence naming the dropped sessions it does not mention.

    ``plan`` is the plan as it is now: only a day without a session in it lost one
    without a replacement. In German and English. In any other language the prompt alone asks for it.
    """
    missing = [(when, kind) for when, kind in sessions if not _said(text, when, kind)]
    if not missing or (language or "English") not in _LINE:
        return text
    language = language or "English"
    trained = _trained_days(plan)
    for lines, days in (
        (_LINE, [s for s in missing if s[0].isoformat() not in trained]),
        (_LINE_REPLACED, [s for s in missing if s[0].isoformat() in trained]),
    ):
        if days:
            said = lines[language].format(sessions=_listed(days, language))
            text = f"{text}\n\n{said}"
    return text
