"""Bike and power meter from intervals.icu, and where they do not go (ai-trainer-ops#403).

The serial numbers and names here are made up.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta

import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

import crud
import database
import models
import schemas
from config import settings
from domain import ride_equipment as eq
from routers.intervals import _activity_response
from services import (
    activity_sync,
    duration_refresh,
    intervals_service,
    llm,
    ride_equipment,
    ride_type_repair,
)
from services.dates import app_today
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

SERIAL = "SYNTH-SERIAL-0815"
BIKE = "Testbike Zebra"
METER = "Testmeter Quokka"
HEAD_UNIT = "Testcomputer Lemur"
REPORTED = {
    "gear": {"id": "b1", "name": BIKE, "distance": 1000.0, "primary": True},
    "power_meter": METER,
    "power_meter_serial": SERIAL,
    "power_meter_battery": "ok",
    "device_name": HEAD_UNIT,
    "power_field": "power",
}
STORED = {
    "gear_id": "b1",
    "gear_name": BIKE,
    "power_meter": METER,
    "power_meter_serial": SERIAL,
    "device_name": HEAD_UNIT,
    "power_field": "power",
}


# -- What the provider sends ----------------------------------------------------------


def test_the_named_fields_are_read_and_the_battery_is_not():
    assert eq.reported_equipment(REPORTED) == STORED


@pytest.mark.parametrize(
    ("activity", "expected"),
    [
        ({}, None),
        ({"gear": None, "power_meter": None, "power_meter_serial": None}, None),
        ({"gear": {}, "device_name": "  ", "power_field": ""}, None),
        ({"gear": "b1", "power_meter": ["x"], "device_name": {"a": 1}}, None),
        ({"gear": {"id": 12, "name": None}}, {"gear_id": "12"}),
        ({"power_meter_serial": 12345}, {"power_meter_serial": "12345"}),
        ({"power_meter_serial": 12345.0}, {"power_meter_serial": "12345"}),
        ({"power_meter_serial": True, "power_meter": 1.5}, None),
        ({"power_meter": f" {METER} "}, {"power_meter": METER}),
        ({"power_meter": "x" * 500}, {"power_meter": "x" * eq.MAX_LENGTH}),
    ],
)
def test_missing_null_and_oddly_typed_values_are_left_out(activity, expected):
    assert eq.reported_equipment(activity) == expected


def test_what_a_later_answer_leaves_out_stays_but_a_new_bike_is_a_whole_one():
    assert eq.merged_equipment(STORED, {"device_name": "Other"}) == {
        **STORED,
        "device_name": "Other",
    }
    other_bike = eq.merged_equipment(STORED, {"gear_id": "b2"})
    assert other_bike["gear_id"] == "b2" and "gear_name" not in other_bike
    other_meter = eq.merged_equipment(STORED, {"power_meter": "Other"})
    assert "power_meter_serial" not in other_meter
    assert eq.merged_equipment(None, {"gear_id": "b2"}) == {"gear_id": "b2"}


@pytest.mark.asyncio
async def test_the_list_is_asked_for_the_fields(monkeypatch):
    asked: dict = {}

    class _Client:
        def __init__(self, *_args, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

        async def get(self, _url, *, params, auth):
            asked.update(params)

            class _Answer:
                status_code = 200
                is_success = True

                @staticmethod
                def json():
                    return []

            return _Answer()

    monkeypatch.setattr(intervals_service.httpx, "AsyncClient", _Client)
    today = app_today()
    await intervals_service.fetch_recent_activities(
        "key", "i1", oldest=today, newest=today
    )
    assert {
        "gear.id",
        "gear.name",
        "power_meter",
        "power_meter_serial",
        "device_name",
        "power_field",
    } <= set(asked["fields"].split(","))


# -- Storing it -------------------------------------------------------------------------


def _activity(name: str, days_ago: int = 1, **fields) -> dict:
    day = app_today() - timedelta(days=days_ago)
    return {
        "id": name,
        "name": f"Ride {name}",
        "type": "Ride",
        "start_date_local": f"{day}T08:00:00",
        "moving_time": 3600,
        "icu_average_watts": 180,
        "icu_weighted_avg_watts": 200,
        **fields,
    }


async def _athlete(email: str, cursor: str | None = "cursor") -> str:
    user_id = await create_user_row(
        email,
        [
            {
                "date": (app_today() - timedelta(days=1)).isoformat(),
                "workoutType": "endurance",
                "title": "Endurance Ride",
                "description": "Steady",
                "durationMinutes": 60,
            }
        ],
        is_onboarded=True,
        intervals_auto_sync_enabled=True,
        current_ftp=250,
        last_intervals_activity_id=(
            intervals_service.intervals_activity_id(cursor) if cursor else None
        ),
    )
    async with TestSessionLocal() as db:
        db.add(
            models.IntervalsToken(
                user_id=user_id, api_key="key", athlete_id="i1", athlete_name="R"
            )
        )
        await db.commit()
    return user_id


async def _store(user_id: str, name: str, **fields) -> None:
    values = dict(
        strava_activity_id=intervals_service.intervals_activity_id(name),
        activity_source="intervals",
        external_activity_id=name,
        activity_date=(app_today() - timedelta(days=1)).isoformat(),
        activity_name=name,
        sport_type="Ride",
        duration_seconds=3600,
        normalized_power_w=200,
    )
    async with TestSessionLocal() as db:
        await crud.upsert_ride_metric(db, user_id, **{**values, **fields})
        await db.commit()


async def _equipment(user_id: str) -> dict[str, dict | None]:
    async with TestSessionLocal() as db:
        rows = await crud.get_all_ride_metrics_ordered(db, user_id)
        return {row.external_activity_id: row.equipment for row in rows}


def _answers(monkeypatch, listed: list[dict], detail: dict | None = None) -> None:
    async def activities(*_args, **_kwargs):
        return listed

    async def one(_key, activity_id):
        return {"id": activity_id, **(detail or {})}

    async def streams(*_args):
        return {}

    monkeypatch.setattr(activity_sync, "fetch_recent_intervals_activities", activities)
    monkeypatch.setattr(activity_sync, "fetch_intervals_activity_detail", one)
    monkeypatch.setattr(activity_sync, "fetch_intervals_activity_streams", streams)
    monkeypatch.setattr(duration_refresh, "fetch_recent_activities", activities)
    monkeypatch.setattr(ride_type_repair, "fetch_recent_activities", activities)


async def _sync(user_id: str) -> None:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await activity_sync.sync_intervals_for_user(db, user)
        await db.commit()


@pytest.mark.asyncio
async def test_a_new_ride_is_stored_with_what_the_detail_names(monkeypatch):
    user_id = await _athlete("equip-new@example.com")
    _answers(monkeypatch, [_activity("i1"), _activity("cursor")], REPORTED)
    await _sync(user_id)
    assert await _equipment(user_id) == {"i1": STORED}


@pytest.mark.asyncio
async def test_a_ride_without_any_of_it_is_stored_as_before(monkeypatch):
    user_id = await _athlete("equip-none@example.com")
    _answers(monkeypatch, [_activity("i1"), _activity("cursor")])
    await _sync(user_id)
    assert await _equipment(user_id) == {"i1": None}


@pytest.mark.asyncio
@pytest.mark.parametrize("cursor", ["i1", None])
async def test_the_syncs_list_fills_rides_stored_before(monkeypatch, cursor):
    user_id = await _athlete("equip-list@example.com", cursor=cursor)
    rounded = int(float(intervals_service.intervals_activity_id("i2")))
    await _store(user_id, "i1", equipment={"device_name": "Old", "gear_id": "b9"})
    await _store(
        user_id,
        "i2",
        strava_activity_id=rounded,
        external_activity_id=str(rounded),
        activity_date=(app_today() - timedelta(days=3)).isoformat(),
    )
    await _store(
        user_id,
        "i3",
        activity_date=(app_today() - timedelta(days=5)).isoformat(),
    )
    _answers(
        monkeypatch,
        [_activity("i1", gear=REPORTED["gear"]), _activity("i2", 3, **REPORTED)],
    )
    await _sync(user_id)
    assert await _equipment(user_id) == {
        "i1": {"device_name": "Old", "gear_id": "b1", "gear_name": BIKE},
        str(rounded): STORED,
        "i3": None,
    }


@pytest.mark.asyncio
async def test_the_detail_fetched_to_classify_a_ride_fills_it(monkeypatch):
    user_id = await _athlete("equip-detail@example.com")
    await _store(user_id, "i1", ride_purpose="unknown")
    _answers(monkeypatch, [], REPORTED)
    await _sync(user_id)
    assert await _equipment(user_id) == {"i1": STORED}


@pytest.mark.asyncio
@pytest.mark.parametrize("apply", [True, False])
async def test_the_duration_refresh_fills_from_its_list(monkeypatch, apply):
    user_id = await _athlete("equip-duration@example.com")
    await _store(user_id, "i1")
    _answers(monkeypatch, [_activity("i1", **REPORTED)])
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await duration_refresh.refresh_user_durations(db, user, apply=apply)
    assert await _equipment(user_id) == {"i1": STORED if apply else None}


@pytest.mark.asyncio
async def test_the_type_repair_fills_from_its_list(monkeypatch):
    user_id = await _athlete("equip-type@example.com")
    await _store(user_id, "i1", sport_type="cycling")
    await _store(
        user_id,
        "i2",
        activity_date=(app_today() - timedelta(days=4)).isoformat(),
    )
    _answers(monkeypatch, [_activity("i1", **REPORTED), _activity("i2", 4, **REPORTED)])
    await ride_type_repair.run_ride_type_repair(TestSessionLocal, pause_s=0)
    assert await _equipment(user_id) == {"i1": STORED, "i2": STORED}


@pytest.mark.asyncio
async def test_a_reimport_that_names_nothing_erases_nothing():
    user_id = await _athlete("equip-again@example.com")
    await _store(user_id, "i1", equipment=dict(STORED))
    await _store(user_id, "i1")
    assert await _equipment(user_id) == {"i1": STORED}
    await _store(user_id, "i1", equipment={"device_name": "New"})
    assert await _equipment(user_id) == {"i1": {**STORED, "device_name": "New"}}


@pytest.mark.asyncio
async def test_a_failure_to_store_it_does_not_stop_the_sync(monkeypatch, caplog):
    user_id = await _athlete("equip-fail@example.com")

    def fail(*_args):
        raise RuntimeError("no")

    await _store(user_id, "i0")
    listed = [_activity("i0", **REPORTED), _activity("i1"), _activity("cursor")]
    _answers(monkeypatch, listed, REPORTED)
    monkeypatch.setattr(ride_equipment, "fill_row", fail)
    await _sync(user_id)
    assert await _equipment(user_id) == {"i0": None, "i1": STORED}
    assert "Could not store the equipment" in caplog.text


# -- Where it goes, and where not ---------------------------------------------------------


@pytest.mark.asyncio
async def test_the_browser_gets_bike_and_meter_and_no_serial(client, auth_headers):
    async with TestSessionLocal() as db:
        user_id = (await crud.get_user_by_email(db, "rider@example.com")).id
    await _store(user_id, "i1", equipment=dict(STORED))
    await _store(
        user_id,
        "i2",
        activity_date=(app_today() - timedelta(days=9)).isoformat(),
        equipment={"power_meter_serial": SERIAL},
    )
    response = await client.get(
        "/api/v1/users/me/ride-metrics-history", headers=auth_headers
    )
    shown = {r["externalActivityId"]: r["equipment"] for r in response.json()["rides"]}
    assert shown == {"i1": {"bike": BIKE, "powerMeter": METER}, "i2": None}
    assert SERIAL not in response.text
    assert SERIAL not in json.dumps(_activity_response(_activity("i1", **REPORTED)))
    # The gear of a run is a pair of shoes.
    run = {
        "strava_activity_id": 1,
        "activity_date": "2026-07-01",
        "sport_type": "Run",
        "equipment": dict(STORED),
    }
    assert schemas.RideMetricSchema.model_validate(run).equipment is None


@pytest.mark.asyncio
async def test_the_export_holds_it_and_the_deletion_removes_it(client, auth_headers):
    async with TestSessionLocal() as db:
        user_id = (await crud.get_user_by_email(db, "rider@example.com")).id
    await _store(user_id, "i1", equipment=dict(STORED))
    async with TestSessionLocal() as db:
        [row] = await crud.get_all_ride_metrics_ordered(db, user_id)
        row.power_deviation_choice_pct = 7.5
        await db.commit()

    export = await client.get("/api/v1/users/me/export", headers=auth_headers)
    [ride] = export.json()["tables"]["ride_metrics"]
    assert ride["equipment"] == STORED
    assert ride["power_deviation_choice_pct"] == 7.5

    async with TestSessionLocal() as db:
        await db.delete(await crud.get_user_by_id(db, user_id))
        await db.commit()
    assert await _equipment(user_id) == {}


@pytest.mark.asyncio
async def test_neither_the_prompts_nor_the_logs_hold_it(
    client, auth_headers, monkeypatch, caplog
):
    """A ride synced with its review, the analysis of the list, and a chat: every
    text handed to the provider, and every log line on the way."""
    monkeypatch.setattr(settings, "ai_stub_provider", True)
    monkeypatch.setattr(settings, "app_env", "test")
    sent: list[str] = []
    answer = llm.StubProvider._answer

    async def chat(self, system, user, json_mode=False, response_schema=None):
        sent.append(f"{system}\n{user}")
        return answer(self, json_mode, response_schema)

    async def chat_history(
        self, system, messages, json_mode=False, response_schema=None
    ):
        sent.append(f"{system}\n{json.dumps(messages, ensure_ascii=False)}")
        return answer(self, json_mode, response_schema)

    monkeypatch.setattr(llm.StubProvider, "chat", chat)
    monkeypatch.setattr(llm.StubProvider, "chat_history", chat_history)
    caplog.set_level(logging.DEBUG)

    user_id = await _athlete("equip-prompt@example.com")
    listed = [_activity("i1", **REPORTED), _activity("cursor")]
    _answers(monkeypatch, listed, REPORTED)
    await _sync(user_id)
    assert await _equipment(user_id) == {"i1": STORED}
    synced = len(sent)
    assert synced > 0

    # The chat, whose prompt lists the recent rides.
    async with TestSessionLocal() as db:
        rider = await crud.get_user_by_email(db, "rider@example.com")
        rider_id = rider.id
    await _store(rider_id, "i5", equipment=dict(STORED))
    reply = await client.post(
        "/api/v1/ai/ask-trainer",
        headers=auth_headers,
        json={"question": "Which bike and which power meter did I ride last?"},
    )
    assert reply.status_code == 200, reply.text
    assert any("sport:Ride" in prompt for prompt in sent[synced:])

    everything = "\n".join(sent)
    # At DEBUG, which nothing here runs at outside a test, the SQLite driver
    # prints the statements it is handed.
    logged = "\n".join(
        record.getMessage() + str(record.exc_text or "")
        for record in caplog.records
        if record.name != "aiosqlite"
    )
    for value in (SERIAL, BIKE, METER, HEAD_UNIT):
        assert value not in everything
        assert value not in logged


@pytest.mark.asyncio
async def test_a_failed_statement_is_logged_without_its_values(tmp_path):
    """A traceback in the log quotes the statement; its values stay out."""
    assert database.engine.sync_engine.hide_parameters is True
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'x.db'}",
        hide_parameters=database.engine.sync_engine.hide_parameters,
    )
    with pytest.raises(DBAPIError) as raised:
        async with engine.begin() as conn:
            await conn.execute(text("INSERT INTO nowhere VALUES (:s)"), {"s": SERIAL})
    await engine.dispose()
    assert SERIAL not in str(raised.value)
