"""Several sessions on one day count as one with their summed load (ai-trainer-ops#408).

A second session used to cost a day of decay that never passed. The rule, both
chains, the plan projection and the ingest are held to it here, and the job that
replays the stored values once. All figures are made up. A model call fails.
"""

from __future__ import annotations

import importlib.util
import inspect
import itertools
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import select

import crud
import models
from domain.activity_identity import SPORT_CYCLING, SPORT_RUNNING, SPORT_STRENGTH
from domain.fitness_ledger import (
    ALPHA_ATL,
    ALPHA_CTL,
    LOAD_CHAIN_VERSION,
    LoadLedger,
    apply_ctl_atl_decay,
    days_between,
)
from services import ai_service, analysis, metrics_service, ride_ingest, rides_pipeline
from services import load_chain_replay as job
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

DAY = "2026-05-20"
START = LoadLedger(
    {SPORT_CYCLING: 50.0, SPORT_RUNNING: 20.0, SPORT_STRENGTH: 5.0}, atl=40.0
)


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("no model call")

    monkeypatch.setattr(ai_service, "get_provider", refuse)


# -- The rule -------------------------------------------------------------------


def _through_a_day(
    sessions, *, start: LoadLedger = START, first_gap: int = 1
) -> LoadLedger:
    ledger, gap = start, first_gap
    for sport, load in sessions:
        ledger = ledger.advance(sport=sport, load=load, days_since_previous=gap)
        gap = 0
    return ledger


def _same(one: LoadLedger, other: LoadLedger) -> None:
    assert one.atl == pytest.approx(other.atl)
    assert dict(one.ctl_by_sport) == pytest.approx(dict(other.ctl_by_sport))


@pytest.mark.parametrize("first_gap", [1, 4])
@pytest.mark.parametrize("loads", [[80.0, 60.0], [30.0, 0.0, 110.0]])
def test_sessions_of_one_sport_equal_one_with_the_summed_load(loads, first_gap):
    split = _through_a_day([("Ride", load) for load in loads], first_gap=first_gap)
    whole = _through_a_day([("Ride", sum(loads))], first_gap=first_gap)
    _same(split, whole)


def test_the_order_of_a_days_sessions_does_not_matter():
    sessions = [("Ride", 120.0), ("Run", 45.0), ("WeightTraining", 30.0), ("Ride", 5.0)]
    results = [_through_a_day(order) for order in itertools.permutations(sessions)]
    for result in results[1:]:
        _same(results[0], result)


def test_two_sports_share_the_fatigue_and_keep_their_own_fitness():
    after = _through_a_day([("Ride", 80.0), ("Run", 60.0)])
    assert after.ctl("Ride") == pytest.approx(50 + ALPHA_CTL * (80 - 50))
    # The run comes second, and its own fitness has still rested one day.
    assert after.ctl("Run") == pytest.approx(20 + ALPHA_CTL * (60 - 20))
    assert after.ctl("WeightTraining") == pytest.approx(5 * (1 - ALPHA_CTL))
    assert after.atl == pytest.approx(40 + ALPHA_ATL * (140 - 40))


def test_the_first_day_ever_with_two_sessions():
    after = _through_a_day([("Ride", 80.0), ("Ride", 20.0)], start=LoadLedger())
    assert after.ctl("Ride") == pytest.approx(ALPHA_CTL * 100)
    assert after.atl == pytest.approx(ALPHA_ATL * 100)


@pytest.mark.parametrize("gap", [1, 2, 7])
def test_days_that_pass_decay_as_before_to_the_digit(gap):
    silent = gap - 1
    ctl = 50.0 * (1 - ALPHA_CTL) ** silent
    atl = 40.0 * (1 - ALPHA_ATL) ** silent
    assert apply_ctl_atl_decay(50.0, 40.0, 70.0, gap_days=gap) == (
        ctl + ALPHA_CTL * (70.0 - ctl),
        atl + ALPHA_ATL * (70.0 - atl),
    )


@pytest.mark.parametrize(
    ("previous", "current", "days"),
    [
        (DAY, DAY, 0),
        (DAY, "2026-05-21", 1),
        (DAY, "2026-05-24", 4),
        # A start time after the date does not hide that the day is the same.
        (f"{DAY}T06:00:00+02:00", f"{DAY}T23:30:00-05:00", 0),
        # The athlete's own date can step back when they fly west.
        ("2026-05-21", DAY, 0),
        (None, DAY, 1),
        ("unknown", DAY, 1),
        (DAY, None, 1),
    ],
)
def test_days_between_two_sessions(previous, current, days):
    assert days_between(previous, current) == days


# -- Everything that walks the ledger -------------------------------------------


