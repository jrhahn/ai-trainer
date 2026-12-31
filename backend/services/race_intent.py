"""The athlete saying they have no race, as a proposal to confirm (ai-trainer-ops#71).

A race entered at setup stays on the profile until the athlete changes it in
Settings, and for months the coach planned toward one the athlete had said was
off. Clearing it automatically on a chat sentence would delete a real goal on a
false match, so the owner chose a confirm step (#63, Q21): the chat reply offers
to remove the race and the athlete presses the button or not.
"""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta

# One race that will not take place, whatever the athlete calls it and whatever
# stands between: "Das Event am 12. Juni wurde abgesagt", "the gran fondo in May has
# been cancelled" (ai-trainer-ops#432).
_EVENT_WORDS = (
    r"(?:races?|rennen|radrennen|wettkampf|event|veranstaltung|gran\s*fondo|sportive"
    r"|radmarathon|marathon|giro|crit(?:erium)?)"
)
_CALLED_OFF = (
    rf"{_EVENT_WORDS}\b(?:(?!\bnicht\b|\bnot\b|n't)[^!?\n]){{0,60}}?\b(?:abgesagt|f(?:ä|ae)llt\s+(?:\w+\s+){{0,2}}?(?:aus|flach)"
    r"|findet\s+(?:\w+\s+){0,2}?nicht\s+statt|cancell?ed|called\s+off|(?:won'?t|will\s+not)\s+take\s+place)"
)

_NO_RACE = re.compile(
    r"\b(?:"
    r"(?:i\s+have\s+|i've\s+got\s+|there\s+is\s+|there's\s+)?no\s+(?:upcoming\s+|more\s+)?races?(?:\s+planned)?"
    r"|(?:not|no\s+longer)\s+(?:doing|racing|riding)\s+(?:the|that|any)\s+race"
    r"|(?:don'?t|do\s+not)\s+have\s+(?:any\s+)?(?:further\s+|more\s+)?races?(?:\s+events?)?"
    r"|kein(?:e|en)?\s+(?:rennen|wettkampf|wettkämpfe)"
    r"|(?:das\s+)?(?:rennen|race)\s+(?:ist\s+)?(?:abgesagt|gestrichen|vorbei|cancelled|canceled|off|over)"
    rf"|{_CALLED_OFF}"
    # "the goal over the winter" and "goal off-road" are not the goal being gone:
    # over/off/vorbei need the verb, only the unambiguous words may stand alone.
    r"|(?:\w+\s+)?(?:ziel|goal)\s+(?:ist\s+|is\s+)?(?:erst\s+mal\s+|erstmal\s+)?(?:weg|gestrichen|gone|dropped)"
    r"|(?:\w+\s+)?(?:ziel|goal)\s+(?:ist|is)\s+(?:erst\s+mal\s+|erstmal\s+)?(?:vorbei|over|off)"
    r")\b",
    re.IGNORECASE,
)


# "No race pace this week", "no race this weekend": training talk about the
# next days, not the season's race. Clearing deletes calendar races, so these
# must not even propose it.
_NOT_THE_SEASON = re.compile(
    r"\brace\s+(?:pace|day|week|weekend|prep|bike|wheels?|tyres?|tires?)\b"
    r"|\b(?:this|next)\s+(?:week|weekend)\b|\b(?:today|tomorrow|tonight)\b"
    r"|\b(?:heute|morgen|diese[ns]?\s+woche|(?:am|dieses?)\s+wochenende)\b",
    re.IGNORECASE,
)


def says_no_race(message: str) -> bool:
    """A statement (not a question) that the athlete has no race ahead."""
    return _no_race(message) is not None


def _no_race(message: str) -> tuple[str, re.Match[str]] | None:
    # Not at the dot of "am 12. Juni".
    for sentence in re.split(r"(?<=[!?\n])|(?<=\.)(?<!\b\d\.)(?<!\b\d\d\.)", message):
        if sentence.rstrip().endswith("?"):
            continue
        # "The race this weekend is cancelled" is about the race all the same.
        if _NOT_THE_SEASON.search(sentence) and not _CALLED_OFF_RE.search(sentence):
            continue
        match = _NO_RACE.search(sentence)
        if match:
            return sentence, match
    return None


