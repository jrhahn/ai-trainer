"""Short-lived athlete states said in chat: ill, tired for days, or a day with less to give (ai-trainer-ops#18).

"I'm ill" used to reach the planner only as chat text, and nothing could check
a plan against it. These states are captured from the message the same way
availability constraints are, and they expire on their own. They are priors,
not a guard (#39 Q1): ``plan_priors`` reports a plan that puts hard work into
an illness or its return, and the coach either brings the plan back or says why
not. Two exceptions hold by code: a warning sign (``clearance_hold``), and an
illness while it lasts (``illness_guard``, ai-trainer-ops#384): a fever rests
every session, an illness without one takes the intensity out.

Only the kind and the dates are stored, never the athlete's sentence: an illness
is health data (Art. 9 GDPR), and the planner needs no more than the dates.

Pure: no database, no clock.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from domain import fever_words
from domain.availability import WEEKDAYS, _next_weekday, _target_dates

KIND_ILL = "ill"
# Ill with fever or symptoms below the neck: no riding at all while it lasts,
# and a return at least as long as the illness. The "neck check" (Eichner) and
# the IOC 2016 consensus (Schwellnus): above the neck, light exercise may do;
# fever, body aches, chest or gut symptoms mean none, and exercise with a fever
# risks myocarditis (review of 2026-11-01, ai-trainer-ops#338).
KIND_FEVER = "fever"
ILL_KINDS = frozenset({KIND_ILL, KIND_FEVER})
KIND_REDUCED = "reduced"
KIND_TIRED = "tired"
# A warning sign said in chat (chest pain, fainting, …, ``domain.red_flags``):
# no session until the athlete says a doctor has checked it. ESC 2020 and
# AHA/ACC: stop exercising and get a prompt medical evaluation (review of
# 2026-11-01, ai-trainer-ops#338, A1). Only the dates are stored, not the
# symptom (Art. 9 GDPR).
KIND_CLEARANCE = "clearance"
# How long an unanswered warning sign holds the plan, from its last mention.
# The athlete who never says the doctor's word gets their plan back after two
# weeks; the note under each reply until then keeps asking.
OPEN_CLEARANCE_DAYS = 14
# Pain in a knee, the back or another joint, said as the athlete's own (review
# of 2026-11-01, A6). Not a medical judgement: a prior against low-cadence,
# big-gear and torque work while it holds, and a physio's word when it lasts.
# Only the dates are stored, not the body part (Art. 9 GDPR).
KIND_INJURY = "injury"
# An injury with no end lasts this long from its last mention.
OPEN_INJURY_DAYS = 14
# The coach reply's word for it in ``reportedState`` (ai-trainer-ops#342).
REPORTED_PAIN = "pain"
# Glandular fever (Pfeiffer, mononucleosis, EBV), said as the athlete's own
# (ai-trainer-ops#387). Its own kind, not an illness: "wieder gesund" does not
# end it, and no "still ill" merges it into a cold. No hard training for
# ``MONO_HOLD_DAYS`` from the first symptoms, unless a doctor clears the
# athlete earlier. The AMSSM position statement on mononucleosis (Putukian et
# al. 2023, doi:10.1097/jsm.0000000000001161): the spleen is often enlarged,
# and a rupture, rare, typically happens within a month of symptom onset, which
# is why activity is restricted and a doctor decides the return. A caution for
# the training, not a diagnosis: only the dates are stored (Art. 9 GDPR).
KIND_MONO = "mono"
# About a month from the first symptoms.
MONO_HOLD_DAYS = 28
# The kinds that hold every session, not only intensity.
NO_SESSION_KINDS = frozenset({KIND_FEVER, KIND_CLEARANCE})


def is_ill(kind: str) -> bool:
    """Either kind of illness: everything that holds for one holds for both."""
    return kind in ILL_KINDS


# An illness with no stated end is assumed to be over this long after the
# athlete last said it. Without a cap, one "I have a cold" would mark the athlete
# ill for good; counted from the last mention, saying it again keeps it.
OPEN_ILLNESS_DAYS = 10
# Days after an illness ends in which hard work is still a departure. Return-to-
# sport consensus (IOC 2016 consensus on load and illness; the "neck check")
# asks for a graded return, with no fixed number of days. Three is the prior.
RETURN_EASY_DAYS = 3
# Easy days that tiredness lasting for days asks for, counted from the day the
# athlete says it (ai-trainer-ops#103 Q34, the owner's (a)). The consensus on
# overreaching (Meeusen et al. 2013, ECSS and ACSM) asks for less load first when
# fatigue and poor performance persist, with no fixed number of days. Three, as
# for the return from an illness, is the prior. Saying it again extends it.
TIRED_EASY_DAYS = 3
# A fever that lasted this many days or more asks for a longer graded return:
# at least ``LONG_RETURN_DAYS`` of progressive build-up instead of as many easy
# days as it lasted (the owner's yes of 2026-12-20, ai-trainer-ops#387). A
# heuristic, and a cautious one: the only evidence is a review of bed rest in
# healthy non-athletes (Spiering, Weakley & Mujika 2023,
# doi:10.1007/s40279-023-01889-y), where performance dropped within days and
# bed rest of up to 28 days asked for at least 2-4 weeks of progressive
# rehabilitation. No study in athletes.
LONG_ILLNESS_DAYS = 7
LONG_RETURN_DAYS = 14

# A shot, a jab or a test is no illness (ai-trainer-ops#115): "I got a flu shot",
# "I have a covid test tomorrow" and "Corona-Test" each opened ten ill days.
_NOT_THE_ILLNESS = r"(?![\s-]*(?:shot|jab|vaccin\w*|booster|test\w*|impf\w*|dream\w*))"
# One word that is no negation, so "Ich habe kein Fieber" is no fever.
_NOT_NEGATED_WORD = r"(?:(?!(?:kein\w*|nicht|nie|no|not)\b)\w+\s+)"
_ILL = re.compile(
    r"\b(?:"
    # "ill-prepared" is no illness.
    r"(?:i'?m|i\s+am|i've\s+been|i\s+have\s+been|i\s+feel|feeling)\s+(?:\w+\s+){0,2}(?:sick|ill(?!-)|unwell)"
    r"|i(?:'ve|\s+have)?\s+(?:got\s+|caught\s+)?"
    # "a chest infection": after an article, one word of what kind (review of
    # 2026-11-01, A4). Not without one: "I had covid" is past.
    r"(?:(?:a|an|the)\s+" + _NOT_NEGATED_WORD + r"?)?"
    r"(?:cold(?!\s+(?:shower|water|weather|ride|start|feet|hands))|flu|fever|covid|virus"
    r"|stomach\s+bug|infection|bronchitis|sore\s+throat|runny\s+nose|stuffy\s+nose"
    r"|blocked\s+nose|cough)"
    + _NOT_THE_ILLNESS
    + r"|my\s+throat\s+(?:is|feels)\s+(?:\w+\s+)?sore"
    r"|(?:mir\s+tut\s+(?:der\s+)?hals|(?:mein\s+)?hals\s+tut\s+(?:mir\s+)?)\s*weh"
    # A test that came back positive is the illness, not the test; the
    # athlete's own: "my wife tested positive" is not.
    r"|i(?:'ve|\s+have|\s+just)?\s+tested\s+positive"
    r"|(?:bin|wurde)\s+(?:\w+\s+){0,3}positiv\s+(?:auf\s+\w+\s+)?getestet"
    r"|bin\s+(?:\w+\s+)?(?:corona|covid)-?positiv"
    r"|^(?:corona|covid)(?:-19)?[\s-]+positiv"
    # "Ich liege mit 39 Grad im Bett", "38,5 Grad Fieber", "a fever of 39".
    r"|liege\s+(?:\w+\s+){0,2}mit\s+(?:3[89]|4[01])"
    r"|(?:3[89]|4[01])(?:[.,]\d)?\s*(?:°\s*c?\s*|grad\s+)fieber"
    r"|(?:fever|temperature)\s+of\s+(?:3[89]|4[01])"
    r"|(?:ich\s+)?bin\s+(?:\w+\s+){0,3}(?:krank(?:geschrieben)?|erkältet|erkaeltet)"
    # "Seit vorgestern erkältet", said without the verb.
    r"|seit\s+(?:\w+\s+){1,2}(?:krank|erkältet|erkaeltet)"
    r"|(?:ich\s+)?(?:habe?|hab)\s+" + _NOT_NEGATED_WORD + r"{0,2}"
    r"(?:fieber|grippe|erkältung|erkaeltung|corona|covid|infekt|magen-darm|bronchitis"
    r"|schnupfen|halsweh|halsschmerzen|husten|lungenentzündung)"
    + _NOT_THE_ILLNESS
    + r")\b",
    re.IGNORECASE,
)
# "sick of intervals" is not an illness, "not sick" and "was ill" are not now.
# Only a negation or a past tense right before the word counts, so "I'm ill and
# not riding" is still an illness.
_ILL_WORD = r"(?:sick|ill|unwell|krank|erkältet|erkaeltet)"
_NOT_ILL = re.compile(
    r"\bsick\s+of\b|\bsick\s+and\s+tired\b"
    rf"|\b(?:not|never|no\s+longer|nicht|nie|was|were|war|waren)\s+(?:\w+\s+)?{_ILL_WORD}\b"
    # "Ich habe gestern Fieber gehabt, heute geht es": over, not now. Only after
    # a symptom: "Ich bin krank und habe gestern frei gehabt" is ill (review of #927).
    r"|\b(?:fieber|grippe|erkältung|erkaeltung|corona|covid|infekt|magen-darm|husten"
    r"|schnupfen|halsweh)\s+(?:\w+\s+){0,2}?gehabt\b",
    re.IGNORECASE,
)
# The athlete taking an illness back (ai-trainer-ops#115): it never was. Not a
# recovery, which keeps the easy days of a return: "nicht mehr krank" and
# "not sick any more" stay recoveries.
# A false take-back deletes real health data, so it is guarded at least as
# tightly as a capture (review of #927): not "sick of"/"sick and tired"/"ill-",
# not about another time ("I wasn't sick last week"), and see ``says_not_ill``.
_NOT_ABOUT_NOW = (
    r"(?!\s+any\s*more|\s+(?:of|and\s+tired)\b|-"
    r"|\s+(?:\w+\s+)?(?:last|yesterday|before|earlier|then|tomorrow"
    r"|letzte\w*|gestern|vorher|damals|morgen|mehr)\b)"
)
_NOT_ILL_AT_ALL = re.compile(
    r"\b(?:"
    r"ich\s+(?:bin|war)\s+(?:doch\s+|gar\s+|überhaupt\s+|ueberhaupt\s+)?nicht\s+krank"
    + _NOT_ABOUT_NOW
    + r"|i'?m\s+not\s+(?:actually\s+)?(?:sick|ill)"
    + _NOT_ABOUT_NOW
    + r"|i\s+am\s+not\s+(?:actually\s+)?(?:sick|ill)"
    + _NOT_ABOUT_NOW
    + r"|i\s+(?:wasn't|was\s+not|wasnt)\s+(?:actually\s+|really\s+)?(?:sick|ill)"
    + _NOT_ABOUT_NOW
    + r")\b",
    re.IGNORECASE,
)
_RECOVERED = re.compile(
    r"\b(?:"
    r"wieder\s+(?:gesund|fit)|(?:bin|fühle\s+mich)\s+(?:\w+\s+)?gesund|nicht\s+mehr\s+krank"
    r"|fieberfrei|symptomfrei|fever[-\s]?free|symptom[-\s]free"
    r"|no\s+longer\s+(?:sick|ill)|not\s+(?:sick|ill)\s+any\s*more"
    r"|kein(?:e|en)?\s+(?:fieber|erkältung|erkaeltung|grippe|symptome)\s+mehr"
    r"|(?:i'?m|i\s+am|i\s+feel|feeling)\s+(?:\w+\s+)?(?:better|healthy|recovered)(?!\s+(?:at|than)\b)"
    r"|i'?ve\s+recovered|i\s+have\s+recovered"
    r")\b",
    re.IGNORECASE,
)
# A past illness the message ends recently: "Ich war eine Woche krank und bin
# seit gestern fieberfrei", "I was ill until yesterday". "Was ill" alone stays
# not-now; with an end this recent, the return prior has a day to count from.
_PAST_ILL = re.compile(
    rf"\b(?:was|were|war|waren)\s+(?:\w+\s+){{0,3}}{_ILL_WORD}\b", re.IGNORECASE
)
_ENDED_YESTERDAY = re.compile(
    r"\b(?:bis\s+gestern|until\s+yesterday|till\s+yesterday)\b", re.IGNORECASE
)
_SINCE_RECENTLY = re.compile(
    r"\b(?:seit\s+(?:gestern|heute)|since\s+(?:yesterday|today|this\s+morning))\b",
    re.IGNORECASE,
)
_TIRED_WORD = (
    r"(?:müde|kaputt|platt|erschöpft|erschoepft|ausgelaugt|schlapp|tired|exhausted|"
    r"fatigued|drained|knackered|wiped(?:\s+out)?|worn\s+out|run\s+down)"
)
_SINCE_DAYS = (
    r"seit\s+(?:(?:einer|einigen|mehreren|ein\s+paar|\w+)\s+)?(?:woche|wochen|tagen)"
)
# Tiredness that has lasted, not one bad day: "Seit einer Woche bin ich ständig
# müde", "ständig platt", "tired all week", "always tired". "Ich bin müde" alone
# is today's state, which the coach hears in the message itself.
_TIRED = re.compile(
    r"\b(?:"
    rf"{_SINCE_DAYS}\b[^.!?\n]{{0,40}}?\b{_TIRED_WORD}"
    rf"|{_TIRED_WORD}\b[^.!?\n]{{0,30}}?\b{_SINCE_DAYS}"
    rf"|(?:ständig|staendig|dauernd|permanent|die\s+ganze\s+(?:zeit|woche))\s+(?:so\s+)?{_TIRED_WORD}"
    rf"|müdigkeit\b[^.!?\n]{{0,40}}?\b{_SINCE_DAYS}"
    rf"|{_TIRED_WORD}\b[^.!?\n]{{0,20}}?\b(?:for|all)\s+(?:a\s+|the\s+|this\s+)?(?:whole\s+)?"
    r"(?:week|weeks|days|few\s+days|several\s+days)"
    rf"|(?:always|constantly|permanently)\s+(?:so\s+)?{_TIRED_WORD}"
    r")\b",
    re.IGNORECASE,
)
# "Nicht mehr müde" is not tired, and a flat tyre or a broken derailleur is not
# the athlete ("Das Schaltwerk ist seit einer Woche kaputt"): the sentence has to
# be about themselves.
_NOT_TIRED = re.compile(
    rf"\b(?:not|no\s+longer|never|nicht|nie|kein\w*)\s+(?:mehr\s+|so\s+|more\s+)?{_TIRED_WORD}"
    r"|\b(?:\w*reifen|schlauch|tires?|tyres?|tubes?)\b",
    re.IGNORECASE,
)
# The athlete has to be the one who is tired, in the same clause: "Ich bin seit
# Tagen platt", "Meine Beine sind seit Tagen kaputt", "I've been tired all week".
# An "ich" elsewhere is not enough: "Mein Rad ist seit Tagen kaputt und ich weiß
# nicht weiter", "Mein Sohn ist seit Tagen müde und ich mache mir Sorgen".
_SELF_SUBJECT = re.compile(
    # The apostrophe is required: a bare "im" is German ("Mein Rad im Keller …").
    # ``_statements`` has already turned a curly one into "'".
    r"(?:\b(?:ich\s+bin|bin\s+ich|fühle?\s+(?:ich\s+)?mich|meine\s+beine|i'm|i\s+am"
    r"|i've\s+been|i\s+have\s+been|i\s+feel|my\s+legs)|^bin)\b"
    rf"[^.!?,;\n]{{0,40}}?\b{_TIRED_WORD}"
    r"|\bmeine\s+müdigkeit\b|\bmüdigkeit\b[^.!?,;\n]{0,30}?\bbei\s+mir\b",
    re.IGNORECASE,
)
# A day with less to give. A party or a late night costs the day after, the
# others cost the day they happen on.
_REDUCED_NEXT_DAY = re.compile(
    r"\b(?:party|feier|geburtstagsfeier|late\s+night|lange\s+nacht)\b", re.IGNORECASE
)
_REDUCED_SAME_DAY = re.compile(
    r"\b(?:"
    r"long\s+(?:day|shift)\s+at\s+work|\d{2}\s*-?\s*h(?:our)?\s+(?:work\s*)?(?:day|shift)"
    r"|langer?\s+(?:arbeitstag|bürotag|buerotag)|\d{2}\s*-?\s*(?:h|stunden)\s*-?\s*(?:tag|schicht)"
    r"|slept\s+(?:badly|poorly)|barely\s+slept|(?:schlecht|kaum)\s+geschlafen"
    r")\b",
    re.IGNORECASE,
)
_YESTERDAY = re.compile(
    r"\b(?:yesterday|last\s+night|gestern|letzte\s+nacht)\b", re.IGNORECASE
)
_UNTIL = re.compile(
    r"\b(?:until|till|bis)\s+(?:(?:on|zum|am)\s+)?("
    + "|".join(WEEKDAYS)
    + r"|tomorrow|morgen)\b",
    re.IGNORECASE,
)
# The prefix is required: "I ride 5 days a week" is not an illness end. Each
# language's count words go with its own units (review of #927).
_FOR_DAYS = re.compile(
    r"\b(?:for\s+(?:the\s+next\s+)?|next\s+)(\d{1,2}|one|two|three|four)\s+(days?|weeks?)\b"
    r"|\b(?:für\s+(?:die\s+nächsten\s+)?|die\s+nächsten\s+|noch\s+)"
    r"(\d{1,2}|einen|eine|zwei|drei|vier)\s+(tage?|wochen?)\b",
    re.IGNORECASE,
)
# What makes a duration no time left ill (review of #927). With four weeks
# allowed, each misread held intensity back for up to a month.
# A countdown: "noch 3 Wochen bis Weihnachten". "Bis ich wieder fit bin" is the
# illness's own end. "To" is left out: "rest for 3 days to recover" is one too.
_COUNTDOWN_AFTER = re.compile(
    r"\s+(?:bis|until|till|before|vor)\b(?!\s+(?:ich|i)\b)", re.IGNORECASE
)
# An event in the duration's clause: "my race is in the next 2 weeks".
_EVENT_WORD = re.compile(
    r"\b(?:race|rennen|wettkampf|competition|event|marathon|triathlon|gran\s*fondo"
    r"|urlaub|holiday|vacation|trip|reise)\b",
    re.IGNORECASE,
)
# Time already past, just before it: "I've been training for 3 weeks", "I've
# had it for 3 days", "Ich war für 2 Wochen weg".
_PAST_BEFORE = re.compile(
    r"\b(?:been|had|was|were|war|waren|hatte|hatten|gewesen)\s+(?:[\w']+\s+){0,3}$",
    re.IGNORECASE,
)
# A stated illness may run longer than the cap on an open one: "ill for 14
# days" became ten (ai-trainer-ops#115). Four weeks is where it stops being a
# training question.
MAX_STATED_ILLNESS_DAYS = 28
_NUMBER_WORDS = {
    "one": 1,
    "einen": 1,
    "eine": 1,
    "einem": 1,
    "einer": 1,
    "two": 2,
    "zwei": 2,
    "three": 3,
    "drei": 3,
    "four": 4,
    "vier": 4,
}
# Time already ill, not time left: "I've been sick for 3 days", "seit 2 Wochen
# krank". It has to be the illness's time: "I've been training for 3 days, now
# I'm sick" started today (review of #927).
_ILL_NOW_WORD = r"(?:sick|ill(?!-)|unwell|krank|erkältet|erkaeltet)"
_ELAPSED = re.compile(
    rf"\bbeen\s+(?:\w+\s+){{0,2}}?{_ILL_NOW_WORD}\s+(?:\w+\s+){{0,2}}?"
    r"for\s+(\d{1,2}|one|two|three|four)\s+(days?|weeks?)\b"
    r"|\bseit\s+(\d{1,2}|einem|einer|zwei|drei|vier)\s+(tag(?:en)?|wochen?)\s+(?:\w+\s+){0,3}?"
    rf"{_ILL_NOW_WORD}"
    rf"|{_ILL_NOW_WORD}\s+(?:\w+\s+){{0,2}}?seit\s+(\d{{1,2}}|einem|einer|zwei|drei|vier)"
    r"\s+(tag(?:en)?|wochen?)\b",
    re.IGNORECASE,
)
_SINCE_DAY_BEFORE = re.compile(
    r"\b(?:seit\s+vorgestern|since\s+the\s+day\s+before\s+yesterday)\b", re.IGNORECASE
)
_SINCE_LAST_WEEK = re.compile(
    r"\b(?:seit\s+(?:der\s+)?(?:letzte|vorige)[rn]?\s+woche|since\s+last\s+week)\b",
    re.IGNORECASE,
)
_SINCE_YESTERDAY = re.compile(
    r"\b(?:seit\s+gestern|since\s+(?:yesterday|last\s+night))\b", re.IGNORECASE
)
# A clause that is the illness's "since": "Since yesterday, I'm sick", "Ich bin
# krank, schon seit gestern".
_LEADS_WITH_SINCE = re.compile(
    r"\s*(?:(?:schon|erst|already)\s+)?(?:seit|since)\b", re.IGNORECASE
)
_CLAUSE_MARK = re.compile(r"[,;]")
# "If I get a fever", "I hope I don't get the flu": not ill now.
_HYPOTHETICAL = re.compile(
    r"\b(?:if|in\s+case|hope|hoping|might|may|could|falls|wenn|hoffe|hoffentlich|vielleicht)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")


@dataclass(frozen=True, slots=True)
class StatedState:
    kind: str
    starts_on: date
    ends_on: date | None
    # When the athlete last said it; an open illness expires from here.
    said_on: date | None = None


# Where a question's asking clause starts: "Ich bin krank, kann ich morgen
# fahren?" states the illness before it asks (review of #1284).
# A clause that opens as a question: an auxiliary or a question word first.
_ASKS = re.compile(
    r"(?:do|does|did|can|could|should|would|will|am|is|are|was|were|have|has|had|may"
    r"|might|must|shall|what|why|how|when|where|who|which"
    r"|habe?|hab|hast|hat|bin|bist|ist|sind|war|warst|kann|kannst|könnte|soll|sollte"
    r"|darf|muss|wird|werde|hätte|wäre|hatte|hattest|wurde|würde|dürfte|müsste|musste"
    r"|konnte|durfte|was|warum|wieso|weshalb|wie|wann|wo|wer|welche\w*)"
    r"\s+(?:ich|i|du|you|es|it|das|that|mein\w*|my|man|wir|we)\b",
    re.IGNORECASE,
)
_ASKING_CLAUSE = re.compile(r"[,;]|\s[-–—]\s")


def _statements(message: str) -> list[str]:
    """The message's statements: its sentences that are not questions, and of
    a question what it states before the clause that asks."""
    # "38.5 Fieber" holds a full stop: read before the sentences are cut (#455).
    message = fever_words.plain(message)
    found = []
    for match in _SENTENCE.finditer(message):
        sentence = match.group().strip()
        if not sentence.endswith("?"):
            if sentence:
                found.append(sentence)
            continue
        cuts = [cut.start() for cut in _ASKING_CLAUSE.finditer(sentence)]
        head = sentence[: cuts[-1]].strip() if cuts else ""
        # "Do I have the flu, or is it a cold?", "Habe ich Fieber, oder …?":
        # the head asks too (review of #1284).
        if head and not _ASKS.match(head):
            found.append(head)
    return found


def _count(word: str) -> int | None:
    """A number the patterns allow, or None for a word the list does not know."""
    return int(word) if word.isdigit() else _NUMBER_WORDS.get(word.lower())


def _days(count: str, unit: str) -> int | None:
    """``count`` days or weeks, in days."""
    number = _count(count)
    if number is not None and unit.lower().startswith(("week", "woche")):
        return number * 7
    return number


def _clause_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    """Where the comma- or semicolon-delimited clause around ``text[start:end]`` lies."""
    left = max(text.rfind(",", 0, start), text.rfind(";", 0, start)) + 1
    ends = [i for i in (text.find(",", end), text.find(";", end)) if i >= 0]
    return left, min(ends, default=len(text))


def _stated_days(text: str) -> int | None:
    """The days left ill that ``text`` states: no countdown, no time past, and
    no more than ``MAX_STATED_ILLNESS_DAYS``. A duration that fails one of these
    leaves the next one in the sentence to be read (review of #927)."""
    for match in _FOR_DAYS.finditer(text):
        left, right = _clause_bounds(text, match.start(), match.end())
        if (
            _COUNTDOWN_AFTER.match(text, match.end())
            or _EVENT_WORD.search(text, left, right)
            or _PAST_BEFORE.search(text, left, match.start())
        ):
            continue
        days = _days(*(group for group in match.groups() if group))
        if days is not None and 0 < days <= MAX_STATED_ILLNESS_DAYS:
            return days
    return None


def _illness_end(sentence: str, today: date) -> date | None:
    until = _UNTIL.search(sentence)
    if until:
        word = until.group(1).lower()
        if word in ("tomorrow", "morgen"):
            return today + timedelta(days=1)
        return _next_weekday(today, WEEKDAYS[word])
    # Time already ill is no time left; a remainder said beside it still is:
    # "Ich bin seit 3 Tagen krank, noch 2 Tage".
    days = _stated_days(_ELAPSED.sub(" ", sentence))
    return None if days is None else today + timedelta(days=days - 1)


def _illness_context(sentence: str, illness: re.Match[str]) -> str:
    """The clause that names the illness, with a "since …" clause beside it.

    In "I'm sick, I haven't run since yesterday" the date is the running's
    (review of #927).
    """
    clauses = _CLAUSE_MARK.split(sentence)
    at = len(_CLAUSE_MARK.findall(sentence, 0, illness.start()))
    beside = [
        clauses[i]
        for i in (at - 1, at + 1)
        if 0 <= i < len(clauses) and _LEADS_WITH_SINCE.match(clauses[i])
    ]
    return ", ".join([clauses[at], *beside])


def _illness_start(sentence: str, today: date, illness: re.Match[str]) -> date:
    """The day an illness began, when the sentence says (ai-trainer-ops#115).

    "Ich bin seit gestern krank" was stored as starting today. An open illness
    expires from the day it was last said (``said_on``), so an early start
    shortens nothing: "sick for 14 days" starts 14 days back (review of #927).
    """
    context = _illness_context(sentence, illness)
    # Some day of it: a week back is the middle of what it can mean.
    if _SINCE_LAST_WEEK.search(context):
        return today - timedelta(days=7)
    if _SINCE_DAY_BEFORE.search(context):
        return today - timedelta(days=2)
    if _SINCE_YESTERDAY.search(context):
        return today - timedelta(days=1)
    elapsed = _ELAPSED.search(sentence)
    if elapsed:
        days = _days(*(group for group in elapsed.groups() if group))
        if days:
            return today - timedelta(days=days)
    return today


# Below the neck: fever, flu, a stomach bug, body aches, the chest. Not when
# denied ("kein Fieber", "no fever") in the words just before. "Flu" as a
# word: "Flug" made a cold before a flight a fever (ai-trainer-ops#391).
_SYSTEMIC = re.compile(
    r"\b(?:fieber(?!frei)\w*|fever(?!-?free)\w*|febrile|grippe|influenza|flu\b|covid\w*|corona"
    r"|magen-?darm\w*|gliederschmerz\w*|body\s*aches?|bronchitis"
    r"|(?:chest|lung)\s+infection|(?:brust|lungen)\w*infekt\w*"
    r"|lungenentzündung|pneumonia|3[89](?:[.,]\d)?\s*(?:°|grad\b))",
    re.IGNORECASE,
)
# Within the clause only: in "Not great, fever since Monday" the "not" is
# about something else (review of #1248).
_DENIED = re.compile(
    r"\b(?:kein\w*|ohne|no|not|without)\b(?:[^\S\n]+\w+){0,2}[^\S\n]*$",
    re.IGNORECASE,
)
# A fever word about someone or something else: "Meine Frau hat die Grippe",
# "I skipped my flu shot" (review of #1248).
_NOT_MINE = re.compile(
    r"\b(?:frau|mann|partner\w*|freund\w*|kind\w*|sohn|tochter|mutter|vater"
    r"|kolleg\w*|wife|husband|kids?|children|son|daughter|mother|father|colleague\w*"
    r"|impf\w*|shot|jab|vaccin\w*)\b",
    re.IGNORECASE,
)
# …unless the athlete says it is theirs: "Mein Mann hat mich angesteckt, ich
# habe Fieber" (re-review of #1248).
_MY_FEVER = re.compile(
    r"\b(?:ich\s+(?:habe|hab|hatte)\s+(?:\w+\s+){0,2}(?:fieber|grippe)"
    r"|i(?:\s+(?:have|had|got)|'ve\s+got)\s+(?:\w+\s+){0,2}(?:fever|flu|temperature)"
    r"(?!\s+(?:shot|jab|vaccin\w*)))",
    re.IGNORECASE,
)


def _systemic(sentence: str) -> bool:
    for match in _SYSTEMIC.finditer(sentence):
        if not _DENIED.search(sentence[max(0, match.start() - 30) : match.start()]):
            return True
    return False


def _with_fever(illness: str, message: str) -> bool:
    """The illness sentence names fever, or another sentence does that is about
    the athlete: "Ich bin krank. Fieber seit gestern." but not "Ich bin
    erkältet. Meine Frau hat die Grippe."."""
    if _systemic(illness):
        return True
    return any(
        _systemic(sentence)
        and (not _NOT_MINE.search(sentence) or _MY_FEVER.search(sentence))
        for sentence in _statements(message)
        if sentence != illness
    )


# A body part, for pain in one place (review of 2026-11-01, A6; the calf, the
# shin, the ankle, the foot, the shoulder and the neck since ai-trainer-ops#342,
# where a local complaint is told apart from general fatigue).
_BODY = (
    r"(?:knie\w*|knee|knees|rücken|ruecken|back|hüfte|huefte|hip|achilles\w*|ferse|sehne"
    r"|wade|waden|calf|calves|schienbein\w*|shins?|knöchel|knoechel|sprunggelenk\w*"
    r"|ankles?|fuß|fuss|füße|fuesse|foot|feet|schulter\w*|shoulders?|nacken|neck"
    r"|handgelenk\w*|wrists?|leiste|groin)"
)
_HURTS = (
    r"(?:tut|tun|schmerzt|schmerzen|zwickt|zwicken|meldet\s+sich|hurts?|hurting|aches?"
    r"|aching|is\s+(?:sore|painful|hurting|playing\s+up)|has\s+been\s+(?:sore|hurting|aching)"
    r"|feels?\s+sore|is\s+(?:\w+\s+)?sore"
    # Tight, irritated or troubling in one place: "die Wade ist verhärtet",
    # "my calf is tight", "das Knie macht Probleme" (ai-trainer-ops#342).
    r"|(?:ist|sind|fühlt\s+sich|is|are|feels?)\s+(?:\w+\s+)?"
    r"(?:verhärtet|verhaertet|verspannt|gereizt|geschwollen|tight|stiff|swollen)"
    r"|macht\s+(?:\w+\s+)?(?:probleme|ärger|aerger|zicken))"
)
_PAIN = re.compile(
    r"\b(?:"
    r"(?:knie|rücken|ruecken|hüft|hueft|achillessehnen?|fersen|sehnen|waden|schienbein"
    r"|fuß|fuss|schulter|nacken|leisten)schmerz\w*"
    # "Das Knie tut weh", "Die Wade zwickt": an article as well as "mein".
    r"|(?:mein|meine|meinem|meinen|my|das|der|die|dem|den)\s+(?:\w+\s+)?"
    + _BODY
    + r"\s+(?:\w+\s+){0,3}?"
    + _HURTS
    # The body part first: "Knie macht Probleme", "Wade zwickt".
    + r"|^"
    + _BODY
    + r"\s+(?:\w+\s+){0,2}?"
    + _HURTS
    + r"|(?:knee|back|hip|achilles|tendon|calf|shin|ankle|foot|shoulder|neck)\s+pain"
    # "sore knee", "a tight calf".
    r"|(?:sore|tight|painful|stiff|swollen)\s+(?:left\s+|right\s+)?"
    + _BODY
    + r"|pain\s+in\s+(?:my|the)\s+(?:\w+\s+)?"
    + _BODY
    + r"|(?:schmerzen|zwickt|zieht|sticht|schmerzt|tut\s+weh)\s+(?:es\s+)?(?:\w+\s+)?"
    r"(?:im|in\s+der|in\s+den|am|an\s+der)\s+(?:\w+\s+)?"
    + _BODY
    + r"|(?:mir\s+tut|tut\s+mir)\s+(?:das|der|die|mein\w*)\s+"
    + _BODY
    + r"\s+weh"
    + r"|probleme?\s+mit\s+(?:dem|der|meinem|meiner|den|meinen)\s+(?:\w+\s+)?"
    + _BODY
    + r"|(?:trouble|problems?|issues?)\s+with\s+my\s+(?:\w+\s+)?"
    + _BODY
    + r")\b",
    re.IGNORECASE,
)
# "Keine Knieschmerzen mehr", "no knee pain", "mein Knie tut nicht mehr weh".
_NO_PAIN = re.compile(
    # Not across a "but": "No issues but my knee hurts" (review of #1460).
    r"\b(?:kein\w*|no|not|nicht|nie|never|ohne|without)\b"
    r"(?:(?!\b(?:but|aber|sondern|doch|however)\b)[^.!?,;\n]){0,25}"
    r"(?:schmerz|pain|weh|hurt|sore|ache|zwick|verhärtet|verhaertet|verspannt|gereizt"
    r"|geschwollen|tight|stiff|swollen)"
    # "Keine Probleme mit dem Knie", but not the small talk of "No problem, my
    # knee hurts" (review of #1460): the problem has to be with something.
    r"|\b(?:kein\w*|no|not|nicht|never|ohne|without)\s+(?:\w+\s+)?"
    r"(?:probleme?|problems?|trouble|issues?)\s+(?:mehr\s+)?(?:mit|with|im|am|in)\b"
    r"|(?:schmerz\w*|pain)\s+(?:ist\s+|is\s+)?(?:weg|gone|vorbei|over)"
    # "My knee hurts no more", "doesn't hurt any longer" (review of #1460).
    # "No more than usual" compares, it does not deny.
    r"|\b(?:hurts?|aches?|pains?)\s+no\s+(?:more|longer)\b(?!\s+than)",
    re.IGNORECASE,
)
_NOT_MY_PAIN = re.compile(
    r"\b(?:frau|mann|partner\w*|freund\w*|kind\w*|sohn|tochter|mutter|vater"
    r"|wife|husband|kids?|son|daughter|mother|father|friend|colleague\w*|kolleg\w*)"
    # "My wife has a tight calf": up to three words between (ai-trainer-ops#342).
    r"(?:'s)?\s+(?:\w+\s+){0,3}?(?:" + _BODY[3:-1] + r")",
    re.IGNORECASE,
)


def denies_pain(message: str) -> bool:
    """A statement in ``message`` says a pain is gone or not there: "Das Knie
    tut nicht mehr weh", "no knee pain" (ai-trainer-ops#342)."""
    return any(_NO_PAIN.search(sentence) for sentence in _statements(message))


# Where a clause ends for a denial of pain: a comma, a semicolon or a "but"
# ("No problem with the plan, my knee hurts", "No pain but my knee hurts",
# review of #1460).
_CLAUSE_BREAK = re.compile(r"[,;]|\b(?:but|aber|sondern|doch|however)\b", re.IGNORECASE)


def _pain_clause(sentence: str, start: int, end: int) -> tuple[int, int]:
    """The clause around ``sentence[start:end]``, cut at ``_CLAUSE_BREAK``."""
    left = max((m.end() for m in _CLAUSE_BREAK.finditer(sentence, 0, start)), default=0)
    right = next(
        (m.start() for m in _CLAUSE_BREAK.finditer(sentence, end)), len(sentence)
    )
    return left, right


def says_pain(sentence: str) -> bool:
    """The sentence states pain in a knee, the back or another joint as the
    athlete's own, now (review of 2026-11-01, A6). A denial counts in the
    clause that holds the pain, not in another (review of #1460)."""
    for match in _PAIN.finditer(sentence):
        left, right = _pain_clause(sentence, match.start(), match.end())
        if (
            not _NO_PAIN.search(sentence[left:right])
            and not _NOT_MY_PAIN.search(sentence)
            and not _HYPOTHETICAL.search(sentence, 0, match.start())
        ):
            return True
    return False


_A_TEST = re.compile(r"tested|getestet|positiv", re.IGNORECASE)

# Glandular fever by its names (ai-trainer-ops#387). "Pfeiffer" alone is also a
# surname ("Ich habe Pfeiffer angerufen", "Michelle Pfeiffer"), and "mono" is
# also sound or a bike part: both only after a verb that has an illness, and not
# before a participle that does something with a person. "EBV" and the names of
# the illness itself count on their own. A test, a shot or a vaccine is none.
_PARTICIPLE_AFTER = r"(?!\s+(?:\w+\s+){0,2}(?:ge\w+t|ge\w+en|an\w*en|\w+iert)\b)"
_MONO = re.compile(
    r"\b(?:"
    r"pfeiffer['-]?sch\w*(?:\s+drüsenfieber)?|(?:pfeiffer[\s-]+)?drüsenfieber|druesenfieber"
    r"|mononu(?:kleose|cleosis)|glandular\s+fever|epstein[\s-]+barr(?:[\s-]+virus)?"
    r"|ebv(?:[\s-]+infe\w*)?"
    r"|(?:habe?|hab|hat|hatte|verdacht\s+auf|erkrankt\s+an)\s+(?:\w+\s+){0,3}?pfeiffer"
    + _PARTICIPLE_AFTER
    + r"|pfeiffer[\s-]+(?:diagnose|diagnostiziert|positiv|bestätigt)"
    r"|(?:sagt|meint|vermutet|tippt\s+auf)\s+(?:es\s+ist\s+|es\s+sei\s+)?pfeiffer"
    r"|(?:have|has|had|got|caught|diagnosed\s+with)\s+mono"
    r"(?!\s+(?:speakers?|audio|sound|track|mode|setup|chainring|bike|frame))"
    r"|mono\s+(?:diagnosis|infection)"
    r")\b" + _NOT_THE_ILLNESS,
    re.IGNORECASE,
)
# "Der Pfeiffer-Test war negativ", "mono was ruled out".
_MONO_RULED_OUT = re.compile(
    r"\b(?:negativ\w*|ausgeschlossen|ruled\s+out|nicht\s+bestätigt|not\s+confirmed)\b",
    re.IGNORECASE,
)
# When it began, if said: "seit gestern", "seit 2 Wochen", "for 10 days",
# "vor einer Woche", "a week ago".
_MONO_SINCE = re.compile(
    r"\b(?:seit|for|vor)\s+(\d{1,2}|einem|einer|eine|one|a|two|three|four|zwei|drei|vier)"
    r"\s+(tag(?:e|en)?|days?|wochen?|weeks?)\b"
    r"|\b(\d{1,2}|one|a|two|three|four)\s+(days?|weeks?)\s+ago\b",
    re.IGNORECASE,
)


def _mono_start(sentence: str, today: date) -> date:
    """The first day of glandular fever as the sentence says, today if not; at
    most ``MONO_HOLD_DAYS`` back."""
    if _SINCE_DAY_BEFORE.search(sentence):
        return today - timedelta(days=2)
    if _SINCE_YESTERDAY.search(sentence):
        return today - timedelta(days=1)
    match = _MONO_SINCE.search(sentence)
    if match:
        count, unit = (group for group in match.groups() if group)
        days = _days("one" if count.lower() == "a" else count, unit)
        if days:
            return today - timedelta(days=min(days, MONO_HOLD_DAYS))
    return today


# Glandular fever named at all, for a doctor's word on it: "Mein Arzt sagt,
# Pfeiffer ist durch, ich darf wieder" (review of #1434).
_MONO_NAMED = re.compile(
    r"\b(?:pfeiffer\w*|\w*drüsenfieber|druesenfieber|mononu\w+|glandular\s+fever"
    r"|mono|ebv|epstein[\s-]+barr)\b",
    re.IGNORECASE,
)


def names_mono(message: str) -> bool:
    """Whether ``message`` names glandular fever, in whatever words."""
    return bool(_MONO_NAMED.search(message))


def says_mono(sentence: str) -> re.Match[str] | None:
    """Glandular fever named in ``sentence`` as the athlete's own, now or
    recently: not denied, not ruled out, not someone else's, not a
    hypothetical, not long ago (ai-trainer-ops#387)."""
    for match in _MONO.finditer(sentence):
        before = sentence[: match.start()]
        if (
            _DENIED.search(before[-30:])
            or _NEGATION.search(match.group())
            or _MONO_RULED_OUT.search(
                sentence, *_clause_bounds(sentence, *match.span())
            )
        ):
            continue
        # "Meine Tochter hat Pfeiffer", "Pfeiffer bei meinem Sohn": theirs.
        if _SOMEONE.search(sentence) and not _FIRST_PERSON.search(sentence):
            continue
        if _SOMEONE.search(before) and not _FIRST_PERSON.search(
            sentence[: match.end()]
        ):
            continue
        if _HYPOTHETICAL.search(before) or _LONG_AGO.search(sentence):
            continue
        return match
    return None


# A cold in the words people use for one, with no "ich bin" or "ich habe"
# before it (ai-trainer-ops#391, C7): "Halsschmerzen und laufende Nase", "Nase
# noch verstopft", "die Erkältung ist nicht besser geworden", "Kratzen im
# Hals", "coming down with something". Each captured nothing, and neither the
# illness hold nor the return window applied. Above the neck, so the mildest
# illness: ``_with_fever`` still makes one with fever a fever. Guarded clause by
# clause in ``_symptom``.
_SYMPTOM = re.compile(
    r"\b(?:"
    r"hals(?:schmerz\w*|weh|kratzen)|schnupfen|husten|reizhusten"
    r"|(?:laufende|verstopfte|rinnende|zue)\s+nase"
    r"|nase\s+(?:\w+\s+){0,3}?(?:läuft|lauft|verstopft|zu|dicht)"
    r"|kratz\w*\s+(?:\w+\s+){0,2}?(?:im|in\s+der)\s+hals"
    r"|hals\s+(?:\w+\s+){0,2}?(?:kratzt|brennt|tut\s+weh)"
    r"|(?:leicht|etwas|bisschen|ziemlich|stark|total|richtig)\s+erkältet"
    r"|fühle?\s+mich\s+(?:\w+\s+){0,2}?(?:erkältet|angeschlagen)"
    r"|(?:bin|etwas|leicht|bisschen|ziemlich|noch|gesundheitlich)\s+(?:\w+\s+)?angeschlagen"
    r"|kränkl\w*|kränkel\w*|kraenkel\w*"
    r"|(?:(?:es|da)\s+bahnt\s+sich\s+(?:bei\s+mir\s+)?|bei\s+mir\s+bahnt\s+sich\s+)"
    r"(?:was|etwas|eine\s+erkältung|ein\s+infekt|eine\s+grippe)\s+an"
    r"|(?:meine?|die|der)\s+erkältung"
    r"|(?:sore|scratchy|tickly)\s+throat|throat\s+is\s+(?:\w+\s+)?(?:scratchy|sore)"
    r"|(?:runny|stuffy|blocked|stuffed[\s-]up)\s+nose"
    r"|nose\s+is\s+(?:\w+\s+)?(?:running|blocked|stuffed|stuffy)"
    r"|coming\s+down\s+with"
    r"|(?:feel|feeling)\s+(?:a|the)\s+(?:cold|flu)\s+coming"
    r")\b",
    re.IGNORECASE,
)
# Where a symptom's clause starts: "Ich hoffe, ich werde nicht krank, der Hals
# kratzt schon" fears in one clause and states in the next.
_SYMPTOM_CLAUSE = re.compile(r"[,;:]|\s[-–—]\s")
# Denied, or something to prevent: "keine Halsschmerzen", "no runny nose",
# "was hilft gegen Schnupfen". One word between at most: "nicht gut mit
# Halsschmerzen" is no denial.
_SYMPTOM_DENIED = re.compile(
    r"\b(?:kein\w*|nicht|nie|ohne|no|not|never|without|gegen|against|prevent\w*"
    r"|avoid\w*)\b(?:[^\S\n]+\w+)?[^\S\n]*$",
    re.IGNORECASE,
)
# Over, said in its own clause: "die Halsschmerzen sind weg".
_SYMPTOM_GONE = re.compile(
    r"\s+(?:(?:ist|sind|is|are|has|have)\s+)?(?:\w+\s+){0,2}?"
    r"(?:weg|vorbei|überstanden|ueberstanden|abgeklungen|gone|over|cleared\s+up)\b",
    re.IGNORECASE,
)
# A past clause: "Ich hatte letzte Woche Halsschmerzen" is the past illness's
# (``_HAD_ILLNESS``), not one now.
# English "was" only after a subject: German "was" is "what" or "something"
# ("Halsschmerzen und weiß nicht was ich tun soll", review of #1439).
_SYMPTOM_PAST = re.compile(
    r"\b(?:hatte\w*|had|gehabt|gewesen|war|waren|were)\b"
    r"|\b(?:i|it|that|this|he|she|we|they|you)\s+was\b",
    re.IGNORECASE,
)
# The symptom as the subject of an English "was": "My sore throat was bad".
_SYMPTOM_WAS = re.compile(r"\s+was\b", re.IGNORECASE)
_FIRST_PERSON_ANY = re.compile(r"\b(?:ich|i|mich|mir|me)\b", re.IGNORECASE)


def _symptom(sentence: str) -> re.Match[str] | None:
    """A cold's symptom in ``sentence`` as the athlete's own, now: not denied
    or gone, not something to prevent, not someone else's, not a fear or an
    "if", not past (ai-trainer-ops#391)."""
    for match in _SYMPTOM.finditer(sentence):
        cuts = [0, *(m.end() for m in _SYMPTOM_CLAUSE.finditer(sentence))]
        left = max(cut for cut in cuts if cut <= match.start())
        ends = [m.start() for m in _SYMPTOM_CLAUSE.finditer(sentence, match.end())]
        right = min(ends, default=len(sentence))
        clause = sentence[left:right]
        before = sentence[left : match.start()]
        # The clause around the symptom: "da bahnt sich was an" is no past.
        around = before + " " + sentence[match.end() : right]
        gone = _SYMPTOM_GONE.match(sentence, match.end())
        if (
            _SYMPTOM_DENIED.search(before)
            or _NEGATION.search(match.group())
            or (gone and not _NEGATION.search(gone.group()))
            or _HYPOTHETICAL.search(before)
            or _SYMPTOM_PAST.search(around)
            or _SYMPTOM_WAS.match(sentence, match.end())
            or _LONG_AGO.search(sentence)
        ):
            continue
        # "Meine Frau hat Schnupfen, ich hoffe, ich stecke mich nicht an".
        if _SOMEONE.search(sentence, 0, match.start()) and not _FIRST_PERSON_ANY.search(
            clause
        ):
            continue
        return match
    return None


def _illness_in(sentence: str, *, alone: bool = True) -> re.Match[str] | None:
    """Where ``sentence`` says the athlete is ill now: in the words an illness
    is said with, as a fever (ai-trainer-ops#455), else as a cold's symptom
    (ai-trainer-ops#391). ``alone``: the message names nobody else."""
    match = _ILL.search(sentence)
    if (
        match
        and not _NOT_ILL.search(sentence)
        and not _HYPOTHETICAL.search(sentence, 0, match.start())
        # "I tested positive for covid in 2021" (review of #1284).
        and not (_A_TEST.search(match.group()) and _LONG_AGO.search(sentence))
        and not fever_words.not_had(sentence, match)
    ):
        return match
    return fever_words.own_fever(sentence, alone=alone) or _symptom(sentence)


def may_be_own_illness(message: str) -> bool:
    """Whether ``message`` can report an illness of the athlete's own now, for
    the model's reading of it (ai-trainer-ops#391, review of #1439): not when
    every statement in it is a fear or an "if" ("Falls ich krank werde, was
    dann?"), and not when it names someone else and never the athlete ("Meine
    Frau ist krank")."""
    statements = _statements(message)
    if statements and all(_HYPOTHETICAL.search(s) for s in statements):
        return False
    return not (_SOMEONE.search(message) and not _FIRST_PERSON_ANY.search(message))


def extract_states(message: str, today: date) -> list[StatedState]:
    """The states the athlete states in ``message``: at most one illness, at most
    one tiredness that has lasted days, any reduced days."""
    found: list[StatedState] = []
    ill = False
    tired = False
    alone = not fever_words.names_someone(message)
    for sentence in _statements(message):
        match = None if ill else _illness_in(sentence, alone=alone)
        if match:
            ill = True
            found.append(
                StatedState(
                    KIND_FEVER if _with_fever(sentence, message) else KIND_ILL,
                    _illness_start(sentence, today, match),
                    _illness_end(sentence, today),
                )
            )
            continue
        match = _TIRED.search(sentence)
        if (
            not tired
            and match
            and _SELF_SUBJECT.search(sentence)
            and not _NOT_TIRED.search(sentence)
            and not _HYPOTHETICAL.search(sentence, 0, match.start())
        ):
            # Its easy days cover what a bad night in the same sentence costs.
            tired = True
            end = today + timedelta(days=TIRED_EASY_DAYS - 1)
            found.append(StatedState(KIND_TIRED, today, end))
            continue
        # "Party on Saturday" costs Sunday; "late night yesterday" costs today.
        shift = (
            1
            if _REDUCED_NEXT_DAY.search(sentence) and not _YESTERDAY.search(sentence)
            else 0
        )
        if not (
            _REDUCED_NEXT_DAY.search(sentence) or _REDUCED_SAME_DAY.search(sentence)
        ):
            continue
        named = [
            date.fromisoformat(iso) for iso, _ in _target_dates(sentence.lower(), today)
        ]
        for day in named or [today]:
            costs = day + timedelta(days=shift)
            found.append(StatedState(KIND_REDUCED, costs, costs))
    if any(says_pain(sentence) for sentence in _statements(message)):
        found.append(StatedState(KIND_INJURY, today, None))
    for sentence in _statements(message):
        if says_mono(sentence):
            found.append(StatedState(KIND_MONO, _mono_start(sentence, today), None))
            break
    if not ill:
        past = _recent_past_illness(message, today)
        if past is not None:
            found.insert(0, past)
    return found


# A past illness, said as one: "Ich war eine Woche krank", "I had the flu last
# week", "Ich hatte Corona", "Grippe gehabt" (review of 2026-11-01, A4). The
# comeback's first message is exactly this, and without a state no return prior
# and no writer guard applied.
_PAST_SYMPTOM = (
    r"(?:fieber|grippe|erkältung|erkaeltung|corona|covid|infekt\w*|magen-darm|bronchitis"
    r"|schnupfen|halsweh|halsschmerzen|husten|lungenentzündung)"
)
# "ill-prepared" is no illness, as in the present (review of #1284).
_PAST_ILL_WORD = r"(?:sick|ill(?!-)|unwell|krank|erkältet|erkaeltet)"
# When, between the verb and the illness: "Ich hatte letzte Woche eine Grippe",
# "Ich war letzte Woche mit Grippe krank" (the model runs of ops#338).
_PAST_WHEN = (
    r"(?:(?:(?:letzte|vorige|vergangene)[nmrs]?\s+woche|last\s+week|gestern|vorgestern"
    r"|yesterday|am\s+wochenende|over\s+the\s+weekend"
    r"|vor\s+(?:\w+\s+)?(?:tag(?:en)?|woche(?:n)?)|\w+\s+days\s+ago|a\s+week\s+ago)\s+)?"
)
_WAS_ILL = re.compile(
    rf"\b(?:was|were|war|waren)\s+{_PAST_WHEN}(?:\w+\s+){{0,3}}{_PAST_ILL_WORD}\b",
    re.IGNORECASE,
)
_HAD_ILLNESS = re.compile(
    rf"\b(?:was|were|war|waren)\s+{_PAST_WHEN}(?:\w+\s+){{0,3}}{_PAST_ILL_WORD}\b"
    r"(?!\s+(?:of|and\s+tired)\b)"
    r"|\bi\s+had\s+(?:(?:a|an|the)\s+" + _NOT_NEGATED_WORD + r"?)?"
    r"(?:cold(?!\s+(?:shower|water|weather|ride|start|feet|hands))|flu|fever|covid|corona"
    r"|virus|stomach\s+bug|infection|bronchitis|sore\s+throat|cough|pneumonia)\b"
    + _NOT_THE_ILLNESS
    + r"|\b(?:ich\s+)?hatte\s+"
    + _PAST_WHEN
    + _NOT_NEGATED_WORD
    + r"{0,2}"
    + _PAST_SYMPTOM
    + r"\b"
    + _NOT_THE_ILLNESS
    + r"|\b"
    + _PAST_SYMPTOM
    + r"\s+(?:\w+\s+){0,2}?gehabt\b",
    re.IGNORECASE,
)
_PAST_DENIED = re.compile(
    r"\b(?:kein\w*|nicht|nie|never|not|no)\b(?:[^\S\n]+\w+){0,1}[^\S\n]*$",
    re.IGNORECASE,
)
# Long enough ago that the return is over: "I had covid in 2021", "letztes Jahr",
# "als Kind".
_LONG_AGO = re.compile(
    r"\b(?:last\s+(?:year|month|winter|summer|spring|autumn|fall)"
    r"|(?:letzte|vorige|vergangene)[nmrs]?\s+(?:jahr|monat|winter|sommer|frühling|herbst)"
    r"|vor\s+(?:\w+\s+){0,2}(?:monaten?|jahren?)|(?:months?|years?)\s+ago"
    r"|(?:im|in)\s+(?:januar|februar|märz|april|mai|juni|juli|august|september|oktober"
    r"|november|dezember|january|february|march|may|june|july|october|december)"
    # Not "once", "einmal", "ever": "can I do intervals once I feel fine?"
    # is about the return (review of #1284).
    r"|(?:19|20)\d\d|damals|früher|als\s+kind|as\s+a\s+(?:kid|child))\b",
    re.IGNORECASE,
)
_SOMEONE = re.compile(
    r"\b(?:frau|mann|partner\w*|freund\w*|kind\w*|sohn|tochter|mutter|vater|bruder"
    r"|schwester|kolleg\w*|wife|husband|kids?|children|son|daughter|mother|father"
    r"|brother|sister|friend|colleague\w*)\b",
    re.IGNORECASE,
)
_FIRST_PERSON = re.compile(r"\b(?:ich|i)\b", re.IGNORECASE)
# "I was sick", "ich war eine Woche krank", "war ich krank": the athlete is the
# subject of "was", not just somewhere in the sentence ("I think that climb was
# sick!", review of #1284).
_I_BEFORE = re.compile(
    r"\b(?:i|ich)\s+(?:(?:also|really|actually|auch|wirklich|ja|leider)\s+)?$",
    re.IGNORECASE,
)
_I_AFTER_WAS = re.compile(r"\w+\s+(?:ich|i)\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:kein\w*|nicht|nie|never|not|no)\b", re.IGNORECASE)
# How long it lasted: "eine Woche", "all last week", "3 Tage". Not "vor 2
# Wochen" or "2 weeks ago", which say when.
_PAST_LENGTH = re.compile(
    r"\b(?:(?:all|the\s+whole)\s+(?:of\s+)?(?:last\s+|the\s+|this\s+)?week"
    r"|(?:die\s+)?ganze\s+(?:letzte\s+)?woche"
    # "once a week" is how often, not how long.
    r"|(?<!once\s)(?<!twice\s)(?:eine|a|one)\s+(?:ganze\s+|whole\s+|full\s+)?"
    r"(?:woche|week))\b(?!\s+ago)"
    r"|(?<!vor\s)\b(\d{1,2}|zwei|drei|vier|two|three|four)\s+(tagen?|tage|days?|wochen?|weeks?)\b"
    r"(?!\s+ago)",
    re.IGNORECASE,
)


def _past_length(sentence: str) -> int:
    """How many days the past illness lasted, as the sentence says; one if not."""
    match = _PAST_LENGTH.search(sentence)
    if match is None:
        return 1
    if match.group(1) is None:
        return 7
    days = _days(match.group(1), match.group(2)) or 1
    return min(days, MAX_STATED_ILLNESS_DAYS)


def _had_illness(sentence: str) -> re.Match[str] | None:
    """The athlete's own past illness in ``sentence``: not denied, not
    someone else's, not a hypothetical."""
    for match in _HAD_ILLNESS.finditer(sentence):
        before = sentence[: match.start()]
        if _PAST_DENIED.search(before) or _NEGATION.search(match.group()):
            continue
        mine = _FIRST_PERSON.search(sentence[: match.end()])
        if _SOMEONE.search(before) and not mine:
            continue
        # "was sick" needs the athlete as its subject, or none said: "That
        # climb was sick!" is slang (review of #1284). "War eine Woche krank"
        # leaves the "ich" out.
        if _WAS_ILL.fullmatch(match.group()) and not (
            match.start() == 0
            or _I_BEFORE.search(before)
            or _I_AFTER_WAS.match(match.group())
        ):
            continue
        if _HYPOTHETICAL.search(before):
            continue
        return match
    return None


def _recent_past_illness(message: str, today: date) -> StatedState | None:
    """A past illness recent enough that its return is still ahead: ended
    yesterday, as far as the app can tell. With fever or symptoms below the
    neck, the return is at least as long as the illness (``return_days``)."""
    yesterday = today - timedelta(days=1)
    ended_yesterday = _past_illness_ended_yesterday(message)
    for sentence in _statements(message):
        if _had_illness(sentence) is None:
            continue
        if _LONG_AGO.search(sentence) and not ended_yesterday:
            continue
        kind = KIND_FEVER if _systemic(sentence) else KIND_ILL
        length = _past_length(sentence)
        return StatedState(kind, yesterday - timedelta(days=length - 1), yesterday)
    if ended_yesterday:
        return StatedState(KIND_ILL, yesterday, yesterday)
    return None


def _past_illness_ended_yesterday(message: str) -> bool:
    """A past illness whose end the message puts at yesterday.

    "Bis gestern" has to sit in the illness's own sentence: in "Ich war letzte
    Woche krank. Bis gestern war ich im Urlaub." it ends the holiday. A recovery
    word with "seit gestern" names the end of an illness by itself, so the
    illness may be told in another sentence ("Ich war krank. Seit gestern bin ich
    fieberfrei.").
    """
    sentences = _statements(message)
    if any(_PAST_ILL.search(s) and _ENDED_YESTERDAY.search(s) for s in sentences):
        return True
    return any(_PAST_ILL.search(s) for s in sentences) and any(
        _RECOVERED.search(s) and _SINCE_RECENTLY.search(s) for s in sentences
    )


def _states_an_illness(sentence: str) -> bool:
    """Whether any clause of ``sentence`` says the athlete is ill now.

    Per clause, because "Ich bin nicht krank, aber ich habe Fieber" negates one
    and states the other.
    """
    for clause in re.split(r",|;|\s+(?:aber|but|doch|however)\s+", sentence):
        match = _ILL.search(clause)
        if (
            match
            and not _NOT_ILL.search(clause)
            and not _HYPOTHETICAL.search(clause, 0, match.start())
        ) or (fever_words.own_fever(clause, alone=True) or _symptom(clause)):
            return True
    return False


def says_not_ill(message: str) -> bool:
    """The athlete taking an illness back: it never was (ai-trainer-ops#115).

    Not in a hypothetical sentence ("I hope I'm not sick tomorrow"), and not in
    a message that states an illness too: a take-back deletes the illness.
    """
    sentences = _statements(message)
    if any(_states_an_illness(sentence) for sentence in sentences):
        return False
    return any(
        _NOT_ILL_AT_ALL.search(sentence) and not _HYPOTHETICAL.search(sentence)
        for sentence in sentences
    )


# "Mein Arzt hat grünes Licht gegeben", "der Kardiologe sagt, alles in
# Ordnung", "the doctor cleared me". A doctor's word in the same sentence as an
# all-clear; not a plan to go ("ich gehe morgen zum Arzt") or a question.
_DOCTOR = re.compile(
    r"\b(?:arzt|ärztin|ärzte?|hausarzt|hausärztin|kardiolog\w*|internist\w*"
    # People, not places: "In der Klinik war es voll, aber alles gut" is no
    # all-clear (review of #1253).
    r"|sportmediziner\w*|doc|doctor|gp|cardiologist|physician)\b",
    re.IGNORECASE,
)
_ALL_CLEAR = re.compile(
    r"\b(?:grünes\s+licht|freigegeben|freigabe|entwarnung|alles\s+(?:in\s+ordnung|ok|okay|gut)"
    r"|nichts\s+gefunden|unauffällig|darf\s+wieder|kann\s+wieder|ohne\s+befund"
    r"|cleared|green\s+light|all\s+clear|nothing\s+(?:wrong|found)|(?:is|was|all)\s+fine"
    r"|i'?m\s+fine\s+to|ok(?:ay)?\s+to\s+(?:ride|train)|can\s+(?:ride|train)\s+again)",
    re.IGNORECASE,
)
_NOT_YET = re.compile(
    r"\b(?:noch\s+nicht|nicht|kein\w*|not|no|never|\w+n't|cannot|cant|hoffe\w*|hope\w*"
    r"|wenn|if|ob|whether"
    r"|morgen|tomorrow|nächste\w*|next|termin|appointment|will|werde?)\b",
    re.IGNORECASE,
)


def says_cleared(message: str) -> bool:
    """The athlete says a doctor has checked the warning sign and cleared them."""
    return any(
        _DOCTOR.search(sentence)
        and (clear := _ALL_CLEAR.search(sentence))
        and not _NOT_YET.search(sentence[: clear.start()])
        for sentence in _statements(message)
    )


def says_recovered(message: str) -> bool:
    """A statement that the athlete is well again."""
    return any(_RECOVERED.search(sentence) for sentence in _statements(message))


def effective_end(state: StatedState) -> date:
    """The last day a state holds; an open illness lasts ``OPEN_ILLNESS_DAYS`` from its last mention."""
    if state.ends_on is not None:
        return state.ends_on
    said = state.said_on or state.starts_on
    if state.kind == KIND_CLEARANCE:
        return said + timedelta(days=OPEN_CLEARANCE_DAYS - 1)
    if state.kind == KIND_INJURY:
        return said + timedelta(days=OPEN_INJURY_DAYS - 1)
    if state.kind == KIND_MONO:
        # From the first symptoms, not from the last mention: the month is the
        # illness's, and saying it again does not move it.
        return state.starts_on + timedelta(days=MONO_HOLD_DAYS - 1)
    if not is_ill(state.kind):
        return state.starts_on
    return said + timedelta(days=OPEN_ILLNESS_DAYS - 1)


def long_fever(kind: str, starts_on: date, ends_on: date | None) -> bool:
    """A fever that lasted ``LONG_ILLNESS_DAYS`` or more (ai-trainer-ops#387)."""
    return (
        kind == KIND_FEVER
        and ends_on is not None
        and (ends_on - starts_on).days + 1 >= LONG_ILLNESS_DAYS
    )


def return_days(kind: str, starts_on: date, ends_on: date | None) -> int:
    """Easy days after an illness ends. After a fever, at least as many as the
    illness lasted: a week of flu is no 3-day cold (ai-trainer-ops#338). After a
    fever of a week or more, a graded build-up of at least ``LONG_RETURN_DAYS``
    (ai-trainer-ops#387). An illness with no stated end has no known length: the
    usual days (review of #1248)."""
    if kind == KIND_FEVER and ends_on is not None:
        days = max(RETURN_EASY_DAYS, (ends_on - starts_on).days + 1)
        if long_fever(kind, starts_on, ends_on):
            days = max(days, LONG_RETURN_DAYS)
        return days
    return RETURN_EASY_DAYS if is_ill(kind) else 0


def return_window(state: StatedState) -> tuple[date, date]:
    """The first and the last easy day after an illness (ai-trainer-ops#446)."""
    end = effective_end(state)
    back = return_days(state.kind, state.starts_on, state.ends_on)
    return end + timedelta(days=1), end + timedelta(days=back)


def still_relevant(state: StatedState, today: date) -> bool:
    """Whether a state still says anything about the plan from ``today``."""
    end = effective_end(state)
    tail = return_days(state.kind, state.starts_on, state.ends_on)
    return end + timedelta(days=tail) >= today


def label(kind: str, starts_on: date, ends_on: date | None) -> str:
    """How the reply names a captured state."""
    if kind == KIND_CLEARANCE:
        return (
            f"Warning sign on {starts_on.isoformat()}: no training until a doctor "
            "has checked it"
        )
    if kind == KIND_INJURY:
        return f"Pain since {starts_on.isoformat()}: no big-gear or low-cadence work"
    if kind == KIND_MONO:
        until = ends_on or starts_on + timedelta(days=MONO_HOLD_DAYS - 1)
        return (
            f"Glandular fever since {starts_on.isoformat()}: no hard training "
            f"until {until.isoformat()} and a doctor's OK"
        )
    if kind == KIND_FEVER:
        if ends_on is None:
            return f"Ill with fever since {starts_on.isoformat()}: no training"
        return f"Ill with fever until {ends_on.isoformat()}: no training"
    if kind == KIND_ILL:
        if ends_on is None:
            return f"Ill since {starts_on.isoformat()}"
        return f"Ill until {ends_on.isoformat()}"
    if kind == KIND_TIRED:
        return f"Tired for days: easy until {(ends_on or starts_on).isoformat()}"
    return f"Less to give on {starts_on.isoformat()}"


def retracted_label() -> str:
    """How the reply names an illness the athlete took back."""
    return "Not ill: the illness is removed"


def mono_cleared_label() -> str:
    """How the reply names glandular fever a doctor has now cleared."""
    return "Glandular fever cleared by a doctor: build up gradually"


def cleared_label() -> str:
    """How the reply names a warning sign a doctor has now checked."""
    return "Cleared by a doctor: the plan goes on"


def recovered_label(ends_on: date, easy_days: int = RETURN_EASY_DAYS) -> str:
    """How the reply names an illness the athlete just said is over."""
    return (
        f"Well again: easy days until "
        f"{(ends_on + timedelta(days=easy_days)).isoformat()}"
    )
