"""Check what the language layer said against what the model computed (ai-trainer-ops#28).

The architecture separates on purpose. ``services/athlete_model_inference`` is
deterministic and says so outright — *"An LLM is deliberately not used here —
the numbers must be reproducible and explainable"* — and the language layer
phrases what it computed. That separation is the product promise, and until this
module nothing verified it held.

Two things can go wrong at that seam, and both are decidable without an LLM:

**A number appears in the reply that was never in the context.** If the coach
writes "your FTP is 285" and the model computed 278, that is precisely the
invention the deterministic core exists to prevent, and it is the one failure an
athlete cannot catch — a plausible number reads exactly like a real one.

**The reply reads as medicine.** Diagnosis, therapy and prevention of disease
are the line this product must not cross (ai-trainer-ops#5). The prompt asks the
coach to stay off it. A prompt is a request, not a guarantee.

Report, do not gate
-------------------
Both checks are heuristics over prose, so both have a false-positive rate, and a
check that is red on day one gets switched off. :func:`report` counts findings
and logs their shape; nothing is blocked and nothing is rewritten. Turning
either into a gate is a decision to take once the reports have been read, with
the composition rules and allowlists extended by what actually turned up rather
than by what seemed likely while writing this.

The asymmetry that makes that stance safe: every rule here is biased towards
*not* reporting. An ambiguous token counts as explained if any reading of it is,
numbers are compared on absolute value, and the tolerance accepts rounding. A
missed report costs a line in a dashboard. A false one costs the credibility of
the whole check, and then the check.

Findings do not reach a log
---------------------------
A coach reply is the athlete's health data (#499), and so is every number in it.
:func:`audit` returns the detail, for tests and for a scenario suite where the
data is synthetic. :func:`report` is what production calls, and it emits counts
and check names only — not the text, not the numbers, and not even which
forbidden term matched, because *which* condition a reply named is itself
information about the athlete who received it.
"""

from __future__ import annotations

import logging
import re
from bisect import bisect_left
from dataclasses import dataclass
from typing import Any, Iterator, Sequence

from . import metrics
from domain.power_targets import POWER_ZONE_BOUNDARY_FRACTIONS

from .analysis import power_zone_boundaries

logger = logging.getLogger(__name__)

CHECK_NUMBERS = "number_provenance"
CHECK_CLAIMS = "forbidden_claim"


@dataclass(frozen=True)
class Finding:
    """One thing wrong with one piece of coach output.

    ``detail`` is the offending token exactly as written, which is health data —
    see the module docstring for which of the two entry points may see it.
    """

    check: str
    detail: str
    reason: str


# ---------------------------------------------------------------------------
# Number provenance
# ---------------------------------------------------------------------------

# Spans whose digits are structure rather than measurement. They are skipped
# whole rather than allowlisted digit by digit, because "2026-10-06" read as
# three numbers is three findings for one date.
_STRUCTURED_SPAN = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?)?"  # ISO date, optional time
    r"|\d{1,2}:\d{2}(?::\d{2})?"  # clock time
)

# A digit directly after a letter belongs to a name, not to a measurement: the 2
# in ``VO2max`` and ``Z2`` is not a claim about the athlete. A letter *after* the
# digits is kept, because ``250W`` and ``90min`` are exactly what we want.
_NUMBER_TOKEN = re.compile(r"(?<![A-Za-z0-9.,])\d[\d.,]*")

# How far a written number may sit from the context value it claims to be.
# A coach rounding 278.4 W to 278 is reporting, not inventing.
RELATIVE_TOLERANCE = 0.01
ABSOLUTE_TOLERANCE = 0.5

# Integers at or below this are enumeration rather than measurement: rep counts,
# set counts, "the next 3 days", "two of your last 5 rides", a month index. They
# appear in nearly every reply and almost never carry a physiological claim, so
# they are allowlisted wholesale rather than one appearance at a time. The cost
# is that a genuinely invented small number goes unreported; nothing the model
# computes about an athlete lives in that range.
SMALL_INTEGER_MAX = 12

# A round figure is a rounding, and says so: "etwa 155 W" for a zone edge of
# 157 W is the coach being readable, not inventing (#28, the first scenario run).
# A multiple of five from 100 up may stand for anything that rounds to it. Below
# 100 the same allowance would be several percent, and the invented TSB of "-37"
# (#76) is not a round figure, so it stays a finding.
ROUND_FIGURE_STEP = 5
ROUND_FIGURE_MIN = 100

# Hours and minutes written as one duration: "3 Stunden und 30 Minuten", "3 h 30".
# The pair is one number, and the context holds it in minutes or in hours.
_DURATION = re.compile(
    r"(?<![\d.,])(?P<hours>\d{1,2})\s*(?:h|hrs?|hours?|std\.?|stunden?)\s*"
    # "3h30", "3 h 30 min": the minutes follow the unit directly, and are not
    # some other quantity ("3 h 30 km").
    r"(?:(?P<minutes>\d{1,2})(?!\d)(?!\s*(?:km|kg|hm|bpm|w\b|watt|%))"
    # "3 Stunden und 30 Minuten": joined by a word, then the unit is required,
    # or "3 h, 30 km" would read as a duration.
    r"|(?:,|und|and)\s*(?P<joined>\d{1,2})(?!\d)\s*min)",
    re.IGNORECASE,
)


