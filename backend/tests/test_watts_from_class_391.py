"""A session's watts come from its class and the profile FTP (ai-trainer-ops#391 C1).

The app's endurance zone is 55–75 % of FTP. The chat coach said 175–215 W, the
nightly writer 135–180 W, and a planned day had no target at all; rides in the
middle of the app's zone 2 were then scored below "Perfect". The model now
picks the class, the code sets the watts, every writer goes through it, and the
score reads what it set.
"""

from __future__ import annotations

import importlib.util
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy import select

import crud
import models
from domain import plan_compliance, power_targets
from domain.power_targets import class_target, session_class, with_class_target
from services import prompts
from services.analysis import power_zone_boundaries
from tests.conftest import TestSessionLocal

# ---------------------------------------------------------------------------
# The table
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("session", "ftp", "low", "high"),
    [
        ("recovery", 300, 120, 165),
        ("endurance", 300, 165, 225),
        ("tempo", 300, 225, 270),
        ("sweet_spot", 300, 265, 280),
        ("threshold", 300, 270, 315),
        ("vo2max", 300, 315, 360),
        # 285 W: every edge falls between two 5 W steps and is rounded.
        ("recovery", 285, 115, 155),  # 114 and 156.75
        ("endurance", 285, 155, 215),  # 156.75 and 213.75
        ("tempo", 285, 215, 255),  # 213.75 and 256.5
        ("sweet_spot", 285, 250, 270),  # 250.8 and 267.9
        ("threshold", 285, 255, 300),  # 256.5 and 299.25
        ("vo2max", 285, 300, 340),  # 299.25 and 342
    ],
)
def test_each_class_is_its_share_of_the_ftp_to_the_nearest_5_w(session, ftp, low, high):
    assert class_target(session, ftp) == {"low": low, "high": high}


def test_watts_round_half_up_to_5():
    assert power_targets.round_watts(162.5) == 165
    assert power_targets.round_watts(162.49) == 160
    assert power_targets.round_watts(157.5) == 160


def test_endurance_is_the_zone_table_s_zone_2():
    """One table: the zones the coach is shown and the plan's watts agree."""
    for ftp in (200, 285, 300, 320):
        z2 = power_zone_boundaries(ftp)[1]
        assert class_target("endurance", ftp) == {
            "low": z2["low_w"],
            "high": z2["high_w"],
        }


def test_no_ftp_or_no_class_gives_no_target():
    assert class_target("endurance", None) is None
    assert class_target("endurance", 0) is None
    assert class_target("endurance", -10) is None
    assert class_target(None, 300) is None
    assert class_target("intervals", 300) is None


@pytest.mark.parametrize(
    "word",
    [
        "endurance",
        "Endurance",
        "Grundlage",
        "grundlagenausdauer",
        "GA1",
        "GA 1",
        "ga-1",
        "Z2",
        "zone 2",
        "Zone_2",
        "base",
        "aerobic",
        "endurance ride",
    ],
)
def test_the_endurance_synonyms_name_the_endurance_class(word):
    assert session_class(word) == "endurance"


@pytest.mark.parametrize(
    ("word", "session"),
    [
        ("recovery", "recovery"),
        ("Regeneration", "recovery"),
        ("Z1", "recovery"),
        ("tempo", "tempo"),
        ("sweet_spot", "sweet_spot"),
        ("sweetspot", "sweet_spot"),
        ("Sweet Spot", "sweet_spot"),
        ("threshold", "threshold"),
        ("Schwelle", "threshold"),
        ("FTP", "threshold"),  # a session at the FTP is a threshold session
        ("vo2max", "vo2max"),
        ("VO2 max", "vo2max"),
    ],
)
def test_the_other_classes_and_their_words(word, session):
    assert session_class(word) == session


@pytest.mark.parametrize(
    "word", ["rest", "strength", "intervals", "race", "", None, 7, "GA2"]
)
def test_a_type_without_watts_of_its_own_names_no_class(word):
    assert session_class(word) is None


# ---------------------------------------------------------------------------
# A day
# ---------------------------------------------------------------------------


def _ride(**fields) -> dict:
    return {
        "date": "2026-12-22",
        "workoutType": "endurance",
        "title": "Endurance ride",
        "description": "Ride 90 minutes at 135–180 W, steady.",
        "durationMinutes": 90,
        "targetPower": {"low": 135, "high": 180},
        **fields,
    }


