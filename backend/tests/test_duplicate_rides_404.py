"""One ride is stored once, and the pairs already stored are merged (ai-trainer-ops#404).

All ids are made up. A model call fails the test.
"""

from __future__ import annotations

import inspect
import json
import logging
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import func, select

import crud
import models
import schemas
from domain import duplicate_rides as dup
from domain.activity_identity import clock_start, recordings_started_together
from services import ai_service, athlete_model_inference, metrics_service
from services import duplicate_ride_repair as repair
from services import ride_ingest, rides_pipeline
from services.activity_imports import ImportedActivity, find_existing_import
from services.intervals_service import intervals_activity_id
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

DAY = "2026-05-20"
NEXT_DAY = "2026-05-21"
START = f"{DAY}T08:00:00"
STRAVA_ID = 11111111111


def in_a_browser(activity_id: int) -> int:
    """The number JSON carries back after JavaScript has read it."""
    return int(Decimal(repr(float(activity_id))))


def _hash_that_rounds(prefix: str) -> str:
    """An intervals.icu id whose number a browser really changes."""
    return next(
        name
        for name in (f"{prefix}{n}" for n in range(100))
        if in_a_browser(intervals_activity_id(name)) != intervals_activity_id(name)
    )


ICU = _hash_that_rounds("i900")
ICU_NUMBER = intervals_activity_id(ICU)
ROUNDED = in_a_browser(ICU_NUMBER)


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("no model call")

    monkeypatch.setattr(ai_service, "get_provider", refuse)


async def _athlete(email: str = "twice@example.com", **fields) -> str:
    return await create_user_row(
        email, [], **{"is_onboarded": True, "current_ftp": 250, **fields}
    )


def _row(user_id: str, number: int, external: str | None = None, **fields):
    values = dict(
        user_id=user_id,
        strava_activity_id=number,
        external_activity_id=external or str(number),
        activity_source="strava",
        activity_date=DAY,
        activity_start_datetime=START,
        activity_name="Ride",
        sport_type="Ride",
        duration_seconds=3600,
        normalized_power_w=200,
        tss=64.0,
        tss_source="power",
        ftp_used=250,
    )
    values.update(fields)
    return models.RideMetric(**values)


async def _add(*rows) -> None:
    async with TestSessionLocal() as db:
        db.add_all(rows)
        await db.commit()


async def _rides(user_id: str) -> list[models.RideMetric]:
    async with TestSessionLocal() as db:
        return await crud.get_all_ride_metrics_ordered(db, user_id)


async def _repair() -> repair.MergeResult:
    return await repair.run_duplicate_ride_repair(TestSessionLocal)


# -- Rounded numbers ------------------------------------------------------------


def test_a_browsers_number_is_recognised():
    assert ROUNDED != ICU_NUMBER
    assert dup.is_browser_rounded(ROUNDED)
    assert not dup.is_browser_rounded(ICU_NUMBER)
    assert not dup.is_browser_rounded(STRAVA_ID)
    assert dup.same_number_in_a_browser(ICU_NUMBER, ROUNDED)
    assert not dup.same_number_in_a_browser(ICU_NUMBER, ROUNDED + 4096)
    # Below 2^53 a browser keeps every number, so equal is no proof of anything.
    assert not dup.same_number_in_a_browser(STRAVA_ID, STRAVA_ID)


def test_a_real_text_id_is_never_a_rounded_one():
    assert dup.has_only_a_rounded_id(ROUNDED, str(ROUNDED))
    assert dup.has_only_a_rounded_id(ROUNDED, None)
    assert not dup.has_only_a_rounded_id(ROUNDED, ICU)


# -- New rides ------------------------------------------------------------------


async def _upsert(user_id: str, number: int, external: str | None, **fields) -> None:
    values = dict(
        strava_activity_id=number,
        external_activity_id=external,
        activity_source="intervals",
        activity_date=DAY,
        activity_start_datetime=START,
        activity_name="Ride",
        sport_type="Ride",
        duration_seconds=3600,
    )
    values.update(fields)
    async with TestSessionLocal() as db:
        await crud.upsert_ride_metric(db, user_id, **values)
        await db.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("rounded_first", [True, False])