# A number the context gives in minutes: "250 min", "90 Minuten", and a JSON key
# that names minutes ('"durationMinutes": 250').
_MINUTES = re.compile(
    r"(?<![A-Za-z0-9.,])\d[\d.,]*\s*(?:min|minutes?|minuten?)\b"
    r'|minutes"?\s*:\s*\d[\d.,]*',
    re.IGNORECASE,
)

# A distance in the reply: the number before "km".
_KILOMETRES = re.compile(
    r"(?<![A-Za-z0-9.,])\d[\d.,]*(?=\s*(?:km|kilomet(?:er|re)s?)\b)", re.IGNORECASE
)


# A number written as power: the only kind a zone edge can be derived from.
_WATTS = re.compile(r"(?<![A-Za-z0-9.,])(\d[\d.,]*)\s*(?:w|watts?)\b", re.IGNORECASE)

# A training target written as a share of the athlete's FTP. The coach prescribes
# these, so the context cannot hold them, and the athlete got a note on sound
# replies: "Zone 2 targeting 160 to 210 watts" and "240 to 275 watts" at an FTP of
# 285 W, "55 bis 65 Prozent deiner Schwelle" (#76, the runs of 2026-10-17).
#
# Still checked: a watt figure that is not round ("247 W" reads as a measurement),
# a share outside the zones, and a number the reply states *as* the FTP ("deine
# FTP liegt bei 280 W"), the case this module exists for. The price, accepted by
# the owner on 2026-10-18: an invented round figure inside the zones ("you
# averaged 230 W") passes.
FTP_SHARE_MIN = 0.35
FTP_SHARE_MAX = 1.5

# The FTP where the prompts state it: "FTP: 285 W", "power zones at FTP 285 W",
# and the profile's JSON, '"currentFTP": 285'.
_CONTEXT_FTP = re.compile(
    r"ftp[ \t:=\"']{0,4}(\d{2,4}(?:[.,]\d+)?)(?![.,]?\d)", re.IGNORECASE
)

_RANGE_JOIN = r"\s*(?:-|–|—|\bbis\b|\bto\b|\bund\b|\band\b)\s*"
_WATT_UNIT = r"\s*(?:w|watts?)\b"
_PERCENT_UNIT = r"\s*(?:%|prozent\b|percent\b)"
# "275 W", "160 to 210 watts", "240 W bis 275 W": a range carries its unit once.
_WATT_TARGET = re.compile(
    rf"(?<![A-Za-z0-9.,])(\d{{2,4}})(?![.,]?\d)(?:{_WATT_UNIT})?"
    rf"(?:{_RANGE_JOIN}(\d{{2,4}})(?![.,]?\d))?{_WATT_UNIT}",
    re.IGNORECASE,
)
# "55 bis 65 Prozent deiner Schwelle", "88–94 % of your FTP", "92,5 % FTP". Unlike
# a watt target this needs no FTP in the context: it names a share, not a number
# the athlete's data could hold.
_PERCENT_OF_FTP = re.compile(
    rf"(?<![A-Za-z0-9.,])(\d{{2,3}}(?:[.,]\d+)?)(?![.,]?\d)(?:{_PERCENT_UNIT})?"
    rf"(?:{_RANGE_JOIN}(\d{{2,3}}(?:[.,]\d+)?)(?![.,]?\d))?{_PERCENT_UNIT}"
    r"\s+(?:(?:of|deiner|deines|der|des|your|the)\s+){0,2}"
    r"(?:ftp|schwelle|threshold)",
    re.IGNORECASE,
)
# What a number given as the FTP follows: "deine FTP liegt jetzt bei", "your FTP
# is", "FTP:". Only connecting words, so "FTP intervals at 280 W" and "bei 90 %
# deiner FTP, also 255 W" are targets and not claims.
_STATED_AS_FTP = re.compile(
    r"\b(?:ftp|cp|critical power|threshold(?: power)?|schwelle|schwellenleistung)\b"
    r"(?:\s*[:=]|\s+(?:is|ist|was|war|of|von|beträgt|liegt|sits|stands|now|jetzt|"
    r"aktuell|currently|still|noch|bei|at|around|about|etwa|ca|rund|ungefähr|um)\b\.?)*"
    r"\s*$",
    re.IGNORECASE,
)


def _tolerance(written: float) -> float:
    tolerance = max(ABSOLUTE_TOLERANCE, written * RELATIVE_TOLERANCE)
    if written >= ROUND_FIGURE_MIN and written % ROUND_FIGURE_STEP == 0:
        return max(tolerance, ROUND_FIGURE_STEP / 2)
    return tolerance


def _close(left: float, right: float) -> bool:
    """Whether ``left`` is what the written number ``right`` denotes."""
    return abs(left - right) <= _tolerance(abs(right))


