"""A ride whose watts were only in its words gets them from its class too
(ai-trainer-ops#398).

The class watts (ai-trainer-ops#391 C1) rewrote a range in a day's words only
where the day already had a ``targetPower`` quoting it. A ride whose writer put
its watts in the words alone got the class target, 165–225 W, and kept
"135 bis 180 W" in its description; the coach quoted the plan, the day showed
its words. Now a field's one watt range becomes the target, and the stored
coming rides are brought in line once. No model call is made here.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import select

import crud
import models
from domain.power_targets import with_class_target, with_words_at_target
from tests.conftest import TestSessionLocal

CLASS_300 = {"low": 165, "high": 225}


def _ride(**fields) -> dict:
    """A steady ride as a writer left it: its watts only in its words."""
    return {
        "date": "2026-12-22",
        "workoutType": "endurance",
        "title": "Steady Aerobic Base Ride",
        "description": "Locker fahren im Bereich von 135 bis 180 W, gleichmäßig.",
        "durationMinutes": 90,
        **fields,
    }


# ---------------------------------------------------------------------------
# A write
# ---------------------------------------------------------------------------


def test_a_ride_with_its_watts_only_in_german_words_quotes_the_class_range():
    day = _ride()
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["targetPower"] == CLASS_300
    assert fixed["description"] == (
        "Locker fahren im Bereich von 165 bis 225 W, gleichmäßig."
    )
    assert fixed["title"] == day["title"]
    assert "targetPower" not in day  # the input is not changed in place


@pytest.mark.parametrize(
    ("words", "rewritten"),
    [
        ("Hold 135–180 W.", "Hold 165–225 W."),
        ("Hold 135-180 W.", "Hold 165-225 W."),
        ("Bei 135 bis 180 Watt rollen.", "Bei 165 bis 225 Watt rollen."),
        ("Ride at 135 to 180 W, steady.", "Ride at 165 to 225 W, steady."),
        ("Ride at 135 to 180 watts.", "Ride at 165 to 225 watts."),
        ("Reversed 180–135 W.", "Reversed 165–225 W."),
    ],
)
@pytest.mark.parametrize(
    "field", ["title", "description", "coachFeedback", "workoutPurpose"]
)
def test_each_prose_field_s_one_range_becomes_the_class_range(field, words, rewritten):
    fixed = with_class_target(_ride(**{field: words}), 300, ride=True)
    assert fixed[field] == rewritten


def test_a_focus_point_s_one_range_becomes_the_class_range():
    day = _ride(keyFocusPoints=["Hold 135–180 W on the flat", "Cadence 90", 7])
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["keyFocusPoints"] == ["Hold 165–225 W on the flat", "Cadence 90", 7]


def test_one_range_that_already_matches_stays_as_it_is():
    day = _ride(description="Locker im Bereich von 165 bis 225 W.")
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["targetPower"] == CLASS_300
    assert fixed["description"] == day["description"]


@pytest.mark.parametrize(
    "words",
    [
        "Mostly 135–180 W, the climbs at 200–230 W.",
        "135 bis 180 W, nie über 180 bis 200 Watt.",
        "Steady, by feel.",
        "Hold 180 W.",
    ],
)
def test_two_ranges_or_none_leave_the_words_alone(words):
    fixed = with_class_target(_ride(description=words), 300, ride=True)
    assert fixed["targetPower"] == CLASS_300
    assert fixed["description"] == words


def test_each_field_is_counted_on_its_own():
    day = _ride(
        title="Base 135–180 W",
        description="Mostly 135–180 W, the climbs at 200–230 W.",
    )
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["title"] == "Base 165–225 W"
    assert fixed["description"] == day["description"]


def test_a_range_that_holds_an_effort_s_watts_describes_the_effort():
    day = _ride(
        description="Easy, three times 380–420 W for 15 s.",
        intervals=[{"duration": 15, "power": 400, "rest": 300}],
    )
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["targetPower"] == CLASS_300
    assert fixed["description"] == day["description"]
    # An effort outside the range does not hold the words back.
    other = with_class_target(
        _ride(intervals=[{"duration": 15, "power": 400, "rest": 300}]), 300, ride=True
    )
    assert "165 bis 225 W" in other["description"]


def test_a_range_round_a_low_interval_is_the_ride_s_range():
    """An interval inside a range at the ride's level does not make that range
    an effort's (review of PR #1461)."""
    day = _ride(intervals=[{"duration": 60, "power": 150, "rest": 60}])
    fixed = with_class_target(day, 300, ride=True)
    assert "165 bis 225 W" in fixed["description"]


