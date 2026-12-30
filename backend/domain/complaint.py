"""A local complaint is told apart from general fatigue, and a vague one is asked about (ai-trainer-ops#342).

An athlete with a sore knee after long descents was told to rest a whole day,
with invented physiology as the reason. A sore knee is a local complaint: the
sessions that load it change (hard climbing, low-cadence, big-gear or standing
efforts), the rest of the plan stays. General fatigue (tired, heavy legs, poor
sleep, no motivation) is what makes the whole plan lighter. A message that only
says the athlete does not feel right is neither yet: the coach asks before it
changes anything (the owner's rule of 2026-11-05: unclear means a question,
never a guess).

The message is read here, by code, and the coach is told which of the three it
is in one short rule for this reply, beside the date and outside the cached
prompt. An illness, glandular fever or a warning sign is none of the three:
their own rules apply (``athlete_states``, ``red_flags``).

Pure: no database, no clock.
"""

from __future__ import annotations

import re
from datetime import date

from domain import athlete_states, red_flags

LOCAL = "local"
GENERAL = "general"
UNCLEAR = "unclear"

# Tired, heavy legs, poor sleep or no motivation, said as the athlete's own
# today; ``athlete_states`` keeps the tiredness that has lasted days.
_GENERAL = re.compile(
    r"\b(?:"
    r"(?:ich\s+bin|bin\s+ich|fühle?\s+(?:ich\s+)?mich|fuehle?\s+(?:ich\s+)?mich|^bin"
    r"|i'?m|i\s+am|i\s+feel|feeling)\s+(?:\w+\s+){0,3}?"
    r"(?:müde|muede|kaputt|platt|erschöpft|erschoepft|ausgelaugt|schlapp|k\.?\s?o\.?"
    r"|tired|exhausted|fatigued|drained|knackered|wiped|worn\s+out|run\s+down|flat)"
    r"|(?:meine\s+|die\s+)?beine\s+(?:sind|fühlen\s+sich|fuehlen\s+sich)\s+(?:\w+\s+){0,2}?"
    r"(?:schwer|leer|müde|muede|platt|tot|wie\s+blei)"
    r"|schwere\s+beine|bleierne\s+beine|leere\s+beine|muskelkater"
    r"|heavy\s+legs|dead\s+legs|(?:my\s+)?legs\s+(?:are|feel)\s+(?:\w+\s+)?(?:heavy|dead|empty|tired)"
    r"|(?:schlecht|kaum|wenig|mies)\s+geschlafen|slept\s+(?:badly|poorly|little)"
    r"|barely\s+slept|(?:poor|bad|little)\s+sleep|didn'?t\s+sleep"
    r"|(?:keine|null|wenig)\s+(?:lust|motivation|energie|antrieb)|unmotiviert|lustlos"
    r"|(?:no|zero|low)\s+(?:motivation|energy)|not\s+motivated|unmotivated"
    r")",
    re.IGNORECASE,
)
# "Nicht müde", "keine schweren Beine", "not tired": a denial just before it.
_DENIED_BEFORE = re.compile(
    r"\b(?:nicht|kein\w*|not|no|never|nie)\s+(?:\w+\s+)?(?:mehr\s+|so\s+|more\s+)?$",
    re.IGNORECASE,
)
# The athlete does not feel right but says not what: "Ich fühl mich nicht so",
# "irgendwie nicht gut drauf", "neben der Spur", "not feeling right", "I feel
# off"; or pain with no place: "es zwickt", "irgendwas tut weh", "something hurts".
_VAGUE = re.compile(
    r"\b(?:"
    r"f(?:ü|ue)hle?\s+(?:ich\s+)?mich\s+(?:\w+\s+){0,2}?(?:nicht|net)\b"
    r"(?!\s+(?:\w+\s+)?(?:müde|muede|krank|schlecht\s+geschlafen))"
    r"|nicht\s+(?:so\s+)?(?:gut\s+|richtig\s+)?(?:drauf|fit|auf\s+der\s+höhe|beisammen|in\s+form)"
    r"|neben\s+der\s+spur|irgendwie\s+(?:komisch|seltsam|merkwürdig|anders|mies)"
    r"|komisches?\s+gefühl"
    r"|(?:(?:geht|ging)\s+(?:es\s+)?mir|mir\s+geht'?s?)\s+(?:\w+\s+){0,3}?"
    r"(?:nicht\s+(?:so\s+)?gut|mies|schlecht)"
    r"|not\s+feeling\s+(?:\w+\s+)?(?:great|good|right|myself|100|well)|not\s+feeling\s+it"
    r"|(?:i\s+)?feel\s+(?:a\s+bit\s+|kind\s+of\s+|somewhat\s+)?(?:off|weird|strange|meh)"
    r"|(?:something|somethings?|something's)\s+(?:is\s+)?(?:off|hurts?|wrong)"
    r"|(?:es|irgendwas|irgendetwas|was|etwas)\s+(?:tut|zwickt|zieht|schmerzt)(?:\s+weh)?"
    r"|schmerzen\s+beim\s+(?:treten|fahren|radfahren|laufen)"
    r")",
    re.IGNORECASE,
)