_CALLED_OFF_RE = re.compile(rf"\b{_CALLED_OFF}\b", re.IGNORECASE)


def one_race_off(message: str) -> bool:
    """Whether the "no race" statement is about one race called off, not about
    having none: "das Rennen wurde abgesagt" with two races ahead must not offer
    to remove both (ai-trainer-ops#432)."""
    found = _no_race(message)
    return found is not None and bool(_CALLED_OFF_RE.search(found[0]))


@dataclass(frozen=True)
class NoRaceScope:
    """The days a "no race" statement is about; an open bound is ``None``."""

    first: date | None = None
    last: date | None = None

    def covers(self, day: date) -> bool:
        return (self.first is None or day >= self.first) and (
            self.last is None or day <= self.last
        )


_YEAR = re.compile(
    r"\b(?:(?P<this>dieses\s+jahr|diesem\s+jahr|this\s+year|diese\s+saison|dieser\s+saison"
    r"|this\s+season|heuer)"
    r"|(?P<next>n(?:ä|ae)chste[ns]?\s+(?:jahr|saison)|next\s+(?:year|season))"
    r"|(?P<year>20\d\d))\b",
    re.IGNORECASE,
)
_CLAUSE = re.compile(r"[,;]|\s+(?:aber|but|doch|sondern)\s+", re.IGNORECASE)


def no_race_scope(message: str, today: date) -> NoRaceScope | None:
    """The period the athlete says has no race, or ``None`` when they say none.

    "Kein Rennen dieses Jahr, aber nächstes" offered to clear every race,
    next year's included (ai-trainer-ops#129). The year counts when it is in
    the clause that says "no race"; without one, the statement is about every
    race ahead.
    """
    found = _no_race(message)
    if found is None:
        return None
    sentence, match = found
    starts = [m.end() for m in _CLAUSE.finditer(sentence, 0, match.start())]
    ends = [m.start() for m in _CLAUSE.finditer(sentence, match.end())]
    clause = sentence[max(starts, default=0) : min(ends, default=len(sentence))]
    year = _YEAR.search(clause)
    if year is None:
        return NoRaceScope()
    if year.group("this"):
        return NoRaceScope(None, date(today.year, 12, 31))
    named = today.year + 1 if year.group("next") else int(year.group("year"))
    return NoRaceScope(date(named, 1, 1), date(named, 12, 31))


# --- A race the athlete says is coming (ai-trainer-ops#175) -------------------
#
# "I have a race in 3 weeks" changed one day and left the race in May: the chat
# had no way to take a race in. Now the sentence is offered as a calendar race,
# with the date resolved here so the athlete sees it and can correct it before
# anything is saved. A wrong match costs a "No thanks", so the words are broad;
# a date is only taken from a sentence that names a race.

_RACE_WORD = re.compile(
    r"\b(?:races?|rennen|radrennen|wettkampf|wettkämpfe|gran\s*fondo|granfondo"
    r"|sportive|radmarathon|crit(?:erium)?|giro)\b(?!\s+(?:pace|bike|wheels?|tyres?|tires?))",
    re.IGNORECASE,
)
# "Das Event ist am 12. Juni": a race to an athlete who has just named their goal,
# a company party to another. Read as one beside a course ("1800 hm") or a goal on
# record; the rest is the model's to tell (``reportedRace``, ai-trainer-ops#432).
_EVENT_WORD = re.compile(r"\b(?:events?|veranstaltung|marathon)\b", re.IGNORECASE)
_COURSE = re.compile(
    r"\d\s*(?:km|hm|h(?:ö|oe)henmeter|kilometers?|kilometres?)\b|\d\s*m\s+(?:of\s+)?climb",
    re.IGNORECASE,
)
# "My race on 12 October went well" is history, not a race to add next year.
_RACE_PAST = re.compile(
    r"\b(?:was|went|had|did|raced|finished|ago|last|war|hatte|bin\s+\w+\s+gefahren"
    r"|gefahren|letzte[nmrs]?|vor\s+\d+|vor\s+(?:einer|einem|zwei|drei|vier)\b)",
    re.IGNORECASE,
)

