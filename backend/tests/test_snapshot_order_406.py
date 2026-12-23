"""The fitness snapshots of a day keep the order of its activities (ai-trainer-ops#406).

A snapshot carries the ride's day and no time, so a day with several activities
had several snapshots with one timestamp, and "the latest" was any of them.
"""

from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

import crud
import models
from services import metrics_service
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

DAY = "2026-05-20"
MIDNIGHT = datetime(2026, 5, 20, tzinfo=timezone.utc)
# A hard ride first, so the acute load falls again during the day: the last
# value is neither the highest nor the lowest.
LOADS = [
    ("Ride", 180.0),
    ("WeightTraining", 5.0),
    ("Run", 60.0),
    ("Ride", 10.0),
    ("Run", 90.0),
    ("Ride", 2.0),
]


def _ride(user_id: str, number: int, *, day: str = DAY, sport="Ride", tss=50.0):
    return models.RideMetric(
        user_id=user_id,
        strava_activity_id=number,
        external_activity_id=str(number),
        activity_source="strava",
        activity_date=day,
        activity_start_datetime=f"{day}T{number % 24:02}:00:00",
        sport_type=sport,
        duration_seconds=3600,
        tss=tss,
        tss_source="heart_rate",
    )


async def _athlete(email: str = "order@example.com") -> str:
    return await create_user_row(email, [], is_onboarded=True, current_ftp=250)


async def _store(*rows) -> None:
    async with TestSessionLocal() as db:
        db.add_all(rows)
        await db.commit()


async def _busy_day(user_id: str) -> None:
    rides = [
        _ride(user_id, number, sport=sport, tss=tss)
        for number, (sport, tss) in enumerate(LOADS, start=6)
    ]
    # Stored in another order than they were ridden in.
    await _store(_ride(user_id, 1, day="2026-05-19"), *reversed(rides))


async def _recalculate(user_id: str) -> None:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await metrics_service.recalculate_metrics_for_user(db, user)
        await db.commit()


async def _chain(user_id: str) -> list[tuple]:
    async with TestSessionLocal() as db:
        return [
            (round(r.ctl_after, 1), round(r.atl_after, 1), round(r.tsb_after, 1))
            for r in await crud.get_all_ride_metrics_ordered(db, user_id)
        ]


async def _history(user_id: str, **kwargs) -> list[models.AthleteMetricSnapshot]:
    async with TestSessionLocal() as db:
        return await crud.get_athlete_metric_history(db, user_id, **kwargs)


def _figures(snapshots) -> list[tuple]:
    return [(s.ctl, s.atl, s.tsb) for s in snapshots]


@pytest.mark.asyncio
async def test_the_history_follows_the_load_chain_within_a_day():
    user_id = await _athlete()
    await _busy_day(user_id)
    await _recalculate(user_id)

    chain = await _chain(user_id)
    assert len(set(chain)) == len(LOADS) + 1
    history = await _history(user_id)
    assert _figures(history) == chain
    assert [s.recorded_at.date().isoformat() for s in history[1:]] == [DAY] * len(LOADS)
    # A day with one activity stays at midnight.
    assert history[0].recorded_at.time() == datetime.min.time()


@pytest.mark.asyncio
async def test_a_history_cut_within_a_day_keeps_its_end():
    user_id = await _athlete()
    await _busy_day(user_id)
    await _recalculate(user_id)
    assert _figures(await _history(user_id, limit=2)) == (await _chain(user_id))[-2:]


@pytest.mark.asyncio
async def test_the_five_minute_power_is_kept_on_the_last_snapshot():
    user_id = await _athlete()
    await _busy_day(user_id)
    async with TestSessionLocal() as db:
        await crud.create_athlete_metric_snapshot(db, user_id, ftp=250, map_5min=320)
        await db.commit()
    await _recalculate(user_id)
    history = await _history(user_id)
    assert [s.map_5min for s in history] == [None] * len(LOADS) + [320]


