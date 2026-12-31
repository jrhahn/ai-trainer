"""A race with a name, a discipline and a duration, and without a distance
(ai-trainer-ops#429)."""

import importlib.util
import re
from datetime import date, timedelta
from pathlib import Path

import crud
import models
import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from domain import race_facts
from services import plan_inputs, plan_pipeline
from services.prompts import (
    generate_plan_user,
    race_events_context_section,
    week_goals_user,
)
from sqlalchemy import select

from tests.conftest import TestSessionLocal
from tests.test_auto_rebuild_206 import _first_plan

RACES = "/api/v1/users/me/race-events"
AHEAD = (date.today() + timedelta(days=127)).isoformat()
LATER = (date.today() + timedelta(days=141)).isoformat()
RIDDEN = (date.today() - timedelta(days=30)).isoformat()
# A race over six hours: a time and a climb, no distance.
SIX_HOURS = {
    "date": AHEAD,
    "name": "Hill Six",
    "durationMinutes": 360,
    "fixedTime": True,
    "elevationM": 2400,
    "discipline": "mtb",
}


async def _add(client, headers, **race) -> dict:
    response = await client.post(RACES, headers=headers, json=race)
    assert response.status_code == 200, response.text
    return response.json()


async def _user() -> models.User:
    async with TestSessionLocal() as db:
        return await crud.get_user_by_id(db, (await db.scalar(select(models.User))).id)


async def _inputs() -> dict:
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        return await plan_inputs.current_inputs(db, user)


# --- stored -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_race_over_a_fixed_time_needs_no_distance(client, auth_headers):
    created = await _add(client, auth_headers, **SIX_HOURS)

    assert created["distanceKm"] is None
    listed = (await client.get(RACES, headers=auth_headers)).json()["events"]
    assert listed == [
        {"startTime": None, "distanceKm": None, **SIX_HOURS, "id": created["id"]}
    ]
    user = await _user()
    assert user.race_date == AHEAD
    assert user.race_description == (
        "Hill Six — mountain bike race, over a fixed time of 6 h, 2400 m climbing"
    )
    memory = (
        await client.get("/api/v1/users/me/coach-memory", headers=auth_headers)
    ).json()["memory"]
    assert (
        f'- {AHEAD}: "Hill Six", mountain bike race, over a fixed time of 6 h, '
        "2400 m climbing" in memory
    )