_NUMBER_WORDS = {
    "a": 1,
    "an": 1,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "ein": 1,
    "eine": 1,
    "einer": 1,
    "einem": 1,
    "einen": 1,
    "zwei": 2,
    "drei": 3,
    "vier": 4,
    "fünf": 5,
    "fuenf": 5,
    "sechs": 6,
    "sieben": 7,
    "acht": 8,
    "neun": 9,
    "zehn": 10,
    "elf": 11,
    "zwölf": 12,
    "zwoelf": 12,
}
_IN_RELATIVE = re.compile(
    r"\b(?:in|within|in\s+about|in\s+etwa|in\s+ca\.?)\s+"
    r"(?P<n>\d{1,3}|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) + r")\s+"
    r"(?P<unit>days?|weeks?|months?|tagen?|wochen?|woche|monaten?|monat)\b",
    re.IGNORECASE,
)

_MONTHS = {
    "jan": 1,
    "january": 1,
    "januar": 1,
    "jän": 1,
    "jänner": 1,
    "feb": 2,
    "february": 2,
    "februar": 2,
    "mar": 3,
    "march": 3,
    "märz": 3,
    "maerz": 3,
    "mär": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "mai": 5,
    "jun": 6,
    "june": 6,
    "juni": 6,
    "jul": 7,
    "july": 7,
    "juli": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "okt": 10,
    "oktober": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
    "dez": 12,
    "dezember": 12,
}
_MONTH = "(?P<month>" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_DAY_MONTH = re.compile(
    r"\b(?P<day>\d{1,2})(?:st|nd|rd|th|\.)?\s+(?:of\s+)?"
    + _MONTH
    + r"(?:\s+(?P<year>20\d\d))?\b",
    re.IGNORECASE,
)
_MONTH_DAY = re.compile(
    r"\b" + _MONTH + r"\s+(?P<day>\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(?P<year>20\d\d))?",
    re.IGNORECASE,
)
_ISO = re.compile(r"\b(?P<year>20\d\d)-(?P<month>\d\d)-(?P<day>\d\d)\b")
# 15.11. or 15.11.2026; never a decimal ("7.5 h"): the day needs its own dot.
_NUMERIC = re.compile(
    r"(?<![\d.])(?P<day>\d{1,2})\.(?P<month>\d{1,2})\.(?P<year>(?:20)?\d\d)?(?![\d])"
)

# A full stop ends a sentence after a word, not after a day ("am 3. Mai") and
# not before one ("Nov. 12", also typed with two spaces). It matches one place or
# one space and never a run of them, which a long message could make slow.
_SENTENCE_END = re.compile(r"(?<=[!?\n])|(?<=[^\W\d_]{2}\.)\s(?!\s?\d)")


def _sentences(text: str) -> list[str]:
    """The sentences of ``text``, without the space around them."""
    return [part for piece in _SENTENCE_END.split(text) if (part := piece.strip())]


# How far ahead a stated race may be and still be read as one.
RACE_HORIZON_DAYS = 730


def _add_months(day: date, months: int) -> date:
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def _relative(sentence: str, today: date) -> date | None:
    match = _IN_RELATIVE.search(sentence)
    if match is None:
        return None
    raw = match.group("n").lower()
    count = int(raw) if raw.isdigit() else _NUMBER_WORDS[raw]
    unit = match.group("unit").lower()
    if unit.startswith(("day", "tag")):
        return today + timedelta(days=count)
    if unit.startswith(("week", "woche")):
        return today + timedelta(weeks=count)
    return _add_months(today, count)


