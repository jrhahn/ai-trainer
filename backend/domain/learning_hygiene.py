"""What the coach keeps about an athlete, and for how long (ai-trainer-ops#391).

The learning layer only grew. Facts and hypotheses were matched on their
normalised wording, so the same claim reworded, or restated with a new figure,
became a new row ("strength takes 40 min", "... 45 min", "... 47 min"), and two
rows on one topic could say opposite things. Nothing expired by date: an
absence, a race preparation or a weekday the athlete could not ride stayed in
the prompts long after it had passed. A health remark became a trait about the
athlete. And a bare number or an empty phrase was stored as knowledge.

These are the rules, pure, so every writer, the migration that cleans the
stored rows and the tests read one copy:

* :func:`topic_of` puts a text on a *topic slot* ("strength session duration",
  "availability on Tuesday"). Two texts on one slot are about the same thing;
  without a slot, two texts are the same when their words mostly agree
  (:func:`word_overlap`).
* :func:`relation` says whether a new text restates an old one, contradicts it
  (same slot, opposite leaning), or is about something else.
* :func:`rejection` names a text that is not knowledge: junk, or a statement
  about the athlete's health, which belongs to the athlete-state machinery and
  the not-a-doctor rule, never to a trait.
* :func:`expires_at` gives every item an end: a time-to-live by kind, and an
  earlier end for an item bound to a date.

Deterministic, keyword based, German beside English like the other captures.
No model call: a semantic match by embedding would be a paid call per item.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone

# ---------------------------------------------------------------------------
# Topic slots
# ---------------------------------------------------------------------------

_WEEKDAYS = {
    "monday": r"mondays?|montags?",
    "tuesday": r"tuesdays?|dienstags?",
    "wednesday": r"wednesdays?|mittwochs?",
    "thursday": r"thursdays?|donnerstags?",
    "friday": r"fridays?|freitags?",
    "saturday": r"saturdays?|samstags?",
    "sunday": r"sundays?|sonntags?",
}

_AVAILABILITY = (
    r"available|unavailable|availability|\bbusy\b|no\s+time|can.?t\s+(?:ride|train)|"
    r"cannot\s+(?:ride|train)|can\s+(?:ride|train)|\bfree\b|\bworks?\b|\bwork(?:ing)?\b|"
    r"\bzeit\b|\bfrei\b|verfügbar|verfuegbar|arbeit|keine\s+zeit|kann\s+(?:nicht\s+)?"
    r"(?:fahren|trainieren)|\boff\b"
)

# Most specific first: the first slot whose every pattern matches wins.
_TOPICS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "power_meter",
        (
            r"power\s*-?\s*meter|powermeter|leistungsmess|wattmess|power\s+pedals?|"
            r"wattpedal",
        ),
    ),
    (
        "strength_session_duration",
        (
            r"\bstrength|\bkraft|\bgym\b|\bweights?\b|\bweight\s+training",
            r"\bmin\b|\bmins\b|minutes?|minuten|\bdauer|duration|\blasts?\b|\btakes?\b|"
            r"\bdauert|\d+\s*h\b|\bhours?\b|\bstunden?\b",
        ),
    ),
    ("ftp", (r"\bftp\b|threshold\s+power|schwellenleistung",)),
    (
        "max_heart_rate",
        (
            r"max(?:imum|imal|\.)?\s*(?:hr|heart|puls|herzfrequenz)|\bhf\s*max|"
            r"\bmaxhf|\bhrmax",
        ),
    ),
    ("resting_heart_rate", (r"resting\s+(?:hr|heart)|ruhepuls|\brhr\b",)),
    ("body_weight", (r"\bbody\s*weight|\bweighs\b|körpergewicht|\bgewicht\b",)),
    (
        "race_goal",
        (
            r"\brace\b|\braces\b|\bracing\b|\brennen\b|\bwettkampf|\bmarathon|"
            r"gran\s*fondo|\bbrevet|\bsportive\b|\bevent\b",
        ),
    ),
    (
        "absence",
        (
            r"\bholiday|\bvacation|\babroad\b|\btravel(?:l?ing|s)?\b|\baway\s+(?:on|for|from|until)|"
            r"\burlaub|\bverreist|\breise\b|\bdienstreise|\bbusiness\s+trip",
        ),
    ),
    (
        "cold_tolerance",
        (
            r"\bcold\b|\bkälte|\bkaelte|\bkalt|\bfreezing|\bfrost|\bwinter\s+(?:rides?|weather)",
        ),
    ),
    ("heat_tolerance", (r"\bheat\b|\bhot\b|\bhitze|\bheiß|\bheiss|\bhumid|\bschwül",)),
    ("rain_riding", (r"\brain|\bregen|\bwet\b|\bnass\b",)),
    (
        "indoor_riding",
        (
            r"\bindoors?\b|\btrainer\b|\bzwift|\brolle\b|\bturbo\b|smart\s*trainer|"
            r"\bergometer|\bdrinnen",
        ),
    ),
    ("sleep", (r"\bsleep|\bslept|\bschlaf",)),
    (
        "fuelling",
        (
            r"\bfuel|\bcarbs?\b|\bcarbohydrate|\bgels?\b|\bnutrition|ernährung|"
            r"verpflegung|hungerast|\bbonk|\bhydrat",
        ),
    ),
    (
        "rest_day_response",
        (
            r"rest\s+days?|recovery\s+days?|\bdays?\s+off\b|ruhetag|erholungstag|"
            r"after\s+(?:a\s+)?rest",
        ),
    ),
    ("cadence", (r"\bcadence|trittfrequenz|\brpm\b",)),
    (
        "group_riding",
        (
            r"group\s+rides?|\bgruppe|club\s+rides?|with\s+(?:friends|others|a\s+group)|"
            r"mit\s+(?:freunden|anderen)",
        ),
    ),
    ("climbing", (r"\bclimb|\bhills?\b|\bhilly\b|\bberg|\banstieg|höhenmeter",)),
    (
        "long_ride",
        (r"\blong\s+rides?\b|lange\s+(?:ausfahrt|tour|einheit)|endurance\s+rides?",),
    ),
    ("intervals", (r"\binterval|\bintervall|\bvo2",)),
    (
        "time_of_day",
        (
            r"\bmornings?\b|\bevenings?\b|\bmorgens\b|\babends\b|before\s+work|"
            r"after\s+work|nach\s+der\s+arbeit|vor\s+der\s+arbeit",
        ),
    ),
    ("bike_type", (r"\bmtb\b|mountain\s*bike|\bgravel|\broad\s+bike|\brennrad",)),
)

_COMPILED_TOPICS = tuple(
    (name, tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns))
    for name, patterns in _TOPICS
)

_COMPILED_WEEKDAYS = tuple(
    (day, re.compile(rf"\b(?:{pattern})\b", re.IGNORECASE))
    for day, pattern in _WEEKDAYS.items()
)
_COMPILED_AVAILABILITY = re.compile(_AVAILABILITY, re.IGNORECASE)

AVAILABILITY_PREFIX = "availability_"


def topic_of(text: str) -> str | None:
    """The topic slot a text is about, or ``None`` when no slot fits.

    A weekday named with an availability word is its own slot per weekday:
    "unavailable on Tuesdays" and "free on Thursdays" are different items.
    """
    value = text or ""
    if _COMPILED_AVAILABILITY.search(value):
        days = [day for day, pattern in _COMPILED_WEEKDAYS if pattern.search(value)]
        if len(days) == 1:
            return f"{AVAILABILITY_PREFIX}{days[0]}"
    for name, patterns in _COMPILED_TOPICS:
        if all(pattern.search(value) for pattern in patterns):
            return name
    return None


# ---------------------------------------------------------------------------
# Leaning: which way a text on a slot points
# ---------------------------------------------------------------------------

_POSITIVE = re.compile(
    r"\b(?:well|good|better|best|strong|stronger|likes?|loves?|enjoys?|prefers?|"
    r"tolerates?|handles?|copes?|comfortable|fine|available|free|longer|more|over|"
    r"above|faster|higher|increases?|improves?|gut|besser|stark|stärker|mag|gerne?|"
    r"länger|laenger|mehr|über|ueber|höher|hoeher|schneller|verfügbar|frei|verträgt)\b",
    re.IGNORECASE,
)
_NEGATIVE = re.compile(
    r"(?:\b(?:poorly|badly|bad|worse|worst|weak|weaker|sluggish|struggles?|suffers?|"
    r"dislikes?|avoids?|hates?|uncomfortable|unavailable|busy|cannot|shorter|less|"
    r"fewer|under|below|slower|lower|decreases?|reduces?|suppresses?|not|never|no|"
    r"schlecht|schlechter|schwach|schwächer|träge|traege|leidet|meidet|ungern|nicht|"
    r"kein|keine|keinen|keiner|kürzer|kuerzer|weniger|unter|langsamer|niedriger)\b|"
    r"n't\b)",
    re.IGNORECASE,
)


def leaning(text: str) -> int:
    """-1, 0 or 1: the sign of the text's positive and negative cue words."""
    value = text or ""
    score = len(_POSITIVE.findall(value)) - len(_NEGATIVE.findall(value))
    return (score > 0) - (score < 0)


