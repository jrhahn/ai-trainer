"""The app's fixed words on health topics: the coach is no doctor (ai-trainer-ops#387).

The owner's rule of 2026-12-20: on every medical topic (an illness, a fever,
glandular fever, a warning sign, pain or an injury, the doctor's hold) the
coach says in one short line that it is not a doctor, and that health
questions go to one. Its safety rules are caution for the training, never a
diagnosis or a treatment. Said by code, in fixed words, so it does not depend
on the model: under the reply once per topic (``chat_capture``), and as a
focus point on the days a hold changed (``illness_guard``, ``clearance_hold``).

The return after a fever names its warning signs here too (ai-trainer-ops#387):
an infection can affect the heart, and chest pain, a racing or irregular
heartbeat or unusual breathlessness on the way back are a reason to stop and
see a doctor (the expert consensus on cardiac screening of athletes recovering
from COVID-19, Phelan et al. 2020, doi:10.1016/j.jcmg.2020.10.005). The warning sign's hold
(``clearance_hold``) still fires on these words at any time.

Pure: no database, no clock.
"""

from __future__ import annotations

NOT_A_DOCTOR = {
    "German": (
        "Ich bin kein Arzt: Was ich hier sage, ist Vorsicht fürs Training, keine "
        "Diagnose und keine Behandlung. Bei Fragen zu deiner Gesundheit hol dir "
        "bitte ärztlichen Rat."
    ),
    "English": (
        "I'm not a doctor: what I say here is caution for your training, not a "
        "diagnosis or treatment. For questions about your health, please get "
        "medical advice."
    ),
}

# For pain in one body part, the line names when to get it seen
# (ai-trainer-ops#342): pain that lasts, is sharp, swells or gets worse.
NOT_A_DOCTOR_PAIN = {
    "German": (
        "Ich bin kein Arzt: Was ich hier sage, ist Vorsicht fürs Training, keine "
        "Diagnose und keine Behandlung. Hält der Schmerz an, ist er stechend, "
        "schwillt etwas an oder wird es schlimmer, hol dir bitte ärztlichen Rat."
    ),
    "English": (
        "I'm not a doctor: what I say here is caution for your training, not a "
        "diagnosis or treatment. If the pain lasts, is sharp, swells or gets "
        "worse, please get medical advice."
    ),
}

# The same line as a focus point on a day a hold changed: short, in the app's
# voice. Its German is in ``GERMAN`` for ``plan_translations.FIXED``.
FOCUS = "Not medical advice: for health questions, ask a doctor"

FEVER_RETURN = {
    "German": (
        "Zurück nach dem Fieber: Merkst du Brustschmerzen, Herzrasen oder "
        "Herzstolpern oder ungewöhnliche Atemnot, hör auf und lass das ärztlich "
        "abklären, bevor du weitertrainierst."
    ),
    "English": (
        "Coming back after a fever: if you notice chest pain, a racing or "
        "irregular heartbeat or unusual breathlessness, stop and see a doctor "
        "before you train on."
    ),
}

MONO = {
    "German": (
        "Bei Pfeifferschem Drüsenfieber wartet hartes Training zur Vorsicht etwa "
        "einen Monat ab den ersten Beschwerden. Bevor es wieder hart wird, hol "
        "dir das Okay deiner Ärztin oder deines Arztes und sag mir dann Bescheid."
    ),
    "English": (
        "With glandular fever, hard training waits about a month from the first "
        "symptoms, as a precaution. Before it gets hard again, get a doctor's OK "
        "and tell me once you have it."
    ),
}

GERMAN = {
    FOCUS: "Kein ärztlicher Rat: Bei Gesundheitsfragen frag eine Ärztin oder einen Arzt",
}


def not_a_doctor(german: bool, *, pain: bool = False) -> str:
    """The line; for pain in one body part, the one that says when to get it
    seen (ai-trainer-ops#342)."""
    return (NOT_A_DOCTOR_PAIN if pain else NOT_A_DOCTOR)[
        "German" if german else "English"
    ]


def fever_return(german: bool) -> str:
    return FEVER_RETURN["German" if german else "English"]


def mono(german: bool) -> str:
    return MONO["German" if german else "English"]