async def test_a_ride_and_its_rounded_number_are_stored_once(rounded_first):
    """Renamed, moved and longer in between, so that only the number can tell."""
    user_id = await _athlete()
    real = (ICU_NUMBER, ICU, {"activity_name": "Evening loop"})
    rounded = (
        ROUNDED,
        str(ROUNDED),
        {"activity_start_datetime": f"{DAY}T12:00:00", "duration_seconds": 7200},
    )
    for number, external, fields in (
        (rounded, real) if rounded_first else (real, rounded)
    ):
        await _upsert(user_id, number, external, **fields)

    [ride] = await _rides(user_id)
    assert (ride.strava_activity_id, ride.external_activity_id) == (ICU_NUMBER, ICU)
    assert ride.activity_name == "Evening loop"


@pytest.mark.asyncio
async def test_a_row_the_old_migration_labelled_strava_is_found_again():
    user_id = await _athlete()
    await _add(_row(user_id, ROUNDED))
    await _upsert(user_id, ICU_NUMBER, ICU, activity_name="Another name")
    [ride] = await _rides(user_id)
    assert (ride.activity_source, ride.external_activity_id) == ("intervals", ICU)


@pytest.mark.asyncio
async def test_a_rounded_number_never_replaces_a_provider_id():
    user_id = await _athlete()
    await _add(_row(user_id, STRAVA_ID))
    await _upsert(user_id, ROUNDED, str(ROUNDED))
    [ride] = await _rides(user_id)
    assert (ride.activity_source, ride.strava_activity_id) == ("strava", STRAVA_ID)


def _imported(source="intervals", external=ICU, number=ICU_NUMBER, **fields):
    values = dict(
        source=source,
        external_activity_id=external,
        name="Town Road Cycling",
        start_datetime=f"{DAY}T08:00:20",
        activity_date=DAY,
        sport_type="Ride",
        duration_seconds=3500,
        legacy_activity_id=number,
    )
    values.update(fields)
    return ImportedActivity(**values)


async def _found(user_id: str, activity: ImportedActivity) -> bool:
    async with TestSessionLocal() as db:
        return await find_existing_import(db, user_id, activity) is not None


@pytest.mark.asyncio
async def test_the_sync_finds_a_ride_stored_under_its_rounded_number():
    user_id = await _athlete()
    await _add(_row(user_id, ROUNDED, activity_start_datetime=f"{DAY}T15:00:00"))
    assert await _found(user_id, _imported())
    other = _hash_that_rounds("i901")
    assert not await _found(
        user_id, _imported(external=other, number=intervals_activity_id(other))
    )


@pytest.mark.asyncio
async def test_two_sources_that_name_one_ride_differently_store_it_once():
    user_id = await _athlete()
    await _add(_row(user_id, STRAVA_ID, activity_name="Morning Ride"))
    assert await _found(user_id, _imported())
    # The history imports go straight to the store.
    await _upsert(
        user_id,
        ICU_NUMBER,
        ICU,
        activity_name="Town Road Cycling",
        activity_start_datetime=f"{DAY}T08:00:20",
    )
    assert len(await _rides(user_id)) == 1


@pytest.mark.asyncio
async def test_a_file_of_a_synced_ride_is_known_by_its_start_in_utc():
    """A .fit file has UTC times and, near midnight, the day before."""
    user_id = await _athlete(timezone_name="Europe/Berlin")
    await _add(
        _row(user_id, STRAVA_ID, activity_start_datetime=f"{DAY}T00:30:00Z"),
    )
    file = dict(source="fit", external="77", number=77, activity_date="2026-05-19")
    assert await _found(
        user_id, _imported(start_datetime="2026-05-19T22:30:00", **file)
    )
    assert not await _found(
        user_id, _imported(start_datetime="2026-05-19T20:30:00", **file)
    )


