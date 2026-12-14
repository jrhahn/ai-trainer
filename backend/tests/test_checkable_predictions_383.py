"""Predictions the code can check (ai-trainer-ops#383): the rules, the reads
of the metrics, the store and the migration."""

from __future__ import annotations

import importlib.util
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain import prediction_claims as claims
from domain.passwords import hash_password
from services import prediction_checks


# ---------------------------------------------------------------------------
# domain.prediction_claims
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "comparison, actual, target, expected",
    [
        ("at_least", 50.0, 50.0, True),
        ("at_least", 49.9, 50.0, False),
        ("at_most", 270.0, 270.0, True),
        ("at_most", 271.0, 270.0, False),
    ],
)
def test_a_comparison_decides_on_the_numbers(comparison, actual, target, expected):
    assert claims.holds(comparison, actual, target) is expected


def test_an_unknown_comparison_decides_nothing():
    with pytest.raises(ValueError, match="unknown comparison"):
        claims.holds("about", 1.0, 1.0)


def test_the_hit_rate_waits_for_twenty_checked_predictions():
    assert claims.MIN_CHECKED_FOR_HIT_RATE == 20
    assert claims.hit_rate(0, 0) is None
    assert claims.hit_rate(19, 19) is None
    assert claims.hit_rate(20, 15) == pytest.approx(0.75)


def test_claims_and_outcomes_read_as_one_line():
    due = date(2027, 2, 1)
    assert (
        claims.claim_text("ctl", "running", "at_least", 30, due)
        == "Running CTL at least 30.0 on 2027-02-01"
    )
    assert (
        claims.claim_text("threshold_pace", None, "at_most", 269.6, due)
        == "Threshold pace at most 270 s/km on 2027-02-01"
    )
    assert (
        claims.claim_text("critical_speed", None, "at_least", 3.8, due)
        == "Critical speed at least 3.80 m/s on 2027-02-01"
    )
    assert claims.outcome_text("ftp", None, 251.4, due) == "Estimated FTP was 251 W"
    assert (
        claims.outcome_text("weekly_hours", None, None, due)
        == "No weekly training hours could be computed for 2027-02-01"
    )


# ---------------------------------------------------------------------------
# schemas.PredictionCandidate, beyond what the model replies exercise
# ---------------------------------------------------------------------------


def test_a_candidate_validates_without_context():
    candidate = schemas.PredictionCandidate.model_validate(
        {
            "metric": "ctl",
            "sport": " Cycling ",
            "comparison": "at_most",
            "targetValue": 60,
            "dueDate": "2030-01-01",
            "confidence": 0.5,
        }
    )
    assert (candidate.sport, candidate.category) == ("cycling", "general")


def test_a_blank_sport_is_no_sport():
    with pytest.raises(ValidationError, match="names its sport"):
        schemas.PredictionCandidate.model_validate(
            {
                "metric": "ctl",
                "sport": "  ",
                "comparison": "at_most",
                "targetValue": 60,
                "dueDate": "2030-01-01",
                "confidence": 0.5,
            }
        )


def test_the_metric_key_names_the_sport_only_where_there_is_one():
    assert schemas.metric_key("ctl", "running") == "ctl:running"
    assert schemas.metric_key("ftp", None) == "ftp"


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------


async def _user(db: AsyncSession, email: str) -> models.User:
    user = models.User(
        email=email,
        name="Rider",
        hashed_password=hash_password("Str0ng!Pass"),
        is_onboarded=True,
    )
    db.add(user)
    await db.flush()
    return user


def _ride(user_id: str, day: str, *, ident: int, seconds: int = 3600, **extra):
    return models.RideMetric(
        user_id=user_id,
        strava_activity_id=ident,
        activity_source="strava",
        external_activity_id=str(ident),
        activity_date=day,
        activity_start_datetime=f"{day[:10]}T08:00:00",
        activity_name="Ride",
        sport_type="Ride",
        duration_seconds=seconds,
        **extra,
    )


