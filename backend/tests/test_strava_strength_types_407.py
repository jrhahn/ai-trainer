"""Strava strength sessions stored as "cycling" become strength sessions.

ai-trainer-ops#407. As in the tests of #405, no provider and no model is asked: a
call to either fails the test.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect as sa_inspect

import crud
import models
from domain import power_correction as pc
from domain import ride_purpose_question as purpose_question
from domain.activity_identity import sport_type_in_strava_default_name
from routers import strava as strava_router
from services import (
    activity_sync,
    ai_service,
    athlete_model_inference,
    metrics_service,
    power_correction,
    ride_ingest,
    rides_pipeline,
    strava_service,
)
from services import ride_type_repair as repair
from services.activity_imports import ImportedActivity
from services.dates import app_today
from services.ride_matching import (
    MATCH_AMBIGUOUS,
    MATCH_AUTO,
    MATCH_MANUAL,
    MATCH_UNMATCHED,
)
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

NOW = datetime.now(timezone.utc)
TODAY = app_today(NOW)
FTP = 280
NAME = "Evening Weight Training"
RIDE_NAME = "Home loop"
OLD_MARK = {repair.REPAIR_KEY: "no_type_in_name"}


@pytest.fixture(autouse=True)
def _nobody_is_asked_or_told(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the repair by name must ask and tell nobody")

    monkeypatch.setattr(ai_service, "get_provider", refuse)
    monkeypatch.setattr(repair, "fetch_recent_activities", refuse)
    monkeypatch.setattr(strava_service.httpx, "AsyncClient", refuse)
    repair.BACKOFF.clear()
    yield
    repair.BACKOFF.clear()


def _day(days_ago: int) -> str:
    return (TODAY - timedelta(days=days_ago)).isoformat()


async def _athlete(email: str) -> str:
    return await create_user_row(email, [], is_onboarded=True, current_ftp=FTP)


async def _ingest(user_id: str, number: int, name: str, sport: str, **fields) -> None:
    """Store an activity through the ingest, as the activity list does."""
    ride = ImportedActivity(
        source="strava",
        external_activity_id=str(number),
        name=name,
        start_datetime=f"{_day(number)}T18:00:00",
        activity_date=_day(number),
        sport_type=sport,
        duration_seconds=3600,
        metadata={"strava_activity_id": number},
        **fields,
    ).to_ride_input()
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await ride_ingest.ingest_rides(
            db, user, [ride], ftp=FTP, policy=ride_ingest.HISTORY
        )
        await db.commit()


async def _change(user_id: str, number: int, **values) -> None:
    async with TestSessionLocal() as db:
        row = await crud.get_ride_metric_by_strava_id(db, user_id, number)
        for column, value in values.items():
            setattr(row, column, value)
        await db.commit()


async def _rows(user_id: str) -> dict[int, models.RideMetric]:
    async with TestSessionLocal() as db:
        rows = await crud.get_all_ride_metrics_ordered(db, user_id)
        return {row.strava_activity_id: row for row in rows}


def _columns(row: models.RideMetric, *besides: str) -> dict:
    return {
        column.key: getattr(row, column.key)
        for column in sa_inspect(models.RideMetric).column_attrs
        if column.key not in {"id", "user_id", "created_at", *besides}
    }


async def _run(now: datetime = NOW) -> tuple[int, int, int]:
    result = await repair.run_ride_type_repair(TestSessionLocal, now=now)
    return result.strava_repaired, result.strava_left, result.strava_failed


# -- The name -----------------------------------------------------------------


@pytest.mark.parametrize("part", ["Morning", "Lunch", "Afternoon", "Evening", "Night"])
def test_stravas_own_name_states_a_strength_session(part):
    name = f"{part} Weight Training"
    assert sport_type_in_strava_default_name(name) == "WeightTraining"


@pytest.mark.parametrize(
    "name",
    [
        "Weight Training",
        "evening weight training",
        "Evening Weight Training ",
        "Evening Weight Training with Kim",
        "Heavy Evening Weight Training",
        "Evening Weight Training Ride",
        "Evening Workout",
        "Krafttraining am Abend",
    ],
)
def test_a_title_of_the_athletes_own_states_nothing(name):
    assert sport_type_in_strava_default_name(name) is None


# -- The repaired row ---------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("heart_rate", [None, 120])
async def test_a_repaired_row_is_the_one_a_strength_session_gets_today(heart_rate):
    """Every column, and the fitness of the rides around it."""
    users = {}
    for sport in ("cycling", "WeightTraining"):
        user_id = users[sport] = await _athlete(f"{sport.lower()}@example.com")
        async with TestSessionLocal() as db:
            (await crud.get_user_by_id(db, user_id)).max_heart_rate = 185
            await db.commit()
        for number, name, stored in (
            (9, RIDE_NAME, "Ride"),
            (5, NAME, sport),
            (2, RIDE_NAME, "Ride"),
        ):
            await _ingest(user_id, number, name, stored, summary_avg_hr_bpm=heart_rate)
    before = (await _rows(users["cycling"]))[5]
    assert before.ctl_by_sport.keys() == {"cycling"}
    assert before.ride_purpose == "unknown"

    assert await _run() == (1, 0, 0)

    repaired, expected = [await _rows(user_id) for user_id in users.values()]
    for number in (9, 5, 2):
        assert _columns(repaired[number]) == _columns(expected[number])
    row = repaired[5]
    assert row.sport_type == "WeightTraining"
    assert row.ctl_by_sport["strength"] > 0
    assert row.tss_source == ("heart_rate" if heart_rate else "duration")
    assert (row.tss == before.tss) is (heart_rate is not None)
    assert row.summary.startswith("Strength")


@pytest.mark.asyncio
async def test_a_row_marked_by_the_first_repair_is_looked_at_once_more():
    user_id = await _athlete("strength-marked@example.com")
    for number, name in ((1, NAME), (2, RIDE_NAME), (3, NAME), (4, NAME)):
        await _ingest(user_id, number, name, "cycling")
    for number in (1, 2):
        await _change(user_id, number, source_metadata={"a": 1, **OLD_MARK})
    given_up = {repair.REPAIR_KEY: repair.GAVE_UP}
    await _change(user_id, 3, source_metadata=given_up)

    assert await _run() == (2, 1, 0)

    rows = await _rows(user_id)
    assert (rows[1].sport_type, rows[1].source_metadata) == ("WeightTraining", {"a": 1})
    assert rows[2].sport_type == "cycling"
    assert rows[2].source_metadata == {
        "a": 1,
        repair.REPAIR_KEY: repair.NO_TYPE_IN_NAME,
    }
    # Given up is given up.
    assert (rows[3].sport_type, rows[3].source_metadata) == ("cycling", given_up)

    # And only once.
    assert await _run() == (0, 0, 0)
    assert await _run(NOW + timedelta(days=1)) == (0, 0, 0)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "figures",
    [
        {"avg_power_w": 180},
        {"normalized_power_w": 200},
        {"perf_signals": {"power_curve": {"1200": 210}}},
        {"power_correction": {"deviation_pct": 18.0, "raw": {}}},
        {"tss_source": "power"},
    ],
)
async def test_a_row_with_power_figures_is_no_strength_session(figures):
    user_id = await _athlete("strength-power@example.com")
    await _ingest(user_id, 1, NAME, "cycling")
    await _change(user_id, 1, **figures)
    before = _columns((await _rows(user_id))[1], "source_metadata")
    assert await _run() == (0, 1, 0)
    row = (await _rows(user_id))[1]
    assert _columns(row, "source_metadata") == before
    assert row.source_metadata[repair.REPAIR_KEY] == repair.NO_TYPE_IN_NAME


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [
        {"activity_source": "fit"},
        {"activity_source": "logged"},
        {"activity_source": "intervals"},
        {"sport_type": "Ride"},
        {"activity_name": "Weight Training with Kim"},
    ],
)
async def test_uploads_typed_in_sessions_and_own_titles_stay(fields):
    user_id = await _athlete("strength-others@example.com")
    # Beside a session of the same athlete that is repaired, and is older, so
    # that only the fitness after it may move here.
    for number in (2, 1):
        await _ingest(user_id, number, NAME, "cycling")
    await _change(user_id, 1, **fields)
    chain = ("ctl_after", "atl_after", "tsb_after", "ctl_by_sport")
    before = _columns((await _rows(user_id))[1], "source_metadata", *chain)
    assert (await _run())[0] == 1
    rows = await _rows(user_id)
    assert rows[2].sport_type == "WeightTraining"
    assert _columns(rows[1], "source_metadata", *chain) == before


# -- What the athlete said ----------------------------------------------------


@pytest.mark.asyncio
async def test_what_the_athlete_said_stays_and_the_summary_follows_the_load():
    user_id = await _athlete("strength-stated@example.com")
    await _ingest(user_id, 1, NAME, "cycling")
    async with TestSessionLocal() as db:
        await crud.answer_ride_purpose_question(db, user_id, 1, "recovery")
        await db.commit()
    said = dict(user_note="Heavy.", coach_note="Well done.", feel_legs="heavy")
    await _change(user_id, 1, **said)

    assert await _run() == (1, 0, 0)

    row = (await _rows(user_id))[1]
    assert row.ride_purpose == "recovery"
    assert row.classification_confidence == purpose_question.ATHLETE_STATED_CONFIDENCE
    assert row.purpose_question_status == purpose_question.QUESTION_ANSWERED
    assert row.tss == 55.0
    assert row.summary.startswith("Recovery") and "~55" in row.summary
    assert {column: getattr(row, column) for column in said} == said


# -- The planned session ------------------------------------------------------


def _session(workout_type: str, minutes: int = 60) -> dict:
    return {
        "date": _day(1),
        "title": "Planned",
        "workoutType": workout_type,
        "durationMinutes": minutes,
    }


async def _matched(email: str, status: str, session: dict | None) -> str:
    user_id = await _athlete(email)
    await _ingest(user_id, 1, NAME, "cycling")
    async with TestSessionLocal() as db:
        row = await crud.get_ride_metric_by_strava_id(db, user_id, 1)
        await crud.update_ride_match(
            db,
            row,
            status=status,
            matched_plan_date=_day(1),
            matched_plan_slot=0,
            matched_plan_snapshot=session,
            matched_at=NOW,
            label_override="Very different",
            label_override_auto=status == MATCH_AUTO,
        )
        await db.commit()
    return user_id


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [MATCH_AUTO, MATCH_AMBIGUOUS, MATCH_UNMATCHED])
async def test_it_leaves_a_planned_ride_and_loses_the_badge(status):
    user_id = await _matched("strength-ride@example.com", status, _session("endurance"))
    assert await _run() == (1, 0, 0)
    row = (await _rows(user_id))[1]
    assert row.plan_match_status == MATCH_UNMATCHED
    for column in (
        "matched_plan_date",
        "matched_plan_slot",
        "matched_plan_snapshot",
        "matched_at",
        "match_score",
        "match_label",
        "label_override",
    ):
        assert getattr(row, column) is None, column


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "session"),
    [
        (MATCH_AUTO, _session("strength")),
        # Matched by hand: the athlete's word, whatever was planned.
        (MATCH_MANUAL, _session("endurance")),
        # A rest day is context, not a session of another sport.
        (MATCH_UNMATCHED, _session("rest", 0)),
    ],
)
async def test_every_other_match_stays(status, session):
    user_id = await _matched("strength-match@example.com", status, session)
    before = (await _rows(user_id))[1]
    assert await _run() == (1, 0, 0)
    row = (await _rows(user_id))[1]
    for column in (
        "plan_match_status",
        "matched_plan_date",
        "matched_plan_slot",
        "matched_plan_snapshot",
        "matched_at",
        "match_score",
        "match_label",
        "label_override",
    ):
        assert getattr(row, column) == getattr(before, column), column


async def _plan(user_id: str, *sessions: dict) -> None:
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, list(sessions))
        await db.commit()


async def _two_on_one_day(email: str) -> str:
    """A ride (1) and, on the same day, the strength session (2) that had taken
    the planned ride."""
    user_id = await _athlete(email)
    for number, name, sport in ((2, NAME, "cycling"), (1, RIDE_NAME, "Ride")):
        await _ingest(user_id, number, name, sport)
    await _change(user_id, 2, activity_date=_day(1))
    planned = _session("endurance")
    for number, status in ((1, MATCH_UNMATCHED), (2, MATCH_AUTO)):
        await _change(
            user_id,
            number,
            plan_match_status=status,
            matched_plan_date=_day(1),
            matched_plan_snapshot=planned,
        )
    return user_id


@pytest.mark.asyncio
@pytest.mark.parametrize("strength_planned", [False, True])
async def test_a_day_the_plan_still_holds_is_matched_again(strength_planned):
    user_id = await _two_on_one_day("strength-day@example.com")
    ride, strength = _session("endurance"), {**_session("strength"), "slot": 1}
    await _plan(user_id, ride, *([strength] if strength_planned else []))

    assert await _run() == (1, 0, 0)

    rows = await _rows(user_id)
    assert rows[1].plan_match_status == MATCH_AUTO
    assert rows[1].matched_plan_snapshot["workoutType"] == "endurance"
    assert rows[1].match_label == "As planned"
    if strength_planned:
        assert rows[2].plan_match_status == MATCH_AUTO
        assert rows[2].matched_plan_snapshot["workoutType"] == "strength"
        assert rows[2].match_label == "As planned"
    else:
        assert rows[2].plan_match_status == MATCH_UNMATCHED
        assert (rows[2].matched_plan_snapshot, rows[2].match_label) == (None, None)


@pytest.mark.asyncio
async def test_on_a_day_the_plan_dropped_only_the_repaired_row_changes():
    user_id = await _two_on_one_day("strength-dropped@example.com")
    await _change(user_id, 1, plan_match_status=MATCH_AUTO, matched_plan_slot=0)
    await _plan(user_id, {**_session("endurance"), "date": _day(0)})
    before = (await _rows(user_id))[1]

    assert await _run() == (1, 0, 0)

    rows = await _rows(user_id)
    assert rows[2].plan_match_status == MATCH_UNMATCHED
    assert rows[1].plan_match_status == MATCH_AUTO
    assert rows[1].matched_plan_snapshot == before.matched_plan_snapshot


# -- What follows, once -------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("with_bike", [False, True])
async def test_fitness_and_its_chart_follow_once_and_quietly(monkeypatch, with_bike):
    user_id = await _athlete("strength-chain@example.com")
    for number in (3, 5):
        await _ingest(user_id, number, NAME, "cycling")
    await _ingest(user_id, 1, RIDE_NAME, "Ride")
    if with_bike:
        # A mountain-bike ride repaired in the same run, with a correction.
        await _ingest(
            user_id,
            4,
            "Morning Mountain Bike Ride",
            "cycling",
            summary_avg_power_w=200,
            summary_normalized_power_w=236,
        )
        async with TestSessionLocal() as db:
            await crud.create_power_meter_correction(
                db,
                user_id,
                ride_kind=pc.RIDE_KIND_MOUNTAIN_BIKE,
                start_date=None,
                end_date=TODAY.isoformat(),
                deviation_pct=18.0,
            )
            await db.commit()
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await metrics_service.recalculate_metrics_for_user(db, user)
        db.add(
            models.RiderAssessment(
                user_id=user_id,
                rider_type="allrounder",
                last_ride_feedback="Good.",
                login_summary="Six weeks.",
            )
        )
        await db.commit()
    replays: list[int] = []
    replay = metrics_service.replay_load_chain

    def counted_replay(rows):
        replays.append(len(rows))
        return replay(rows)

    async def told(*_args, **_kwargs):
        raise AssertionError("nobody asked for this")

    async def no_inference(*_args, **_kwargs):
        return None

    monkeypatch.setattr(metrics_service, "replay_load_chain", counted_replay)
    monkeypatch.setattr(metrics_service, "refresh_rider_assessment_feedback", told)
    monkeypatch.setattr(rides_pipeline, "notify_changed", told)
    monkeypatch.setattr(
        athlete_model_inference, "refresh_performance_model", no_inference
    )

    assert await _run() == (3 if with_bike else 2, 0, 0)

    rows = await _rows(user_id)
    assert replays == [len(rows)]
    if with_bike:
        assert rows[4].normalized_power_w == 200
    newest = rows[1]
    assert newest.ctl_by_sport.keys() == {"cycling", "strength"}
    async with TestSessionLocal() as db:
        assessment = await crud.get_rider_assessment(db, user_id)
        assert assessment.last_ride_feedback == "Good."
        assert assessment.login_summary == "Six weeks."
        chart = await crud.get_recalculated_metric_snapshots(db, user_id)
        assert [(point.ctl, point.tsb, point.ctl_by_sport) for point in chart] == [
            (round(row.ctl_after, 1), round(row.tsb_after, 1), row.ctl_by_sport)
            for row in rows.values()
        ]

    assert await _run() == (0, 0, 0)
    assert len(replays) == 1


@pytest.mark.asyncio
async def test_a_failing_write_is_undone_and_given_up_on_the_third_day(monkeypatch):
    user_id = await _athlete("strength-broken@example.com")
    await _ingest(user_id, 1, NAME, "cycling")
    await _change(user_id, 1, source_metadata=OLD_MARK)
    before = _columns((await _rows(user_id))[1], "source_metadata")

    async def failing(*_args, **_kwargs):
        raise RuntimeError("no")

    monkeypatch.setattr(power_correction, "apply_power_corrections", failing)
    assert await _run() == (0, 0, 1)
    assert await _run(NOW + timedelta(minutes=1)) == (0, 0, 0)
    assert await _run(NOW + timedelta(days=1)) == (0, 0, 1)
    assert await _run(NOW + timedelta(days=2)) == (0, 1, 1)
    assert await _run(NOW + timedelta(days=3)) == (0, 0, 0)
    row = (await _rows(user_id))[1]
    assert _columns(row, "source_metadata") == before
    assert row.source_metadata == {repair.REPAIR_KEY: repair.GAVE_UP}


# -- No path stores a strength session as "cycling" today ----------------------
#
# Until May 2026 the activity list read ``sportType`` and ``sport_type``, which its
# schema did not have, and never ``type``: everything became "cycling".

_LISTED = {
    "id": 101,
    "name": NAME,
    "distance": 0.0,
    "moving_time": 3600,
    "elapsed_time": 3700,
    "total_elevation_gain": 0.0,
    "start_date": f"{TODAY}T18:00:00Z",
    "start_date_local": f"{TODAY}T20:00:00",
}
_TYPES = pytest.mark.parametrize(
    "types",
    [
        {"type": "WeightTraining", "sport_type": "WeightTraining"},
        # Strava's older field alone, which the list did not read.
        {"type": "WeightTraining"},
        {"type": "Workout", "sport_type": "WeightTraining"},
    ],
)


@_TYPES
def test_the_sync_stores_a_strength_session(types):
    imported = activity_sync._strava_activity_to_imported_activity(
        {**_LISTED, **types}, {}, {}
    )
    assert imported.sport_type == "WeightTraining"


@_TYPES
@pytest.mark.asyncio
async def test_the_activity_list_stores_a_strength_session(
    client, auth_headers, monkeypatch, types
):
    async def analyse(*_args, **_kwargs):
        return {
            "estimatedFTP": None,
            "riderType": "allrounder",
            "notes": "n",
            "rideInsights": "i",
            "lastRideFeedback": "f",
            "loginSummary": "s",
            "planUpdates": [],
        }

    monkeypatch.setattr(ai_service, "analyse_strava_activities", analyse)
    response = await client.post(
        "/api/v1/ai/analyse-activities",
        headers=auth_headers,
        json={"source": "strava", "activities": [{**_LISTED, **types}]},
    )
    assert response.status_code == 200, response.text
    history = await client.get(
        "/api/v1/users/me/ride-metrics-history", headers=auth_headers
    )
    (ride,) = history.json()["rides"]
    assert (ride["sportType"], ride["ridePurpose"]) == ("WeightTraining", "strength")


@_TYPES
@pytest.mark.asyncio
async def test_the_history_import_stores_a_strength_session(monkeypatch, types):
    user_id = await _athlete("strength-history@example.com")

    class _Resp:
        is_success = True
        status_code = 200

        def __init__(self, data):
            self._data = data

        def json(self):
            return self._data

    async def answer(_client, url, **kwargs):
        if url.endswith("/streams"):
            return _Resp({})
        return _Resp([{**_LISTED, **types}] if kwargs["params"]["page"] == 1 else [])

    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return False

    async def no_weather(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(strava_router.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(strava_router, "_get_with_retry", answer)
    monkeypatch.setattr(strava_router, "enrich_activity_weather", no_weather)
    monkeypatch.setattr(strava_router, "async_session_maker", TestSessionLocal)

    await strava_router._run_import_background(
        user_id=user_id, access_token="tok", ftp=float(FTP), after_ts=0
    )

    row = (await _rows(user_id))[101]
    assert (row.sport_type, row.ride_purpose) == ("WeightTraining", "strength")