def test_the_model_s_contradicting_watts_are_replaced_and_the_words_follow():
    day = _ride(keyFocusPoints=["Hold 135-180 W on the flat", "Cadence 90"])

    fixed = with_class_target(day, 300, ride=True)

    assert fixed["targetPower"] == {"low": 165, "high": 225}
    assert fixed["description"] == "Ride 90 minutes at 165–225 W, steady."
    assert fixed["keyFocusPoints"] == ["Hold 165-225 W on the flat", "Cadence 90"]
    # Everything else as written.
    assert fixed["title"] == day["title"]
    assert fixed["durationMinutes"] == 90


def test_only_the_old_range_in_the_words_changes():
    day = _ride(
        description="135 to 180 watts, a 1135–1800 W sprint is not this, nor 180–135 W."
    )
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["description"] == (
        "165 to 225 watts, a 1135–1800 W sprint is not this, nor 180–135 W."
    )


def test_a_day_without_a_target_gets_one():
    day = _ride()
    del day["targetPower"]
    fixed = with_class_target(day, 285, ride=True)
    assert fixed["targetPower"] == {"low": 155, "high": 215}
    # Its one range was its target: the words quote the class's (ops#398).
    assert fixed["description"] == "Ride 90 minutes at 155–215 W, steady."


@pytest.mark.parametrize(
    "broken",
    [{"low": True, "high": 180}, {"low": "135", "high": 180}, "135-180", None],
)
def test_a_target_the_writer_garbled_is_replaced_and_the_words_follow(broken):
    """A garbled target counts as none; the words' one range was the target
    (ai-trainer-ops#398)."""
    day = _ride(targetPower=broken)
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["targetPower"] == {"low": 165, "high": 225}
    assert fixed["description"] == "Ride 90 minutes at 165–225 W, steady."


def test_a_day_that_agrees_is_returned_as_it_is():
    day = _ride(targetPower={"low": 165, "high": 225})
    assert with_class_target(day, 300, ride=True) is day


def test_a_synonym_is_written_as_its_class():
    fixed = with_class_target(_ride(workoutType="Grundlage"), 300, ride=True)
    assert fixed["workoutType"] == "endurance"
    assert fixed["targetPower"] == {"low": 165, "high": 225}


@pytest.mark.parametrize(
    "day",
    [
        _ride(workoutType="rest", targetPower=None, durationMinutes=0),
        _ride(workoutType="strength", targetPower=None),
        _ride(workoutType="intervals"),
        _ride(workoutType="race"),
        _ride(workoutType="something new"),
    ],
)
def test_a_day_of_no_class_is_left_alone(day):
    assert with_class_target(day, 300, ride=True) is day


def test_a_run_a_walk_or_a_gym_day_gets_no_watts():
    """The caller says whether the day is a ride; a run is no ride."""
    day = _ride(sport="running", targetPower=None)
    assert with_class_target(day, 300, ride=False) is day


def test_without_an_ftp_nothing_is_set():
    day = _ride()
    del day["targetPower"]
    assert with_class_target(day, None, ride=True) is day
    assert with_class_target(day, 0, ride=True) is day


def test_an_interval_session_of_a_harder_class_keeps_its_target():
    day = _ride(
        workoutType="vo2max",
        targetPower={"low": 330, "high": 345},
        intervals=[{"duration": 240, "power": 340, "rest": 240}],
    )
    assert with_class_target(day, 300, ride=True) is day
    # Steady, it gets the class's watts.
    steady = with_class_target({**day, "intervals": None}, 300, ride=True)
    assert steady["targetPower"] == {"low": 315, "high": 360}


def test_an_endurance_ride_with_a_few_efforts_is_still_endurance():
    day = _ride(intervals=[{"duration": 30, "power": 400, "rest": 270}])
    fixed = with_class_target(day, 300, ride=True)
    assert fixed["targetPower"] == {"low": 165, "high": 225}
    assert fixed["intervals"] == day["intervals"]


# ---------------------------------------------------------------------------
# Every writer
# ---------------------------------------------------------------------------


def _coming(days: int = 2) -> str:
    return (date.today() + timedelta(days=days)).isoformat()


