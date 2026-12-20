"""An illness limits the plan by code while it lasts (ai-trainer-ops#384).

Illness was a prior (#39 Q1): ``plan_priors`` reported a plan that kept
sessions in a fever or intensity in an illness, and the coach decided. The
owner's decision of 2026-12-15 on ai-trainer-ops#384 ("(a) ja, krank kann
locker sein oder eben auch pause") makes two halves of it guards, built like
the warning sign's hold (``clearance_hold``):

* **Fever** (``athlete_states.KIND_FEVER``): every session from today to the
  fever's end becomes rest. The IOC consensus on load and illness
  (Schwellnus et al. 2016, doi:10.1136/bjsports-2016-096572) and the "neck
  check": with fever or symptoms below the neck, no exercise; exercise with a
  fever risks myocarditis.
* **Ill without fever** (``athlete_states.KIND_ILL``): no intensity. The same
  consensus: symptoms above the neck may allow light exercise, no hard work. A
  hard session becomes an easy one, no longer than it was. Easy sessions and
  rest days stay as they are: the coach may plan easy or rest, and the guard
  never turns rest into a session.

* **Glandular fever** (``athlete_states.KIND_MONO``, ai-trainer-ops#387): no
  intensity for about a month from the first symptoms, or until a doctor has
  cleared the athlete. The AMSSM position statement (Putukian et al. 2023,
  doi:10.1097/jsm.0000000000001161): a splenic rupture typically happens
  within a month of symptom onset, and the return is a doctor's decision. A
  hard session becomes an easy one, as for an illness without fever.

Every day the guard changes carries the not-a-doctor line as a focus point
(``medical_line``, the owner's rule of 2026-12-20): the rule is caution, not a
diagnosis or a treatment.

The easy days after the illness stay a prior, and so does every other state.
Like the hold, the guard runs in every write but the athlete's own edit, last,
and a day done or ridden stays as it is. Pure: the caller loads the states and
says which days are done.

When the athlete is well again, ``illness_return`` gives back what the guard
took, read from the plan history by the fixed texts below.
"""

from __future__ import annotations

from datetime import date, timedelta

import schemas
from domain import athlete_states, medical_line
from domain.plan_day import INTENSITY_TYPES
from domain.plan_day import workout_type as _workout_type
from services import rest_days

FEVER_REASON = (
    "Rest while you have a fever: training waits until the fever is gone. "
    "Tell your coach when you are well again and the sessions come back."
)
FEVER_PURPOSE = "Your health first: with a fever the body needs rest, not training."
FEVER_FOCUS = (
    "Rest, drink enough and sleep",
    "Chest pain, breathlessness or a racing heart: see a doctor",
    medical_line.FOCUS,
)
# A hard session while ill, as an easy one (by sport, as ``illness_return``
# brings one back inside the easy days).
EASY_TITLES = {"cycling": "Easy ride", "running": "Easy run", "walking": "Easy walk"}
EASY_TITLE = "Easy session"
EASY_DESCRIPTION = (
    "Easy while you are ill: an effort you could talk through, or rest if you "
    "feel worse. The hard work comes back when you are well again."
)
# What an easy day in an illness keeps in mind.
EASY_FOCUS = (medical_line.FOCUS,)
# A hard session after glandular fever, as an easy one (ai-trainer-ops#387).
MONO_DESCRIPTION = (
    "Easy only after glandular fever: hard training waits about a month from the "
    "first symptoms and for a doctor's OK. Rest if you feel worse."
)
MONO_FOCUS = (
    "Before hard training comes back: a doctor's OK",
    medical_line.FOCUS,
)
# Fixed words, so the German is fixed too (``plan_translations.FIXED``).
GERMAN = {
    **medical_line.GERMAN,
    MONO_DESCRIPTION: (
        "Nach Pfeifferschem Drüsenfieber nur locker: Hartes Training wartet etwa "
        "einen Monat ab den ersten Beschwerden und auf das ärztliche Okay. Pause, "
        "wenn es dir schlechter geht."
    ),
    MONO_FOCUS[0]: "Bevor hartes Training zurückkommt: das ärztliche Okay",
    FEVER_REASON: (
        "Pause, solange du Fieber hast: Das Training wartet, bis das Fieber weg "
        "ist. Sag deinem Coach, wenn du wieder gesund bist, dann kommen die "
        "Einheiten zurück."
    ),
    FEVER_PURPOSE: (
        "Deine Gesundheit zuerst: Mit Fieber braucht der Körper Ruhe, kein Training."
    ),
    FEVER_FOCUS[0]: "Ruh dich aus, trink genug und schlaf viel",
    FEVER_FOCUS[1]: "Brustschmerz, Atemnot oder Herzrasen: zum Arzt",
    "Easy ride": "Lockere Ausfahrt",
    "Easy run": "Lockerer Lauf",
    "Easy walk": "Lockerer Spaziergang",
    EASY_TITLE: "Lockere Einheit",
    EASY_DESCRIPTION: (
        "Locker, solange du krank bist: so, dass du dich dabei unterhalten "
        "könntest, oder Pause, wenn es dir schlechter geht. Die harten Einheiten "
        "kommen zurück, wenn du wieder gesund bist."
    ),
}