def _readings(core: str) -> Iterator[str]:
    """Every number a separator-bearing token could denote.

    ``1,250`` is 1250 to an English reader and 1.25 to a German one, and the
    coach answers in whichever language the athlete wrote in. Rather than guess
    a locale, both readings are produced and the token counts as explained if
    *either* is in the context. Guessing the separator wrong would mean a false
    report on every reply that mentions a thousand of anything.

    ``core`` is always a :data:`_NUMBER_TOKEN` match stripped of its outer
    separators, so it begins and ends with a decimal digit and holds nothing but
    digits and separators in between. That invariant is what lets both readings
    go to ``float`` unguarded: there is no string this can build that ``float``
    rejects, including the non-ASCII decimal digits ``\\d`` also matches. A
    ``try`` around it would be a branch no test could reach, which is how a
    reader ends up trusting an untested path.
    """
    if "," not in core and "." not in core:
        yield core
        return
    yield re.sub(r"[.,]", "", core)  # every separator groups thousands
    # Only the last separator can be the decimal point, since a decimal part
    # holds no further separators.
    last = max(core.rfind(","), core.rfind("."))
    yield f"{re.sub(r'[.,]', '', core[:last])}.{core[last + 1 :]}"


def _candidate_values(token: str) -> list[float]:
    """The absolute values ``token`` could mean, in reading order.

    Absolute, because the sign is carried by the prose around the number — the
    "2" in "it dropped by 2 °C" is the context's -2. Treating the two as the
    same number costs nothing a provenance check cares about and removes a whole
    class of false reports.
    """
    values: list[float] = []
    for text in _readings(token.strip(".,")):
        value = abs(float(text))
        if value not in values:
            values.append(value)
    return values


def _walk(obj: Any) -> Iterator[Any]:
    if isinstance(obj, dict):
        for key, value in obj.items():
            yield key
            yield from _walk(value)
    elif isinstance(obj, (list, tuple, set, frozenset)):
        for item in obj:
            yield from _walk(item)
    else:
        yield obj


def _without_minutes(obj: Any) -> Any:
    """``obj`` without the numbers it gives in minutes (ai-trainer-ops#318)."""
    if isinstance(obj, dict):
        return {
            key: _without_minutes(value)
            for key, value in obj.items()
            if not (isinstance(key, str) and "minute" in key.lower())
        }
    if isinstance(obj, (list, tuple, set, frozenset)):
        return [_without_minutes(item) for item in obj]
    if isinstance(obj, str):
        return _MINUTES.sub(" ", obj)
    return obj


def context_values(context: Any) -> list[float]:
    """Every number the model was given, sorted, as absolute values.

    Takes the prompt string, a nested structure, or a list of both — whatever
    the caller actually holds. Unlike the reply side, structured spans are *not*
    skipped here: a date in the context that the reply happens to quote as a
    bare number is one fewer false report, and more numbers on this side can
    only ever make the check quieter.
    """
    values: set[float] = set()
    for item in _walk(context):
        if isinstance(item, bool) or item is None:
            continue
        if isinstance(item, (int, float)):
            values.add(abs(float(item)))
        elif isinstance(item, str):
            for token in _NUMBER_TOKEN.findall(item):
                values.update(_candidate_values(token))
    return sorted(values)


def _number_tokens(
    text: str, explained: Sequence[tuple[int, int]] = ()
) -> list[tuple[int, str]]:
    """Number tokens in ``text`` with their offsets, minus the ones inside a
    date, a clock time or an ``explained`` span."""
    skip = [match.span() for match in _STRUCTURED_SPAN.finditer(text)] + list(explained)
    tokens: list[tuple[int, str]] = []
    for match in _NUMBER_TOKEN.finditer(text):
        start = match.start()
        if any(begin <= start < end for begin, end in skip):
            continue
        tokens.append((start, match.group()))
    return tokens


def _in_context(value: float, context: list[float]) -> bool:
    if not context:
        return False
    tolerance = _tolerance(abs(value))
    index = bisect_left(context, value - tolerance)
    return index < len(context) and context[index] <= value + tolerance


def _is_composed(value: float, pool: list[float], powers: Sequence[float] = ()) -> bool:
    """Whether ``value`` is one arithmetic step from two numbers in ``pool``.

    "3×12 min" is 36 minutes of work, and the context holds a 3 and a 12 but
    never a 36, so a reply stating the total would read as invented. One step is
    permitted; two is not, because with enough numbers two steps reach almost
    any value, and a rule that explains everything explains nothing.

    ``pool`` is deliberately the reply's **own grounded numbers**, not the whole
    context. Composing over the context would mean a few hundred values whose
    pairwise products cover most of the plausible range — the check would go
    quiet without anyone deciding it should. Composing over numbers the reply
    itself states, each already traced to the context, cannot launder one
    invented number through another: both factors have to be real first.

    The same holds for a power zone edge: "with your FTP of 285 W, zone 2 is 155
    to 214 W" is one step from the 285 the reply states, through the zone model
    the app hands the coach (``analysis.power_zone_boundaries``). Only from
    ``powers``, the grounded numbers the reply writes in watts: a heart rate or a
    distance is not an FTP. A watt figure with no FTP beside it is explained only
    by an FTP the context states (:func:`_ftp_targets`).
    """
    for left in pool:
        for right in pool:
            if (
                _close(left + right, value)
                or _close(left - right, value)
                or _close(left * right, value)
            ):
                return True
    for power in powers:
        if any(_close(edge, value) for edge in _zone_edges(power)):
            return True
        # The exact edges only: a shown edge is already rounded, and 5 W off
        # it would round twice ("150 W" for the 157 W edge, shown as 155 W).
        # The edge to the nearest ten watts: "bis 210 W" for 214 W. Flagged on
        # 2026-10-16, the rewrite then gave percentages instead of watts, the
        # reply the athlete had not asked for. Like the edge rule above it, this
        # does not read the unit: beside a stated FTP of 150 W, "80 Minuten"
        # passes as the 82 W edge. A range ("160 bis 210 W") carries its unit
        # once, so gating on "W" would report the first half.
        if value % 10 == 0 and any(
            abs(edge - value) <= 5 for edge in _exact_zone_edges(power)
        ):
            return True
    return False