async def _user(db, ftp: int | None = 300) -> models.User:
    user = await db.scalar(select(models.User))
    user.current_ftp = ftp
    return user


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source",
    [
        "generate",  # the first plan
        "history_rebuild",  # a rebuild
        "nightly_maintenance",  # the nightly adaptation and the fill
        "adapt",
        "coach_chat",  # a plan the chat writes
        "user_edit",
    ],
)
async def test_every_full_plan_writer_sets_the_class_watts(
    client, auth_headers, source
):
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _user(db)
        day = _ride(date=_coming())
        result = await plan_pipeline.commit_plan(
            db, user, [day], base_plan=[], source=source
        )
        await db.commit()
        stored = (await crud.get_training_plan(db, user.id)).plan

    assert result.plan[0]["targetPower"] == {"low": 165, "high": 225}
    assert stored[0]["targetPower"] == {"low": 165, "high": 225}
    assert stored[0]["description"] == "Ride 90 minutes at 165–225 W, steady."


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["coach_chat", "ride_review", "auto_adapt"])
async def test_a_per_day_update_gets_the_class_watts(client, auth_headers, source):
    """The chat's planUpdates and the ride review's go through the same gate."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _user(db, ftp=285)
        base = [_ride(date=_coming(), targetPower={"low": 155, "high": 215})]
        await crud.upsert_training_plan(db, user.id, base)
        await db.flush()
        result = await plan_pipeline.commit_plan_updates(
            db,
            user,
            [
                {
                    "date": _coming(),
                    "workoutType": "GA1",
                    "title": "Long Grundlage",
                    "description": "Long and easy at 175–215 W.",
                    "durationMinutes": 150,
                    "targetPower": {"low": 175, "high": 215},
                }
            ],
            base_plan=base,
            source=source,
        )
        await db.commit()

    day = result.plan[0]
    assert day["workoutType"] == "endurance"
    assert day["targetPower"] == {"low": 155, "high": 215}
    assert day["description"] == "Long and easy at 155–215 W."


@pytest.mark.asyncio
async def test_a_session_the_write_leaves_alone_keeps_its_watts(client, auth_headers):
    """Changed on the way, it would be narrated as this write's change and read
    as half of a move (the stored plans were aligned by the migration)."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _user(db)
        kept = _ride(date=_coming(5), title="Long ride")
        asked = _ride(date=_coming(2), targetPower=None, description="Easy.")
        base = [{**asked, "durationMinutes": 60}, kept]
        await crud.upsert_training_plan(db, user.id, base)
        await db.flush()
        result = await plan_pipeline.commit_plan(
            db, user, [asked, kept], base_plan=base, source="nightly_maintenance"
        )
        await db.commit()

    by_date = {day["date"]: day for day in result.plan}
    assert by_date[_coming(2)]["targetPower"] == {"low": 165, "high": 225}
    assert by_date[_coming(5)]["targetPower"] == {"low": 135, "high": 180}


@pytest.mark.asyncio
async def test_a_past_day_keeps_the_watts_it_was_ridden_to(client, auth_headers):
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _user(db)
        past = _ride(date=(date.today() - timedelta(days=2)).isoformat())
        result = await plan_pipeline.commit_plan(
            db, user, [past], base_plan=[], source="generate"
        )
        await db.commit()

    assert result.plan[0]["targetPower"] == {"low": 135, "high": 180}


@pytest.mark.asyncio
async def test_without_an_ftp_the_gate_sets_no_watts(client, auth_headers):
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _user(db, ftp=None)
        day = _ride(date=_coming())
        result = await plan_pipeline.commit_plan(
            db, user, [day], base_plan=[], source="generate"
        )
        await db.commit()

    assert "targetPower" not in result.plan[0]


@pytest.mark.asyncio
async def test_a_run_and_a_gym_day_get_no_watts_through_the_gate(client, auth_headers):
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _user(db)
        user.sports = ["cycling", "running", "strength"]
        run = {
            "date": _coming(2),
            "sport": "running",
            "workoutType": "endurance",
            "title": "Easy run",
            "description": "Easy run, chatty pace.",
            "durationMinutes": 40,
        }
        gym = {
            "date": _coming(3),
            "sport": "strength",
            "workoutType": "strength",
            "title": "Gym",
            "description": "Squats and rows.",
            "durationMinutes": 45,
        }
        result = await plan_pipeline.commit_plan(
            db, user, [run, gym], base_plan=[], source="generate"
        )
        await db.commit()

    for day in result.plan:
        assert "targetPower" not in day
        assert "targetHeartRate" not in day


