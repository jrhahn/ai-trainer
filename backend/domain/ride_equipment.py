"""The bike, power meter and head unit a provider names for a ride (ai-trainer-ops#403).

intervals.icu's activity carries ``gear`` (an object with ``id`` and ``name``),
``power_meter``, ``power_meter_serial``, ``device_name`` and ``power_field``, all
text in its API schema. Whether they are filled depends on where the ride came
from, so a missing, empty or oddly typed one is left out and nothing depends on
any of them.

The meter's serial number is personal device data. It is stored for the athlete's
export; :func:`shown_equipment` is what may leave the database otherwise.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

GEAR_ID = "gear_id"
GEAR_NAME = "gear_name"
POWER_METER = "power_meter"
POWER_METER_SERIAL = "power_meter_serial"
DEVICE_NAME = "device_name"
POWER_FIELD = "power_field"

# Names one thing together: a new bike must not keep the old one's name.
_GROUPS = (
    (GEAR_ID, GEAR_NAME),
    (POWER_METER, POWER_METER_SERIAL),
    (DEVICE_NAME,),
    (POWER_FIELD,),
)
MAX_LENGTH = 200


def _text(value: object) -> str | None:
    """A provider's text, a whole number as its digits, or ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int) or (isinstance(value, float) and value.is_integer()):
        return str(int(value))
    if isinstance(value, str):
        return value.strip()[:MAX_LENGTH] or None
    return None


def reported_equipment(activity: Mapping[str, Any]) -> dict[str, str] | None:
    """What an intervals.icu activity says it was ridden with, or ``None``."""
    gear = activity.get("gear")
    gear = gear if isinstance(gear, Mapping) else {}
    found = {
        GEAR_ID: _text(gear.get("id")),
        GEAR_NAME: _text(gear.get("name")),
        **{
            key: _text(activity.get(key))
            for key in (POWER_METER, POWER_METER_SERIAL, DEVICE_NAME, POWER_FIELD)
        },
    }
    return {key: value for key, value in found.items() if value} or None


def merged_equipment(
    stored: Mapping[str, Any] | None, reported: Mapping[str, str]
) -> dict[str, Any]:
    """``stored`` with what the provider says now; what it leaves out stays."""
    merged = dict(stored or {})
    for group in _GROUPS:
        if any(key in reported for key in group):
            for key in group:
                merged.pop(key, None)
    return {**merged, **reported}


def shown_equipment(stored: object) -> dict[str, str] | None:
    """The names the activity shows: the bike and the power meter, no serial."""
    if not isinstance(stored, Mapping):
        return None
    names = {"bike": stored.get(GEAR_NAME), "power_meter": stored.get(POWER_METER)}
    return {key: value for key, value in names.items() if value} or None