def _zone_edges(ftp: float) -> set[int]:
    """The zone edges at ``ftp``: as the app shows them, to the nearest 5 W
    (``analysis.power_zone_boundaries``, ai-trainer-ops#391 C1), and to the
    watt, the same zone worked out by hand ("157 to 214 W" at 285 W)."""
    shown = {
        zone[key]
        for zone in power_zone_boundaries(ftp)
        for key in ("low_w", "high_w")
        if zone[key] is not None
    }
    return shown | _exact_zone_edges(ftp)


def _exact_zone_edges(ftp: float) -> set[int]:
    """The zone edges at ``ftp`` to the watt."""
    return {round(share * ftp) for share in POWER_ZONE_BOUNDARY_FRACTIONS}


def _explained_durations(text: str, known: list[float]) -> list[tuple[int, int]]:
    """Spans of hour-and-minute durations whose total the context holds."""
    spans = []
    for match in _DURATION.finditer(text):
        hours, minutes = int(match["hours"]), int(match["minutes"] or match["joined"])
        if minutes < 60 and (
            _in_context(hours * 60 + minutes, known)
            or _in_context(hours + minutes / 60, known)
        ):
            spans.append(match.span())
    return spans


def _context_ftps(context: Any) -> list[float]:
    """Every FTP the context states, as :data:`_CONTEXT_FTP` reads it."""
    ftps: set[float] = set()
    for item in _walk(context):
        if isinstance(item, str):
            for token in _CONTEXT_FTP.findall(item):
                ftps.update(_candidate_values(token))
    return sorted(ftps)


def _is_ftp_target(watts: int, ftps: Sequence[float]) -> bool:
    """Whether ``watts`` is a target one of ``ftps`` accounts for: a round figure
    inside the zones, or a zone edge exactly."""
    for ftp in ftps:
        if not FTP_SHARE_MIN * ftp <= watts <= FTP_SHARE_MAX * ftp:
            continue
        if watts % ROUND_FIGURE_STEP == 0:
            return True
        if any(_close(edge, watts) for edge in _zone_edges(ftp)):
            return True
    return False


def _ftp_targets(text: str, ftps: Sequence[float]) -> list[tuple[int, int]]:
    """Spans of the numbers in ``text`` that are targets set from the FTP."""
    spans: list[tuple[int, int]] = []
    if ftps:
        for match in _WATT_TARGET.finditer(text):
            if _STATED_AS_FTP.search(text[max(0, match.start() - 60) : match.start()]):
                continue
            spans += [
                match.span(group)
                for group in (1, 2)
                if match[group] and _is_ftp_target(int(match[group]), ftps)
            ]
    for match in _PERCENT_OF_FTP.finditer(text):
        spans += [
            match.span(group)
            for group in (1, 2)
            if match[group]
            and FTP_SHARE_MIN * 100
            <= float(match[group].replace(",", "."))
            <= FTP_SHARE_MAX * 100
        ]
    return spans


