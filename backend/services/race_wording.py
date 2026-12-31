"""What a plan's texts say about the athlete's race agrees with the race calendar
(ai-trainer-ops#451).

A plan called a race of five hours "your 180–210 min target event", and a race on a
Sunday "Saturday's event". Two phrases like these can be checked for certain, and
only they are: the weekday of the race a day leads up to, and the length of the
athlete's one race. With more than one race it could mean, a text is left alone.

Pure: no I/O, no model.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from datetime import date

from services.rest_days import WEEKDAYS_EN

_WEEKDAY = re.compile(
    rf"\b(?P<day>{'|'.join(WEEKDAYS_EN)})(?P<rest>['’]s\s(?:race|event))\b(?!-)"
)
_LENGTH = re.compile(
    r"\b(?P<your>your\s)(?P<low>\d{1,3})(?:\s?[–-]\s?(?P<high>\d{1,3}))?[\s-]?"
    r"(?:min|minutes?|(?P<hours>h|hours?))[\s-]"
    r"(?P<race>(?:(?:target|goal|upcoming)\s)?(?:race|event))\b"
    r"(?!-|\s(?:pace|simulation|effort|rehearsal))",
    re.IGNORECASE,
)
# "Saturday's event" is the race a day leads up to when that is this near.
_NEAR_DAYS = 7
# A length this far off is another race's, not a rounded one.
_TOLERANCE = 0.25
_TEXTS = ("title", "description", "workoutPurpose")


def _day(value: Mapping) -> date | None:
    try:
        return date.fromisoformat(str(value.get("date") or ""))
    except ValueError:
        return None


def _corrected(text: str, weekday: str | None, minutes: int | None) -> str:
    if weekday:
        text = _WEEKDAY.sub(lambda m: f"{weekday}{m['rest']}", text)
    if not minutes:
        return text

    def without_length(match: re.Match[str]) -> str:
        unit = 60 if match["hours"] else 1
        low = int(match["low"]) * unit
        high = int(match["high"] or match["low"]) * unit
        if low * (1 - _TOLERANCE) <= minutes <= high * (1 + _TOLERANCE):
            return match[0]
        return f"{match['your']}{match['race']}"

    return _LENGTH.sub(without_length, text)


def agreeing(days: list[dict], races: Iterable[Mapping] | None) -> list[dict]:
    """``days`` with a wrong weekday of the race corrected and a wrong length of it
    left out."""
    dated = [(on, race) for race in races or [] if (on := _day(race))]
    result = []
    for day in days:
        on = _day(day)
        ahead = [(when, race) for when, race in dated if on and when >= on]
        if len(ahead) != 1:
            result.append(day)
            continue
        when, race = ahead[0]
        near = (when - on).days < _NEAR_DAYS
        weekday = WEEKDAYS_EN[when.weekday()] if near else None
        minutes = race.get("durationMinutes")

        def fixed(value: object, weekday=weekday, minutes=minutes) -> object:
            if isinstance(value, list):
                return [fixed(item) for item in value]
            return (
                _corrected(value, weekday, minutes) if isinstance(value, str) else value
            )

        texts = {
            key: fixed(day[key]) for key in (*_TEXTS, "keyFocusPoints") if key in day
        }
        result.append({**day, **texts})
    return result
