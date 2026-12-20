"""The plan-match curve: nothing off within the tolerance, a gentle ramp past it
(ai-trainer-ops#390).

A ride slightly over its power cap used to lose points for it: 2 % over cost 7
points, and the badge read "Solid" for a ride that was on plan. Now a part
inside :data:`DEVIATION_TOLERANCE` of its nearest bound scores full marks, and
the deduction past it eases in with no step, while a clearly off-plan ride
still scores clearly lower.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from domain import plan_compliance
from domain.plan_compliance import (
    DEVIATION_TOLERANCE,
    DURATION_DEDUCTION_SLOPE,
    POWER_DEDUCTION_SLOPE,
    deviation_score,
)


def _ride(**kwargs) -> SimpleNamespace:
    fields = {
        "duration_seconds": None,
        "normalized_power_w": None,
        "avg_power_w": None,
        "intensity_factor": None,
        "tss": None,
        "avg_heart_rate_bpm": None,
        "distance_km": None,
    }
    fields.update(kwargs)
    return SimpleNamespace(**fields)


POWER_RANGE_PLAN = {
    "workoutType": "endurance",
    "targetPower": {"low": 150, "high": 200},
}
POWER_SINGLE_PLAN = {
    "workoutType": "endurance",
    "targetPower": {"low": 200, "high": 200},
}
DURATION_RANGE_PLAN = {
    "workoutType": "endurance",
    "durationMinMinutes": 80,
    "durationMaxMinutes": 100,
}
DURATION_SINGLE_PLAN = {"workoutType": "endurance", "durationMinutes": 100}

# deviation from the nearest bound → (power score, duration score)
CURVE = [
    (0.0, 100, 100),
    (0.02, 100, 100),
    (0.05, 100, 100),  # exactly the tolerance
    (0.055, 100, 100),  # just above it: the ramp starts at zero
    (0.10, 93, 95),
    (0.30, 33, 55),
]


def _only(ride, day) -> plan_compliance.ScoreComponent:
    [component] = plan_compliance.score_components(ride, day)
    assert component.score == plan_compliance.compute_match_score(ride, day)
    return component


@pytest.mark.parametrize("plan", [POWER_RANGE_PLAN, POWER_SINGLE_PLAN])
@pytest.mark.parametrize("direction", ["over", "under"])
@pytest.mark.parametrize(("deviation", "power_score", "_duration"), CURVE)
def test_power_curve(plan, direction, deviation, power_score, _duration):
    low, high = plan["targetPower"]["low"], plan["targetPower"]["high"]
    watts = high * (1 + deviation) if direction == "over" else low * (1 - deviation)
    component = _only(_ride(normalized_power_w=watts), plan)
    assert component.kind == "power"
    assert component.score == power_score


@pytest.mark.parametrize("plan", [DURATION_RANGE_PLAN, DURATION_SINGLE_PLAN])
@pytest.mark.parametrize("direction", ["over", "under"])
@pytest.mark.parametrize(("deviation", "_power", "duration_score"), CURVE)
def test_duration_curve(plan, direction, deviation, _power, duration_score):
    low = plan.get("durationMinMinutes", plan.get("durationMinutes"))
    high = plan.get("durationMaxMinutes", plan.get("durationMinutes"))
    minutes = high * (1 + deviation) if direction == "over" else low * (1 - deviation)
    component = _only(_ride(duration_seconds=minutes * 60), plan)
    assert component.kind == "duration"
    assert component.score == duration_score


def test_clearly_off_plan_rides_still_score_clearly_lower():
    # +30 % power and half the planned time each land in the bottom labels.
    over_power = plan_compliance.compute_match_score(
        _ride(normalized_power_w=260), POWER_RANGE_PLAN
    )
    half_time = plan_compliance.compute_match_score(
        _ride(duration_seconds=40 * 60), DURATION_RANGE_PLAN
    )
    assert over_power == 33
    assert half_time == 15
    assert (
        plan_compliance.match_score_label(over_power, POWER_RANGE_PLAN) == "Needs work"
    )
    assert (
        plan_compliance.match_score_label(half_time, DURATION_RANGE_PLAN)
        == "Needs work"
    )


@pytest.mark.parametrize("slope", [POWER_DEDUCTION_SLOPE, DURATION_DEDUCTION_SLOPE])
def test_the_curve_has_no_step(slope):
    scores = [deviation_score(step / 1000, slope) for step in range(0, 801)]
    assert all(a >= b for a, b in zip(scores, scores[1:])), "never rises"
    assert max(a - b for a, b in zip(scores, scores[1:])) <= 1, "no cliff"
    assert scores[-1] == 0


@pytest.mark.parametrize("slope", [POWER_DEDUCTION_SLOPE, DURATION_DEDUCTION_SLOPE])
def test_the_deduction_eases_in_past_the_tolerance(slope):
    # Nothing until the tolerance, then less per percent at first than later.
    assert deviation_score(DEVIATION_TOLERANCE, slope) == 100
    first = 100 - deviation_score(0.10, slope)
    second = deviation_score(0.10, slope) - deviation_score(0.15, slope)
    assert 0 < first < second


def test_within_the_tolerance_is_never_a_deduction_or_a_fault():
    """Every part the verdict calls on plan or slightly off scores full marks."""
    for watts in range(100, 260):
        component = _only(_ride(normalized_power_w=watts), POWER_RANGE_PLAN)
        if component.verdict in ("within", "slightly over", "slightly under"):
            assert component.score == 100, watts
    for minutes in range(60, 130):
        component = _only(_ride(duration_seconds=minutes * 60), DURATION_RANGE_PLAN)
        if component.verdict in ("within", "slightly over", "slightly under"):
            assert component.score == 100, minutes


# A ride slightly over its power cap: at most 180 W planned, 184 W ridden.
CAPPED_PLAN = {
    "workoutType": "endurance",
    "durationMinMinutes": 80,
    "durationMaxMinutes": 100,
    "targetPower": {"low": 135, "high": 180},
}
CAPPED_RIDE = _ride(duration_seconds=90 * 60, normalized_power_w=184, avg_power_w=184)


def test_slightly_over_the_power_cap_scores_full_marks_and_reads_as_no_fault():
    score, label = plan_compliance.score_and_label(CAPPED_RIDE, CAPPED_PLAN)
    components = {
        c.kind: c for c in plan_compliance.score_components(CAPPED_RIDE, CAPPED_PLAN)
    }

    power = components["power"]
    assert power.verdict == "slightly over"
    assert power.score == 100
    assert components["duration"].score == 100
    assert (score, label) == (100, "Perfect")

    described = plan_compliance.describe_badge(score, label, CAPPED_PLAN, CAPPED_RIDE)
    power_part = plan_compliance.describe_component(power)
    assert power_part in described
    assert "slightly over" in power_part
    assert "not a fault" in power_part
    assert power_part.endswith(", 100/100")
    assert "over by" not in described


# ---------------------------------------------------------------------------
# Stored scores are rescored by a migration
# ---------------------------------------------------------------------------

MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "20261220_000002_rescore_match_badges.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location(
        "_rescore_match_badges", MIGRATION_PATH
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def _table(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE ride_metrics (id INTEGER PRIMARY KEY, "
                "duration_seconds INTEGER, normalized_power_w INTEGER, "
                "avg_power_w INTEGER, intensity_factor FLOAT, tss FLOAT, "
                "avg_heart_rate_bpm INTEGER, distance_km FLOAT, "
                "matched_plan_snapshot TEXT, match_score INTEGER, "
                "match_label VARCHAR(50), label_override VARCHAR(50))"
            )
        )


def _insert(conn, ride_id, snapshot, score, label, override=None, **fields):
    values = {
        "duration_seconds": None,
        "normalized_power_w": None,
        "avg_power_w": None,
        "intensity_factor": None,
        "tss": None,
        "avg_heart_rate_bpm": None,
        "distance_km": None,
        **fields,
    }
    conn.execute(
        sa.text(
            "INSERT INTO ride_metrics VALUES (:id, :duration_seconds, "
            ":normalized_power_w, :avg_power_w, :intensity_factor, :tss, "
            ":avg_heart_rate_bpm, :distance_km, :snapshot, :score, :label, :override)"
        ),
        {
            "id": ride_id,
            "snapshot": json.dumps(snapshot)
            if isinstance(snapshot, dict)
            else snapshot,
            "score": score,
            "label": label,
            "override": override,
            **values,
        },
    )


def _rows(engine) -> dict[int, tuple]:
    with engine.begin() as conn:
        rows = conn.execute(
            sa.text(
                "SELECT id, match_score, match_label, label_override FROM ride_metrics"
            )
        ).fetchall()
    return {row.id: tuple(row[1:]) for row in rows}


def test_the_migration_rescores_stored_badges_on_the_new_curve(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'rides.db'}")
    _table(engine)
    with engine.begin() as conn:
        # Scored on the old curve: 2 % over the cap cost 7 points.
        _insert(
            conn,
            1,
            CAPPED_PLAN,
            97,
            "Perfect",
            duration_seconds=90 * 60,
            normalized_power_w=184,
        )
        # Same, with an explicit label the rescore must not touch.
        _insert(
            conn,
            2,
            CAPPED_PLAN,
            85,
            "Solid",
            override="Mismatch",
            duration_seconds=111 * 60,
            normalized_power_w=184,
        )
        # Already right: left alone.
        _insert(conn, 3, POWER_RANGE_PLAN, 100, "Perfect", normalized_power_w=170)
        # Not matched, or an unreadable snapshot: nothing to score against.
        _insert(conn, 4, None, None, None, normalized_power_w=300)
        _insert(conn, 5, "not json", 40, "Off plan", normalized_power_w=300)

    migration = _load_migration()
    with engine.begin() as conn:
        assert migration.rescore(conn) == 2

    rows = _rows(engine)
    assert rows[1] == (100, "Perfect", None)
    assert rows[2] == (96, "Perfect", "Mismatch")
    assert rows[3] == (100, "Perfect", None)
    assert rows[4] == (None, None, None)
    assert rows[5] == (40, "Off plan", None)

    # Idempotent: a second run finds nothing to change.
    with engine.begin() as conn:
        assert migration.rescore(conn) == 0


def test_the_migration_scores_heart_rate_intervals_from_the_stored_heart_rate(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'rides.db'}")
    _table(engine)
    plan = {
        "workoutType": "intervals",
        "title": "Threshold intervals",
        "durationMinutes": 60,
        "intervals": [{"heartRate": 160}, {"heartRate": 170}],
    }
    with engine.begin() as conn:
        # On the clock and in the band: full marks.
        _insert(
            conn,
            1,
            plan,
            10,
            "Needs work",
            duration_seconds=60 * 60,
            avg_heart_rate_bpm=165,
        )
        # On the clock but far below the band: the heart rate is what costs.
        _insert(
            conn,
            2,
            plan,
            100,
            "Perfect",
            duration_seconds=60 * 60,
            avg_heart_rate_bpm=110,
        )
    with engine.begin() as conn:
        _load_migration().rescore(conn)
    rows = _rows(engine)
    assert rows[1] == (100, "Perfect", None)
    assert rows[2][0] < 60