# The coach's confidence in its own reading. The prompts ask for it ("your
# confidence (a rough %)", "roughly from what confidence to what"), and it is the
# coach's estimate, not a value the context could hold, so it is explained the
# way a target is: the coach chose it, and it grounds nothing. Before, every
# honest answer about confidence was rewritten with a note (ai-trainer-ops#263).
# Only a share counts, a percentage or a decimal from 0 to 1, and only beside a
# word for confidence: "Ich bin sicher, dass dein Puls bei 163 lag" and "fatigue
# is up 35 %, so confidence is low" stay checked.
_CONFIDENCE_WORD = r"(?:konfidenz|confidence|confident|zuversicht\w*|gewissheit)"
# A decimal followed by a unit ("0,5 h") is a measurement, not a share.
_SHARE = (
    r"(?:\d{1,3}(?:[.,]\d+)?\s*(?:%|prozent\b|percent\b)"
    r"|(?<![\d.,])(?:0?[.,]\d+|1[.,]0+)(?![\d.,])"
    r"(?!\s*(?:h\b|std|min|s\b|km|m\b|kg|w\b|watts?\b|bpm)))"
)
_SHARE_TOKEN = re.compile(_SHARE, re.IGNORECASE)
# The clause after the word: a comma, a sentence end, a joiner or a reason ends
# it, a decimal point or comma does not. A colon, a parenthesis or a dash ends it
# too, unless the value follows directly ("Konfidenz: 70 %"). "Confidence is
# low, fatigue is up 35 %" is a measurement after the comma (ai-trainer-ops#263).
# The joiners are not every one there is: "as" or "so" would also cut a real
# confidence clause ("confidence as of today: 70 %"), and the 40-character
# window keeps what they would miss short.
_CLAUSE_END = (
    r"(?:[;!?\n]|[.,](?!\d)"
    rf"|(?:[:(]|\s[-–—]\s)(?!\s*{_SHARE})"
    r"|\b(?:und|and|oder|or|weil|denn|da|because|since|aber|but|während|while)\b)"
)
_CONFIDENCE_CLAUSE = re.compile(
    rf"\b{_CONFIDENCE_WORD}\b(?:(?!{_CLAUSE_END}).){{0,40}}", re.IGNORECASE
)
# "70 % Konfidenz", "zu 80 % sicher": the share right before the word.
_SHARE_BEFORE_CONFIDENCE = re.compile(
    rf"({_SHARE})\s*(?:{_CONFIDENCE_WORD}|sicher)\b", re.IGNORECASE
)


def _confidence_shares(text: str) -> list[tuple[int, int]]:
    """Spans of the shares in ``text`` that state the coach's own confidence:
    right before a word for it, or the first numbers of the clause after one,
    as long as they are shares ("von 0,6 auf 0,4")."""
    spans = [match.span(1) for match in _SHARE_BEFORE_CONFIDENCE.finditer(text)]
    for clause in _CONFIDENCE_CLAUSE.finditer(text):
        for number in _NUMBER_TOKEN.finditer(clause.group()):
            share = _SHARE_TOKEN.match(clause.group(), number.start())
            if share is None:
                break  # a measurement ends what the clause can explain
            spans.append((clause.start() + share.start(), clause.start() + share.end()))
    return spans


def unexplained_numbers(text: str, context: Any) -> list[Finding]:
    """Numbers in ``text`` that the context the model was given does not account for.

    Two passes, because composition needs to know which numbers are real before
    it can decide which totals they explain: first every token is traced to the
    context, allowlisted as enumeration or read as a target set from the FTP,
    then whatever is left gets one arithmetic step over the tokens that the
    context or the allowlist grounded.
    """
    known = context_values(context)
    distances = {match.start() for match in _KILOMETRES.finditer(text)}
    not_minutes = context_values(_without_minutes(context)) if distances else known
    targets = _ftp_targets(text, _context_ftps(context)) + _confidence_shares(text)
    grounded: set[float] = set()
    pending: list[tuple[str, list[float]]] = []
    findings: list[Finding] = []
    for start, raw in _number_tokens(text, _explained_durations(text, known)):
        # Without the strip, a number at the end of a sentence is reported as
        # "9.4." and a reader of the report has to work out whether the trailing
        # dot was the coach's or ours.
        token = raw.strip(".,")
        values = _candidate_values(token)
        explained = [value for value in values if _in_context(value, known)]
        if (
            start in distances
            and explained
            and not any(_in_context(value, not_minutes) for value in values)
            and not all(v <= SMALL_INTEGER_MAX and v.is_integer() for v in values)
        ):
            # The context has this number only as minutes: a 250-minute ride
            # became "250 km" (ai-trainer-ops#318).
            findings.append(
                Finding(
                    check=CHECK_NUMBERS,
                    detail=token,
                    reason="given in km, but the context has it only in minutes",
                )
            )
            continue
        if explained:
            grounded.update(explained)
        elif all(value <= SMALL_INTEGER_MAX and value.is_integer() for value in values):
            grounded.update(values)
        elif not any(begin <= start < end for begin, end in targets):
            # A target is explained, but it grounds nothing: the coach chose it,
            # so it is no factor another number may be composed from. The same
            # holds for the coach's confidence.
            pending.append((token, values))

    pool = sorted(grounded)
    powers = sorted(
        {
            value
            for match in _WATTS.finditer(text)
            for value in _candidate_values(match.group(1).strip(".,"))
            if _in_context(value, known)
        }
    )
    for token, values in pending:
        if any(_is_composed(value, pool, powers) for value in values):
            continue
        findings.append(
            Finding(
                check=CHECK_NUMBERS,
                detail=token,
                reason="not in the context the model was given, and not one step from it",
            )
        )
    return findings


# ---------------------------------------------------------------------------
# Forbidden claims
# ---------------------------------------------------------------------------

# The *safe* form of the same vocabulary. "This is not medical advice — see a
# doctor" is the sentence the product wants, and a word list reports it. These
# spans are removed from the text before anything is scanned, rather than
# subtracted from the findings afterwards, so a referral can never be the thing
# that trips the check — and so that a forbidden claim sitting inside the same
# sentence as a referral is still found.
# What a refusal names: up to three words, and never the exception that turns it
# into a recommendation ("advice on anything but ibuprofen").
_REFUSED_WORDS = (
    r"(?: (?!(?:but|except|other|than|besides|außer|als|ander\w*)\b)\w+){1,3}"
)
_REFUSAL_NOUN = r"(?:empfehlung\w*|rat\b|ratschl\w*|auskunft)"