@pytest.mark.asyncio
async def test_an_unknown_time_zone_or_day_does_not_stop_an_import():
    user_id = await _athlete(timezone_name="Not/AZone")
    await _add(_row(user_id, STRAVA_ID))
    file = dict(source="fit", external="77", number=77, start_datetime=START)
    assert await _found(user_id, _imported(**file))
    assert not await _found(user_id, _imported(activity_date="someday"))


@pytest.mark.parametrize(
    ("other", "one_session"),
    [
        ({}, True),
        ({"other_start": clock_start(f"{DAY}T08:02:00Z")}, True),
        ({"other_start": clock_start(f"{DAY}T08:03:00")}, False),
        ({"other_start": clock_start(f"{DAY}T17:00:00")}, False),
        # A date alone is no start time.
        ({"other_start": clock_start(DAY)}, False),
        ({"other_sport_type": "Run"}, False),
        # Stopped at once and started again.
        ({"other_duration_seconds": 60}, False),
        ({"other_duration_seconds": None}, False),
    ],
)
def test_what_counts_as_one_session_from_two_sources(other, one_session):
    values = dict(
        sport_type="Ride",
        start=clock_start(START),
        duration_seconds=3600,
        other_sport_type="GravelRide",
        other_start=clock_start(START),
        other_duration_seconds=5400,
    )
    assert recordings_started_together(**{**values, **other}) is one_session


@pytest.mark.asyncio
async def test_two_activities_of_one_source_with_one_start_stay_two():
    """Entered by hand at the provider, both with the time its form suggests."""
    user_id = await _athlete()
    noon = f"{DAY}T12:00:00"
    await _upsert(
        user_id, 1, "i1", activity_name="Commute", activity_start_datetime=noon
    )
    await _upsert(
        user_id, 2, "i2", activity_name="Club ride", activity_start_datetime=noon
    )
    assert len(await _rides(user_id)) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("known", [True, False])
async def test_the_analysis_of_a_list_without_text_ids_adds_no_second_row(
    client, auth_headers, monkeypatch, known
):
    """A client older than the text id sends the rounded number alone."""

    async def analyse(*_args, **_kwargs):
        return {"estimatedFTP": None, "riderType": "allrounder", "notes": "n"}

    ingested: list[dict] = []

    async def ingest(_db, _user, rides, **_kwargs):
        ingested.extend(rides)
        return ride_ingest.IngestResult()

    monkeypatch.setattr(ai_service, "analyse_strava_activities", analyse)
    monkeypatch.setattr(ride_ingest, "ingest_rides", ingest)
    async with TestSessionLocal() as db:
        user_id = await db.scalar(select(models.User.id))
    if known:
        await _add(_row(user_id, ICU_NUMBER, ICU, activity_source="intervals"))

    response = await client.post(
        "/api/v1/ai/analyse-activities",
        headers=auth_headers,
        json={
            "source": "intervals",
            "activities": [
                {
                    "id": ROUNDED,
                    "name": "Renamed",
                    "type": "Ride",
                    "distance": 1,
                    "moving_time": 60,
                    "elapsed_time": 60,
                    "total_elevation_gain": 0,
                    "start_date": f"{DAY}T18:00:00",
                }
            ],
        },
    )
    assert response.status_code == 200, response.text
    assert len(ingested) == (0 if known else 1)


# -- Stored pairs ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_intervals_pair_is_merged_on_its_id():
    """The id proves it, whatever else the two rows say."""
    user_id = await _athlete()
    await _add(
        _row(user_id, ICU_NUMBER, ICU, activity_source="intervals"),
        _row(
            user_id,
            ROUNDED,
            activity_source="intervals",
            activity_name="Renamed",
            duration_seconds=5400,
            normalized_power_w=150,
        ),
    )
    result = await _repair()
    assert (result.merged, result.in_doubt, result.failed) == (1, 0, 0)
    [ride] = await _rides(user_id)
    assert ride.external_activity_id == ICU