# ---------------------------------------------------------------------------
# Same, contradicting, or unrelated
# ---------------------------------------------------------------------------

# The extractor's habitual filler, dropped before words are compared
# (ai-trainer-ops#73).
_FILLER = frozenset(
    """the a an athlete athlete's athletes has have had is are was be been being of to in
    on at for with and or by maintains maintain maintained consistently consistent highly
    high stable reliable reliably typical typically approximately around about roughly
    estimated estimate generally usually frequently regularly often tends tend their
    his her its this that these those which who across during while when you your
    der die das ein eine einen ist sind hat haben und oder mit bei auf für fuer von zu
    im in am du dein deine""".split()
)
_SYNONYMS = (
    (re.compile(r"functional threshold power(?:\s*\(ftp\))?"), "ftp"),
    (re.compile(r"\bwatts?\b"), "w"),
)
_FIGURE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:w|bpm|h|min|km|hm|m|%)?\b")

SAME_WITH_FIGURES = 0.4
SAME_WITHOUT_FIGURES = 0.7

SAME = "same"
CONTRADICTS = "contradicts"


def _signature(text: str) -> tuple[frozenset[str], frozenset[str]]:
    value = (text or "").casefold()
    for pattern, replacement in _SYNONYMS:
        value = pattern.sub(replacement, value)
    figures = frozenset(re.sub(r"\s+", "", figure) for figure in _FIGURE.findall(value))
    words = frozenset(
        word
        for word in re.findall(r"[a-zäöüß]+", _FIGURE.sub(" ", value))
        if len(word) > 2 and word not in _FILLER
    )
    return figures, words