def _priced(day: str, load: float, number: int, sport: str = "Ride") -> dict:
    return {
        "strava_activity_id": number,
        "activity_date": day,
        "sport_type": sport,
        # As long as the load takes: one no hour can hold is not taken from the
        # provider (ai-trainer-ops#466).
        "duration_seconds": max(3600, round(load * 36)),
        "streams": {},
        "_summary_tss": load,
    }


@pytest.mark.parametrize("seeded", [False, True])
def test_the_chain_of_new_rides_does_the_same(seeded):
    seed = {"initial_ledger": START, "initial_date": DAY} if seeded else {}

    def chain(*loads):
        return analysis.build_ride_metrics_chain(
            [_priced(DAY, load, n) for n, load in enumerate(loads, start=1)],
            250.0,
            **seed,
        )[-1]

    split, whole, turned = chain(70.0, 25.0), chain(95.0), chain(25.0, 70.0)
    for key in ("ctl_after", "atl_after", "tsb_after", "ctl_by_sport"):
        assert split[key] == whole[key] == turned[key]
    if seeded:
        # The seed stands after a ride of that very day.
        assert whole["atl_after"] == pytest.approx(40 + ALPHA_ATL * 95, abs=0.01)


def test_the_replay_gives_a_split_day_the_result_of_a_whole_one():
    def replay(*days):
        rows = [
            SimpleNamespace(activity_date=day, sport_type="Ride", tss=load)
            for day, load in days
        ]
        metrics_service.replay_load_chain(rows)
        return rows[-1]

    before, after = ("2026-05-18", 90.0), ("2026-05-22", 40.0)
    split = replay(before, (DAY, 70.0), (DAY, 25.0), (DAY, 5.0), after)
    whole = replay(before, (DAY, 100.0), after)
    assert (split.ctl_after, split.atl_after, split.tsb_after) == (
        whole.ctl_after,
        whole.atl_after,
        whole.tsb_after,
    )


def _plan_day(day: str | None, minutes: int, sport: str = "cycling") -> dict:
    return {
        "date": day,
        "sport": sport,
        "workoutType": "endurance",
        "durationMinutes": minutes,
        "targetPower": {"low": 150, "high": 150},
    }


@pytest.mark.parametrize("seeded", [False, True])
def test_a_planned_two_a_day_projects_like_one_longer_session(seeded):
    def project(plan):
        if seeded:
            return analysis.project_training_load_from_seed(
                plan, 250.0, seed_ledger=LoadLedger({SPORT_CYCLING: 60.0}, atl=70.0)
            )
        return analysis.compute_training_load(plan, 250.0)

    lead_in = [_plan_day(f"2026-05-{n:02}", 180) for n in range(10, 20)]
    split = project([*lead_in, _plan_day(DAY, 60), _plan_day(DAY, 120)])
    whole = project([*lead_in, _plan_day(DAY, 180)])
    assert (split["ctl"], split["atl"], split["tsb"]) == (
        whole["ctl"],
        whole["atl"],
        whole["tsb"],
    )
    # Every session is still listed with its own load.
    assert len(split["daily_tss"]) == len(whole["daily_tss"]) + 1


def test_planned_entries_without_a_date_are_a_day_each():
    undated = analysis.compute_training_load([_plan_day(None, 120)] * 5, 250.0)
    dated = analysis.compute_training_load(
        [_plan_day(f"2026-05-{n}", 120) for n in range(10, 15)], 250.0
    )
    assert undated == dated


# -- Stored values --------------------------------------------------------------


def _ride(user_id: str, number: int, day: str, tss: float | None, sport="Ride"):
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
        tss_source="provider" if tss is not None else None,
    )


async def _rides(user_id: str) -> list[models.RideMetric]:
    async with TestSessionLocal() as db:
        return await crud.get_all_ride_metrics_ordered(db, user_id)


async def _chart(user_id: str) -> list[models.AthleteMetricSnapshot]:
    async with TestSessionLocal() as db:
        return await crud.get_athlete_metric_history(db, user_id, limit=500)


async def _version(user_id: str) -> int:
    async with TestSessionLocal() as db:
        return await db.scalar(
            select(models.User.load_chain_version).where(models.User.id == user_id)
        )


def _chain(rides) -> list[tuple]:
    return [(r.ctl_after, r.atl_after, r.tsb_after, r.ctl_by_sport) for r in rides]


