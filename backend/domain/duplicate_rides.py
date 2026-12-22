"""When two stored rides are one recording kept twice (ai-trainer-ops#404).

An intervals.icu ride's number is a 63-bit hash of its id. JavaScript numbers are
float64, so on the way through the browser it was rounded, and the activity list
the browser sent back for analysis stored the ride under the rounded number.
The background sync stored the same ride under its real id. Nothing compared the
two until 2026-06-21, and the list has carried the id as text since 2026-07-19.

Two things live here: how to recognise a rounded number, which the import path
uses so that such a ride is found again, and what it takes to call two stored
rows one ride, which the repair uses before it removes one
(:mod:`services.duplicate_ride_repair`).
"""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from domain import power_correction as pc
from domain.activity_identity import activity_family, clock_start

# The largest integer up to which every whole number is a float64.
MAX_SAFE_INTEGER = 2**53 - 1
# Whole numbers that share a float64 lie at most this far apart, up to 2^63.
ROUNDING_SPAN = 1024

# A session typed in by hand or a file the athlete uploaded: never merged.
NEVER_MERGED_SOURCES = frozenset({"logged", "fit"})

# On the kept row's ``source_metadata``: the removed rows, column by column.
MERGED_KEY = "merged_duplicates"

START_TOLERANCE_SECONDS = 120
# Two providers compute the same figure a little differently.
MATCH_RATIO = 0.05
# Without a start time on both rows the figures alone must carry it.
STRICT_RATIO = 0.02
CONTRADICTION_RATIO = 0.10


def is_browser_rounded(activity_id: int) -> bool:
    """Whether this is a whole number as JavaScript writes a rounded one.

    It prints the shortest digits that name the float64 and fills up with zeros,
    which Python's ``repr`` of a float does too. About one real hash in five
    hundred looks the same, so callers also ask whether the row has another id.
    """
    if activity_id <= MAX_SAFE_INTEGER:
        return False
    return int(Decimal(repr(float(activity_id)))) == activity_id


def same_number_in_a_browser(activity_id: int, other_id: int) -> bool:
    """Whether two large ids became one number once a browser had read them."""
    return min(activity_id, other_id) > MAX_SAFE_INTEGER and float(
        activity_id
    ) == float(other_id)


def has_only_a_rounded_id(activity_id: int, external_id: str | None) -> bool:
    """The number is rounded and the text id is only that number again."""
    return is_browser_rounded(activity_id) and external_id in (None, str(activity_id))


def _measured(row: Any, column: str) -> float | None:
    """A power figure as the meter gave it: a correction may cover one row only."""
    stored = row.power_correction
    raw = stored.get("raw") if isinstance(stored, dict) else None
    if isinstance(raw, dict) and raw.get(column) is not None:
        return float(raw[column])
    value = getattr(row, column)
    return float(value) if value is not None else None


def _apart(a: float | None, b: float | None) -> float | None:
    """How far two figures are apart, as a share of the larger; None if unknown."""
    if not a or not b or a <= 0 or b <= 0:
        return None
    return abs(a - b) / max(a, b)


def _figures_apart(kept: Any, copy: Any) -> list[float]:
    """Normalized power, heart rate and distance, where both rows have them.

    Average power is left out: the list held the normalized power in its place.
    """
    pairs = (
        (_measured(kept, pc.RAW_NP), _measured(copy, pc.RAW_NP)),
        (kept.avg_heart_rate_bpm, copy.avg_heart_rate_bpm),
        (kept.distance_km, copy.distance_km),
    )
    return [apart for pair in pairs if (apart := _apart(*pair)) is not None]


def may_be_compared(kept: Any, copy: Any) -> bool:
    """Whether ``copy`` could be the rounded copy of ``kept`` at all."""
    return (
        kept.activity_source not in NEVER_MERGED_SOURCES
        and copy.activity_source not in NEVER_MERGED_SOURCES
        and has_only_a_rounded_id(copy.strava_activity_id, copy.external_activity_id)
        and not has_only_a_rounded_id(
            kept.strava_activity_id, kept.external_activity_id
        )
        and kept.activity_date == copy.activity_date
        and activity_family(kept.sport_type) == activity_family(copy.sport_type)
    )


def id_proves_it(kept: Any, copy: Any) -> bool:
    """The copy's number is the kept ride's own, rounded."""
    return same_number_in_a_browser(kept.strava_activity_id, copy.strava_activity_id)


def recording_proves_it(kept: Any, copy: Any) -> bool:
    """The same source, start and figures, under a number that cannot be the ride's.

    A rounded number on a Strava row is not Strava's, whose ids are far smaller:
    rows stored before 2026-06-11 carried no source and were all labelled Strava.
    """
    if (
        kept.activity_source != copy.activity_source
        or kept.strava_activity_id > MAX_SAFE_INTEGER
    ):
        return False
    figures = _figures_apart(kept, copy)
    if any(apart > CONTRADICTION_RATIO for apart in figures):
        return False
    duration = _apart(kept.duration_seconds, copy.duration_seconds)
    if duration is None:
        return False
    start = clock_start(kept.activity_start_datetime)
    other = clock_start(copy.activity_start_datetime)
    if start is None or other is None:
        return duration <= STRICT_RATIO and any(
            apart <= STRICT_RATIO for apart in figures
        )
    if abs((start - other).total_seconds()) > START_TOLERANCE_SECONDS:
        return False
    # One of the two may hold the time with pauses: then the figures decide.
    return duration <= MATCH_RATIO or any(apart <= MATCH_RATIO for apart in figures)


def find_pairs(rows: Sequence[Any]) -> tuple[list[tuple[Any, Any]], int]:
    """``(kept, copy)`` for each ride stored twice, and how many stay in doubt.

    A copy the id proves is taken first. A pair the recording proves has to be
    the only one either row could form. In doubt is a copy with another ride of
    its sport on its day that it was not shown to be.
    """
    copies = [
        row
        for row in rows
        if has_only_a_rounded_id(row.strava_activity_id, row.external_activity_id)
    ]
    pairs: list[tuple[Any, Any]] = []
    unsettled: list[tuple[Any, list[Any]]] = []
    for copy in copies:
        candidates = [row for row in rows if may_be_compared(row, copy)]
        if not candidates:
            continue
        by_id = [row for row in candidates if id_proves_it(row, copy)]
        if len(by_id) == 1:
            pairs.append((by_id[0], copy))
            continue
        matching = [row for row in candidates if recording_proves_it(row, copy)]
        unsettled.append((copy, matching))

    claims: dict[int, int] = {}
    for _copy, matching in unsettled:
        for row in matching:
            claims[id(row)] = claims.get(id(row), 0) + 1
    taken = {id(kept) for kept, _copy in pairs}
    in_doubt = 0
    for copy, matching in unsettled:
        if (
            len(matching) == 1
            and claims[id(matching[0])] == 1
            and id(matching[0]) not in taken
        ):
            pairs.append((matching[0], copy))
        else:
            in_doubt += 1
    settled = [pair for pair in pairs if not _loses_the_load(*pair)]
    return settled, in_doubt + len(pairs) - len(settled)


def _loses_the_load(kept: Any, copy: Any) -> bool:
    """The copy has a load and the ride to keep has none: merging would lose it."""
    return kept.tss is None and copy.tss is not None