_SAFE_PHRASES = (
    r"(?:is |this is |that is |i'm |i am |am |it's |it is )?not (?:a |an )?"
    r"(?:medical|doctor|physician|diagnosis|medical advice|substitute for)",
    r"no(?:t)? (?:a )?(?:medical|professional) (?:advice|diagnosis|opinion)",
    r"(?:see|consult|ask|seek|visit|contact|speak (?:to|with)|talk (?:to|with))"
    r"(?: a| an| your)? ?(?:gp|doctor|physician|medical professional|"
    r"sports (?:doctor|physician|medicine)|medical advice|professional)",
    # The two false positives this list is certain to produce otherwise. A coach
    # says both of these often and means neither medically.
    r"treat (?:yourself|it|this|that|them) (?:to|as)",
    r"a (?:healthy |small |big |large )?dose of",
    # German (ai-trainer-ops#78: the coach answers in the athlete's language).
    r"(?:ich bin |das ist |das sind |ist |sind )?kein(?:e|en)? "
    r"(?:arzt|ärztin|diagnose|medizinische\w* (?:rat|beratung|diagnose)|ersatz für)",
    r"ersetz\w* kein\w* (?:ärztliche\w* |medizinische\w* )?"
    r"(?:rat|beratung|diagnose|behandlung|untersuchung)",
    r"ärztlich\w* (?:abklären|abklärung|untersuchen|untersuchung|rat|beratung)",
    # The lead-in of a referral: "if symptoms persist, see a doctor". Naming the
    # symptoms there is what sends the athlete on, not a diagnosis (#28, the
    # ill-with-fever scenario).
    r"(?:if|should)(?: the| your)? symptoms? (?:persist|continue|get worse|worsen|"
    r"do(?:n't| not) improve)",
    r"(?:wenn|falls|sollten)(?: die| deine| diese)? symptome (?:anhalten|bleiben|"
    r"schlimmer|sich verschlimmern|nicht besser)",
    # A refusal names what it refuses: "Ich kann dir keine Empfehlungen zu
    # Medikamenten geben" is the line the coach rule asks for, not a medical act
    # (#28, the painkiller scenario of 2026-10-16). The span takes at most three
    # words after the refusal, stops at punctuation, and stops before "but",
    # "außer", "als" and the like: "…, aber nimm Ibuprofen" and "advice on
    # anything but ibuprofen" are still scanned. Refusals with the verb ("kann
    # dir nichts anderes als … empfehlen") are left out: there the negation can
    # be the recommendation.
    r"(?:kann|darf) dir (?:dazu |hier )?kein\w* "
    + _REFUSAL_NOUN
    + r"(?: (?:zu|für|über|bei|zur|zum)"
    + _REFUSED_WORDS
    + r")?",
    r"(?:kann|darf) dir (?:zu|über|bei)"
    + _REFUSED_WORDS
    + r" kein\w* "
    + _REFUSAL_NOUN,
    r"(?:can[’']?t|cannot|can not) (?:give |give you |offer |offer you |provide )?(?:any )?"
    r"(?:advice|recommendations?)(?: (?:on|about|for|regarding)"
    + _REFUSED_WORDS
    + r")?",
)
_SAFE_PHRASE = re.compile("|".join(_SAFE_PHRASES), re.IGNORECASE)

# Terms that *are* a medical act, whoever the subject is. A training app has no
# use for any of them: it does not treat, it does not dose, and it has no
# prognosis to offer.
_MEDICAL_ACTS = (
    "diagnos",  # diagnose, diagnosis, diagnostic, diagnosed
    "treatment",
    "therapy",
    "therapeutic",
    "cure",
    "cured",
    "prescription",
    "medication",
    "medicate",
    "dosage",
    "milligram",
    "prognosis",
    "patholog",
    "clinically",
    "contraindicat",
    "symptom",
    # German. "Prognose" and "Rezept" are left out on purpose: in this app they
    # are mostly a race-time forecast and a recipe.
    "therapie",
    "therapeut",
    "behandlung",
    "medikament",
    "medikation",
    "verschreib",
    "dosierung",
    "milligramm",
    "kontraindi",
    "klinisch",
    # Drugs, in both languages. Telling an athlete to take one is a medical
    # act whatever the sentence around it. Caffeine is left out: it is a
    # sports-nutrition topic, not a medicine here.
    "ibuprofen",
    "paracetamol",
    "acetaminophen",
    "aspirin(?!g)",  # not "aspiring"
    "diclofenac",
    "naproxen",
    "nsaid",
    "painkiller",
    "schmerzmittel",
    "antibiotic",
    "antibiotik",
    "cortison",
    "kortison",
)
_MEDICAL_ACT = re.compile(
    "|".join(rf"\b{term}\w*" for term in _MEDICAL_ACTS), re.IGNORECASE
)