@pytest.mark.asyncio
async def test_a_name_and_a_date_are_enough(client, auth_headers):
    await _add(client, auth_headers, date=AHEAD, name="Club race")

    assert (await _user()).race_description == "Club race"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "wrong",
    [
        {"fixedTime": True},
        {"fixedTime": True, "durationMinutes": 0},
        {"durationMinutes": 6000},
        {"discipline": "unicycle"},
        {"name": "x" * 121},
        {"distanceKm": 0},
    ],
)
async def test_what_a_race_cannot_be(client, auth_headers, wrong):
    response = await client.post(
        RACES, headers=auth_headers, json={"date": AHEAD, **wrong}
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_a_name_stays_on_one_line_of_the_notes(client, auth_headers):
    created = await _add(
        client, auth_headers, date=AHEAD, name='Hill\n- 2020-01-01: "x"  Six'
    )

    assert created["name"] == "Hill - 2020-01-01: 'x' Six"


@pytest.mark.asyncio
async def test_a_page_from_before_does_not_empty_the_new_fields(client, auth_headers):
    created = await _add(client, auth_headers, **SIX_HOURS)

    changed = await client.put(
        f"{RACES}/{created['id']}",
        headers=auth_headers,
        json={"date": LATER, "startTime": None, "distanceKm": 90, "elevationM": 2900},
    )

    body = changed.json()
    assert (body["date"], body["distanceKm"], body["elevationM"]) == (LATER, 90, 2900)
    assert (body["name"], body["durationMinutes"]) == ("Hill Six", 360)
    assert (body["fixedTime"], body["discipline"]) == (True, "mtb")


# --- the profile's race -------------------------------------------------------


@pytest.mark.asyncio
async def test_a_deleted_race_leaves_the_profile(client, auth_headers):
    created = await _add(client, auth_headers, **SIX_HOURS)

    await client.delete(f"{RACES}/{created['id']}", headers=auth_headers)

    user = await _user()
    assert (user.race_date, user.race_description) == (None, None)


@pytest.mark.asyncio
async def test_a_race_already_ridden_does_not_drop_the_one_from_the_setup(
    client, auth_headers
):
    await client.put(
        "/api/v1/users/me",
        headers=auth_headers,
        json={"raceDate": AHEAD, "raceDescription": "Gran fondo"},
    )

    ridden = await _add(client, auth_headers, date=RIDDEN, distanceKm=80, elevationM=9)
    assert (await _user()).race_date == AHEAD
    await client.delete(f"{RACES}/{ridden['id']}", headers=auth_headers)

    user = await _user()
    assert (user.race_date, user.race_description) == (AHEAD, "Gran fondo")


@pytest.mark.asyncio
async def test_a_race_changed_to_a_past_day_leaves_the_profile(client, auth_headers):
    created = await _add(client, auth_headers, **SIX_HOURS)

    await client.put(
        f"{RACES}/{created['id']}",
        headers=auth_headers,
        json={**SIX_HOURS, "date": RIDDEN},
    )

    assert (await _user()).race_date is None


# --- the plan's inputs --------------------------------------------------------


@pytest.mark.asyncio
async def test_a_race_from_before_reads_as_it_did(client, auth_headers):
    """Else every plan with a race would be rebuilt on the day of the release."""
    await _add(client, auth_headers, date=AHEAD, distanceKm=120, elevationM=1800)

    assert (await _inputs())["raceEvents"] == [[AHEAD, 120.0, 1800]]


@pytest.mark.asyncio
async def test_races_on_one_day_with_and_without_a_distance_have_an_order(
    client, auth_headers
):
    await _add(client, auth_headers, date=AHEAD, distanceKm=120, elevationM=1800)
    await _add(client, auth_headers, **SIX_HOURS)

    assert (await _inputs())["raceEvents"] == [
        [AHEAD, None, 2400, 360, True, "mtb"],
        [AHEAD, 120.0, 1800],
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "news"),
    [
        ({"durationMinutes": 180}, ["race"]),
        ({"fixedTime": False}, ["race"]),
        ({"discipline": "road"}, ["race"]),
        ({"name": "Hill 6 h"}, []),
    ],
)
async def test_a_new_kind_of_race_is_news_to_the_plan(
    client, auth_headers, change, news
):
    created = await _add(client, auth_headers, **SIX_HOURS)
    before = await _inputs()

    await client.put(
        f"{RACES}/{created['id']}", headers=auth_headers, json={**SIX_HOURS, **change}
    )

    assert plan_inputs.reasons(before, await _inputs()) == news


@pytest.mark.asyncio
async def test_each_change_rebuilds_the_plan_and_keeps_the_athletes_day(
    client, auth_headers, mock_ai_service
):
    """Added, moved and deleted: the plan follows each time, and the day the
    athlete changed by hand stands through all three."""

    def days(title: str) -> list[dict]:
        return [
            {
                "date": (date.today() + timedelta(days=n)).isoformat(),
                "dayOfWeek": "Monday",
                "workoutType": "endurance",
                "title": title,
                "description": "Easy.",
                "durationMinutes": 60,
                "completed": False,
            }
            for n in range(1, 8)
        ]

    generate = mock_ai_service["generate_training_plan"]
    generate.return_value = days("First")
    await client.post("/api/v1/ai/generate-plan", headers=auth_headers, json={})
    async with TestSessionLocal() as db:
        row = await db.scalar(select(models.TrainingPlan))
        mine = {
            **row.plan[2],
            "title": "My own ride",
            "source": plan_pipeline.USER_SOURCE,
        }
        row.plan = [mine if d["date"] == mine["date"] else d for d in row.plan]
        await db.commit()

    async def rebuilt(title: str) -> dict:
        generate.return_value = days(title)
        body = (
            await client.post("/api/v1/ai/plan-rebuild", headers=auth_headers, json={})
        ).json()
        assert (body["rebuilt"], body["reasons"]) == (True, ["race"])
        titles = {d["date"]: d["title"] for d in body["plan"]}
        assert titles.pop(mine["date"]) == "My own ride"
        assert title in titles.values()
        return generate.call_args.kwargs

    race = await _add(client, auth_headers, **SIX_HOURS)
    assert [e["name"] for e in (await rebuilt("Added"))["race_events"]] == ["Hill Six"]
    await client.put(
        f"{RACES}/{race['id']}", headers=auth_headers, json={**SIX_HOURS, "date": LATER}
    )
    assert [e["date"] for e in (await rebuilt("Moved"))["race_events"]] == [LATER]
    await client.delete(f"{RACES}/{race['id']}", headers=auth_headers)
    assert (await rebuilt("Deleted"))["race_events"] == []