@pytest.mark.parametrize(
    "words",
    [
        "Locker rollen. Die letzten 10 Minuten 200–250 W.",
        "Gleichmäßig, am Ende 200 bis 250 Watt.",
        "Steady, the final 15 minutes at 200–250 W.",
        "Warm-up at 120–150 W, then by feel.",
        "Zum Einfahren 120 bis 150 W, dann locker.",
        "Easy, with three sprints at 380–420 W.",
        "Am Anstieg 230–260 W halten.",
        "Two blocks at 230–260 W.",
        "Warm-up 0.5 h at 120–150 W.",  # "0.5" does not end the sentence
    ],
)
def test_a_range_for_a_part_of_the_ride_keeps_its_figures(words):
    """A ride without intervals can name an effort in its words alone; its
    range is not the session's (review of PR #1461)."""
    fixed = with_class_target(_ride(description=words), 300, ride=True)
    assert fixed["targetPower"] == CLASS_300
    assert fixed["description"] == words


@pytest.mark.parametrize(
    ("words", "rewritten"),
    [
        (
            "Die letzten 10 Minuten zügiger. Sonst 135–180 W.",
            "Die letzten 10 Minuten zügiger. Sonst 165–225 W.",
        ),
        ("1.5 h at 135–180 W, steady.", "1.5 h at 165–225 W, steady."),
    ],
)
def test_only_the_range_s_own_sentence_counts(words, rewritten):
    fixed = with_class_target(_ride(description=words), 300, ride=True)
    assert fixed["description"] == rewritten


@pytest.mark.parametrize(
    "words",
    ["Hold 2.5-3.0 W/kg.", "Hold 10–20 W/kg.", "Bei 1.135–180 W rollen."],
)
def test_a_ratio_or_a_decimal_is_no_watt_range(words):
    fixed = with_class_target(_ride(description=words), 300, ride=True)
    assert fixed["description"] == words


def test_an_interval_session_keeps_its_words():
    day = _ride(
        workoutType="vo2max",
        description="5 × 4 min at 330–345 W.",
        intervals=[{"duration": 240, "power": 340, "rest": 240}],
    )
    assert with_class_target(day, 300, ride=True) is day


def test_a_terrain_ride_still_loses_its_watts():
    day = _ride(title="MTB endurance", description="Easy at 135–180 W on the trails.")
    fixed = with_class_target(day, 300, ride=True, terrain=True)
    assert "targetPower" not in fixed
    assert fixed["description"] == "Easy on the trails."


def test_a_garbled_target_counts_as_none():
    day = _ride(targetPower="135-180")
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["targetPower"] == CLASS_300
    assert "165 bis 225 W" in fixed["description"]


# ---------------------------------------------------------------------------
# The words of a day that has its target
# ---------------------------------------------------------------------------


def test_the_words_follow_the_day_s_own_target():
    day = _ride(targetPower=CLASS_300, keyFocusPoints=["135–180 W"])
    fixed = with_words_at_target(day)
    assert fixed["description"] == (
        "Locker fahren im Bereich von 165 bis 225 W, gleichmäßig."
    )
    assert fixed["keyFocusPoints"] == ["165–225 W"]
    assert fixed["targetPower"] == CLASS_300


@pytest.mark.parametrize(
    "day",
    [
        _ride(targetPower=CLASS_300, description="Locker bei 165 bis 225 W."),
        _ride(),  # no target
        _ride(targetPower={"low": True, "high": 180}),
        _ride(targetPower=CLASS_300, workoutType="rest"),
        _ride(targetPower=CLASS_300, workoutType="something new"),
        _ride(
            targetPower={"low": 330, "high": 345},
            workoutType="vo2max",
            description="5 × 4 min at 340–360 W.",
            intervals=[{"duration": 240, "power": 340, "rest": 240}],
        ),
    ],
)
def test_words_that_agree_or_have_nothing_to_follow_are_left_alone(day):
    assert with_words_at_target(day) is day


def test_a_steady_tempo_ride_s_words_follow_its_target():
    day = _ride(workoutType="tempo", targetPower={"low": 225, "high": 270})
    assert "225 bis 270 W" in with_words_at_target(day)["description"]


def test_something_that_is_no_day_is_returned_as_it_is():
    assert with_words_at_target("x") == "x"


# ---------------------------------------------------------------------------
# Through the write gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_write_stores_the_class_range_in_the_words(client, auth_headers):
    from services import plan_pipeline

    coming = (date.today() + timedelta(days=2)).isoformat()
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        user.current_ftp = 300
        await plan_pipeline.commit_plan(
            db, user, [_ride(date=coming)], base_plan=[], source="nightly_maintenance"
        )
        await db.commit()
        stored = (await crud.get_training_plan(db, user.id)).plan

    assert stored[0]["targetPower"] == CLASS_300
    assert stored[0]["description"] == (
        "Locker fahren im Bereich von 165 bis 225 W, gleichmäßig."
    )