@pytest.mark.asyncio
async def test_the_fill_step_sets_the_class_watts(monkeypatch):
    """The new days the nightly fill asks for (ai-trainer-ops#391 C4)."""
    from datetime import datetime, timezone

    from services import ai_service, plan_maintenance
    from tests.test_plan_maintenance import _create_user_with_plan, _get_plan

    now = datetime(2026, 12, 20, 1, 5, tzinfo=timezone.utc)
    first = date(2026, 12, 20)
    # A ride every other day, so the rest-day rule leaves the new day a ride.
    plan = [
        _ride(date=(first + timedelta(days=i)).isoformat())
        if i % 2 == 0
        else {
            "date": (first + timedelta(days=i)).isoformat(),
            "workoutType": "rest",
            "durationMinutes": 0,
        }
        for i in range(13)
    ]

    async def fill(plan, profile, fill_dates, **kwargs):
        return [
            _ride(date=iso, targetPower={"low": 140, "high": 175}) for iso in fill_dates
        ]

    async def adapt(plan, feedback, profile, **kwargs):
        return []

    async def no_weather(*args, **kwargs):
        return ""

    monkeypatch.setattr(ai_service, "fill_training_plan", fill)
    monkeypatch.setattr(ai_service, "adapt_training_plan", adapt)
    monkeypatch.setattr(
        plan_maintenance, "training_weather_context_for_user", no_weather
    )
    user_id = await _create_user_with_plan(email="fill-watts@example.com", plan=plan)

    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await plan_maintenance.fill_plan_window(
            db, user, plan, now=now, timezone_name="Europe/Berlin"
        )
        await db.commit()
    stored = {day["date"]: day for day in await _get_plan(user_id)}

    # The profile FTP is 250 W: endurance is 140–190 W (137.5 and 187.5).
    assert stored["2027-01-02"]["workoutType"] == "endurance", stored["2027-01-02"]
    assert stored["2027-01-02"]["targetPower"] == {"low": 140, "high": 190}


# ---------------------------------------------------------------------------
# The score reads what the code set
# ---------------------------------------------------------------------------


def _ridden(np_w: int, minutes: int = 90) -> SimpleNamespace:
    return SimpleNamespace(
        duration_seconds=minutes * 60,
        normalized_power_w=np_w,
        avg_power_w=np_w - 5,
        intensity_factor=np_w / 300,
        tss=None,
        avg_heart_rate_bpm=None,
        distance_km=None,
    )