# What an easy session leaves out of an intense one: its targets, and the words
# that describe the hard work.
_INTENSE_KEYS = frozenset(
    {"intervals", "targetPower", "targetHeartRate", "workoutPurpose", "keyFocusPoints"}
)


def is_intense(day: dict) -> bool:
    """A hard session: its type is one of the intensity types."""
    return _workout_type(day) in INTENSITY_TYPES


def easy(day: dict, description: str = EASY_DESCRIPTION) -> dict:
    """``day`` as an easy session, no longer than it was. A session already easy
    stays as it was."""
    if not is_intense(day) and not day.get("intervals"):
        return day
    return {
        **{key: value for key, value in day.items() if key not in _INTENSE_KEYS},
        "workoutType": "recovery",
        "title": EASY_TITLES.get(schemas.day_sport(day), EASY_TITLE),
        "description": description,
    }


def _dates(
    states: list[athlete_states.StatedState], today: date, kind: str
) -> set[str]:
    """The ISO dates from today to the end of each state of ``kind``."""
    dates: set[str] = set()
    for state in states:
        if state.kind != kind:
            continue
        # An illness said to be over ended on its ``ends_on``, so nothing from
        # the day after on is held.
        end = athlete_states.effective_end(state)
        day = max(state.starts_on, today)
        while day <= end:
            dates.add(day.isoformat())
            day += timedelta(days=1)
    return dates


def fever_dates(states: list[athlete_states.StatedState], today: date) -> set[str]:
    """The ISO dates from today on that a fever holds."""
    return _dates(states, today, athlete_states.KIND_FEVER)


def ill_dates(states: list[athlete_states.StatedState], today: date) -> set[str]:
    """The ISO dates from today on of an illness without fever."""
    return _dates(states, today, athlete_states.KIND_ILL)


def mono_dates(states: list[athlete_states.StatedState], today: date) -> set[str]:
    """The ISO dates from today on that glandular fever holds intensity off.
    A doctor's OK (an end) releases it at once, as it does the warning sign's
    hold: it ends today when the illness was said today."""
    return _dates(
        [state for state in states if state.ends_on is None],
        today,
        athlete_states.KIND_MONO,
    )


def guard(
    plan: list[dict],
    states: list[athlete_states.StatedState],
    *,
    today: date,
    done: set[str],
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """``plan`` with every session in a fever turned into rest and every hard
    session in an illness without one, or in glandular fever's month, turned
    easy, and the reason per (date, slot) for the change history."""
    fever = fever_dates(states, today) - done
    mono = mono_dates(states, today) - done - fever
    ill = ill_dates(states, today) - done - fever - mono
    if not fever and not ill and not mono:
        return plan, {}
    result: list[dict] = []
    reasons: dict[tuple[str, int], str] = {}
    for day in plan:
        when = str(day.get("date"))
        if day.get("completed") or rest_days.is_rest(day):
            pass
        elif when in fever:
            day = {
                **rest_days._as_rest(day, FEVER_REASON),
                "workoutPurpose": FEVER_PURPOSE,
                "keyFocusPoints": list(FEVER_FOCUS),
            }
            reasons[schemas.session_key(day)] = FEVER_REASON
        elif when in mono and is_intense(day):
            day = {**easy(day, MONO_DESCRIPTION), "keyFocusPoints": list(MONO_FOCUS)}
            reasons[schemas.session_key(day)] = MONO_DESCRIPTION
        elif when in ill and is_intense(day):
            day = {**easy(day), "keyFocusPoints": list(EASY_FOCUS)}
            reasons[schemas.session_key(day)] = EASY_DESCRIPTION
        result.append(day)
    return result, reasons