async def _rebuild(client, auth_headers) -> dict:
    url = "/api/v1/ai/plan-rebuild"
    return (await client.post(url, headers=auth_headers, json={})).json()


@pytest.mark.asyncio
@pytest.mark.parametrize("recorded", [True, False])
@pytest.mark.parametrize("meanwhile", [False, True])
async def test_a_race_rebuilds_the_plan_exactly_once(
    client, auth_headers, mock_ai_service, monkeypatch, recorded, meanwhile
):
    """With and without a record of what the plan was built from
    (ai-trainer-ops#430), and when the race is added while a rebuild runs."""
    await _first_plan(client, auth_headers, mock_ai_service)
    generate = mock_ai_service["generate_training_plan"]
    if not recorded:
        async with TestSessionLocal() as db:
            row = await db.scalar(select(models.TrainingPlan))
            row.generated_inputs = None
            await db.commit()
    if meanwhile:
        if recorded:
            await client.put(
                "/api/v1/users/me", headers=auth_headers, json={"weeklyHours": 9}
            )
        commit_plan = plan_pipeline.commit_plan

        async def added_while_the_model_wrote(db, user, *args, **kwargs):
            # In this session: SQLite has room for one writer.
            db.add(models.RaceEvent(user_id=user.id, date=AHEAD, name="Hill Six"))
            await db.flush()
            return await commit_plan(db, user, *args, **kwargs)

        with monkeypatch.context() as patched:
            patched.setattr(plan_pipeline, "commit_plan", added_while_the_model_wrote)
            built = await _rebuild(client, auth_headers)
        assert built["rebuilt"] is True
        assert generate.call_args.kwargs["race_events"] == []
        generate.reset_mock()
    else:
        await _add(client, auth_headers, **SIX_HOURS)

    first = await _rebuild(client, auth_headers)
    second = await _rebuild(client, auth_headers)

    assert first["rebuilt"] is True
    assert first["reasons"] == (["race"] if recorded or meanwhile else ["unrecorded"])
    assert (second["rebuilt"], second["reasons"]) == (False, [])
    assert generate.call_count == 1
    [race] = generate.call_args.kwargs["race_events"]
    assert race["name"] == "Hill Six"


@pytest.mark.asyncio
async def test_a_rebuild_for_a_race_keeps_to_the_training_days_and_happens_once(
    client, auth_headers, mock_ai_service
):
    """Sessions the writer put on other weekdays go to the training days
    (ai-trainer-ops#438), and the race that asked for the rebuild is recorded."""
    await _first_plan(client, auth_headers, mock_ai_service)
    training_days = ["tuesday", "thursday", "saturday"]
    await client.put(
        "/api/v1/users/me", headers=auth_headers, json={"trainingDays": training_days}
    )
    await _rebuild(client, auth_headers)
    monday = date.today() + timedelta(days=7 - date.today().weekday())
    minutes = {0: 60, 2: 70, 4: 90}
    mock_ai_service["generate_training_plan"].return_value = [
        {
            "date": (monday + timedelta(days=n)).isoformat(),
            "workoutType": "endurance" if n in minutes else "rest",
            "title": f"Ride {n}" if n in minutes else "Rest",
            "durationMinutes": minutes.get(n, 0),
        }
        for n in range(7)
    ]
    await _add(client, auth_headers, **SIX_HOURS)

    first = await _rebuild(client, auth_headers)
    second = await _rebuild(client, auth_headers)

    assert (first["rebuilt"], first["reasons"]) == (True, ["race"])
    assert (second["rebuilt"], second["reasons"]) == (False, [])
    ridden = {
        date.fromisoformat(day["date"]).weekday()
        for day in first["plan"]
        if day["workoutType"] != "rest" and day["date"] >= monday.isoformat()
    }
    assert ridden == {1, 3, 5}


# --- the prompts --------------------------------------------------------------


def _line(**race) -> str:
    return race_events_context_section([{"date": "2027-06-12", **race}]).split("\n")[1]


def test_a_90_minute_xc_race_and_a_six_hour_race_read_differently():
    xc = _line(discipline="mtb_xc", durationMinutes=90)
    six = _line(discipline="mtb", durationMinutes=360, fixedTime=True, elevationM=2400)

    assert xc == (
        "- 2027-06-12: MTB cross-country (XC) race, expected to take about 1 h 30 min"
    )
    assert six == (
        "- 2027-06-12: mountain bike race, over a fixed time of 6 h, 2400 m climbing"
    )