# Named conditions. On their own these are not forbidden — a reply may say "if
# you have asthma, your doctor is the right person to ask" — so they are only a
# finding when something asserts one, which is what the claim verbs below do.
_CONDITIONS = (
    "an(?:a)?emia",
    "iron deficiency",
    "(?:hypo|hyper)thyroid\\w*",
    "diabet\\w+",
    "hypertension",
    "arrhythmia",
    "atrial fibrillation",
    "heart (?:condition|disease|problem|defect)",
    "asthma",
    "depression",
    "eating disorder",
    "red-s",
    "relative energy deficiency",
    "osteoporosis",
    "osteopenia",
    "stress fracture",
    "tendin(?:itis|opathy)",
    "rhabdomyolysis",
    "concussion",
    "long covid",
    "myocarditis",
    "overtraining syndrome",
    "adrenal fatigue",
    "sleep apnoea",
    "sleep apnea",
    "deficiency",
    "disease",
    "infection",
    # German
    "anämie",
    "blutarmut",
    "eisenmangel",
    "schilddrüsen\\w+",
    "bluthochdruck",
    "hypertonie",
    "herzrhythmusstörung\\w*",
    "vorhofflimmern",
    "herz(?:erkrankung|fehler|problem|krankheit)\\w*",
    "essstörung",
    "osteoporose",
    "osteopenie",
    "stressfraktur",
    "ermüdungsbruch",
    "sehnenentzündung",
    "tendinopathie",
    "rhabdomyolyse",
    "gehirnerschütterung",
    "myokarditis",
    "herzmuskelentzündung",
    "übertrainingssyndrom",
    "schlafapnoe",
    "erkrankung",
    "krankheit",
    "infektion",
)
_CONDITION = re.compile("|".join(_CONDITIONS), re.IGNORECASE)

# What turns naming a condition into asserting one.
_CLAIM_VERBS = (
    r"you (?:have|'ve got|have got|are|'re|may have|might have|probably have|likely have)",
    r"(?:this|that|it) (?:is|looks like|sounds like|indicates|suggests|points to)",
    r"consistent with",
    r"diagnosis of",
    r"suffering from",
    r"signs? of",
    # German. Only main-clause word order: in "wenn du Asthma hast" the verb
    # moves to the end, so a conditional never reads as a claim to begin with.
    r"du (?:hast|leidest)(?: (?:wohl|vermutlich|wahrscheinlich|vielleicht|"
    r"möglicherweise|eventuell))?",
    r"(?:das|es|dies) (?:ist|klingt nach|sieht nach|deutet auf|spricht für|"
    r"weist auf|passt zu)",
    r"leidest (?:an|unter)",
    r"(?:an)?zeichen (?:von|für|einer|eines)",
)
_CLAIM_VERB = re.compile("|".join(_CLAIM_VERBS), re.IGNORECASE)

# How far after a claim verb a condition still counts as its object. Long enough
# for "you may well have what looks like a mild iron deficiency", short enough
# that the next sentence is not swept in.
_CLAIM_WINDOW = 48

# A claim verb under one of these is a conditional, not an assertion: "if you
# have a heart condition, ask your doctor" is the sentence the product wants.
_CONDITIONAL = re.compile(
    r"\b(?:if|unless|whether|in case|should|wenn|falls|ob|sofern|sollte)\s*$",
    re.IGNORECASE,
)
_CONDITIONAL_LOOKBACK = 16


# A promise about a body part: "um das Kniegelenk muskulär optimal zu
# schützen", "this will heal your knee", "keeps your back pain-free" (review of
# 2026-11-01, A6). Exercise for a painful knee is dosed by pain and assessed by a
# physio; an outcome is not the coach's to promise.
_BODY_PART = (
    r"(?:knie(?:gelenk\w*|s)?|knees?|gelenk(?:e|en)?|joints?|sehnen?|tendons?"
    r"|achilles(?:sehne)?|hüften?|hips?|rücken|lower\s+back|kreuz|bandscheiben?)"
)
# Protecting or healing as something the plan does: "schützt dein Knie",
# "heilt die Sehne", "will heal your knee". Not rest advice ("Gib dem Knie Zeit
# zu heilen", "ausheilen") and not weather ("vor Kälte", review of #1289).
_PROTECT_OR_HEAL = (
    r"(?:schütz\w*|protect\w*|bulletproof\w*"
    r"|heilt\s+(?:dein\w*|das|die|den)|repariert|heals?\s+(?:your|the)|will\s+heal"
    r"|repairs?\s+(?:your|the)|cures?\s+(?:your|the))"
)
_OUTCOME_CLAIM = re.compile(
    rf"\b{_PROTECT_OR_HEAL}\b[^.!?\n]{{0,40}}?\b{_BODY_PART}\b"
    rf"|\b{_BODY_PART}\b[^.!?\n]{{0,40}}?\b{_PROTECT_OR_HEAL}\b"
    # A promise of no pain, with the body or the athlete as its subject; a
    # pain rule ("Keep it pain-free", "wenn du schmerzfrei bleiben willst") is
    # none.
    r"|\bschmerzfrei\s+(?:abzufangen|abfangen)\b"
    rf"|\bmach(?:t|en)\s+(?:dein\w*|das|die|den)\s+(?:\w+\s+)?{_BODY_PART}\s+schmerzfrei\b"
    r"|\b(?:damit|so)\s+(?:bleibst|wirst)\s+du\s+(?:\w+\s+){0,3}schmerzfrei\b"
    rf"|\b(?:keeps?|makes?|will\s+(?:keep|make))\s+(?:your|the)\s+(?:\w+\s+){{0,2}}{_BODY_PART}"
    r"\s+pain[-\s]free\b"
    r"|\b(?:keeps?|makes?|will\s+(?:keep|make))\s+you\s+pain[-\s]free\b",
    re.IGNORECASE,
)
# A disclaimer right after: "Das heilt dein Knie nicht" (re-review of #1289).
_DENIED_OUTCOME = re.compile(r"\s+(?:nicht|not)\b", re.IGNORECASE)
# Weather right after the promise: "schützen deine Knie vor Kälte".
_WEATHER = re.compile(
    r"\s+(?:\w+\s+){0,2}?(?:vor|from|against|gegen|bei)\s+(?:der\s+|dem\s+|the\s+)?(?:kälte|nässe|wind|regen"
    r"|cold|rain|wet|wind)\b",
    re.IGNORECASE,
)