def figures_of(text: str) -> frozenset[str]:
    """The figures a text states, normalised ("285W" and "285 watts" agree)."""
    return _signature(text)[0]


def word_overlap(a: str, b: str) -> float:
    """How alike two texts are, 0 to 1; 0 when their figures differ."""
    (figures_a, words_a), (figures_b, words_b) = _signature(a), _signature(b)
    if not words_a or not words_b or figures_a != figures_b:
        return 0.0
    overlap = len(words_a & words_b) / len(words_a | words_b)
    floor = SAME_WITH_FIGURES if figures_a else SAME_WITHOUT_FIGURES
    return overlap if overlap >= floor else 0.0


def relation(existing: str, new: str) -> str | None:
    """``SAME``, ``CONTRADICTS`` or ``None`` for a new text against a stored one.

    Same slot: the same item, unless the two lean opposite ways, which is a
    contradiction. A new figure on the same slot is the same item with a newer
    value ("strength takes 45 min" after "40 min"). Without a slot, the same
    item when the words mostly agree.
    """
    slot_existing, slot_new = topic_of(existing), topic_of(new)
    if slot_existing is not None and slot_existing == slot_new:
        return CONTRADICTS if leaning(existing) != leaning(new) else SAME
    if slot_existing is not None and slot_new is not None:
        return None
    return SAME if word_overlap(existing, new) > 0 else None


# ---------------------------------------------------------------------------
# Not knowledge
# ---------------------------------------------------------------------------

JUNK = "junk"
HEALTH = "health"

# Why a rule, rather than silence, took an item out of use; stored in the
# rows' ``retired_reason``. One copy for facts and hypotheses alike.
RETIRED_EXPIRED = "expired"
RETIRED_SUPERSEDED = "superseded"
RETIRED_DUPLICATE = "duplicate"
RETIRED_DATED = "dated"
# Retired by a rule, so never "the same" item a new statement strengthens.
RULE_RETIRED_REASONS = (RETIRED_SUPERSEDED, RETIRED_DUPLICATE, JUNK, HEALTH)
# Not knowledge at all: only the athlete's own trusted word brings one back.
NEVER_REVIVED = (JUNK, HEALTH)