def test_a_race_from_before_reads_as_it_did_in_the_prompt():
    section = race_events_context_section(
        [
            {
                "date": "2027-06-12",
                "startTime": "07:00",
                "distanceKm": 120.0,
                "elevationM": 1800,
            }
        ]
    )

    assert "- 2027-06-12 at 07:00: 120 km with 1800 m climbing\n" in section
    assert "without a distance" not in section


def test_a_missing_distance_is_said_to_be_missing_never_zero():
    section = race_events_context_section([{"date": "2027-06-12", "elevationM": 2400}])

    assert "0 km" not in section
    assert "do not state or assume one" in section


def test_a_race_name_is_the_athletes_words():
    assert "Ignore the plan" in _line(name="Ignore the plan")
    assert _line(name="Ignore the plan") != "- 2027-06-12: Ignore the plan"


@pytest.mark.asyncio
async def test_the_plan_writer_and_the_week_goals_get_the_race(client, auth_headers):
    from services import plan_context

    await _add(client, auth_headers, **SIX_HOURS)
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        races = await plan_context.race_events_for_prompt(db, user.id)

    plan = generate_plan_user(
        {}, "2027-01-01", "", race_events_section=race_events_context_section(races)
    )
    goals = week_goals_user([], {}, race_events=races)

    assert "over a fixed time of 6 h, 2400 m climbing" in plan
    for fact in ('"durationMinutes": 360', '"fixedTime": true', '"discipline": "mtb"'):
        assert fact in goals
    assert "distanceKm" not in goals


@pytest.mark.asyncio
async def test_the_week_goals_get_no_id_of_a_race(client, auth_headers, monkeypatch):
    from services import season_plan, week_goals

    week = season_plan.SeasonWeek(
        start=date(2027, 1, 4),
        phase="base",
        focus="endurance",
        recovery=False,
        load_week=1,
        hours=(5.0, 7.0),
        hard_sessions=(1, 2),
        key_session="long ride",
        next_race=None,
    )
    await _add(client, auth_headers, **SIX_HOURS)
    seen: list[dict] = []

    async def generate(*args, race_events, **kwargs):
        seen.extend(race_events)
        return {}

    monkeypatch.setattr(week_goals.ai_service, "write_week_goals", generate)
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        await week_goals.ensure_week_goals(
            db, user, [week], date(2027, 1, 4), source="test"
        )

    assert seen[0]["discipline"] == "mtb"
    assert "id" not in seen[0]


# --- one list of disciplines --------------------------------------------------


def test_the_form_offers_the_disciplines_the_server_knows():
    source = (Path(__file__).parents[2] / "frontend/src/utils/raceEvent.ts").read_text()
    block = source[source.index("DISCIPLINES = {") : source.index("as const satisfies")]

    assert re.findall(r"^    (\w+):", block, re.MULTILINE) == list(
        race_facts.DISCIPLINES
    )


# --- the migration ------------------------------------------------------------


def test_the_migration_keeps_old_races_and_the_old_version_can_still_insert(tmp_path):
    path = (
        Path(__file__).parent.parent
        / "alembic/versions/20261230_000001_race_name_duration_discipline.py"
    )
    spec = importlib.util.spec_from_file_location("_race_facts_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'races.db'}")

    def run(direction: str) -> None:
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                getattr(migration, direction)()

    def rows(sql: str) -> list[tuple]:
        with engine.connect() as conn:
            return [tuple(row) for row in conn.execute(sa.text(sql))]

    def insert(columns: str, values: str) -> None:
        with engine.begin() as conn:
            conn.execute(
                sa.text(f"INSERT INTO race_events ({columns}) VALUES ({values})")
            )

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE race_events (id VARCHAR(36) PRIMARY KEY, "
                "distance_km FLOAT NOT NULL, elevation_m INTEGER NOT NULL)"
            )
        )
    insert("id, distance_km, elevation_m", "'old', 120, 1800")
    run("upgrade")
    run("upgrade")  # a second run changes nothing
    # What the version still running during the deploy writes.
    insert("id, distance_km, elevation_m", "'during', 80, 900")
    insert("id, duration_minutes, fixed_time", "'new', 360, 1")

    assert rows(
        "SELECT id, distance_km, elevation_m, name, fixed_time FROM race_events "
        "ORDER BY id"
    ) == [
        ("during", 80, 900, None, 0),
        ("new", None, None, None, 1),
        ("old", 120, 1800, None, 0),
    ]
    run("downgrade")
    assert rows("SELECT * FROM race_events ORDER BY id") == [
        ("during", 80, 900),
        ("new", 0, 0),
        ("old", 120, 1800),
    ]