# ---------------------------------------------------------------------------
# The plans already stored
# ---------------------------------------------------------------------------

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "20261221_000003_plan_watts_in_words.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("_plan_words", MIGRATION_PATH)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_the_migration_brings_the_words_of_coming_open_rides_in_line(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'plans.db'}")
    with engine.begin() as conn:
        conn.execute(
            sa.text("CREATE TABLE users (id TEXT PRIMARY KEY, current_ftp INTEGER)")
        )
        conn.execute(
            sa.text(
                "CREATE TABLE training_plans (id TEXT PRIMARY KEY, user_id TEXT, plan TEXT)"
            )
        )
        conn.execute(
            sa.text("INSERT INTO users VALUES ('a', 300), ('b', NULL), ('c', 300)")
        )
        # As the first alignment left it: the class target, the old words.
        plan_a = [
            _ride(date="2026-12-20", targetPower=CLASS_300),  # past
            _ride(date="2026-12-21", targetPower=CLASS_300, completed=True),
            _ride(date="2026-12-22", targetPower=CLASS_300),  # the case
            _ride(
                date="2026-12-23",
                targetPower=CLASS_300,
                description="Mostly 135–180 W, the climbs at 200–230 W.",
            ),
            _ride(date="2026-12-24", targetPower=CLASS_300, sport="running"),
            _ride(
                date="2026-12-25",
                title="MTB endurance",
                targetPower=CLASS_300,
            ),
            _ride(date="2026-12-26"),  # no target yet: gets the class's
            _ride(
                date="2026-12-27",
                workoutType="vo2max",
                targetPower={"low": 330, "high": 345},
                description="5 × 4 min at 340–360 W.",
                intervals=[{"duration": 240, "power": 340, "rest": 240}],
            ),
            {"date": "2026-12-28", "workoutType": "rest", "durationMinutes": 0},
            _ride(
                date="2026-12-29",
                targetPower=CLASS_300,
                description="Locker rollen. Die letzten 10 Minuten 200–250 W.",
            ),
        ]
        # No FTP, but a target the words disagree with.
        plan_b = [_ride(date="2026-12-22", targetPower={"low": 140, "high": 185})]
        # Already consistent: not written.
        plan_c = [
            _ride(
                date="2026-12-22",
                targetPower=CLASS_300,
                description="Locker bei 165 bis 225 W.",
            )
        ]
        for pid, uid, plan in (
            ("pa", "a", plan_a),
            ("pb", "b", plan_b),
            ("pc", "c", plan_c),
            ("px", "c", "not json"),
        ):
            conn.execute(
                sa.text("INSERT INTO training_plans VALUES (:id, :uid, :plan)"),
                {
                    "id": pid,
                    "uid": uid,
                    "plan": plan if isinstance(plan, str) else json.dumps(plan),
                },
            )

    migration = _load_migration()
    with engine.begin() as conn:
        assert migration.align(conn, today="2026-12-21") == 2
    with engine.begin() as conn:
        rows = {
            row.id: row.plan
            for row in conn.execute(sa.text("SELECT id, plan FROM training_plans"))
        }

    a = json.loads(rows["pa"])
    fixed = "Locker fahren im Bereich von 165 bis 225 W, gleichmäßig."
    assert a[0] == plan_a[0]  # past: as ridden
    assert a[1] == plan_a[1]  # completed
    assert a[2]["description"] == fixed
    assert a[2]["targetPower"] == CLASS_300
    assert a[3] == plan_a[3]  # two ranges
    assert a[4] == plan_a[4]  # a run
    assert a[5] == plan_a[5]  # terrain: its next write takes the watts
    assert a[6]["targetPower"] == CLASS_300
    assert a[6]["description"] == fixed
    assert a[7] == plan_a[7]  # intervals keep their words
    assert a[8] == plan_a[8]
    assert a[9] == plan_a[9]  # an effort in the words alone
    b = json.loads(rows["pb"])
    assert b[0]["description"] == (
        "Locker fahren im Bereich von 140 bis 185 W, gleichmäßig."
    )
    assert json.loads(rows["pc"]) == plan_c
    assert rows["px"] == "not json"


def test_the_migration_reads_a_plan_column_that_comes_back_as_a_list():
    migration = _load_migration()
    assert migration._as_list([1]) == [1]
    assert migration._as_list("") is None
    assert migration._as_list("{}") is None