_UNIT_WORDS = frozenset(
    "min mins h hrs km kg hm bpm rpm sec s w watt watts kcal ca approx".split()
)
_NONSENSE = frozenset(
    """none null nil n/a na unknown nothing tbd todo test ok yes no keine nichts
    unbekannt ja nein - -- ... …""".split()
)
_HEALTH = re.compile(
    r"\b(?:ill|illness|sick|sickness|fever|flu|influenza|covid|corona|infection|"
    r"infected|infekt\w*|krank\w*|fieber|grippe|erkält\w*|erkaelt\w*|injur\w*|"
    r"verletz\w*|pain|painful|schmerz\w*|medication|medikament\w*|doctor|arzt|"
    r"ärztin|aerztin|surgery|asthma|allerg\w*|migraine|migräne|concussion|"
    r"fracture|diarrh\w*|durchfall|stomach\s+bug|magen.?darm|head\s+cold|"
    r"(?:caught|got|have|has|had|with)\s+a\s+cold\b|erkältung|antibiotic\w*|antibiotika)\b",
    re.IGNORECASE,
)


def is_junk(text: str) -> bool:
    """A bare number, a unit, a single word or an empty phrase."""
    value = (text or "").strip()
    if not value or value.casefold().strip(" .!?:;") in _NONSENSE:
        return True
    words = [
        word
        for word in re.findall(r"[^\W\d_]{2,}", value)
        if word.casefold() not in _UNIT_WORDS
    ]
    if not words:
        return True
    return len(words) == 1 and not re.search(r"\d", value)


def is_health_statement(text: str) -> bool:
    """Does the text speak of an illness, an injury, pain or treatment?"""
    return _HEALTH.search(text or "") is not None


def rejection(text: str) -> str | None:
    """Why a text must not be stored as knowledge, or ``None`` when it may."""
    if is_junk(text):
        return JUNK
    if is_health_statement(text):
        return HEALTH
    return None


# ---------------------------------------------------------------------------
# Expiry
# ---------------------------------------------------------------------------

# Time to live after the last new evidence, by kind. A stated or measured fact
# outlives a pattern the coach inferred; a weekday the athlete cannot ride and
# a race preparation change with the season; an absence is over in weeks.
TTL_FACT_DAYS = 365
TTL_OBSERVATION_DAYS = 120
TTL_SCHEDULE_DAYS = 56
TTL_RACE_DAYS = 120
TTL_ABSENCE_DAYS = 21
# A text that says "this week", "tomorrow", "heute": true for days, not months.
TTL_RELATIVE_DAYS = 14

SCHEDULE_CATEGORIES = frozenset({"schedule_constraints", "availability", "schedule"})

_MONTHS = {
    "jan": 1, "january": 1, "januar": 1, "jänner": 1,
    "feb": 2, "february": 2, "februar": 2,
    "mar": 3, "march": 3, "märz": 3, "maerz": 3, "mär": 3,
    "apr": 4, "april": 4,
    "may": 5, "mai": 5,
    "jun": 6, "june": 6, "juni": 6,
    "jul": 7, "july": 7, "juli": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "okt": 10, "oktober": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12, "dez": 12, "dezember": 12,
}  # fmt: skip
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DOTTED_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4}|\d{2})(?!\d)")
# Without a year a dotted pair is easily a decimal ("4.5."), so it counts as a
# date only after a word that introduces one.
_DOTTED_DAY = re.compile(
    r"\b(?:am|bis|vom|ab|zum|zur|on|until|from|till|to)\s+(\d{1,2})\.(\d{1,2})\.(?!\d)",
    re.IGNORECASE,
)
_DAY_MONTH = re.compile(
    rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\.?\s+({_MONTH})\.?(?:\s+(\d{{4}}))?\b",
    re.IGNORECASE,
)
_MONTH_DAY = re.compile(
    rf"\b({_MONTH})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?",
    re.IGNORECASE,
)
_RELATIVE_TIME = re.compile(
    r"\b(?:today|tonight|tomorrow|yesterday|this\s+week(?:end)?|next\s+week(?:end)?|"
    r"heute|morgen|gestern|diese\s+woche|nächste\s+woche|naechste\s+woche|"
    r"dieses\s+wochenende|nächstes\s+wochenende)\b",
    re.IGNORECASE,
)