@pytest.mark.asyncio
async def test_a_strava_pair_is_merged_on_its_recording_and_load_follows_once():
    user_id = await _athlete()
    later = _row(user_id, STRAVA_ID + 1, activity_date=NEXT_DAY, tss=80.0)
    await _add(
        _row(user_id, STRAVA_ID),
        _row(user_id, ROUNDED, activity_start_datetime=f"{DAY}T08:00:30Z"),
        later,
    )
    alone = await _athlete("once@example.com")
    await _add(
        _row(alone, STRAVA_ID),
        _row(alone, STRAVA_ID + 1, activity_date=NEXT_DAY, tss=80.0),
    )
    async with TestSessionLocal() as db:
        for who in (user_id, alone):
            metrics_service.replay_load_chain(
                await crud.get_all_ride_metrics_ordered(db, who)
            )
        await db.commit()
    inflated = (await _rides(user_id))[-1].ctl_after

    assert (await _repair()).merged == 1

    rides, expected = await _rides(user_id), await _rides(alone)
    assert [r.strava_activity_id for r in rides] == [STRAVA_ID, STRAVA_ID + 1]
    chain = [(r.ctl_after, r.atl_after, r.tsb_after, r.ctl_by_sport) for r in rides]
    assert chain == [
        (r.ctl_after, r.atl_after, r.tsb_after, r.ctl_by_sport) for r in expected
    ]
    assert rides[-1].ctl_after < inflated

    # A second run finds nothing and writes nothing.
    again = await _repair()
    assert (again.users, again.merged, again.in_doubt) == (0, 0, 0)


@pytest.mark.parametrize(
    ("copy", "merged"),
    [
        ({}, True),
        # One row with the pauses, one without: the figures decide.
        ({"duration_seconds": 5000}, True),
        ({"duration_seconds": 5000, "normalized_power_w": None}, False),
        ({"duration_seconds": None}, False),
        ({"normalized_power_w": 230}, False),
        ({"activity_start_datetime": f"{DAY}T17:00:00"}, False),
        ({"activity_start_datetime": None}, True),
        ({"activity_start_datetime": None, "normalized_power_w": None}, False),
        ({"activity_start_datetime": None, "duration_seconds": 3500}, False),
        ({"activity_source": "intervals"}, False),
        # As the meter measured it, though a correction covers this row only.
        (
            {
                "normalized_power_w": 160,
                "power_correction": {
                    "deviation_pct": 25.0,
                    "raw": {"normalized_power_w": 200},
                },
            },
            True,
        ),
    ],
)
def test_what_proves_a_strava_pair(copy, merged):
    rows = [_row("u", STRAVA_ID), _row("u", ROUNDED, **copy)]
    pairs, in_doubt = dup.find_pairs(rows)
    assert [(k.strava_activity_id, c.strava_activity_id) for k, c in pairs] == (
        [(STRAVA_ID, ROUNDED)] if merged else []
    )
    assert in_doubt == (0 if merged else 1)


@pytest.mark.parametrize(
    "rows",
    [
        # Two genuine sessions, alike in everything but the id.
        [_row("u", STRAVA_ID), _row("u", STRAVA_ID + 1)],
        [
            _row("u", ICU_NUMBER, ICU, activity_source="intervals"),
            _row("u", 2**62 + 12345, "i7", activity_source="intervals"),
        ],
        # By hand, or a file: never, even under a number like a rounded one.
        [_row("u", STRAVA_ID), _row("u", ROUNDED, activity_source="logged")],
        [_row("u", STRAVA_ID), _row("u", ROUNDED, activity_source="fit")],
        [_row("u", STRAVA_ID, activity_source="logged"), _row("u", ROUNDED)],
        # Another day or another sport.
        [_row("u", STRAVA_ID, activity_date=NEXT_DAY), _row("u", ROUNDED)],
        [_row("u", STRAVA_ID, sport_type="Run"), _row("u", ROUNDED)],
        # The only row of its ride.
        [_row("u", ROUNDED)],
    ],
)
def test_what_is_no_pair_and_no_doubt(rows):
    assert dup.find_pairs(rows) == ([], 0)


