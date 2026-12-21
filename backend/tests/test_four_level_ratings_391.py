"""Four rating levels, and no rating without a plan or data (ai-trainer-ops#391 U11).

A ride's rating was one of thirteen words over three ladders, with its score
always on show. Now it is one of four calm levels for every kind of session;
the score stays for the coach and the expert view. A ride without a planned
session, or without the figures to compare with it, gets no rating at all.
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
    AS_PLANNED,
    CLOSE_TO_PLAN,
    DIFFERENT_FROM_PLAN,
    MATCH_LEVELS,
    VERY_DIFFERENT,
    match_level,
    match_score_label,
    score_and_label,
)
from services.prompts import (
    BADGE_GROUNDING_RULE,
    NOT_RATED_BADGE,
    compliance_badge_phrase,
    ride_metrics_context_section,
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


# --- The cut ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("score", "level"),
    [
        (100, AS_PLANNED),
        (90, AS_PLANNED),
        (89, CLOSE_TO_PLAN),
        (70, CLOSE_TO_PLAN),
        (69, DIFFERENT_FROM_PLAN),
        (40, DIFFERENT_FROM_PLAN),
        (39, VERY_DIFFERENT),
        (0, VERY_DIFFERENT),
        (None, None),
    ],
)
def test_each_score_falls_on_one_level_at_the_boundaries(score, level):
    assert match_score_label(score) == level


def test_there_are_four_levels_in_order():
    assert MATCH_LEVELS == (
        "As planned",
        "Close to plan",
        "Different from plan",
        "Very different",
    )
    labels = [match_score_label(score) for score in range(100, -1, -1)]
    assert sorted(set(labels), key=labels.index) == list(MATCH_LEVELS)


PLAN = {
    "workoutType": "endurance",
    "durationMinutes": 100,
    "targetPower": {"low": 150, "high": 200},
}


@pytest.mark.parametrize(
    ("off", "level"),
    [
        (0.0, AS_PLANNED),
        (0.05, AS_PLANNED),  # inside the tolerance on everything
        (0.10, AS_PLANNED),  # 95 and 93 on the curve
        (0.15, CLOSE_TO_PLAN),  # 85 and 78
        (0.20, DIFFERENT_FROM_PLAN),  # 75 and 63: 69
        (0.30, DIFFERENT_FROM_PLAN),  # 55 and 33: 44
        (0.50, VERY_DIFFERENT),  # 15 and 0
    ],
)
def test_the_levels_on_the_curve(off, level):
    """Over on both duration and power by the same share."""
    ride = _ride(
        duration_seconds=100 * 60 * (1 + off), normalized_power_w=200 * (1 + off)
    )
    assert score_and_label(ride, PLAN)[1] == level


def test_within_the_tolerance_everywhere_is_always_as_planned():
    for minutes in range(95, 106):
        for watts in range(143, 211):
            ride = _ride(duration_seconds=minutes * 60, normalized_power_w=watts)
            assert score_and_label(ride, PLAN) == (100, AS_PLANNED), (minutes, watts)


@pytest.mark.parametrize(
    ("intensity", "level"),
    [
        (0.55, AS_PLANNED),
        (0.65, CLOSE_TO_PLAN),
        (0.75, DIFFERENT_FROM_PLAN),
        (0.9, VERY_DIFFERENT),
    ],
)
def test_a_recovery_ride_takes_one_level_per_step(intensity, level):
    day = {"workoutType": "recovery", "durationMinutes": 45}
    ride = _ride(duration_seconds=45 * 60, intensity_factor=intensity, tss=30)
    assert score_and_label(ride, day)[1] == level


# --- No plan or no data, no rating -----------------------------------------


@pytest.mark.parametrize(
    ("ride", "day"),
    [
        # A free ride: no planned session at all.
        (_ride(duration_seconds=3600, normalized_power_w=200, tss=60), None),
        # A recovery ride without intensity or load.
        (
            _ride(duration_seconds=2700),
            {"workoutType": "recovery", "durationMinutes": 45},
        ),
        # A rest day without load or time.
        (_ride(), {"workoutType": "rest"}),
        # A strength session without its time.
        (_ride(tss=40), {"workoutType": "strength", "durationMinutes": 45}),
        # A plan that names neither a duration nor watts.
        (
            _ride(duration_seconds=3600, tss=80),
            {"workoutType": "endurance", "title": "Ride"},
        ),
        # A ride without power on a plan with only a power target.
        (
            _ride(duration_seconds=3600),
            {"workoutType": "endurance", "targetPower": {"low": 150, "high": 200}},
        ),
    ],
)
def test_no_plan_or_no_data_gives_no_rating(ride, day):
    assert score_and_label(ride, day) == (None, None)
    assert plan_compliance.score_components(ride, day) == []


def test_an_unmatched_ride_is_not_rated_against_the_days_snapshot():
    ride = _ride(
        duration_seconds=100 * 60, normalized_power_w=180, plan_match_status="unmatched"
    )
    assert score_and_label(ride, PLAN) == (None, None)
    ride.plan_match_status = "auto_matched"
    assert score_and_label(ride, PLAN) == (100, AS_PLANNED)


def test_a_ride_on_a_rest_day_is_still_rated_on_its_load():
    """A rest day is a plan: resting. The load taken is what is compared."""
    rest = {"workoutType": "rest"}
    assert score_and_label(_ride(tss=20), rest)[1] == CLOSE_TO_PLAN
    assert score_and_label(_ride(tss=120), rest)[1] == VERY_DIFFERENT


def test_a_terrain_ride_without_a_heart_rate_guide_is_rated_on_time_only():
    day = {**PLAN, "title": "Gravel ride"}
    ride = _ride(
        duration_seconds=100 * 60, normalized_power_w=320, sport_type="GravelRide"
    )
    assert score_and_label(ride, day) == (100, AS_PLANNED)


# --- Old labels on their nearest level -------------------------------------


@pytest.mark.parametrize(
    ("old", "level"),
    [
        ("Perfect", AS_PLANNED),
        ("OK", AS_PLANNED),
        ("Done", AS_PLANNED),
        ("Solid", CLOSE_TO_PLAN),
        ("Close", CLOSE_TO_PLAN),
        ("Nearly on plan", CLOSE_TO_PLAN),
        ("Recovery", CLOSE_TO_PLAN),
        ("Off plan", DIFFERENT_FROM_PLAN),
        ("Partial", DIFFERENT_FROM_PLAN),
        ("Warning", DIFFERENT_FROM_PLAN),
        ("Short", DIFFERENT_FROM_PLAN),
        ("Needs work", VERY_DIFFERENT),
        ("Too much", VERY_DIFFERENT),
        ("Skipped", VERY_DIFFERENT),
        ("Mismatch", VERY_DIFFERENT),
        ("Additional", None),
        ("as planned", AS_PLANNED),
        (" Very different ", VERY_DIFFERENT),
        ("Great", None),
        ("", None),
        (None, None),
    ],
)
def test_match_level_places_every_old_and_new_word(old, level):
    assert match_level(old) == level


# --- The migration ---------------------------------------------------------

MIGRATION_PATH = (
    Path(__file__).resolve().parent.parent
    / "alembic"
    / "versions"
    / "20261221_000001_four_level_ratings.py"
)


def _migration():
    spec = importlib.util.spec_from_file_location("_four_levels", MIGRATION_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("OK", (AS_PLANNED, True)),
        ("Mismatch", (VERY_DIFFERENT, True)),
        ("Additional", (None, False)),
        ("Too much", (None, False)),
        ("Solid", (CLOSE_TO_PLAN, False)),
        ("Needs work", (VERY_DIFFERENT, False)),
        ("Close to plan", (CLOSE_TO_PLAN, False)),
        ("whatever the model wrote", (None, False)),
        (None, (None, False)),
    ],
)
def test_the_migration_moves_each_override(old, new):
    assert _migration().new_override(old) == new


def _table(engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE ride_metrics (id INTEGER PRIMARY KEY, "
                "duration_seconds INTEGER, normalized_power_w INTEGER, "
                "avg_power_w INTEGER, intensity_factor FLOAT, tss FLOAT, "
                "avg_heart_rate_bpm INTEGER, distance_km FLOAT, sport_type TEXT, "
                "plan_match_status TEXT, matched_plan_snapshot TEXT, "
                "match_score INTEGER, match_label VARCHAR(50), "
                "label_override VARCHAR(50))"
            )
        )


def _insert(
    conn,
    ride_id,
    *,
    snapshot=None,
    score=None,
    label=None,
    override=None,
    status="auto_matched",
    **fields,
):
    values = {
        "duration_seconds": None,
        "normalized_power_w": None,
        "avg_power_w": None,
        "intensity_factor": None,
        "tss": None,
        "avg_heart_rate_bpm": None,
        "distance_km": None,
        "sport_type": "Ride",
        **fields,
    }
    conn.execute(
        sa.text(
            "INSERT INTO ride_metrics VALUES (:id, :duration_seconds, "
            ":normalized_power_w, :avg_power_w, :intensity_factor, :tss, "
            ":avg_heart_rate_bpm, :distance_km, :sport_type, :status, :snapshot, "
            ":score, :label, :override)"
        ),
        {
            "id": ride_id,
            "status": status,
            "snapshot": json.dumps(snapshot) if snapshot is not None else None,
            "score": score,
            "label": label,
            "override": override,
            **values,
        },
    )


def _run(engine) -> None:
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    migration = _migration()
    with engine.begin() as conn:
        context = MigrationContext.configure(conn)
        with Operations.context(context):
            migration.upgrade()


def test_the_migration_rates_every_stored_ride_on_four_levels(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'rides.db'}")
    _table(engine)
    with engine.begin() as conn:
        # Rated on the old words: becomes its level, the score unchanged.
        _insert(
            conn,
            1,
            snapshot=PLAN,
            score=85,
            label="Solid",
            duration_seconds=6000,
            normalized_power_w=231,
        )
        # A recovery ride with no intensity or load used to get a made-up 90.
        _insert(
            conn,
            2,
            snapshot={"workoutType": "recovery", "durationMinutes": 45},
            score=90,
            label="OK",
            duration_seconds=2700,
        )
        # An extra ride, unmatched but holding the day's snapshot and its label.
        _insert(
            conn,
            3,
            snapshot=PLAN,
            score=None,
            label=None,
            override="Additional",
            status="unmatched",
            duration_seconds=3600,
        )
        # A stale rating on a ride with no snapshot at all.
        _insert(conn, 4, score=60, label="Close", status="unmatched")
        # A coach's old word, and the matcher's.
        _insert(
            conn,
            5,
            snapshot=PLAN,
            score=100,
            label="Perfect",
            override="Needs work",
            duration_seconds=6000,
            normalized_power_w=180,
        )
        _insert(
            conn,
            6,
            snapshot=PLAN,
            score=15,
            label="Needs work",
            override="Mismatch",
            duration_seconds=600,
        )
        # A terrain ride scored on watts before C3: only its time counts now.
        _insert(
            conn,
            7,
            snapshot=PLAN,
            score=50,
            label="Off plan",
            duration_seconds=6000,
            normalized_power_w=320,
            sport_type="MountainBikeRide",
        )

    _run(engine)

    with engine.begin() as conn:
        rows = {
            row.id: tuple(row[1:])
            for row in conn.execute(
                sa.text(
                    "SELECT id, match_score, match_label, label_override, "
                    "label_override_auto FROM ride_metrics"
                )
            )
        }
    assert rows[1] == (88, CLOSE_TO_PLAN, None, False)
    assert rows[2] == (None, None, None, False)
    assert rows[3] == (None, None, None, False)
    assert rows[4] == (None, None, None, False)
    assert rows[5] == (100, AS_PLANNED, VERY_DIFFERENT, False)
    assert rows[6] == (0, VERY_DIFFERENT, VERY_DIFFERENT, True)
    assert rows[7] == (100, AS_PLANNED, None, False)

    # Run again: nothing left to change.
    with engine.begin() as conn:
        assert _migration().rescore(conn) == 0


# --- The coach -------------------------------------------------------------


def test_the_grounding_rule_names_the_four_levels_and_no_percentage():
    for word in (
        *MATCH_LEVELS,
        "Wie geplant",
        "Nah dran",
        "Anders als geplant",
        "Ganz anders",
    ):
        assert f'"{word}"' in BADGE_GROUNDING_RULE
    assert "not by a percentage" in BADGE_GROUNDING_RULE
    assert "never give it one yourself" in BADGE_GROUNDING_RULE
    for old in ("Perfect", "Solid", "Needs work", "Off plan"):
        assert old not in BADGE_GROUNDING_RULE


def _metric(**kwargs) -> SimpleNamespace:
    fields = {
        "activity_date": "2026-12-20",
        "sport_type": "Ride",
        "ride_purpose": None,
        "classification_confidence": "high",
        "classification_reason": None,
        "tss": None,
        "duration_seconds": 2700,
        "normalized_power_w": None,
        "summary": None,
        "coach_note": None,
        "user_note": None,
        "feel_legs": None,
        "label_override": None,
        "match_score": None,
        "match_label": None,
        "plan_match_status": "auto_matched",
        "matched_plan_date": "2026-12-20",
        "matched_plan_snapshot": {"workoutType": "recovery", "durationMinutes": 45},
    }
    fields.update(kwargs)
    return SimpleNamespace(**fields)


def test_a_linked_ride_without_data_is_told_to_the_coach_as_not_rated():
    assert compliance_badge_phrase(_metric()) == NOT_RATED_BADGE
    section = ride_metrics_context_section([_metric()])
    assert f"badge:{NOT_RATED_BADGE}" in section
    assert BADGE_GROUNDING_RULE in section


def test_a_free_ride_carries_no_badge_at_all():
    free = _metric(
        plan_match_status="unmatched",
        matched_plan_date=None,
        matched_plan_snapshot=None,
    )
    assert compliance_badge_phrase(free) is None


def test_a_rated_ride_reaches_the_coach_by_its_level():
    rated = _metric(
        match_score=85, match_label=CLOSE_TO_PLAN, intensity_factor=0.65, tss=25
    )
    assert compliance_badge_phrase(rated).startswith('"Close to plan" (score 85/100')


def test_a_rest_day_without_load_is_rated_on_its_time():
    rest = {"workoutType": "rest", "durationMinutes": 30}
    assert score_and_label(_ride(duration_seconds=30 * 60), rest) == (100, AS_PLANNED)


@pytest.mark.parametrize(
    ("day", "basis"),
    [
        ({"workoutType": "rest"}, "training load taken on a planned rest day"),
        (
            {"workoutType": "strength", "durationMinutes": 45},
            "how much of the planned session was completed",
        ),
    ],
)
def test_the_grading_basis_names_the_rest_day_and_the_strength_session(day, basis):
    assert plan_compliance.grading_basis(day) == basis


@pytest.mark.asyncio
async def test_a_ride_that_loses_its_plan_loses_a_hand_set_rating():
    """No plan, no rating, not even the coach's (U11)."""
    import crud
    import models
    from tests.conftest import TestSessionLocal
    from tests.factories import create_user_row

    user_id = await create_user_row("u11-unmatched@example.com", is_onboarded=True)
    async with TestSessionLocal() as db:
        ride = models.RideMetric(
            user_id=user_id,
            strava_activity_id=99101,
            activity_date="2026-12-20",
            sport_type="Ride",
            duration_seconds=100 * 60,
            normalized_power_w=180,
        )
        db.add(ride)
        await db.flush()
        await crud.update_ride_match(
            db,
            ride,
            status="manual_matched",
            matched_plan_date="2026-12-20",
            matched_plan_snapshot=PLAN,
            label_override=CLOSE_TO_PLAN,
        )
        assert (ride.label_override, ride.match_label) == (CLOSE_TO_PLAN, AS_PLANNED)

        await crud.update_ride_match(
            db, ride, status="unmatched", label_override=CLOSE_TO_PLAN
        )
        assert (ride.label_override, ride.label_override_auto) == (None, False)
        assert (ride.match_score, ride.match_label) == (None, None)


