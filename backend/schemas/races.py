"""Race events."""

from __future__ import annotations

import re
from typing import Optional

from domain.race_facts import DISCIPLINES
from pydantic import ConfigDict, field_validator, model_validator
from schemas.base import CamelModel, _to_camel
from schemas.profile import _require_iso_calendar_date


# ---------------------------------------------------------------------------
# Race events
# ---------------------------------------------------------------------------


# Four days: longer than any race an amateur plans for, and far below int4.
_MAX_RACE_MINUTES = 4 * 24 * 60


class RaceEventRequest(CamelModel):
    """A race as the form sends it (ai-trainer-ops#429).

    Only the date is required here: the form asks for a name too, but a race
    from before has none and stays editable. A race over a fixed time needs that
    time; a distance is never required.
    """

    date: str
    start_time: Optional[str] = None
    name: Optional[str] = None
    distance_km: Optional[float] = None
    elevation_m: Optional[int] = None
    duration_minutes: Optional[int] = None
    fixed_time: bool = False
    discipline: Optional[str] = None

    @field_validator("name")
    @classmethod
    def name_is_one_short_line(cls, value: Optional[str]) -> Optional[str]:
        # One line: it is written into the race lines of the coach's notes,
        # between double quotes.
        name = " ".join((value or "").split()).replace('"', "'")
        if len(name) > 120:
            raise ValueError("name must have at most 120 characters")
        return name or None

    @field_validator("duration_minutes")
    @classmethod
    def duration_must_be_in_range(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and not 0 < value <= _MAX_RACE_MINUTES:
            raise ValueError(
                f"durationMinutes must be between 1 and {_MAX_RACE_MINUTES}"
            )
        return value

    @field_validator("discipline")
    @classmethod
    def discipline_must_be_known(cls, value: Optional[str]) -> Optional[str]:
        if not value:
            return None
        if value not in DISCIPLINES:
            raise ValueError("discipline is not one the app knows")
        return value

    @model_validator(mode="after")
    def a_fixed_time_needs_its_time(self) -> "RaceEventRequest":
        if self.fixed_time and self.duration_minutes is None:
            raise ValueError("A race over a fixed time needs its duration")
        return self

    @field_validator("date")
    @classmethod
    def date_must_be_iso(cls, value: str) -> str:
        return _require_iso_calendar_date(value)

    @field_validator("start_time")
    @classmethod
    def time_must_be_optional_hhmm(cls, value: Optional[str]) -> Optional[str]:
        if value in (None, ""):
            return None
        if not re.fullmatch(r"\d{2}:\d{2}", value):
            raise ValueError("startTime must be HH:MM")
        return value

    @field_validator("distance_km")
    @classmethod
    def distance_must_be_positive(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and value <= 0:
            raise ValueError("distanceKm must be greater than 0")
        return value

    @field_validator("elevation_m")
    @classmethod
    def elevation_must_be_in_range(cls, value: Optional[int]) -> Optional[int]:
        # 0..100_000 m: non-negative, and bounded well under the DB int4 ceiling
        # so an out-of-range value is a 422 here rather than an unhandled 500 at
        # insert (#912).
        if value is not None and (value < 0 or value > 100_000):
            raise ValueError("elevationM must be between 0 and 100000")
        return value


class RaceEventResponse(CamelModel):
    id: str
    date: str
    start_time: Optional[str] = None
    name: Optional[str] = None
    distance_km: Optional[float] = None
    elevation_m: Optional[int] = None
    duration_minutes: Optional[int] = None
    fixed_time: bool = False
    discipline: Optional[str] = None

    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class RaceEventsResponse(CamelModel):
    events: list[RaceEventResponse]