def test_a_copy_that_fits_two_rides_or_a_ride_with_two_copies_stays():
    other = in_a_browser(intervals_activity_id("i555"))
    assert dup.find_pairs(
        [_row("u", STRAVA_ID), _row("u", STRAVA_ID + 1), _row("u", ROUNDED)]
    ) == ([], 1)
    assert dup.find_pairs(
        [_row("u", STRAVA_ID), _row("u", ROUNDED), _row("u", other)]
    ) == ([], 2)


def test_a_merge_that_would_lose_the_load_is_left():
    rows = [_row("u", STRAVA_ID, tss=None), _row("u", ROUNDED)]
    assert dup.find_pairs(rows) == ([], 1)


@pytest.mark.asyncio
async def test_a_pair_in_doubt_stays_and_only_counts_are_logged(caplog):
    user_id = await _athlete()
    await _add(
        _row(user_id, STRAVA_ID),
        _row(user_id, ROUNDED, activity_start_datetime=f"{DAY}T17:00:00"),
    )
    with caplog.at_level(logging.INFO, logger=repair.logger.name):
        result = await _repair()
    assert (result.merged, result.in_doubt) == (0, 1)
    assert len(await _rides(user_id)) == 2
    [record] = [r for r in caplog.records if r.name == repair.logger.name]
    assert "in_doubt=1" in record.getMessage()
    assert str(ROUNDED) not in record.getMessage()


# -- What is carried over -------------------------------------------------------

REVIEWED = datetime(2026, 5, 22, 9, tzinfo=timezone.utc)
SNAPSHOT = {"date": DAY, "title": "Endurance", "durationMinutes": 60, "targetTSS": 60}


@pytest.mark.asyncio
async def test_everything_said_on_the_removed_row_moves_to_the_kept_one():
    user_id = await _athlete()
    await _add(
        _row(
            user_id,
            STRAVA_ID,
            ride_purpose="unknown",
            classification_confidence="low",
            user_note="Windy",
            start_lat=1.0,
        ),
        _row(
            user_id,
            ROUNDED,
            ride_purpose="tempo",
            classification_confidence="athlete",
            purpose_question_status="answered",
            user_note="Heavy legs",
            coach_note="Good pacing",
            feel_legs="heavy",
            moved_session_dismissed=True,
            coach_reviewed_at=REVIEWED,
            plan_match_status="manual_matched",
            matched_plan_date=DAY,
            matched_plan_slot=1,
            matched_plan_snapshot=SNAPSHOT,
            matched_at=REVIEWED,
            label_override="as_planned",
            distance_km=30.5,
            start_lat=9.0,
            start_lng=8.0,
            weather_condition="Rain",
            weather_temperature_c=7.0,
        ),
    )
    assert (await _repair()).merged == 1

    [ride] = await _rides(user_id)
    assert ride.strava_activity_id == STRAVA_ID
    assert ride.ride_purpose == "tempo"
    assert ride.classification_confidence == "athlete"
    assert ride.purpose_question_status == "answered"
    assert "tempo" in ride.summary.lower()
    assert ride.user_note == "Windy\nHeavy legs"
    assert (ride.coach_note, ride.feel_legs) == ("Good pacing", "heavy")
    assert ride.moved_session_dismissed is True
    assert ride.coach_reviewed_at is not None
    assert ride.plan_match_status == "manual_matched"
    assert (ride.matched_plan_date, ride.matched_plan_slot) == (DAY, 1)
    assert ride.matched_plan_snapshot == SNAPSHOT
    assert (ride.label_override, ride.label_override_auto) == ("as_planned", False)
    assert ride.match_score is not None
    assert (ride.distance_km, ride.weather_condition) == (30.5, "Rain")
    # Half a position is not completed from the other row.
    assert (ride.start_lat, ride.start_lng) == (1.0, None)