@pytest.mark.asyncio
async def test_a_half_structured_prediction_is_refused(db: AsyncSession) -> None:
    user = await _user(db, "half@example.com")
    with pytest.raises(ValueError, match="needs metric, comparison"):
        await crud.record_athlete_prediction(
            db,
            user.id,
            prediction="FTP at least 260",
            expected_outcome="o",
            metric="ftp",
            target_value=260.0,
        )


@pytest.mark.asyncio
async def test_only_due_pending_checkable_predictions_are_listed(
    db: AsyncSession,
) -> None:
    user = await _user(db, "due@example.com")

    async def seed(name: str, due: date) -> str:
        row = await crud.record_athlete_prediction(
            db,
            user.id,
            prediction=name,
            expected_outcome="o",
            metric="ftp",
            comparison="at_least",
            target_value=250.0,
            due_date=due,
        )
        return row.id

    later = await seed("later", date(2027, 1, 20))
    first = await seed("first", date(2027, 1, 5))
    second = await seed("second", date(2027, 1, 10))
    checked = await seed("checked", date(2027, 1, 1))
    await crud.evaluate_athlete_prediction(
        db, user.id, checked, correct=True, actual_outcome="x"
    )
    await crud.record_athlete_prediction(
        db, user.id, prediction="free text", expected_outcome="o"
    )

    due = await crud.list_due_checkable_predictions(
        db, user.id, due_on_or_before=date(2027, 1, 10)
    )

    assert [p.id for p in due] == [first, second]
    assert later not in [p.id for p in due]


@pytest.mark.asyncio
async def test_a_checked_prediction_stays_checked(db: AsyncSession) -> None:
    user = await _user(db, "once@example.com")
    row = await crud.record_athlete_prediction(
        db,
        user.id,
        prediction="FTP at least 250",
        expected_outcome="o",
        metric="ftp",
        comparison="at_least",
        target_value=250.0,
        due_date=date(2027, 1, 5),
    )
    await crud.evaluate_athlete_prediction(
        db, user.id, row.id, correct=None, actual_outcome="none"
    )

    again = await crud.evaluate_athlete_prediction(
        db, user.id, row.id, correct=True, actual_outcome="hit", actual_value=260.0
    )

    assert (again.status, again.actual_value) == ("unverifiable", None)
    assert (
        await crud.evaluate_athlete_prediction(
            db, user.id, "missing", correct=True, actual_outcome="x"
        )
        is None
    )


@pytest.mark.asyncio
async def test_rides_between_two_days_include_both_ends(
    db: AsyncSession,
) -> None:
    user = await _user(db, "between@example.com")
    db.add_all(
        [
            _ride(user.id, "2027-01-01", ident=1),
            _ride(user.id, "2027-01-02", ident=2),
            # A date stored with a time still belongs to its day.
            _ride(user.id, "2027-01-07T00:00:00", ident=3),
            _ride(user.id, "2027-01-08", ident=4),
        ]
    )
    await db.flush()

    rows = await crud.get_ride_metrics_between(
        db, user.id, date(2027, 1, 2), date(2027, 1, 7)
    )

    assert sorted(r.strava_activity_id for r in rows) == [2, 3]


@pytest.mark.asyncio
async def test_the_latest_ride_on_or_before_a_day(db: AsyncSession) -> None:
    user = await _user(db, "latest@example.com")
    db.add_all(
        [
            _ride(user.id, "2027-01-01", ident=1),
            _ride(user.id, "2027-01-05", ident=2),
            _ride(user.id, "2027-01-09", ident=3),
        ]
    )
    await db.flush()

    row = await crud.get_latest_ride_metric_on_or_before(db, user.id, date(2027, 1, 8))

    assert row.strava_activity_id == 2
    assert (
        await crud.get_latest_ride_metric_on_or_before(db, user.id, date(2026, 12, 31))
        is None
    )


# ---------------------------------------------------------------------------
# services.prediction_checks
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_metric_values_the_app_does_not_have_are_none(db: AsyncSession) -> None:
    user = await _user(db, "none@example.com")
    day = date(2027, 1, 10)

    assert await prediction_checks.metric_value(db, user.id, "ctl", None, day) is None
    assert await prediction_checks.metric_value(db, user.id, "vo2", None, day) is None
    assert (
        await prediction_checks.metric_value(db, user.id, "ctl", "cycling", day) is None
    )
    # Weekly hours are a count of what was recorded: none is zero.
    assert (
        await prediction_checks.metric_value(db, user.id, "weekly_hours", None, day)
        == 0.0
    )