@pytest.mark.asyncio
async def test_one_timestamp_is_always_read_in_the_same_order():
    """What an import estimated and what a recalculation stored can share one."""
    user_id = await _athlete()
    await _store(
        *(
            models.AthleteMetricSnapshot(
                id=snapshot_id,
                user_id=user_id,
                recorded_at=MIDNIGHT,
                map_5min=int(snapshot_id) * 100,
            )
            for snapshot_id in ("2", "4", "1", "3")
        )
    )
    assert [s.id for s in await _history(user_id)] == ["1", "2", "3", "4"]
    assert [s.id for s in await _history(user_id, limit=2)] == ["3", "4"]
    async with TestSessionLocal() as db:
        assert await crud.get_latest_map_5min(db, user_id) == 400


async def _refresh(user_id: str) -> None:
    async with TestSessionLocal() as db:
        rides = await crud.get_all_ride_metrics_ordered(db, user_id)
        metrics_service.replay_load_chain(rides)
        await metrics_service.refresh_fitness_chart(db, user_id, rides, DAY)
        await db.commit()


@pytest.mark.asyncio
async def test_a_refreshed_day_ends_with_a_ride_added_since():
    user_id = await _athlete()
    await _busy_day(user_id)
    await _recalculate(user_id)
    await _store(_ride(user_id, 20, tss=120.0))
    await _refresh(user_id)
    chain = await _chain(user_id)
    # The day before is before ``since``; the day has one snapshot too few.
    assert _figures(await _history(user_id))[1:] == chain[2:]


@pytest.mark.asyncio
async def test_a_surplus_snapshot_that_stays_shows_the_end_of_the_day():
    """It stays for its 5-minute power, not for the figures of a ride that is gone."""
    user_id = await _athlete()
    await _store(_ride(user_id, 6), _ride(user_id, 7, tss=200.0))
    async with TestSessionLocal() as db:
        await crud.create_athlete_metric_snapshot(db, user_id, ftp=250, map_5min=320)
        await db.commit()
    await _recalculate(user_id)
    async with TestSessionLocal() as db:
        await db.delete((await crud.get_all_ride_metrics_ordered(db, user_id))[-1])
        await db.commit()
    await _refresh(user_id)
    [end] = await _chain(user_id)
    history = await _history(user_id)
    assert _figures(history) == [end, end]
    assert history[-1].map_5min == 320


# ---------------------------------------------------------------------------
# The migration that orders the stored snapshots
# ---------------------------------------------------------------------------

MIGRATION = (
    Path(__file__).parent.parent
    / "alembic/versions/20261223_000001_snapshot_order_within_a_day.py"
)
FIGURES = [(40.0, 60.0, -20.0), (3.0, 55.0, -15.0), (40.5, 70.0, -29.5)]


def _load_migration():
    spec = importlib.util.spec_from_file_location("_snapshot_order_406", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine, direction: str = "upgrade") -> None:
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(_load_migration(), direction)()


@pytest.fixture()
def engine(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'order.db'}")
    for model in (models.User, models.RideMetric, models.AthleteMetricSnapshot):
        model.__table__.create(engine)
    with engine.begin() as conn:
        for user_id in ("a", "b"):
            conn.execute(
                models.User.__table__.insert(),
                {
                    "id": user_id,
                    "email": f"{user_id}@example.com",
                    "hashed_password": "x",
                },
            )
    return engine


def _add_rides(engine, figures, *, user_id="a", day=DAY) -> None:
    """The day's rides in this order, stored the other way round."""
    with engine.begin() as conn:
        for number, (ctl, atl, tsb) in reversed(list(enumerate(figures))):
            conn.execute(
                models.RideMetric.__table__.insert(),
                {
                    "id": f"{user_id}{day}{9 - number}",
                    "user_id": user_id,
                    "strava_activity_id": number,
                    "external_activity_id": f"{day}{number}",
                    "activity_date": day,
                    # The first has no start time, which sorts it first.
                    "activity_start_datetime": f"{day}T1{number}:00"
                    if number
                    else None,
                    "ctl_after": ctl + 0.02,
                    "atl_after": atl + 0.02,
                    "tsb_after": tsb + 0.02,
                },
            )