@pytest.mark.parametrize(
    ("status", "snapshot", "rated"),
    [
        ("auto_matched", PLAN, True),
        ("manual_matched", PLAN, True),
        ("unmatched", PLAN, False),
        ("auto_matched", None, False),
        (None, None, False),
    ],
)
def test_only_a_ride_with_a_planned_session_can_be_rated(status, snapshot, rated):
    ride = SimpleNamespace(plan_match_status=status, matched_plan_snapshot=snapshot)
    assert plan_compliance.has_planned_session(ride) is rated


@pytest.mark.asyncio
async def test_a_hand_set_rating_is_not_stored_on_a_ride_without_a_plan():
    """The rule holds for any caller of update_ride_metric_notes (U11)."""
    import crud
    import models
    from tests.conftest import TestSessionLocal
    from tests.factories import create_user_row

    user_id = await create_user_row("u11-notes@example.com", is_onboarded=True)
    async with TestSessionLocal() as db:
        db.add(
            models.RideMetric(
                user_id=user_id,
                strava_activity_id=99102,
                activity_date="2026-12-20",
                sport_type="Ride",
                plan_match_status="auto_matched",
                matched_plan_snapshot=None,
            )
        )
        await db.flush()
        row = await crud.update_ride_metric_notes(
            db, user_id, 99102, user_note="Windy", label_override=AS_PLANNED
        )
        assert row.user_note == "Windy"
        assert row.label_override is None