def _calendar_date(year: int | None, month: int, day: int, today: date) -> date | None:
    """The date named; without a year, the next one from today."""
    try:
        if year is not None:
            return date(year + 2000 if year < 100 else year, month, day)
        named = date(today.year, month, day)
    except ValueError:
        return None
    return (
        named if named >= today else _calendar_date(today.year + 1, month, day, today)
    )


# Public holidays a race stands on, as days from Easter Sunday. Not the ones that
# are two days ("Pfingsten"): which of them is the athlete's to say.
_HOLIDAYS = (
    (r"karfreitag|good\s+friday", -2),
    (r"ostersonntag|easter\s+sunday", 0),
    (r"ostermontag|easter\s+monday", 1),
    (
        r"christi\s*himmelfahrt|(?<!mariä\s)(?<!maria\s)himmelfahrt|vatertag|ascension(?:\s+day)?",
        39,
    ),
    (r"pfingstsonntag|whit\s*sunday", 49),
    (r"pfingstmontag|whit\s*monday", 50),
    (r"fronleichnam|corpus\s+christi", 60),
)
_NAMED_YEAR = re.compile(r"\b20\d\d\b")


def _easter(year: int) -> date:
    """Easter Sunday in the Gregorian calendar (Butcher's algorithm)."""
    a, (b, c) = year % 19, divmod(year, 100)
    d, e = divmod(b, 4)
    h = (19 * a + b - d - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def _holiday(sentence: str, today: date) -> date | None:
    """The holiday named, in the year named, else the next one from today."""
    for pattern, offset in _HOLIDAYS:
        if re.search(rf"\b(?:{pattern})\b", sentence, re.IGNORECASE):
            named = _NAMED_YEAR.search(sentence)
            if named:
                return _easter(int(named.group())) + timedelta(days=offset)
            day = _easter(today.year) + timedelta(days=offset)
            if day >= today:
                return day
            return _easter(today.year + 1) + timedelta(days=offset)
    return None


_TWO_DAY_HOLIDAY = re.compile(
    r"\b(?:pfingsten|ostern|easter|pentecost|whitsun|weihnachten|christmas)\b",
    re.IGNORECASE,
)


def sentence_naming(name: str | None, message: str) -> str:
    """The sentence of ``message`` that holds the race's name, else all of it:
    "Am Karfreitag bin ich weg. Ich fahre den Cup." gives the cup no day."""
    for sentence in _sentences(message):
        if name and name.casefold() in sentence.casefold():
            return sentence
    return message


def holiday_day(message: str, today: date) -> tuple[bool, date | None]:
    """Whether the message names a holiday, and its day when that is one day.

    The model reports a race on a movable holiday a week off, so the date is
    the app's to work out, never the model's (ai-trainer-ops#432). A date beside
    the holiday ("über Ostern weg, der Cup ist am 6. Juni") leaves it to the model.
    """
    day = _holiday(message, today)
    if _relative(message, today) or _absolute(message, today) != day:
        return False, None
    return day is not None or bool(_TWO_DAY_HOLIDAY.search(message)), day


def _absolute(sentence: str, today: date) -> date | None:
    for pattern in (_ISO, _NUMERIC):
        match = pattern.search(sentence)
        if match:
            year = match.group("year")
            return _calendar_date(
                int(year) if year else None,
                int(match.group("month")),
                int(match.group("day")),
                today,
            )
    for pattern in (_DAY_MONTH, _MONTH_DAY):
        match = pattern.search(sentence)
        if match:
            year = match.group("year")
            return _calendar_date(
                int(year) if year else None,
                _MONTHS[match.group("month").lower()],
                int(match.group("day")),
                today,
            )
    return _holiday(sentence, today)


def _race_sentence(
    message: str, today: date, *, has_goal: bool = False
) -> tuple[str, date] | None:
    """The first sentence that names a race and a date ahead, with that date;
    with none ahead, the first that names a race and any date.

    ``has_goal``: the athlete has a goal on record, so "das Event" is it. A "no
    race" sentence never counts: that is :func:`no_race_scope`'s offer. The date
    may be past; the callers tell the two apart.
    """
    course = has_goal or bool(_COURSE.search(message))
    first = None
    for sentence in _sentences(message.replace("’", "'")):
        if _NO_RACE.search(sentence) or not (
            _RACE_WORD.search(sentence) or (course and _EVENT_WORD.search(sentence))
        ):
            continue
        if _RACE_PAST.search(sentence):
            continue
        day = _relative(sentence, today) or _absolute(sentence, today)
        if day is None:
            continue
        # "Das Rennen im Mai 2025 war schön. Mein Rennen ist am 5. Juli."
        if is_ahead(day, today):
            return sentence, day
        first = first or (sentence, day)
    return first


def race_off_on(message: str, today: date) -> date | None:
    """The day of the race the athlete says is called off, when they name it."""
    found = _no_race(message)
    return _absolute(found[0], today) if found else None


def is_ahead(day: date, today: date) -> bool:
    """Whether a race on ``day`` is one to offer: ahead, and near enough to be
    meant."""
    return today < day <= today + timedelta(days=RACE_HORIZON_DAYS)


def stated_race_date(
    message: str, today: date, *, has_goal: bool = False
) -> date | None:
    """The date of a race the athlete says is ahead, or ``None``."""
    found = _race_sentence(message, today, has_goal=has_goal)
    return found[1] if found and is_ahead(found[1], today) else None


# The race is spoken of as coming: "ist am", "is on", "I have", "Ziel". "Die Datei
# vom Rennen am 12.6.2026" is not.
_AS_COMING = re.compile(
    r"\b(?:ist\s+(?:am|an)|is\s+on|findet|steht|kommt|habe\s+ich|ich\s+habe|i\s+have"
    r"|i've\s+got|ziel|goal)\b",
    re.IGNORECASE,
)


def past_race_date(message: str, today: date, *, has_goal: bool = False) -> date | None:
    """The day of a race the athlete speaks of as coming that has already passed:
    "mein Rennen ist am 12. Juni 2026" in December. Most likely the wrong year, and
    not the app's to correct (ai-trainer-ops#432)."""
    found = _race_sentence(message, today, has_goal=has_goal)
    if found is None or found[1] >= today or not _AS_COMING.search(found[0]):
        return None
    return found[1]


# "Ich habe ein Rennen", "another race": one more than the athlete has. "Das
# Rennen ist am …", "race on …" may as well be the one they have.
_ONE_MORE = re.compile(
    rf"\b(?:eine?n?|noch|weitere\w*|zweite\w*|a|an|another|second|also|auch)"
    rf"\s+(?:[\w-]+\s+){{0,2}}?{_EVENT_WORDS}\b",
    re.IGNORECASE,
)


def may_be_the_known_race(message: str) -> bool:
    """Whether the race spoken of may be the one already on record, now with
    another date (ai-trainer-ops#432)."""
    return not _ONE_MORE.search(message)


# "Das Rennen wird verschoben: neues Datum ist der 17. Januar" moves the race
# the athlete has; it is not a second one. The persona run of 2026-10-21 got an
# offer for 17 January and kept the profile's 30 December beside it.
_MOVED = re.compile(
    r"\b(?:verschoben|verschiebt|verlegt|verlegen|neues\s+datum|neuer\s+termin"
    r"|ist\s+jetzt\s+am|findet\s+jetzt|moved|postponed|rescheduled"
    r"|pushed\s+back|brought\s+forward|new\s+date|is\s+now\s+on)\b",
    re.IGNORECASE,
)


def stated_race_move(message: str, today: date, *, has_goal: bool = False) -> bool:
    """Whether the sentence that gives the race's date says the race moves."""
    found = _race_sentence(message, today, has_goal=has_goal)
    return bool(found and _MOVED.search(found[0]))


# --- The reply saying a race is entered (ai-trainer-ops#432) -------------------

_ENTERED = re.compile(
    r"\b(?:eingetragen|eingeplant|(?:ab)?gespeichert|vorgemerkt|notiert|festgehalten|hinterlegt"
    r"|(?:is|it's|have|has|i've)\s+(?:now\s+)?(?:been\s+)?(?:entered|saved|added|noted|stored)"
    r"|(?:steht|ist)\s+(?:jetzt\s+|nun\s+)?(?:fest\s+)?(?:im|in\s+deinem)\s+kalender"
    r"|is\s+(?:now\s+)?(?:in|on)\s+(?:your|the)\s+calendar"
    # "Ich trage dir das Event ein": the coach cannot.
    r"|(?:ich\s+trage|trage\s+ich)\b[^.!?]*\bein|(?:ich\s+merke|merke\s+ich)\b[^.!?]*\bvor"
    r"|(?:i'll|i\s+will|i'm|i\s+am)\s+(?:add|enter|sav|put)(?:e|ing|ting)?)\b",
    re.IGNORECASE,
)
_NOT_ENTERED = re.compile(
    r"\b(?:nicht|noch\s+kein\w*|sobald|wenn|falls|not|once|if|when)\b|n't\b",
    re.IGNORECASE,
)
_RACE_NAMED = re.compile(
    rf"\b(?:{_EVENT_WORDS}|zieltermin|renntermin|stichtag|race\s+day|renntag)\b",
    re.IGNORECASE,
)


def claims_race_entered(reply: str, *, race_spoken_of: bool = False) -> bool:
    """Whether the coach's reply says a race, or its day, was stored. A question, a
    condition ("sobald es eingetragen ist") and a denial do not. A sentence with a
    day and no race ("den 12. Juni habe ich eingetragen") is about one only when the
    athlete spoke of a race: it may be the works outing."""
    text = reply.replace("’", "'")
    # "Ich trage es ein — wie sieht deine Woche aus?" claims before it asks.
    clauses = [
        clause
        for sentence in _sentences(text)
        for clause in re.split(r"\s[—–-]\s", sentence)
    ]
    for sentence in clauses:
        if sentence.rstrip().endswith("?") or _NOT_ENTERED.search(sentence):
            continue
        named = _RACE_NAMED.search(sentence) or (
            race_spoken_of and _absolute(sentence, date.min)
        )
        if named and _ENTERED.search(sentence):
            return True
    return False


RACE_DATE_PAST_NOTE = {
    "German": "Der {day} liegt schon zurück. An welchem Tag ist dein Rennen, mit Jahr? "
    "Dann kann ich es für den Kalender anbieten.",
    "English": "{day} has already passed. Which day is your race, with the year? "
    "Then I can offer it for the calendar.",
}
RACE_DATE_MISSING_NOTE = {
    "German": "An welchem Tag ist dein Rennen? Mit dem Datum kann ich es für den "
    "Kalender anbieten, und dein Plan richtet sich danach.",
    "English": "Which day is your race? With the date I can offer it for the calendar, "
    "and your plan is built toward it.",
}
RACE_WHICH_NOTE = {
    "German": "Du hast mehrere Rennen im Kalender. Welches ist abgesagt? Du kannst es "
    "auch selbst unter „Kalender & Saison“ löschen.",
    "English": "You have several races in your calendar. Which one is off? You can "
    'also delete it yourself in "Calendar & season".',
}
# Said under a reply that calls a race entered when the app stored none.
RACE_CLAIM_NOTE = {
    "German": "Das Rennen steht noch nicht in deinem Kalender, und dein Plan kennt es "
    "nicht. Eingetragen wird es erst, wenn du es bestätigst oder selbst unter "
    "„Kalender & Saison“ hinzufügst.",
    "English": "The race is not in your calendar yet, and your plan does not know it. It "
    'is entered only when you confirm it or add it yourself in "Calendar & season".',
}
