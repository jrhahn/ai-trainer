"""Today's and tomorrow's weather by the hour in the chat (ai-trainer-ops#391, C10).

Asked whether the weather still allowed a ride outside today, the coach had
only the daily forecast and could name no time window. The hours come from the
same Open-Meteo call as the daily forecast, cached beside it, and reach the
chat as one line per day. Every upstream call here is faked.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services import weather_service
from services.home_location import TrainingLocation
from tests.test_weather_service import _FakeResp, _patch_httpx, _patch_location

# Sunday 2026-12-20, 12:20 in Berlin (UTC+1).
NOW = datetime(2026, 12, 20, 11, 20, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clear_cache():
    weather_service.clear_forecast_cache()
    yield
    weather_service.clear_forecast_cache()


def _hours(day: str, rain_hours: set[int], *, code_wet: int = 61) -> dict:
    """Twenty-four hours of ``day``: rain in ``rain_hours``, dry otherwise."""
    return {
        "time": [f"{day}T{h:02d}:00" for h in range(24)],
        "temperature_2m": [4.0 + (h % 5) for h in range(24)],
        "precipitation": [0.6 if h in rain_hours else 0.0 for h in range(24)],
        "weather_code": [code_wet if h in rain_hours else 3 for h in range(24)],
        "wind_speed_10m": [12.0 for _ in range(24)],
    }


def _payload(today_rain: set[int], tomorrow_rain: set[int], **kwargs) -> dict:
    today = _hours("2026-12-20", today_rain, **kwargs)
    tomorrow = _hours("2026-12-21", tomorrow_rain, **kwargs)
    return {
        "utc_offset_seconds": 3600,
        "daily": {
            "time": ["2026-12-20", "2026-12-21"],
            "temperature_2m_max": [8.0, 8.0],
            "temperature_2m_min": [4.0, 4.0],
            "weather_code": [61, 61],
            "precipitation_sum": [3.0, 1.0],
            "wind_speed_10m_max": [12.0, 12.0],
            "sunrise": ["2026-12-20T08:14", "2026-12-21T08:15"],
            "sunset": ["2026-12-20T16:28", "2026-12-21T16:29"],
        },
        "hourly": {key: today[key] + tomorrow[key] for key in today},
    }


async def _context(monkeypatch, payload, calls=None, *, now=NOW, hourly=True):
    _patch_location(
        monkeypatch, TrainingLocation(latitude=52.5, longitude=13.4, label="Berlin")
    )
    _patch_httpx(monkeypatch, _FakeResp(payload), calls)
    return await weather_service.training_weather_context_for_user(
        None, "u1", days=2, hourly=hourly, now=now
    )


@pytest.mark.asyncio
async def test_the_chat_gets_one_line_per_day_with_the_dry_window(monkeypatch):
    result = await _context(monkeypatch, _payload({12, 16, 17}, {7, 8}))

    lines = result.splitlines()
    start = lines.index("By the hour (local time):")
    # From the current hour; dry from 13 to 16, the rest of the day wet.
    assert lines[start + 1 : start + 3] == [
        "- Today Sun 2026-12-20, 12-22h: rain 12-13h, dry 13-16h, rain 16-18h, "
        "dry 18-22h (1.8 mm); 4-8 °C; daylight 08:14-16:28",
        "- Tomorrow Mon 2026-12-21, 6-22h: dry 6-7h, rain 7-9h, dry 9-22h "
        "(1.2 mm); 4-8 °C; daylight 08:15-16:29",
    ]
    # After the daily outlook, which stays as it was.
    assert result.index("Upcoming weather near Berlin") < result.index("By the hour")


@pytest.mark.asyncio
async def test_the_hours_cost_no_call_of_their_own(monkeypatch):
    """One upstream call serves the daily forecast and the hours, and the cache
    serves every chat message after it within the hour."""
    calls: list = []
    payload = _payload(set(), set())

    await _context(monkeypatch, payload, calls)
    await _context(monkeypatch, payload, calls)
    await weather_service.fetch_daily_forecast(52.5, 13.4, days=2)
    await weather_service.fetch_hourly_outlook(52.5, 13.4)

    assert len(calls) == 1
    url, params = calls[0]
    assert url == weather_service.FORECAST_URL
    assert params["hourly"] == weather_service.WEATHER_FORECAST_HOURLY
    assert params["daily"].endswith(",sunrise,sunset")


@pytest.mark.asyncio
async def test_a_stale_cache_is_refilled_once(monkeypatch):
    calls: list = []
    _patch_httpx(monkeypatch, _FakeResp(_payload(set(), set())), calls)

    await weather_service.fetch_hourly_outlook(52.5, 13.4, now=0.0)
    await weather_service.fetch_hourly_outlook(52.5, 13.4, now=10.0)
    later = weather_service.FORECAST_CACHE_TTL_SECONDS + 1.0
    outlook = await weather_service.fetch_hourly_outlook(52.5, 13.4, now=later)

    assert len(calls) == 2
    assert outlook["utc_offset_seconds"] == 3600
    assert outlook["daylight"]["2026-12-21"] == ("08:15", "16:29")


@pytest.mark.asyncio
async def test_without_hourly_the_section_is_unchanged(monkeypatch):
    """The nightly run and the plan writers ask for the daily outlook only."""
    result = await _context(monkeypatch, _payload({12}, set()), hourly=False)

    assert "Upcoming weather near Berlin" in result
    assert "By the hour" not in result


@pytest.mark.asyncio
async def test_a_failing_provider_leaves_the_section_out(monkeypatch):
    _patch_location(monkeypatch, TrainingLocation(latitude=52.5, longitude=13.4))
    _patch_httpx(monkeypatch, _FakeResp({}, is_success=False))
    assert (
        await weather_service.training_weather_context_for_user(
            None, "u1", hourly=True, now=NOW
        )
        == ""
    )
    assert await weather_service.fetch_hourly_outlook(52.5, 13.4) is None


@pytest.mark.asyncio
async def test_no_location_no_weather(monkeypatch):
    _patch_location(monkeypatch, None)
    assert (
        await weather_service.training_weather_context_for_user(
            None, "u1", hourly=True, now=NOW
        )
        == ""
    )
    assert await weather_service.fetch_hourly_outlook(None, 13.4) is None


@pytest.mark.asyncio
async def test_a_failing_hourly_part_keeps_the_daily_outlook(monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(weather_service, "fetch_hourly_outlook", broken)
    result = await _context(monkeypatch, _payload({12}, set()))

    assert "Upcoming weather near Berlin" in result
    assert "By the hour" not in result


@pytest.mark.asyncio
async def test_a_payload_without_hours_gives_no_hour_lines(monkeypatch):
    payload = _payload(set(), set())
    del payload["hourly"]
    result = await _context(monkeypatch, payload)

    assert "Upcoming weather near Berlin" in result
    assert "By the hour" not in result


def _outlook(payload: dict) -> dict:
    return weather_service._parse_hourly_payload(payload)


def test_late_in_the_evening_only_tomorrow_is_shown():
    late = datetime(2026, 12, 20, 21, 30, tzinfo=timezone.utc)  # 22:30 in Berlin
    lines = weather_service.hourly_outlook_lines(_outlook(_payload(set(), set())), late)

    assert len(lines) == 1
    assert lines[0].startswith("Tomorrow Mon 2026-12-21, 6-22h: dry 6-22h")


def test_the_day_is_the_locations_not_utcs():
    # 23:30 UTC on the 20th is already the 21st at UTC+1.
    after_midnight = datetime(2026, 12, 20, 23, 30, tzinfo=timezone.utc)
    lines = weather_service.hourly_outlook_lines(
        _outlook(_payload(set(), set())), after_midnight
    )

    assert lines[0].startswith("Today Mon 2026-12-21, 6-22h")
    # A naive time is UTC.
    assert (
        weather_service.hourly_outlook_lines(
            _outlook(_payload(set(), set())), after_midnight.replace(tzinfo=None)
        )
        == lines
    )


def test_showers_on_and_off_are_summed_up():
    flicker = {7, 9, 11, 13, 15}
    lines = weather_service.hourly_outlook_lines(
        _outlook(_payload(set(), flicker)), NOW
    )

    assert lines[1] == (
        "Tomorrow Mon 2026-12-21, 6-22h: showers on and off, wet in 5 of 16 hours, "
        "longest dry stretch 16-22h (3.0 mm); 4-8 °C; daylight 08:15-16:29"
    )


def test_snow_thunder_and_wind_are_named():
    hours = [
        {
            "at": datetime(2026, 12, 21, 10) + timedelta(hours=i),
            "temperature_c": -1.0,
            "precipitation_mm": 0.0,
            "weather_code": code,
            "wind_speed_kph": wind,
        }
        for i, (code, wind) in enumerate([(73, 10.0), (95, 40.4), (0, 10.0)])
    ]

    assert weather_service.outlook_day_line("Tomorrow", hours) == (
        "Tomorrow, 10-13h: snow 10-11h, thunderstorms 11-12h, dry 12-13h; "
        "-1 °C; wind up to 40 km/h"
    )


def test_drizzle_or_measured_rain_is_rain():
    base = {"at": datetime(2026, 12, 21, 10), "temperature_c": None}
    assert weather_service._hour_kind({**base, "weather_code": 51}) == "rain"
    assert (
        weather_service._hour_kind({**base, "weather_code": 3, "precipitation_mm": 0.2})
        == "rain"
    )
    assert (
        weather_service._hour_kind(
            {**base, "weather_code": 3, "precipitation_mm": 0.05}
        )
        == "dry"
    )


def test_an_empty_outlook_gives_no_lines():
    assert weather_service.hourly_outlook_lines(None, NOW) == []
    assert weather_service.hourly_outlook_lines({"hours": []}, NOW) == []


def test_bad_stamps_are_skipped():
    payload = _payload(set(), set())
    payload["hourly"]["time"][0] = "not a time"
    outlook = _outlook(payload)
    assert len(outlook["hours"]) == 47
    assert _outlook("nonsense") == {
        "hours": [],
        "daylight": {},
        "utc_offset_seconds": 0,
    }


@pytest.mark.asyncio
async def test_the_chat_asks_for_the_hours(monkeypatch):
    from services import chat_context

    seen: dict = {}

    async def fake_weather(db, user_id, days=14, *, hourly=False, now=None):
        seen["hourly"] = hourly
        return "<weather>"

    monkeypatch.setattr(chat_context, "training_weather_context_for_user", fake_weather)
    monkeypatch.setattr(chat_context.crud, "get_ride_metrics_history", _returns([]))
    monkeypatch.setattr(
        chat_context.plan_context, "plan_writer_context", _returns(_WriterContext())
    )
    monkeypatch.setattr(chat_context.plan_context, "coach_saw", lambda *a: [])
    monkeypatch.setattr(
        chat_context.plan_context, "race_events_for_prompt", _returns([])
    )

    class _User:
        id = "u1"
        race_date = None
        race_description = None
        weight_kg = None
        current_ftp = None

    sections = await chat_context.build_prompt_sections(
        None, _User(), [], "Regnet es heute noch?", [], timezone_name="Europe/Berlin"
    )

    assert seen == {"hourly": True}
    assert sections.weather_section == "<weather>"


def _returns(value):
    async def fake(*args, **kwargs):
        return value

    return fake


class _WriterContext:
    sections: list = []
    change_history = ""
    coherence = ""
    commitments = ""

    @staticmethod
    def prior_check(*args, **kwargs):
        return []