def _shown(rides) -> list[tuple]:
    return [
        (round(r.ctl_after, 1), round(r.atl_after, 1), round(r.tsb_after, 1))
        for r in rides
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("arrival", [(7, 18), (18, 7)])
async def test_sessions_synced_one_by_one_give_the_days_sum(arrival):
    user_id = await create_user_row("sync@example.com", [], current_ftp=250)
    for number in (1, *arrival):
        async with TestSessionLocal() as db:
            user = await crud.get_user_by_id(db, user_id)
            ride = _priced("2026-05-18" if number == 1 else DAY, 10.0 * number, number)
            ride["activity_start_datetime"] = f"{ride['activity_date']}T{number:02}:00"
            await ride_ingest.ingest_rides(
                db, user, [ride], ftp=250.0, policy=ride_ingest.IngestPolicy()
            )
            await db.commit()
    newest = (await _rides(user_id))[-1]
    expected = LoadLedger().advance(sport="Ride", load=10.0)
    expected = expected.advance(sport="Ride", load=250.0, days_since_previous=2)
    # A chain continued from a stored row starts from its rounded values.
    assert newest.ctl_after == pytest.approx(expected.ctl("Ride"), abs=0.02)
    assert newest.atl_after == pytest.approx(expected.atl, abs=0.02)


def _old_rule(prev_ctl, prev_atl, tss, gap_days=1):
    return apply_ctl_atl_decay(prev_ctl, prev_atl, tss, gap_days=max(1, gap_days))


async def _athlete_on_the_old_rules(email: str, monkeypatch) -> str:
    """Rides and chart as the version before stored them, days doubled and not."""
    user_id = await create_user_row(
        email, [], is_onboarded=True, current_ftp=250, load_chain_version=0
    )
    async with TestSessionLocal() as db:
        db.add_all(
            [
                _ride(user_id, 1, "2026-05-10", 90.0),
                _ride(user_id, 7, "2026-05-12", 60.0),
                _ride(user_id, 9, "2026-05-12", 40.0, "Run"),
                _ride(user_id, 18, "2026-05-12", 30.0),
                _ride(user_id, 5, "2026-05-13", None, "WeightTraining"),
                _ride(user_id, 8, DAY, 110.0),
                _ride(user_id, 19, DAY, 20.0),
            ]
        )
        await db.flush()
        user = await crud.get_user_by_id(db, user_id)
        with monkeypatch.context() as patch:
            patch.setattr("domain.fitness_ledger.apply_ctl_atl_decay", _old_rule)
            await metrics_service.recalculate_metrics_for_user(db, user)
        # Not a recalculation's: it shows an FTP and no fitness.
        await crud.create_athlete_metric_snapshot(
            db, user_id, ftp=255, source="ftp_estimation"
        )
        # A day no ride is stored for: nothing to compute it from.
        await crud.create_athlete_metric_snapshot(
            db,
            user_id,
            ftp=250,
            ctl=33.3,
            atl=44.4,
            tsb=-11.1,
            source="manual_recalculate",
            recorded_at=datetime(2026, 5, 15, tzinfo=timezone.utc),
        )
        await db.commit()
    return user_id


async def _run() -> job.ReplayResult:
    return await job.run_load_chain_replay(TestSessionLocal)


@pytest.mark.asyncio
async def test_stored_rides_and_chart_are_replayed_once(monkeypatch):
    user_id = await _athlete_on_the_old_rules("old@example.com", monkeypatch)
    before = await _rides(user_id)
    chart_before = await _chart(user_id)

    assert await _run() == job.ReplayResult(users=1, failed=0)

    after = await _rides(user_id)
    # The load of a day's three sessions, on the ledger as the day before left it.
    day_atl = 90 * ALPHA_ATL * (1 - ALPHA_ATL) ** 2 + ALPHA_ATL * (60 + 40 + 30)
    assert after[3].atl_after == pytest.approx(day_atl, abs=0.006)
    assert after[3].atl_after > before[3].atl_after
    expected = [
        SimpleNamespace(
            activity_date=r.activity_date, sport_type=r.sport_type, tss=r.tss
        )
        for r in after
    ]
    metrics_service.replay_load_chain(expected)
    assert _chain(after) == _chain(expected)
    # The first double day's first session is as it was; the loads all are.
    assert _chain(after[:2]) == _chain(before[:2])
    assert [(r.tss, r.tss_source) for r in after] == [
        (r.tss, r.tss_source) for r in before
    ]

    chart = await _chart(user_id)
    assert [(s.id, s.recorded_at) for s in chart] == [
        (s.id, s.recorded_at) for s in chart_before
    ]
    of_rides = [s for s in chart if s.ctl is not None and s.ctl != 33.3]
    assert [(s.ctl, s.atl, s.tsb) for s in of_rides] == _shown(after)
    assert [s.ctl_by_sport for s in of_rides] == [r.ctl_by_sport for r in after]
    [no_ride] = [s for s in chart if s.ctl == 33.3]
    assert (no_ride.atl, no_ride.tsb) == (44.4, -11.1)
    assert await _version(user_id) == LOAD_CHAIN_VERSION


@pytest.mark.asyncio
async def test_a_second_run_changes_nothing(monkeypatch):
    user_id = await _athlete_on_the_old_rules("twice@example.com", monkeypatch)
    await _run()
    rides, chart = _chain(await _rides(user_id)), await _chart(user_id)

    assert await _run() == job.ReplayResult(users=0, failed=0)

    # Nor would it if the account came round again.
    async with TestSessionLocal() as db:
        await job.replay_user(db, await crud.get_user_by_id(db, user_id))
        assert not [
            row
            for row in db.dirty
            if db.is_modified(row) and not isinstance(row, models.User)
        ]
        await db.commit()
    assert _chain(await _rides(user_id)) == rides
    assert [(s.id, s.ctl, s.atl, s.tsb) for s in await _chart(user_id)] == [
        (s.id, s.ctl, s.atl, s.tsb) for s in chart
    ]


@pytest.mark.asyncio
async def test_one_failure_keeps_the_old_values_and_is_tried_again(monkeypatch):
    broken = await _athlete_on_the_old_rules("broken@example.com", monkeypatch)
    fine = await _athlete_on_the_old_rules("fine@example.com", monkeypatch)
    before = _chain(await _rides(broken))
    real = metrics_service.refresh_fitness_chart

    async def refresh(db, user_id, *args, **kwargs):
        await db.flush()
        if user_id == broken:
            raise RuntimeError("broken")
        await real(db, user_id, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(metrics_service, "refresh_fitness_chart", refresh)
        assert await _run() == job.ReplayResult(users=1, failed=1)
    assert _chain(await _rides(broken)) == before
    assert await _version(broken) == 0
    assert _chain(await _rides(fine)) != before
    assert await _version(fine) == LOAD_CHAIN_VERSION

    assert await _run() == job.ReplayResult(users=1, failed=0)
    assert _chain(await _rides(broken)) == _chain(await _rides(fine))


@pytest.mark.asyncio
async def test_a_ride_without_a_readable_date_does_not_hold_the_account_back(
    monkeypatch,
):
    user_id = await _athlete_on_the_old_rules("undated@example.com", monkeypatch)
    async with TestSessionLocal() as db:
        ride = _ride(user_id, 21, DAY, 10.0)
        ride.activity_date = "unknown"
        db.add(ride)
        await db.commit()
    assert await _run() == job.ReplayResult(users=1, failed=0)


@pytest.mark.asyncio
async def test_the_replay_says_nothing_to_anyone(monkeypatch):
    async def loud(*_args, **_kwargs):
        raise AssertionError("nobody asked for this")

    async def said_and_planned() -> list:
        async with TestSessionLocal() as db:
            messages = (await db.scalars(select(models.ChatMessage.id))).all()
            plan = models.TrainingPlan
            plans = (await db.execute(select(plan.id, plan.plan))).all()
        return [messages, plans]

    await _athlete_on_the_old_rules("quiet@example.com", monkeypatch)
    before = await said_and_planned()
    monkeypatch.setattr(rides_pipeline, "notify_changed", loud)
    monkeypatch.setattr(metrics_service, "refresh_rider_assessment_feedback", loud)
    assert await _run() == job.ReplayResult(users=1, failed=0)
    assert await said_and_planned() == before


@pytest.mark.asyncio
async def test_an_account_deleted_meanwhile_is_passed_over(monkeypatch):
    async def gone(_db, _version):
        return ["nobody"]

    monkeypatch.setattr(crud, "get_user_ids_behind_load_chain", gone)
    assert await _run() == job.ReplayResult(users=0, failed=0)


@pytest.mark.asyncio
async def test_a_new_account_starts_on_the_current_rules():
    user_id = await create_user_row("new@example.com", [])
    assert await _version(user_id) == LOAD_CHAIN_VERSION


@pytest.mark.asyncio
async def test_the_job_is_registered_and_runs_soon_then_daily():
    import main

    assert "register(load_chain_replay_job(async_session_maker))" in (
        inspect.getsource(main.lifespan)
    )
    scheduled = job.load_chain_replay_job(TestSessionLocal)
    assert scheduled.next_delay() == job.FIRST_RUN_DELAY_S
    assert scheduled.next_delay() == job.RUN_INTERVAL_S
    assert isinstance(await scheduled.run(), job.ReplayResult)


# -- The migration --------------------------------------------------------------


def _migration():
    path = (
        Path(__file__).parent.parent
        / "alembic"
        / "versions"
        / "20261223_000002_load_chain_version.py"
    )
    spec = importlib.util.spec_from_file_location("load_chain_version", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_puts_existing_accounts_behind():
    migration = _migration()
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE users (id VARCHAR PRIMARY KEY)"))
        connection.execute(sa.text("INSERT INTO users VALUES ('a')"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            migration.upgrade()
            rows = connection.execute(sa.text("SELECT * FROM users")).all()
            migration.downgrade()
        columns = [c["name"] for c in sa.inspect(connection).get_columns("users")]
    assert rows == [("a", 0)]
    assert rows[0][1] < LOAD_CHAIN_VERSION
    assert columns == ["id"]
