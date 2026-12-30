"""Intervals.icu API client and activity mapping helpers."""

from __future__ import annotations

import asyncio
import hashlib
import ssl
import time
from datetime import date
from functools import lru_cache
from typing import Any

import httpx

from services.activity_imports import (
    ImportedActivity,
    reported_distance_km,
    reported_elevation_m,
)
from domain.ride_equipment import reported_equipment
from domain.training_load import LOAD_SOURCE_PROVIDER

INTERVALS_API_BASE = "https://intervals.icu/api/v1"
# The activity list of a long history import is the slow call (#284): httpx's
# default of five seconds failed a 24-month window on an ordinary day.
LISTING_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
INTERVALS_STREAM_TYPES = (
    "time,watts,heartrate,cadence,velocity_smooth,altitude,latlng,distance"
)


class IntervalsAuthError(Exception):
    """Raised when Intervals.icu rejects stored credentials."""


class IntervalsAPIError(Exception):
    """Raised when Intervals.icu returns an unexpected API failure.

    ``status_code`` as on :class:`IntervalsDataUnavailable`.
    """

    def __init__(self, message: str = "", *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class Pace:
    """When the next call to Intervals.icu may start.

    It allows 10 calls a second per IP address, and every athlete on this server
    shares ours. One import at a time never came near that; several rides fetched
    side by side would. So each call takes its turn here, whichever import or
    sync it belongs to. In this process alone, as the app runs as one
    (docs/multi_replica.md).
    """

    def __init__(self, calls_per_second: float) -> None:
        self._gap = 1 / calls_per_second
        self._next = 0.0
        self._held_until = 0.0

    async def turn(self) -> None:
        while True:
            now = time.monotonic()
            at = max(now, self._next, self._held_until)
            self._next = at + self._gap
            if at > now:
                await asyncio.sleep(at - now)
            # A hold that came while this call waited sends it back in line.
            if at >= self._held_until:
                return

    def hold(self, seconds: float) -> None:
        """No call before ``seconds`` from now: the provider said to wait."""
        self._held_until = max(self._held_until, time.monotonic() + seconds)


# Below the 10 it allows, so that a page asking beside an import still fits.
PACE = Pace(calls_per_second=8)


@lru_cache(maxsize=1)
def _tls() -> ssl.SSLContext:
    """Reading the certificates anew for each client blocks the event loop for tens
    of milliseconds, and an import makes hundreds of calls."""
    return httpx.create_ssl_context()


# The longest wait asked by a 429 that is waited for. A used-up day is hours.
MAX_RETRY_AFTER_S = 60.0


def _retry_after(resp: Any) -> float | None:
    """The seconds a refused call is told to wait; ``PACE`` holds for them."""
    if resp.status_code != 429:
        return None
    try:
        seconds = max(0.0, float(resp.headers.get("Retry-After")))
    except (AttributeError, TypeError, ValueError):
        # The limit per second names no wait.
        seconds = 1.0
    PACE.hold(min(seconds, MAX_RETRY_AFTER_S))
    return seconds


class IntervalsDataUnavailable(Exception):
    """Streams/detail couldn't be fetched due to a transient error (429/5xx/network).

    Raised by :func:`fetch_activity_streams` / :func:`fetch_activity_detail` so
    import paths can retry rather than persist an activity with missing data. A
    genuine empty/absent response (permanent non-success) still returns ``{}``.
    Standalone (not an ``IntervalsAPIError``) so it does not trip the fatal
    import-level handler. See #352 (parallels #325).

    ``status_code`` is the provider's answer when there was one (``None`` for a
    network failure), so a caller can tell a rate limit (429) from an outage, and
    ``retry_after`` the seconds a 429 asked to wait.
    """

    def __init__(
        self,
        message: str = "",
        *,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


class IntervalsActivityNotFound(Exception):
    """The activity id does not exist at Intervals.icu (HTTP 404).

    Permanent, unlike :class:`IntervalsDataUnavailable`: asking again can only
    produce the same 404, so callers must record the failure and stop
    re-requesting the id rather than retrying it on every sync tick (#517).
    Raised only by :func:`fetch_activity_detail` — every path fetches the detail
    before the streams, so that one gate is enough to stop the retry loop
    without changing what a stream 404 means for callers that fetch streams
    on their own.
    """


def _is_transient_intervals_status(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500


def intervals_auth(api_key: str) -> httpx.BasicAuth:
    return httpx.BasicAuth("API_KEY", api_key)


def intervals_activity_id(activity_id: Any) -> int:
    """Return a stable signed-bigint-safe id for an Intervals.icu activity."""
    digest = hashlib.blake2b(str(activity_id).encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") & ((1 << 63) - 1)


def is_withheld_strava_activity(activity: dict[str, Any]) -> bool:
    """An activity intervals.icu got from Strava and may not pass on.

    Strava's API agreement (November 2024) forbids forwarding its data, so
    intervals.icu answers such an activity with a stub: its source is
    ``STRAVA`` and a ``_note`` says it is not available through the API, with no
    duration, power or heart rate. Imported, a stub became a ride of 0 minutes.
    Rides from a device synced to intervals.icu directly (Garmin, Wahoo, ...)
    and files uploaded there, a Strava archive included, are not stubs.
    """
    source = activity.get("source")
    # A note with a value, not the key alone: a "_note": null on a real ride
    # must not drop it from every import (review of PR #992).
    return (isinstance(source, str) and source.strip().upper() == "STRAVA") or bool(
        activity.get("_note")
    )


async def fetch_activity_listing(
    api_key: str,
    athlete_id: str,
    *,
    oldest: date,
    newest: date,
) -> tuple[list[dict[str, Any]], int]:
    """The usable activities in the window, and how many were Strava stubs."""
    activities = await _fetch_activity_list(
        api_key, athlete_id, oldest=oldest, newest=newest
    )
    usable = [
        activity for activity in activities if not is_withheld_strava_activity(activity)
    ]
    return usable, len(activities) - len(usable)


async def fetch_recent_activities(
    api_key: str,
    athlete_id: str,
    *,
    oldest: date,
    newest: date,
) -> list[dict[str, Any]]:
    """The activities in the window, without the Strava stubs nothing can use."""
    usable, _withheld = await fetch_activity_listing(
        api_key, athlete_id, oldest=oldest, newest=newest
    )
    return usable


async def _fetch_activity_list(
    api_key: str,
    athlete_id: str,
    *,
    oldest: date,
    newest: date,
) -> list[dict[str, Any]]:
    fields = ",".join(
        (
            "id",
            "name",
            "type",
            "start_date",
            "start_date_local",
            "moving_time",
            "elapsed_time",
            "average_watts",
            "icu_average_watts",
            "icu_weighted_avg_watts",
            "icu_training_load",
            "icu_ctl",
            "icu_atl",
            "average_heartrate",
            "average_cadence",
            "distance",
            # Climbing for goal progress (ai-trainer-ops#65). Every field must be
            # named here: the backfill of 2026-10-11 filled distance on 76 rides
            # and elevation on none, because this list left it out.
            "total_elevation_gain",
            "start_latlng",
            # To tell a Strava stub from a ride (is_withheld_strava_activity).
            "source",
            # What the ride was ridden and measured with (ai-trainer-ops#403).
            "gear.id",
            "gear.name",
            "power_meter",
            "power_meter_serial",
            "device_name",
            "power_field",
        )
    )
    await PACE.turn()
    try:
        async with httpx.AsyncClient(timeout=LISTING_TIMEOUT, verify=_tls()) as client:
            resp = await client.get(
                f"{INTERVALS_API_BASE}/athlete/{athlete_id or '0'}/activities",
                params={
                    "oldest": oldest.isoformat(),
                    "newest": newest.isoformat(),
                    "fields": fields,
                },
                auth=intervals_auth(api_key),
            )
    except httpx.RequestError as exc:
        # Like its siblings: a provider that did not answer is a provider
        # error, not an unhandled httpx exception.
        raise IntervalsAPIError(
            f"Intervals.icu did not answer the activity list ({type(exc).__name__})"
        ) from exc
    if resp.status_code in (401, 403):
        raise IntervalsAuthError("Intervals.icu credentials were rejected")
    if not resp.is_success:
        _retry_after(resp)
        raise IntervalsAPIError(
            f"Intervals.icu list error {resp.status_code}",
            status_code=resp.status_code,
        )
    data = resp.json()
    return data if isinstance(data, list) else []


async def fetch_activity_detail(api_key: str, activity_id: Any) -> dict[str, Any]:
    await PACE.turn()
    try:
        async with httpx.AsyncClient(verify=_tls()) as client:
            resp = await client.get(
                f"{INTERVALS_API_BASE}/activity/{activity_id}",
                # Include the structured interval breakdown (``icu_intervals``) so
                # rides can still be classified when their per-second power stream
                # is missing or unusable.
                params={"intervals": "true"},
                auth=intervals_auth(api_key),
            )
    except httpx.RequestError as exc:
        raise IntervalsDataUnavailable(
            f"detail request failed for activity {activity_id}: {exc}"
        ) from exc
    if resp.status_code in (401, 403):
        raise IntervalsAuthError("Intervals.icu credentials were rejected")
    if _is_transient_intervals_status(resp.status_code):
        raise IntervalsDataUnavailable(
            f"transient Intervals.icu status {resp.status_code} for activity {activity_id}",
            status_code=resp.status_code,
            retry_after=_retry_after(resp),
        )
    if resp.status_code == 404:
        raise IntervalsActivityNotFound(f"Intervals.icu has no activity {activity_id}")
    if not resp.is_success:
        return {}
    data = resp.json()
    return data if isinstance(data, dict) else {}


async def fetch_activity_streams(api_key: str, activity_id: Any) -> dict[str, Any]:
    await PACE.turn()
    try:
        async with httpx.AsyncClient(verify=_tls()) as client:
            resp = await client.get(
                f"{INTERVALS_API_BASE}/activity/{activity_id}/streams",
                params={"types": INTERVALS_STREAM_TYPES},
                auth=intervals_auth(api_key),
            )
    except httpx.RequestError as exc:
        raise IntervalsDataUnavailable(
            f"stream request failed for activity {activity_id}: {exc}"
        ) from exc
    if resp.status_code in (401, 403):
        raise IntervalsAuthError("Intervals.icu credentials were rejected")
    if _is_transient_intervals_status(resp.status_code):
        raise IntervalsDataUnavailable(
            f"transient Intervals.icu status {resp.status_code} for activity {activity_id}",
            status_code=resp.status_code,
            retry_after=_retry_after(resp),
        )
    if not resp.is_success:
        return {}
    data = resp.json()
    return data if isinstance(data, (dict, list)) else {}


def sanitize_intervals_streams(streams: object) -> dict[str, dict[str, list]]:
    """Map common Intervals.icu stream payload shapes to Strava-style streams."""
    aliases = {
        "power": "watts",
        "watts": "watts",
        "heartrate": "heartrate",
        "heart_rate": "heartrate",
        "hr": "heartrate",
        "cadence": "cadence",
        "altitude": "altitude",
        "time": "time",
        "distance": "distance",
        "speed": "velocity_smooth",
        "velocity_smooth": "velocity_smooth",
    }
    collected: dict[str, list] = {}

    if isinstance(streams, dict):
        for raw_key, raw_value in streams.items():
            key = aliases.get(str(raw_key))
            if key is None:
                if raw_key == "latlng":
                    points = _latlng_points(raw_value)
                    if points:
                        collected["latlng"] = points
                continue
            values = raw_value.get("data") if isinstance(raw_value, dict) else raw_value
            numeric = _numeric_list(values)
            if numeric:
                collected[key] = numeric
    elif isinstance(streams, list) and _is_typed_stream_list(streams):
        # Intervals.icu's /activity/{id}/streams returns a list of typed-stream
        # objects: [{"type": "watts", "data": [...]}, {"type": "time", ...}, ...].
        # Without this branch every intervals ride loses its power stream and is
        # classified "unknown" (see #409).
        for stream_obj in streams:
            if not isinstance(stream_obj, dict):
                continue
            type_name = str(stream_obj.get("type") or stream_obj.get("name"))
            data = stream_obj.get("data")
            if data is None:
                data = stream_obj.get("values")
            if type_name == "latlng":
                points = _latlng_points(data)
                if points:
                    collected["latlng"] = points
                continue
            key = aliases.get(type_name)
            if key is None:
                continue
            numeric = _numeric_list(data)
            if numeric:
                collected[key] = numeric
    elif isinstance(streams, list):
        for sample in streams:
            if not isinstance(sample, dict):
                continue
            for raw_key, raw_value in sample.items():
                key = aliases.get(str(raw_key))
                if key is None:
                    continue
                if isinstance(raw_value, (int, float)):
                    collected.setdefault(key, []).append(float(raw_value))
            if "lat" in sample and "lng" in sample:
                lat = sample["lat"]
                lng = sample["lng"]
                if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
                    collected.setdefault("latlng", []).append([float(lat), float(lng)])

    cleaned: dict[str, dict[str, list]] = {}
    for key, data in collected.items():
        if key == "latlng":
            cleaned[key] = {"data": data}
        else:
            cleaned[key] = {"data": [float(v) for v in data]}
    return cleaned


def normalize_provider_intervals(source: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Normalise Intervals.icu's ``icu_intervals`` breakdown for classification.

    Intervals.icu computes clean per-interval averages server-side; we keep them
    so a ride can still be classified when its per-second stream is missing or
    unusable.  Returns a list of
    ``{"duration_secs", "avg_power", "type", "peak_power"}`` dicts, or ``None``
    when no usable interval data is present.
    """
    raw = source.get("icu_intervals")
    if isinstance(raw, dict):
        raw = raw.get("icu_intervals")
    if not isinstance(raw, list):
        return None

    normalized: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        duration = _first_int(
            item, "moving_time", "elapsed_time", "duration", default=0
        )
        avg_power = _first_int(
            item, "average_watts", "icu_average_watts", "avg_watts", "watts"
        )
        if not duration or duration <= 0 or avg_power is None or avg_power <= 0:
            continue
        entry: dict[str, Any] = {
            "duration_secs": duration,
            "avg_power": avg_power,
        }
        itype = _first_str(item, "type")
        if itype:
            entry["type"] = itype
        peak = _first_int(item, "max_watts", "peak_watts")
        if peak:
            entry["peak_power"] = peak
        normalized.append(entry)

    return normalized or None


def reported_sport_type(source: dict[str, Any]) -> str | None:
    """The activity's type as intervals.icu names it, or ``None`` without one."""
    return _first_str(source, "type", "sport")


def reported_average_power(source: dict[str, Any]) -> int | None:
    """The activity's average power, never its normalized power.

    Average power must come from an *average* field — never fall back to
    ``icu_weighted_avg_watts`` (that is Normalized Power). Conflating them
    made avg == NP for intervals rides (#466).
    """
    return _first_int(source, "icu_average_watts", "average_watts")


def map_activity_to_imported_activity(
    activity: dict[str, Any],
    detail: dict[str, Any] | None,
    streams: dict[str, dict[str, list]],
) -> ImportedActivity | None:
    source = {**activity, **(detail or {})}
    raw_id = source.get("id")
    if raw_id is None:
        return None

    start_datetime = _first_str(
        source,
        "start_date_local",
        "start_date",
        "start_time",
        "date",
    )
    activity_date = start_datetime[:10] if start_datetime else ""
    if not activity_date:
        return None

    return ImportedActivity(
        source="intervals",
        external_activity_id=str(raw_id),
        name=_first_str(source, "name", "title"),
        start_datetime=start_datetime,
        activity_date=activity_date,
        sport_type=reported_sport_type(source) or "cycling",
        duration_seconds=_first_int(
            source, "moving_time", "elapsed_time", "duration", default=0
        ),
        distance_km=reported_distance_km(
            _first_float(source, "distance", "icu_distance")
        ),
        elevation_gain_m=reported_elevation_m(
            _first_float(
                source, "total_elevation_gain", "elevation_gain", "icu_elevation_gain"
            )
        ),
        start_lat=_start_latlng(source)[0],
        start_lng=_start_latlng(source)[1],
        streams=streams,
        summary_avg_power_w=reported_average_power(source),
        summary_normalized_power_w=_first_int(
            source, "icu_weighted_avg_watts", "weighted_average_watts"
        ),
        summary_tss=_first_float(source, "icu_training_load", "training_load"),
        # Already requested in ``fetch_recent_activities`` and until now dropped
        # on the floor. It is the only intensity signal a strength session or a
        # hike ships (#579).
        summary_avg_hr_bpm=_first_int(
            source, "average_heartrate", "icu_average_hr", "average_hr"
        ),
        provider_intervals=normalize_provider_intervals(source),
        metadata={"intervals_activity_id": str(raw_id)},
        legacy_activity_id=intervals_activity_id(raw_id),
        equipment=reported_equipment(source),
    )


def map_activity_to_ride_input(
    activity: dict[str, Any],
    detail: dict[str, Any] | None,
    streams: dict[str, dict[str, list]],
) -> dict[str, Any] | None:
    imported = map_activity_to_imported_activity(activity, detail, streams)
    return imported.to_ride_input() if imported is not None else None


def apply_summary_fallback(metric: dict[str, Any], ride: dict[str, Any]) -> None:
    """Fill fields available from Intervals.icu summaries when streams are missing."""
    if (
        metric.get("avg_power_w") is None
        and ride.get("_summary_avg_power_w") is not None
    ):
        metric["avg_power_w"] = ride["_summary_avg_power_w"]
    if (
        metric.get("normalized_power_w") is None
        and ride.get("_summary_np_w") is not None
    ):
        metric["normalized_power_w"] = ride["_summary_np_w"]
    if metric.get("tss") is None and ride.get("_summary_tss") is not None:
        metric["tss"] = ride["_summary_tss"]
        # A load and its provenance travel together, or the coach cannot tell a
        # measured figure from an estimated one (#579).
        metric["tss_source"] = LOAD_SOURCE_PROVIDER


def _first_str(
    source: dict[str, Any], *keys: str, default: str | None = None
) -> str | None:
    for key in keys:
        value = source.get(key)
        if isinstance(value, str) and value:
            return value
    return default


def _first_int(
    source: dict[str, Any], *keys: str, default: int | None = None
) -> int | None:
    for key in keys:
        value = source.get(key)
        if isinstance(value, bool):
            continue
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return round(value)
    return default


def _first_float(source: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = source.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _is_typed_stream_list(streams: list) -> bool:
    """True when *streams* is Intervals.icu's list of typed-stream objects.

    Shape ``[{"type": "watts", "data": [...]}, ...]`` — distinguished from a
    row-oriented list of per-sample dicts (``[{"watts": 100, ...}, ...]``) by a
    ``type``/``name`` label sitting alongside a ``data``/``values`` list.
    """
    for item in streams:
        if not isinstance(item, dict):
            continue
        data = item.get("data")
        if data is None:
            data = item.get("values")
        if ("type" in item or "name" in item) and isinstance(data, list):
            return True
    return False


def _numeric_list(values: object) -> list[float]:
    if not isinstance(values, list):
        return []
    return [float(v) for v in values if isinstance(v, (int, float))]


def _latlng_points(values: object) -> list[list[float]]:
    raw = values.get("data") if isinstance(values, dict) else values
    if not isinstance(raw, list):
        return []
    return [
        [float(point[0]), float(point[1])]
        for point in raw
        if isinstance(point, (list, tuple))
        and len(point) >= 2
        and isinstance(point[0], (int, float))
        and isinstance(point[1], (int, float))
    ]


def _start_latlng(source: dict[str, Any]) -> tuple[float | None, float | None]:
    start_latlng = source.get("start_latlng")
    if (
        isinstance(start_latlng, (list, tuple))
        and len(start_latlng) >= 2
        and isinstance(start_latlng[0], (int, float))
        and isinstance(start_latlng[1], (int, float))
    ):
        return float(start_latlng[0]), float(start_latlng[1])
    lat = source.get("start_lat") or source.get("lat")
    lng = source.get("start_lng") or source.get("lng")
    if isinstance(lat, (int, float)) and isinstance(lng, (int, float)):
        return float(lat), float(lng)
    return None, None