@pytest.mark.asyncio
async def test_an_unreadable_ride_date_gives_no_ctl(db: AsyncSession) -> None:
    user = await _user(db, "baddate@example.com")
    db.add(_ride(user.id, "2027-01-0x", ident=1, ctl_by_sport={"cycling": 50.0}))
    await db.flush()

    assert (
        await prediction_checks.metric_value(
            db, user.id, "ctl", "cycling", date(2027, 1, 10)
        )
        is None
    )


@pytest.mark.parametrize(
    "attributes",
    [
        None,
        {"ftp": "high"},
        {"ftp": {"estimate": None}},
        {"ftp": {"estimate": True}},
        {"ftp": {"estimate": 0}},
    ],
)
@pytest.mark.asyncio
async def test_an_unusable_estimate_is_none(db: AsyncSession, attributes) -> None:
    user = await _user(db, "estimate@example.com")
    snapshot = models.AthletePerformanceSnapshot(
        user_id=user.id,
        attributes=attributes or {},
        recorded_at=datetime(2027, 1, 9, tzinfo=timezone.utc),
    )
    db.add(snapshot)
    await db.flush()
    if attributes is None:
        snapshot.attributes = None  # a row written before the column was strict

    assert (
        await prediction_checks.metric_value(
            db, user.id, "ftp", None, date(2027, 1, 10)
        )
        is None
    )


@pytest.mark.asyncio
async def test_current_values_offer_what_the_app_computes(db: AsyncSession) -> None:
    user = await _user(db, "current@example.com")
    db.add(
        _ride(
            user.id,
            "2027-01-10",
            ident=1,
            ctl_by_sport={"cycling": 50.0, "running": 0.0},
            atl_after=30.0,
        )
    )
    await crud.create_athlete_performance_snapshot(
        db,
        user.id,
        attributes={
            "ftp": {"estimate": 251.0},
            "critical_speed": {"estimate": 3.84},
            "threshold_pace": {"estimate": None},
        },
        recorded_at=datetime(2027, 1, 9, tzinfo=timezone.utc),
    )
    await db.flush()

    values = await prediction_checks.current_values(db, user.id, date(2027, 1, 10))

    assert values == {
        "ctl:cycling": 50.0,
        "ftp": 251.0,
        "critical_speed": 3.84,
        "weekly_hours": 1.0,
    }


# ---------------------------------------------------------------------------
# The migration
# ---------------------------------------------------------------------------

MIGRATION_PATH = (
    Path(__file__).parent.parent
    / "alembic"
    / "versions"
    / "20261214_000001_checkable_predictions.py"
)
COLUMNS = {"metric", "sport", "comparison", "target_value", "due_date", "actual_value"}


def _run(engine, direction: str) -> None:
    spec = importlib.util.spec_from_file_location("_checkable", MIGRATION_PATH)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(migration, direction)()


def _columns(engine) -> dict[str, dict]:
    return {c["name"]: c for c in sa.inspect(engine).get_columns("athlete_predictions")}


def test_the_migration_adds_nullable_columns_and_keeps_old_rows(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'predictions.db'}")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE athlete_predictions (id VARCHAR(36) PRIMARY KEY, "
                "prediction TEXT NOT NULL, status VARCHAR(20) NOT NULL)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO athlete_predictions VALUES "
                "('old', 'Recovered by tomorrow', 'correct')"
            )
        )

    _run(engine, "upgrade")
    _run(engine, "upgrade")  # idempotent

    columns = _columns(engine)
    assert COLUMNS <= set(columns)
    assert all(columns[name]["nullable"] for name in COLUMNS)
    with engine.connect() as conn:
        row = conn.execute(
            sa.text("SELECT metric, due_date FROM athlete_predictions")
        ).one()
    assert tuple(row) == (None, None)

    _run(engine, "downgrade")
    _run(engine, "downgrade")  # idempotent
    assert not COLUMNS & set(_columns(engine))