@pytest.mark.asyncio
async def test_the_kept_rows_own_word_and_match_stand():
    user_id = await _athlete()
    match = dict(
        matched_plan_date=DAY, matched_plan_slot=0, matched_plan_snapshot=SNAPSHOT
    )
    await _add(
        _row(
            user_id,
            STRAVA_ID,
            ride_purpose="endurance",
            classification_confidence="athlete",
            feel_legs="fresh",
            user_note="Same",
            plan_match_status="auto_matched",
            **match,
        ),
        _row(
            user_id,
            ROUNDED,
            ride_purpose="tempo",
            classification_confidence="athlete",
            feel_legs="heavy",
            user_note="Same",
            plan_match_status="auto_matched",
            label_override="off_plan",
            **match,
        ),
    )
    assert (await _repair()).merged == 1
    [ride] = await _rides(user_id)
    assert (ride.ride_purpose, ride.feel_legs) == ("endurance", "fresh")
    assert (ride.user_note, ride.plan_match_status) == ("Same", "auto_matched")
    # A rating by hand on the same session is not lost to a computed one.
    assert ride.label_override == "off_plan"


@pytest.mark.asyncio
async def test_the_removed_row_can_be_restored_and_outlives_a_reimport():
    user_id = await _athlete()
    await _add(
        _row(user_id, STRAVA_ID, source_metadata={"a": 1}),
        _row(user_id, ROUNDED, coach_reviewed_at=REVIEWED, perf_signals={"x": 1}),
    )
    [before] = [r for r in await _rides(user_id) if r.strava_activity_id == ROUNDED]
    await _repair()
    await _upsert(
        user_id,
        STRAVA_ID,
        str(STRAVA_ID),
        activity_source="strava",
        source_metadata={"b": 2},
    )

    [ride] = await _rides(user_id)
    [removed] = ride.source_metadata[dup.MERGED_KEY]
    assert ride.source_metadata["b"] == 2
    for column in models.RideMetric.__table__.columns.keys():
        value = getattr(before, column)
        if isinstance(value, datetime):
            value = value.isoformat()
        assert removed.get(column) == value, column
    json.dumps(removed)
    # For a restore, not for the browser.
    sent = schemas.RideMetricSchema.model_validate(ride, from_attributes=True)
    assert sent.source_metadata == {"b": 2}


# -- What follows ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_row_with_every_column_filled_can_be_kept_and_removed():
    """A column of a type JSON cannot hold would fail here, a new one included."""
    user_id = await _athlete()
    copy = _row(user_id, ROUNDED)
    samples = {bool: True, int: 1, float: 1.5, str: "x", dict: {"x": 1}}
    for column in models.RideMetric.__table__.columns:
        if getattr(copy, column.key) is None:
            kind = column.type.python_type
            setattr(copy, column.key, REVIEWED if kind is datetime else samples[kind])
    await _add(_row(user_id, STRAVA_ID), copy)

    result = await _repair()

    assert (result.merged, result.failed) == (1, 0)
    [ride] = await _rides(user_id)
    [removed] = ride.source_metadata[dup.MERGED_KEY]
    assert set(removed) == set(models.RideMetric.__table__.columns.keys())