# A denial inside "Ich bin nicht müde", "I'm not tired".
_DENIED_INSIDE = re.compile(
    r"^(?:ich\s+bin|bin\s+ich|f\w+\s+(?:ich\s+)?mich|bin|i'?m|i\s+am|i\s+feel|feeling)\s+"
    r"(?:\w+\s+)*?(?:nicht|kein\w*|not|no|never|nie)\b",
    re.IGNORECASE,
)


def _says_general(sentence: str) -> bool:
    return any(
        not _DENIED_BEFORE.search(sentence[max(0, match.start() - 25) : match.start()])
        and not _DENIED_INSIDE.search(match.group())
        for match in _GENERAL.finditer(sentence)
    )


def kinds(message: str, today: date) -> frozenset[str]:
    """Which complaint ``message`` states: ``LOCAL`` (pain or tightness in one
    body part), ``GENERAL`` (fatigue), both, ``UNCLEAR`` (neither said, but
    the athlete does not feel right) or none. None as well when it names an
    illness, glandular fever or a warning sign: those have their own rules."""
    if red_flags.red_flag(message):
        return frozenset()
    stated = athlete_states.extract_states(message, today)
    if any(
        athlete_states.is_ill(state.kind) or state.kind == athlete_states.KIND_MONO
        for state in stated
    ):
        return frozenset()
    statements = [
        sentence
        for sentence in athlete_states._statements(message)
        if not athlete_states._HYPOTHETICAL.search(sentence)
    ]
    found: set[str] = set()
    if any(state.kind == athlete_states.KIND_INJURY for state in stated):
        found.add(LOCAL)
    if any(state.kind == athlete_states.KIND_TIRED for state in stated) or any(
        _says_general(sentence) for sentence in statements
    ):
        found.add(GENERAL)
    if not found and any(_VAGUE.search(sentence) for sentence in statements):
        found.add(UNCLEAR)
    return frozenset(found)


_LOCAL_RULE = (
    "This message reports a local complaint (pain or tightness in one body "
    "part), not general fatigue. Change only the sessions that load that part "
    "(for a knee: hard climbing, low-cadence, big-gear or standing efforts) and "
    "keep the others as planned, intensity included: do not make the whole plan "
    "lighter for it. If the message does not say how bad it is or when it "
    "hurts, ask once. Explain nothing about what happens in the body and name "
    "no cause."
)
# No list of symptoms here. The rule used to spell out what counts as fatigue
# ("tiredness, heavy legs, poor sleep or low motivation"), and an athlete who
# had only said "müde" was told their legs felt heavy (ai-trainer-ops#424).
_GENERAL_RULE = (
    "This message reports general fatigue: make the coming sessions "
    "lighter overall, with less intensity, until the athlete feels better. "
    "Speak of it as they did and add no other symptom, not even as an example."
)
_BOTH_RULE = (
    "Both apply: the local complaint decides which sessions leave out the "
    "load on that part, the fatigue makes the whole plan lighter."
)
_UNCLEAR_RULE = (
    "This message says the athlete does not feel right but not what. Do not "
    "guess and do not change the plan yet: ask one short question, whether "
    "they are tired overall, ill, or have pain somewhere (and where), and adapt "
    "to the answer."
)


def prompt_rule(found: frozenset[str]) -> str:
    """The rule for this reply, empty when the message states no complaint."""
    if UNCLEAR in found:
        return _UNCLEAR_RULE
    parts = []
    if LOCAL in found:
        parts.append(_LOCAL_RULE)
    if GENERAL in found:
        parts.append(_GENERAL_RULE)
    if len(parts) == 2:
        parts.append(_BOTH_RULE)
    return " ".join(parts)