def _add_snapshots(engine, figures, *, user_id="a", at=MIDNIGHT, **fields) -> None:
    """Named after their place in ``figures``, with ids that say the opposite."""
    with engine.begin() as conn:
        for number, (ctl, atl, tsb) in enumerate(figures):
            conn.execute(
                models.AthleteMetricSnapshot.__table__.insert(),
                {
                    "id": f"{user_id}{at:%d}{9 - number}{fields.get('source', '')}",
                    "user_id": user_id,
                    "recorded_at": at,
                    "source": "manual_recalculate",
                    "ctl": ctl,
                    "atl": atl,
                    "tsb": tsb,
                    **fields,
                },
            )


def _stored(engine, user_id="a"):
    table = models.AthleteMetricSnapshot.__table__
    with engine.connect() as conn:
        return conn.execute(
            sa.select(table)
            .where(table.c.user_id == user_id)
            .order_by(table.c.recorded_at, table.c.id)
        ).all()


def _offsets(rows) -> list[timedelta]:
    return [row.recorded_at - MIDNIGHT.replace(tzinfo=None) for row in rows]


def test_the_migration_orders_a_day_like_its_rides(engine):
    _add_rides(engine, FIGURES)
    _add_snapshots(engine, FIGURES)
    assert _figures(_stored(engine)) != FIGURES

    _run(engine)
    rows = _stored(engine)
    assert _figures(rows) == FIGURES
    assert _offsets(rows) == [timedelta(microseconds=n) for n in range(3)]

    _run(engine)
    _run(engine, "downgrade")
    assert _stored(engine) == rows


def test_a_chain_replayed_since_does_not_mix_up_the_day(engine):
    """Every value of the day moved by more than the rides lie apart."""
    _add_rides(engine, [(c + 12, a + 12, t) for c, a, t in FIGURES])
    _add_snapshots(engine, FIGURES)
    _run(engine)
    assert _figures(_stored(engine)) == FIGURES


def test_a_ride_added_or_gone_since_leaves_the_others_in_order(engine):
    _add_rides(engine, FIGURES)
    _add_snapshots(engine, FIGURES[1:])
    _add_rides(engine, FIGURES[1:], user_id="b")
    _add_snapshots(engine, [*FIGURES[1:], FIGURES[0]], user_id="b")
    _run(engine)
    assert _figures(_stored(engine)) == FIGURES[1:]
    # The snapshot whose ride is gone is not the end of the day.
    assert _figures(_stored(engine, "b")) == FIGURES


def test_snapshots_of_a_day_without_rides_only_get_an_order(engine):
    _add_snapshots(engine, [(None, None, None), FIGURES[0]])
    _run(engine)
    rows = _stored(engine)
    assert len(rows) == 2
    assert _offsets(rows) == [timedelta(0), timedelta(microseconds=1)]


def test_what_shares_no_timestamp_is_left_alone(engine):
    _add_rides(engine, FIGURES[:1])
    _add_snapshots(engine, FIGURES[:1])
    _add_snapshots(engine, FIGURES[:1], at=MIDNIGHT + timedelta(days=1))
    # Another athlete's on the same day, and the estimates of an import.
    _add_snapshots(engine, FIGURES[:1], user_id="b")
    _add_snapshots(engine, FIGURES, source="ftp_estimation")
    before = _stored(engine), _stored(engine, "b")
    _run(engine)
    assert (_stored(engine), _stored(engine, "b")) == before


def test_a_database_without_the_tables_is_passed_over(tmp_path):
    _run(sa.create_engine(f"sqlite:///{tmp_path / 'empty.db'}"))


def test_the_day_is_read_in_utc():
    west = timezone(timedelta(hours=-5))
    assert _load_migration()._utc_day(MIDNIGHT.astimezone(west)) == DAY