@pytest.mark.asyncio
async def test_the_merge_is_quiet_and_infers_the_ftp_once(monkeypatch):
    calls: list[str] = []

    async def infer(*_args, **_kwargs):
        calls.append("model")
        raise RuntimeError("the merge stands without it")

    async def loud(*_args, **_kwargs):
        raise AssertionError("nobody asked for this")

    monkeypatch.setattr(athlete_model_inference, "refresh_performance_model", infer)
    monkeypatch.setattr(rides_pipeline, "notify_changed", loud)
    monkeypatch.setattr(metrics_service, "refresh_rider_assessment_feedback", loud)
    user_id = await _athlete()
    other = _hash_that_rounds("i902")
    await _add(
        _row(user_id, STRAVA_ID),
        _row(user_id, ROUNDED),
        _row(user_id, STRAVA_ID + 1, activity_date=NEXT_DAY),
        _row(
            user_id,
            in_a_browser(intervals_activity_id(other)),
            activity_date=NEXT_DAY,
        ),
    )
    assert (await _repair()).merged == 2
    assert calls == ["model"]
    assert len(await _rides(user_id)) == 2
    async with TestSessionLocal() as db:
        assert not await db.scalar(select(func.count(models.ChatMessage.id)))


@pytest.mark.asyncio
async def test_the_chart_follows_the_chain():
    user_id = await _athlete()
    await _add(
        _row(user_id, STRAVA_ID - 1, activity_date="2026-05-19"),
        _row(user_id, STRAVA_ID),
        _row(user_id, ROUNDED),
        _row(user_id, STRAVA_ID + 1, activity_date=NEXT_DAY),
    )
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await metrics_service.recalculate_metrics_for_user(db, user)
        await crud.create_athlete_metric_snapshot(
            db, user_id, ftp=250, source="fit_upload"
        )
        await db.commit()

    await _repair()

    async with TestSessionLocal() as db:
        chart = await crud.get_athlete_metric_history(db, user_id)
        shown = [s.ctl for s in chart if s.source == "manual_recalculate"]
    assert shown == [round(r.ctl_after, 1) for r in await _rides(user_id)]
    assert [s.source for s in chart].count("fit_upload") == 1


@pytest.mark.asyncio
async def test_the_five_minute_power_on_a_surplus_snapshot_stays():
    user_id = await _athlete()
    await _add(_row(user_id, STRAVA_ID), _row(user_id, ROUNDED))
    async with TestSessionLocal() as db:
        for map_5min in (300, 300):
            await crud.create_athlete_metric_snapshot(
                db,
                user_id,
                ftp=250,
                map_5min=map_5min,
                source="manual_recalculate",
                recorded_at=datetime.fromisoformat(f"{DAY}T00:00:00+00:00"),
            )
        await db.commit()
    await _repair()
    async with TestSessionLocal() as db:
        assert len(await crud.get_recalculated_metric_snapshots(db, user_id)) == 2


@pytest.mark.asyncio
async def test_one_athletes_failure_leaves_the_others_merges(monkeypatch):
    broken, fine = await _athlete("a@example.com"), await _athlete("b@example.com")
    for user_id in (broken, fine):
        await _add(_row(user_id, STRAVA_ID), _row(user_id, ROUNDED))
    real = repair.merge_into

    async def merge(db, kept, copy):
        await real(db, kept, copy)
        await db.flush()
        if kept.user_id == broken:
            raise RuntimeError("broken")

    monkeypatch.setattr(repair, "merge_into", merge)
    result = await _repair()
    assert (result.merged, result.failed) == (1, 1)
    assert len(await _rides(broken)) == 2
    assert len(await _rides(fine)) == 1


@pytest.mark.asyncio
async def test_an_athlete_deleted_meanwhile_is_passed_over(monkeypatch):
    async def gone(_db):
        return ["nobody"]

    monkeypatch.setattr(crud, "get_user_ids_with_rounded_activity_ids", gone)
    result = await _repair()
    assert (result.users, result.failed) == (0, 0)


@pytest.mark.asyncio
async def test_the_job_is_registered_and_runs_daily():
    import main

    assert "register(duplicate_ride_repair_job(async_session_maker))" in (
        inspect.getsource(main.lifespan)
    )
    job = repair.duplicate_ride_repair_job(TestSessionLocal)
    assert job.next_delay() == repair.FIRST_RUN_DELAY_S
    assert job.next_delay() == repair.RUN_INTERVAL_S
    assert isinstance(await job.run(), repair.MergeResult)