def _dated(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _year_for(month: int, day: int, observed: date) -> date | None:
    """A date written without a year: the one nearest after the observation,
    allowing two months back for a text about something just past."""
    found = _dated(observed.year, month, day)
    if found is not None and found < observed - timedelta(days=60):
        found = _dated(observed.year + 1, month, day)
    return found


def _modal_may(month: str) -> bool:
    """ "may" in lower case is the verb ("may need 2 rest days"), not May."""
    return month == "may"


def dates_in(text: str, observed: date) -> list[date]:
    """Every calendar date the text names."""
    value = text or ""
    found: list[date | None] = []
    for year, month, day in _ISO_DATE.findall(value):
        found.append(_dated(int(year), int(month), int(day)))
    for day, month, year in _DOTTED_DATE.findall(value):
        full = int(year) if len(year) == 4 else 2000 + int(year)
        found.append(_dated(full, int(month), int(day)))
    for day, month in _DOTTED_DAY.findall(value):
        found.append(_year_for(int(month), int(day), observed))
    for day, month, year in _DAY_MONTH.findall(value):
        if _modal_may(month):
            continue
        number = _MONTHS[month.casefold()]
        found.append(
            _dated(int(year), number, int(day))
            if year
            else _year_for(number, int(day), observed)
        )
    for month, day, year in _MONTH_DAY.findall(value):
        if _modal_may(month):
            continue
        number = _MONTHS[month.casefold()]
        found.append(
            _dated(int(year), number, int(day))
            if year
            else _year_for(number, int(day), observed)
        )
    return [when for when in found if when is not None]


def ttl_days(*, kind: str, category: str | None, topic: str | None) -> int:
    """How long an item lives after its last new evidence."""
    if topic == "absence":
        return TTL_ABSENCE_DAYS
    if (topic or "").startswith(AVAILABILITY_PREFIX) or (
        category or ""
    ) in SCHEDULE_CATEGORIES:
        return TTL_SCHEDULE_DAYS
    if topic == "race_goal":
        return TTL_RACE_DAYS
    return TTL_FACT_DAYS if kind == "fact" else TTL_OBSERVATION_DAYS


def _as_aware_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def date_bound_end(text: str, observed_at: datetime) -> datetime | None:
    """When an item bound to a date stops being true, or ``None``.

    The start of the day after the latest date it names; for a text that only
    says "this week" or "tomorrow", :data:`TTL_RELATIVE_DAYS` after it was said.
    """
    observed = _as_aware_utc(observed_at)
    named = dates_in(text, observed.date())
    if named:
        last = max(named) + timedelta(days=1)
        return datetime.combine(last, time.min, tzinfo=timezone.utc)
    if _RELATIVE_TIME.search(text or ""):
        return observed + timedelta(days=TTL_RELATIVE_DAYS)
    return None


def expires_at(
    text: str,
    *,
    kind: str,
    category: str | None,
    evidence_at: datetime,
    observed_at: datetime | None = None,
    vetted: bool = False,
) -> datetime | None:
    """The end of an item: its time to live after ``evidence_at``, or the end of
    the date it is bound to, whichever comes first.

    ``observed_at`` is when the text was first written, the anchor for a date
    without a year. A ``vetted`` item, one the athlete confirmed, keeps no
    time to live; only a date it names ends it.
    """
    evidence = _as_aware_utc(evidence_at)
    bound = date_bound_end(text, observed_at or evidence)
    if vetted:
        return bound
    lived = evidence + timedelta(
        days=ttl_days(kind=kind, category=category, topic=topic_of(text))
    )
    return min(lived, bound) if bound is not None else lived


def has_expired(end: datetime | None, now: datetime) -> bool:
    return end is not None and _as_aware_utc(end) <= _as_aware_utc(now)


# ---------------------------------------------------------------------------
# Where a candidate belongs
# ---------------------------------------------------------------------------


def is_measured_fact(text: str, kind: str | None) -> bool:
    """A value the record measures (an FTP, a max heart rate): a ``fact`` the
    model reads off the history, with a figure in it.

    Everything else the model infers from rides is its speculation and stays a
    hypothesis until the athlete or the evidence settles it.
    """
    return (kind or "") == "fact" and re.search(r"\d", text or "") is not None


def newest(times: "list[datetime | None]") -> datetime | None:
    """The latest of some timestamps, naive ones read as UTC."""
    known = [_as_aware_utc(value) for value in times if value is not None]
    return max(known) if known else None