@pytest.mark.asyncio
async def test_a_ride_in_the_middle_of_zone_2_scores_full_marks(client, auth_headers):
    """195 W NP at FTP 300 is the middle of 165–225 W; against the model's
    135–180 W it was 8 % over and lost points."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _user(db)
        result = await plan_pipeline.commit_plan(
            db,
            user,
            [_ride(date=_coming())],
            base_plan=[],
            source="nightly_maintenance",
        )
        await db.commit()
        stored = (await crud.get_training_plan(db, user.id)).plan

    ride = _ridden(195)
    assert plan_compliance.compute_match_score(ride, stored[0]) == 100
    assert plan_compliance.compute_match_score(ride, _ride()) < 100
    assert result.plan[0]["targetPower"] == stored[0]["targetPower"]


# ---------------------------------------------------------------------------
# What the coach and the plan writers are told
# ---------------------------------------------------------------------------


def test_the_coach_is_told_the_code_s_watts_and_the_one_ftp():
    section = prompts.power_targets_section(300)
    assert "profile FTP of 300 W is the athlete's FTP" in section
    assert "endurance 165–225 W (55–75 %)" in section
    assert "recovery 120–165 W (40–55 %)" in section
    assert "sweet_spot 265–280 W (88–94 %)" in section
    assert "Grundlage" in section
    assert prompts.power_targets_section(None) == ""
    assert prompts.power_targets_section(0) == ""


def test_the_section_sits_in_the_chat_s_dynamic_part():
    sections = prompts.ask_trainer_system_sections(
        {"currentFTP": 285}, "2026-12-20", [], [], "", "", "", ""
    )
    assert "endurance 155–215 W" in sections["power-targets"]
    assert "155–215" not in sections["static"]


def test_the_plan_writers_are_told_the_watts():
    profile = {"currentFTP": 300}
    assert "endurance 165–225 W" in prompts.generate_plan_user(
        profile, "2026-12-20", ""
    )
    assert "endurance 165–225 W" in prompts.adapt_plan_user(
        profile, "2026-12-20", [], []
    )
    system = prompts.generate_plan_system()
    assert '"sweet_spot"' in system and '"vo2max"' in system
    # The example no longer calls 75–85 % zone 2.
    assert "55–75% of your 260 W FTP" in system
    assert "75–85% of your 260 W FTP" not in system


def test_the_athlete_model_s_ftp_is_not_shown_beside_the_profile_s():
    section = prompts.athlete_model_section({"ftp_watts": 285, "vo2max": 55})
    assert "285" not in section
    assert "55" in section
    assert prompts.athlete_model_section({"ftpWatts": 285}) == ""


# ---------------------------------------------------------------------------
# The plans already stored
# ---------------------------------------------------------------------------

MIGRATION_PATH = (
    Path(__file__).resolve().parents[1]
    / "alembic"
    / "versions"
    / "20261220_000003_plan_watts_from_class.py"
)


def _load_migration():
    spec = importlib.util.spec_from_file_location("_plan_watts", MIGRATION_PATH)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_the_migration_sets_the_watts_of_coming_open_sessions(tmp_path):
    import json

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
            sa.text("INSERT INTO users VALUES ('a', 300), ('b', NULL), ('c', 285)")
        )
        plan_a = [
            _ride(date="2026-12-19"),  # past: as ridden
            _ride(date="2026-12-20", completed=True),  # done today
            _ride(date="2026-12-21"),
            _ride(date="2026-12-22", sport="running", targetPower=None),
            {"date": "2026-12-23", "workoutType": "rest", "durationMinutes": 0},
        ]
        plan_c = [
            _ride(
                date="2026-12-21",
                targetPower={"low": 155, "high": 215},
                description="Easy.",
            )
        ]
        for pid, uid, plan in (
            ("pa", "a", plan_a),
            ("pb", "b", [_ride(date="2026-12-21")]),
            ("pc", "c", plan_c),
        ):
            conn.execute(
                sa.text("INSERT INTO training_plans VALUES (:id, :uid, :plan)"),
                {"id": pid, "uid": uid, "plan": json.dumps(plan)},
            )

    migration = _load_migration()
    with engine.begin() as conn:
        assert migration.align(conn, today="2026-12-20") == 1
    with engine.begin() as conn:
        rows = {
            row.id: json.loads(row.plan)
            for row in conn.execute(sa.text("SELECT id, plan FROM training_plans"))
        }

    a = rows["pa"]
    assert a[0]["targetPower"] == {"low": 135, "high": 180}
    assert a[1]["targetPower"] == {"low": 135, "high": 180}
    assert a[2]["targetPower"] == {"low": 165, "high": 225}
    assert a[2]["description"] == "Ride 90 minutes at 165–225 W, steady."
    assert a[3] == plan_a[3]
    assert a[4] == plan_a[4]
    # No FTP, no watts; a plan that already agrees is not written.
    assert rows["pb"][0]["targetPower"] == {"low": 135, "high": 180}
    assert rows["pc"] == plan_c


def test_the_audit_takes_the_shown_and_the_exact_zone_edges():
    """The coach quoting the app's 155–215 W, or the same zone to the watt, is
    explained; 150 W is 7 W off the 157 W edge and stays a claim."""
    from services.output_audit import unexplained_numbers

    def unexplained(text: str, context: str) -> list[str]:
        return [f.detail for f in unexplained_numbers(text, context)]

    assert unexplained("Zone 2 today is 155 to 215 W.", "Athlete FTP: 285 W.") == []
    assert unexplained("Zone 2 today is 157 to 214 W.", "Athlete FTP: 285 W.") == []
    assert (
        unexplained(
            "Bei deinem FTP von 285 W liegt Z2 bei 155 bis 215 W.", "threshold 285 W."
        )
        == []
    )
    assert unexplained(
        "Bei deinem FTP von 285 W liegt Z2 bei 150 bis 215 W.", "threshold 285 W."
    ) == ["150"]
