"""When a stored login summary can be shown again instead of written anew.

ai-trainer-ops#391 (C14). The dashboard's training summary is a model call, and
the summary was cleared by every upstream notification: a recalculation that
changed nothing, a second device asking for the same ride, a plan write that
only restamped notes. Each clear meant a new call on the next dashboard load,
from the same inputs, for the same text.

A summary is now stored with the *basis* it was written from: a digest of every
input its prompt is built from except the date. The same basis is the same
inputs. On the day it was written that is the whole question. On a later day
the text may have gone stale through the calendar alone, so it is shown again
only when it names no day relative to the day it was written ("tomorrow",
"heute", "next Tuesday") and no planned session has come due since: the "next
session" it describes is then still the next one. After
:data:`MAX_REUSE_DAYS` it is written anew regardless.

Pure: no database, no model call.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Any, Iterable

# A week: the summary reads as "recent training", and a week-old brief about
# a quiet week is still the brief, but not longer than that.
MAX_REUSE_DAYS = 7

# Words that are only true on the day they were written. Case-insensitive and
# on word boundaries. German "morgen" also matches "Morgen" (morning): a false
# positive only costs one regeneration.
_RELATIVE_DAY = re.compile(
    r"\b(?:"
    r"today|tonight|tomorrow|yesterday|"
    r"(?:this|next|last|coming)\s+(?:week|weekend|monday|tuesday|wednesday|thursday|"
    r"friday|saturday|sunday)|"
    r"heute|heut|morgen|übermorgen|uebermorgen|gestern|vorgestern|"
    r"(?:diese|nächste|naechste|kommende|letzte)n?\s+woche|"
    r"(?:dieses|nächstes|naechstes|kommendes|letztes)\s+wochenende|"
    r"(?:diesen|nächsten|naechsten|kommenden|letzten|am\s+kommenden)\s+"
    r"(?:montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag)"
    r")\b",
    re.IGNORECASE,
)


def basis_of(parts: dict[str, Any]) -> str:
    """A digest of the summary's inputs; equal digests mean equal inputs."""
    encoded = json.dumps(parts, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def names_a_relative_day(text: str) -> bool:
    """Does the text say a day relative to when it was written?"""
    return _RELATIVE_DAY.search(text or "") is not None


def _is_session(day: object) -> bool:
    if not isinstance(day, dict):
        return False
    kind = str(day.get("workoutType") or day.get("workout_type") or "rest").lower()
    return kind != "rest"


def session_came_due(plan: Iterable[object] | None, since: date, today: date) -> bool:
    """Was a planned session dated on ``since`` or later, but before ``today``?

    Such a session was "today" or "next" when the summary was written and is
    in the past now.
    """
    for day in plan or ():
        if not _is_session(day):
            continue
        try:
            when = date.fromisoformat(str(day.get("date"))[:10])  # type: ignore[union-attr]
        except ValueError:
            continue
        if since <= when < today:
            return True
    return False


def can_reuse(
    *,
    text: str | None,
    stored_basis: str | None,
    stored_day: date | None,
    basis: str,
    today: date,
    plan: Iterable[object] | None,
) -> bool:
    """May ``text``, written from ``stored_basis`` on ``stored_day``, be shown
    again for inputs with ``basis`` on ``today``?"""
    if not text or not stored_basis or stored_day is None:
        return False
    if stored_basis != basis:
        return False
    if today == stored_day:
        return True
    if today < stored_day or (today - stored_day).days > MAX_REUSE_DAYS:
        return False
    if names_a_relative_day(text):
        return False
    return not session_came_due(plan, stored_day, today)