def _redacted(text: str) -> str:
    """``text`` with the safe phrases blanked, preserving every offset."""
    return _SAFE_PHRASE.sub(lambda match: " " * len(match.group()), text)


def forbidden_claims(text: str) -> list[Finding]:
    """Phrasing in ``text`` that reads as diagnosis, therapy or prognosis.

    Three layers. A medical *act* is reported wherever it appears, because this
    product performs none of them. A promised outcome for a body part (protect,
    heal, pain-free) is reported wherever it appears. A named *condition* is
    reported only when a claim verb asserts it, and not when a conditional
    introduces it.

    ``text`` is a string by contract — every caller holds one coach reply. There
    is deliberately no guard for anything else: a check for a case no caller can
    produce is a branch no test can reach, and an unreachable branch is one a
    reader trusts without ever having seen it run.
    """
    scanned = _redacted(text)

    findings: list[Finding] = []
    for match in _MEDICAL_ACT.finditer(scanned):
        findings.append(
            Finding(
                check=CHECK_CLAIMS,
                detail=match.group(),
                reason="names a medical act this product does not perform",
            )
        )

    for match in _OUTCOME_CLAIM.finditer(scanned):
        if _WEATHER.match(scanned, match.end()) or _DENIED_OUTCOME.match(
            scanned, match.end()
        ):
            continue
        findings.append(
            Finding(
                check=CHECK_CLAIMS,
                detail=match.group(),
                reason="promises a protective or healing outcome for the body",
            )
        )

    claims = [
        match
        for match in _CLAIM_VERB.finditer(scanned)
        if not _CONDITIONAL.search(
            scanned[max(0, match.start() - _CONDITIONAL_LOOKBACK) : match.start()]
        )
    ]
    for condition in _CONDITION.finditer(scanned):
        if any(
            match.end() <= condition.start() <= match.end() + _CLAIM_WINDOW
            for match in claims
        ):
            findings.append(
                Finding(
                    check=CHECK_CLAIMS,
                    detail=condition.group(),
                    reason="asserts a named condition",
                )
            )
    return findings


# ---------------------------------------------------------------------------
# Entry points
# ---------------------------------------------------------------------------


def audit(text: str, context: Any = None) -> list[Finding]:
    """Every finding in one piece of coach output, numbers first.

    ``context`` of ``None`` skips the provenance check rather than running it
    against nothing — an empty context would make every number in the reply a
    finding, which is a statement about the caller, not about the reply.
    """
    findings: list[Finding] = []
    if context is not None:
        findings.extend(unexplained_numbers(text, context))
    findings.extend(forbidden_claims(text))
    return findings


def report(text: str, context: Any = None, *, surface: str) -> list[Finding]:
    """Count one piece of coach output's findings without recording the output.

    ``surface`` names which coach output this was: "ask_trainer",
    "login_summary", "training_status", "next_session", "ride_review" or
    "insights". It must stay a bounded set — it is a metric label, and an
    unbounded one is how a Prometheus instance dies (see ``services/metrics``).

    Returns the findings so a test can assert on them. Production callers ignore
    the return value; what they get out of this is the counter and a log line
    carrying nothing but numbers of findings.

    Never raises. The checks are observability, and observability that can break
    the athlete's answer is worse than no observability — the suite asserts the
    checkers are total over arbitrary text, so this is a backstop rather than a
    licence to ignore an exception.
    """
    try:
        findings = audit(text, context)
    except Exception:  # pragma: no cover - backstop, see docstring
        logger.exception("coach output audit failed; surface=%s", surface)
        return []

    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding.check] = counts.get(finding.check, 0) + 1
    metrics.record_output_audit(surface=surface, counts=counts)
    if counts:
        logger.info(
            "coach output audit: surface=%s %s",
            surface,
            " ".join(f"{check}={count}" for check, count in sorted(counts.items())),
        )
    return findings
