"""Relative day words resolved to dates before the model reads them
(ai-trainer-ops#391, C9).

The athlete wrote "Montag geh ich vermutlich bouldern" on a Saturday, and the
nightly run planned a ride "before you go bouldering on Tuesday"; the coach
called yesterday's ride "vorgestern". Telling the model the date the message
was written did not stop it from counting the days itself. So the app counts
them: every day word in the athlete's text gets the date it names appended,
``"Montag" -> "Montag [Mo 2026-12-21]"``, counted from the day the message was
written. Only the text the model reads is annotated, never the stored message.

The conventions follow the app's own capture (``domain.availability``): a bare
weekday is its next occurrence on or after the day of writing, "nächsten
Sonntag" said on a Sunday is a week away. A weekday in a clause about the past
("am Montag war ich ...") is the occurrence on or before that day. A clause
that reads both ways gets both dates, so the coach can ask; a word that names
no single day ("montags", "Guten Morgen", "heute Morgen") gets nothing.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

_WEEKDAY_INDEX = {
    "montag": 0,
    "dienstag": 1,
    "mittwoch": 2,
    "donnerstag": 3,
    "freitag": 4,
    "samstag": 5,
    "sonnabend": 5,
    "sonntag": 6,
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_SHORT = {
    "German": ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"),
    "English": ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"),
}
_OR = {"German": "oder", "English": "or"}

_WD = "(?:" + "|".join(sorted(_WEEKDAY_INDEX, key=len, reverse=True)) + ")"
# "Montagabend", "Sonntagmorgen" name the day; "montags" and "Mondays" do not.
_WD_WORD = (
    rf"(?P<wd>{_WD})(?:vormittag|nachmittag|mittag|morgen|abend|nacht|früh)?"
    r"(?![\w-])"
)
_START = r"(?<![\w-])"

_NEXT = r"n(?:ä|ae)chste[nmrs]?|kommende[nmrs]?|next|coming|this\s+coming"
_AFTER_NEXT = r"(?:ü|ue)bern(?:ä|ae)chste[nmrs]?"
_LAST = r"letzte[nmrs]?|vergangene[nmrs]?|last|past|previous"
_THIS = r"diese[nmrs]?|this"


def _flags(pattern: str) -> re.Pattern:
    return re.compile(pattern, re.IGNORECASE)


# Most specific first: a span taken by one pattern is not read again by a later.
_PATTERNS: tuple[tuple[str, re.Pattern], ...] = (
    # "nächste Woche Dienstag", "next week on Tuesday"
    (
        "week_day",
        _flags(
            rf"{_START}(?P<mod>{_AFTER_NEXT}|{_NEXT})\s+(?:woche|week)"
            rf"\s+(?:am\s+|on\s+)?{_WD_WORD}"
        ),
    ),
    # "Dienstag nächste Woche", "Tuesday next week"
    (
        "week_day",
        _flags(
            rf"{_START}{_WD_WORD}\s+(?:in\s+der\s+)?(?P<mod>{_AFTER_NEXT}|{_NEXT})"
            r"\s+(?:woche|week)(?![\w-])"
        ),
    ),
    # "nächstes Wochenende", "last weekend", "am Wochenende", "this weekend"
    (
        "weekend",
        _flags(
            rf"{_START}(?:(?P<mod>{_NEXT}|{_LAST}|{_THIS}|am|übers|ueber?s|"
            r"(?:on|at|over)\s+the|the)\s+)?(?:wochenende|weekend)(?![\w-])"
        ),
    ),
    # "nächsten Montag", "last Friday", "diesen Samstag"
    ("mod_day", _flags(rf"{_START}(?P<mod>{_NEXT}|{_LAST}|{_THIS})\s+{_WD_WORD}")),
    # "nächste Woche", "last week"
    (
        "week",
        _flags(
            rf"{_START}(?P<mod>{_AFTER_NEXT}|{_NEXT}|{_LAST})\s+(?:woche|week)(?![\w-])"
        ),
    ),
    (
        "offset",
        _flags(
            r"(?<![\w-])(?P<word>(?:ü|ue)bermorgen|vorgestern|the\s+day\s+after\s+tomorrow"
            r"|the\s+day\s+before\s+yesterday|heute|heut|today|tonight|gestern"
            r"|yesterday|tomorrow|morgen)(?![\w-])"
        ),
    ),
    ("day", _flags(rf"{_START}{_WD_WORD}")),
)

_OFFSETS = {
    "übermorgen": 2,
    "uebermorgen": 2,
    "the day after tomorrow": 2,
    "vorgestern": -2,
    "the day before yesterday": -2,
    "heute": 0,
    "heut": 0,
    "today": 0,
    "tonight": 0,
    "gestern": -1,
    "yesterday": -1,
    "morgen": 1,
    "tomorrow": 1,
}

# "heute Morgen", "Guten Morgen", "Sonntag morgen": the morning, not tomorrow.
# "morgen früh" and "bis morgen" stay tomorrow.
_MORNING_BEFORE = _flags(
    rf"(?:heute|heut|gestern|vorgestern|diesen|am|jeden|guten|den|einen|frühen|vom"
    rf"|zum|morgen|{_WD})\s+$"
)
# A date the athlete wrote themselves, or one already added.
_DATED_AFTER = _flags(
    r"^\s*(?:\[|\(?\d{4}-\d{2}-\d{2}|,?\s*(?:den\s+|the\s+)?\(?"
    r"\d{1,2}(?:\.\s?\d{1,2}\.|/\d{1,2}|\.\s?[a-zä]{3}))"
)

# Where a clause ends, for reading its tense.
_CLAUSE_END = _flags(
    r"[.!?;:\n]|,|\s(?:aber|but|sondern|dann|then|und\s+dann|and\s+then)\s"
)
# A comma clause made only of days ("Montag, Dienstag und Mittwoch war ich
# krank") reads its tense from the sentence.
_ONLY_DAYS = _flags(
    rf"^(?:\s|&|-|und|and|oder|or|sowie|bis|to|am|on|the|{_WD}s?|heute|gestern"
    r"|morgen|today|yesterday|tomorrow)*$"
)

_GERMAN = _flags(
    r"\b(?:ich|und|nicht|bin|ist|der|die|das|mit|auf|heute|morgen|gestern|woche"
    r"|fahre|war|habe|hab)\b|\b(?:wochenende|montag|dienstag|mittwoch|donnerstag"
    r"|freitag|samstag|sonntag|sonnabend|übermorgen|vorgestern)"
)

_GERMAN_PAST = _flags(
    r"\b(?:war|warst|waren|wart|hatte|hattest|hatten|fuhr|fuhren|ging|gingen|lief"
    r"|liefen|fühlte|gewesen|seit)\b"
)
# The perfect: "habe ... gemacht", "bin ... gefahren". With "sein" only the verbs
# of motion: "ich bin Montag eingeladen" is no past.
_GERMAN_HAVE = r"\b(?:habe|hab|hast|hat|haben|habt|hatte|hatten)\b"
_GERMAN_BE = r"\b(?:bin|bist|ist|sind|seid)\b"
_PARTICIPLE = (
    r"\b(?:ab|an|auf|aus|ein|mit|nach|vor|weg|zu|zurück|los|durch)?"
    r"ge(?!plant\b|gen\b|stern\b|nug\b|rne?\b|ben\b|hen\b|meinsam\b|sund\b)"
    r"[a-zäöüß]{2,}(?:t|en)\b|\b[a-zäöüß]{3,}iert\b"
)
_MOTION = (
    r"\b(?:gefahren|gegangen|gelaufen|gewesen|gekommen|geflogen|geblieben|geritten"
    r"|geschwommen|gewandert|geradelt|gestartet|geklettert|gejoggt|aufgestanden"
    r"|zurückgekommen|losgefahren|ausgefallen)\b"
)
_GERMAN_PERFECT = _flags(
    rf"{_GERMAN_HAVE}.*?(?:{_PARTICIPLE})|{_GERMAN_BE}.*?{_MOTION}"
)
_GERMAN_FUTURE = _flags(
    r"\b(?:werde|wirst|wird|werden|werdet|will|möchte|möchten|plane|planen|vorhabe"
    r"|vor\s*habe|ab|bis)\b"
)
_ENGLISH_PAST = _flags(
    r"\b(?:was|were|did|had|rode|ran|went|felt|biked|cycled|trained|raced|climbed"
    r"|rested|skipped|missed|ridden|done|since|ago)\b"
    r"|\b(?:have|has|i've|we've)\s+(?:been|ridden|done|had|trained|raced|cycled)\b"
)
_ENGLISH_FUTURE = _flags(
    r"\b(?:will|i'll|we'll|shall|going\s+to|gonna|plan|planning|want|wanna|would"
    r"|until|till|from)\b"
)


def _language(text: str) -> str:
    return "German" if _GERMAN.search(text) else "English"


def _label(day: date, language: str) -> str:
    return f"{_SHORT[language][day.weekday()]} {day.isoformat()}"


def _clause(text: str, start: int, end: int) -> str:
    """The clause around ``text[start:end]``; a comma clause of days only widens
    to its sentence."""
    begin = max((m.end() for m in _CLAUSE_END.finditer(text, 0, start)), default=0)
    after = _CLAUSE_END.search(text, end)
    stop = after.start() if after else len(text)
    clause = text[begin:stop]
    if _ONLY_DAYS.match(clause):
        sentence_end = re.compile(r"[.!?;\n]")
        begin = max((m.end() for m in sentence_end.finditer(text, 0, start)), default=0)
        after = sentence_end.search(text, end)
        clause = text[begin : after.start() if after else len(text)]
    return clause


def _tense(clause: str, language: str) -> tuple[bool, bool]:
    """Whether ``clause`` reads as past, and whether as ahead."""
    if language == "German":
        past = bool(_GERMAN_PAST.search(clause) or _GERMAN_PERFECT.search(clause))
        ahead = bool(_GERMAN_FUTURE.search(clause))
    else:
        past = bool(_ENGLISH_PAST.search(clause))
        ahead = bool(_ENGLISH_FUTURE.search(clause))
    return past, ahead


def _monday(day: date) -> date:
    return day - timedelta(days=day.weekday())


def _week_offset(mod: str) -> int:
    lowered = mod.casefold()
    if lowered.startswith(("übern", "uebern")):
        return 2
    if re.match(_LAST, lowered):
        return -1
    return 1


def _is_next(mod: str) -> bool:
    return re.fullmatch(_NEXT, mod.casefold()) is not None


def _is_last(mod: str) -> bool:
    return re.fullmatch(_LAST, mod.casefold()) is not None


def _ahead(written: date, weekday: int) -> date:
    return written + timedelta(days=(weekday - written.weekday()) % 7)


def _behind(written: date, weekday: int) -> date:
    return written - timedelta(days=(written.weekday() - weekday) % 7)


def _by_tense(ahead: date, behind: date, past: bool, future: bool) -> list[date] | None:
    if ahead == behind:
        return [ahead]
    if past and future:
        return [behind, ahead]
    return [behind] if past else [ahead]


def _resolve(
    kind: str, match: re.Match, text: str, written: date, language: str
) -> tuple[list[date], bool] | None:
    """The dates a match names, and whether they are a span (first to last)."""
    groups = match.groupdict()
    mod = groups.get("mod") or ""
    weekday = _WEEKDAY_INDEX.get((groups.get("wd") or "").casefold())
    if kind == "week_day":
        return [
            _monday(written) + timedelta(days=7 * _week_offset(mod) + weekday)
        ], False
    if kind == "week":
        first = _monday(written) + timedelta(days=7 * _week_offset(mod))
        return [first, first + timedelta(days=6)], True
    if kind == "mod_day":
        if _is_next(mod):
            delta = (weekday - written.weekday()) % 7 or 7
            return [written + timedelta(days=delta)], False
        if _is_last(mod):
            delta = (written.weekday() - weekday) % 7 or 7
            return [written - timedelta(days=delta)], False
        past, future = _tense(_clause(text, match.start(), match.end()), language)
        dates = _by_tense(
            _ahead(written, weekday), _behind(written, weekday), past, future
        )
        return dates, False
    if kind == "weekend":
        on_weekend = written.weekday() >= 5
        this_saturday = written + timedelta(days=5 - written.weekday())
        coming = this_saturday
        previous = this_saturday - timedelta(days=7)
        if mod and _is_next(mod):
            saturday = this_saturday + timedelta(days=7) if on_weekend else coming
        elif mod and _is_last(mod):
            saturday = previous
        elif on_weekend:
            saturday = this_saturday
        else:
            past, future = _tense(_clause(text, match.start(), match.end()), language)
            if past and future:
                return [
                    previous,
                    previous + timedelta(days=1),
                    coming,
                    coming + timedelta(days=1),
                ], True
            saturday = previous if past else coming
        return [saturday, saturday + timedelta(days=1)], True
    if kind == "offset":
        word = re.sub(r"\s+", " ", groups["word"].casefold())
        if word == "morgen" and _MORNING_BEFORE.search(text[: match.start()]):
            return None
        return [written + timedelta(days=_OFFSETS[word])], False
    # A bare weekday.
    if weekday is None:
        return None
    before = text[: match.start()].casefold()
    if re.search(r"\b(?:seit|since)\s+(?:dem\s+|am\s+|last\s+)?$", before):
        return [_behind(written, weekday)], False
    # "für Montag gebucht": the booking is past, the Monday ahead.
    if re.search(r"\b(?:für|fuer|for|ab)\s+(?:den\s+|kommenden\s+)?$", before):
        return [_ahead(written, weekday)], False
    past, future = _tense(_clause(text, match.start(), match.end()), language)
    return _by_tense(
        _ahead(written, weekday), _behind(written, weekday), past, future
    ), False


def _annotation(dates: list[date], span: bool, language: str) -> str:
    if span:
        spans = [
            f"{_label(dates[i], language)} – {_label(dates[i + 1], language)}"
            for i in range(0, len(dates), 2)
        ]
        return f"[{f' {_OR[language]} '.join(spans)}]"
    return f"[{f' {_OR[language]} '.join(_label(d, language) for d in dates)}]"


def annotate_day_words(text: str, written: date) -> str:
    """``text`` with the date each relative day word names appended in square
    brackets, counted from ``written``, the athlete's local day of writing.

    >>> annotate_day_words("Montag geh ich bouldern", date(2026, 12, 19))
    'Montag [Mo 2026-12-21] geh ich bouldern'
    """
    if not isinstance(text, str) or not text.strip():
        return text
    language = _language(text)
    taken: list[tuple[int, int]] = []
    inserts: list[tuple[int, str]] = []
    for kind, pattern in _PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if any(start < t_end and t_start < end for t_start, t_end in taken):
                continue
            taken.append((start, end))
            if _DATED_AFTER.match(text[end:]):
                continue
            resolved = _resolve(kind, match, text, written, language)
            if not resolved:
                continue
            dates, span = resolved
            inserts.append((end, _annotation(dates, span, language)))
    for position, note in sorted(inserts, reverse=True):
        text = f"{text[:position]} {note}{text[position:]}"
    return text


_ANNOTATION = re.compile(
    r"\[(?:" + "|".join(_SHORT["German"] + _SHORT["English"]) + r") \d{4}-\d{2}-\d{2}"
)


def has_day_annotation(text: str) -> bool:
    """Whether ``text`` carries a date :func:`annotate_day_words` added."""
    return bool(_ANNOTATION.search(text or ""))


# One line for the coach, outside the cached prefix.
DAY_ANNOTATION_RULE = (
    "A date in square brackets after a day word in the athlete's messages (e.g. "
    '"Montag [Mo 2026-12-21]") was resolved by the app from the day the message '
    "was written. It is authoritative: use it, do not count the days yourself. "
    "Where it gives two dates, the athlete's words allow both."
)
