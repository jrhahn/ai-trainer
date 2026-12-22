"""Rides keep their real type, and the stored ones get it back (ai-trainer-ops#402).

intervals.icu is stubbed throughout, and a model call fails the test.
"""

from __future__ import annotations

import inspect
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

import crud
import models
import schemas
from domain import power_correction as pc
from routers.intervals import _activity_response
from services import (
    ai_service,
    athlete_model_inference,
    intervals_service,
    metrics_service,
    power_correction,
    ride_ingest,
)
from services import ride_type_repair as repair
from services.analysis import compute_ride_tss
from services.backfill_pacing import RATE_LIMIT_BACKOFF_S
from services.dates import app_today
from services.intervals_service import IntervalsAPIError, IntervalsAuthError
from tests.conftest import TestSessionLocal
from tests.factories import create_user_row

NOW = datetime.now(timezone.utc)
TODAY = app_today(NOW)
FTP = 280


@pytest.fixture(autouse=True)
def _fresh_backoff():
    repair.BACKOFF.clear()
    yield
    repair.BACKOFF.clear()


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("the repair must not ask the model")

    monkeypatch.setattr(ai_service, "get_provider", refuse)


# -- New rides ----------------------------------------------------------------


@pytest.mark.parametrize(
    "sport",
    ["MountainBikeRide", "GravelRide", "VirtualRide", "Ride", "Handcycle", "Run"],
)
def test_the_list_hands_the_providers_type_through_to_the_store(sport):
    listed = _activity_response({"id": "i1", "type": sport, "start_date": "2026-07-01"})
    posted = schemas.StravaActivitySchema.model_validate(listed)
    assert posted.provider_sport_type == sport
    # The prompts keep reading the general sport, and nothing new reaches them.
    assert posted.sport_type == ("Run" if sport == "Run" else "cycling")
    assert "MountainBikeRide" not in str(
        {k: v for k, v in posted.model_dump().items() if k != "type"}
    )


def test_stravas_finer_type_wins_over_its_older_field():
    listed = {
        **_activity_response({"id": "i1", "start_date": "2026-07-01"}),
        "type": "Ride",
        "sport_type": "MountainBikeRide",
    }
    posted = schemas.StravaActivitySchema.model_validate(listed)
    assert posted.provider_sport_type == "MountainBikeRide"


@pytest.mark.asyncio
async def test_the_analysis_stores_the_type_and_average_the_provider_gave(
    client, auth_headers, monkeypatch
):
    stored: list[dict] = []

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

    async def ingest(_db, _user, rides, **_kwargs):
        stored.extend(rides)
        return ride_ingest.IngestResult()

    monkeypatch.setattr(ai_service, "analyse_strava_activities", analyse)
    monkeypatch.setattr(ride_ingest, "ingest_rides", ingest)
    listed = _activity_response(
        {
            "id": "i1",
            "type": "MountainBikeRide",
            "start_date_local": f"{TODAY}T08:00:00",
            "moving_time": 3600,
            "icu_average_watts": 160,
            "icu_weighted_avg_watts": 200,
        }
    )

    response = await client.post(
        "/api/v1/ai/analyse-activities",
        headers=auth_headers,
        json={"source": "intervals", "activities": [listed]},
    )

    assert response.status_code == 200, response.text
    [ride] = stored
    assert ride["sport_type"] == "MountainBikeRide"
    assert (ride["_summary_avg_power_w"], ride["_summary_np_w"]) == (160, 200)


# -- Stored rides -------------------------------------------------------------


async def _athlete(email: str, **fields) -> str:
    user_id = await create_user_row(
        email,
        [],
        **{
            "is_onboarded": True,
            "intervals_auto_sync_enabled": True,
            "current_ftp": FTP,
            **fields,
        },
    )
    async with TestSessionLocal() as db:
        db.add(
            models.IntervalsToken(
                user_id=user_id, api_key="key", athlete_id="i1", athlete_name="R"
            )
        )
        await db.commit()
    return user_id


async def _ride(user_id: str, name: str, days_ago: int = 1, **fields) -> None:
    """A ride as the activity list left it: "cycling", its average its NP."""
    np_w = fields.pop("np_w", 236)
    values = dict(
        strava_activity_id=intervals_service.intervals_activity_id(name),
        activity_source="intervals",
        external_activity_id=name,
        source_metadata={"intervals_activity_id": name},
        activity_date=(TODAY - timedelta(days=days_ago)).isoformat(),
        activity_name=name,
        sport_type="cycling",
        duration_seconds=3600,
        avg_power_w=np_w,
        normalized_power_w=np_w,
        intensity_factor=round(np_w / FTP, 3),
        tss=compute_ride_tss(3600, np_w, FTP),
        tss_source="power",
        ftp_used=FTP,
        ride_purpose="endurance",
    )
    values.update(fields)
    async with TestSessionLocal() as db:
        await crud.upsert_ride_metric(db, user_id, **values)
        await db.commit()


async def _rows(user_id: str) -> dict[str, models.RideMetric]:
    async with TestSessionLocal() as db:
        rows = await crud.get_all_ride_metrics_ordered(db, user_id)
        return {row.external_activity_id: row for row in rows}


async def _correct(user_id: str, kind: str, pct: float = 18.0) -> None:
    """An entry the athlete makes, applied as the endpoint applies it."""
    async with TestSessionLocal() as db:
        await crud.create_power_meter_correction(
            db,
            user_id,
            ride_kind=kind,
            start_date=None,
            end_date=TODAY.isoformat(),
            deviation_pct=pct,
        )
        user = await crud.get_user_by_id(db, user_id)
        await power_correction.apply_power_corrections(db, user)
        await db.commit()


def _listed(name: str, sport: str | None = "MountainBikeRide", avg: int | None = 200):
    return {"id": name, "type": sport, "icu_average_watts": avg}


class _Provider:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked: list[tuple[date, date]] = []

    async def __call__(self, _api_key, _athlete_id, *, oldest, newest):
        self.asked.append((oldest, newest))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


async def _run(monkeypatch, provider, *, now=NOW, pauses=None):
    async def sleep(seconds):
        if pauses is not None:
            pauses.append(seconds)

    monkeypatch.setattr(repair, "fetch_recent_activities", provider)
    return await repair.run_ride_type_repair(TestSessionLocal, now=now, sleep=sleep)


@pytest.mark.asyncio
async def test_a_ride_gets_its_type_and_average_back_and_is_not_asked_again(
    monkeypatch,
):
    user_id = await _athlete("type-basic@example.com")
    await _ride(user_id, "i10")
    before = (await _rows(user_id))["i10"]
    provider = _Provider([_listed("i9", "Ride"), _listed("i10")])

    result = await _run(monkeypatch, provider)

    assert (result.repaired, result.marked, result.failed) == (1, 0, 0)
    row = (await _rows(user_id))["i10"]
    assert (row.sport_type, row.avg_power_w) == ("MountainBikeRide", 200)
    # Without a correction nothing else moves.
    for name in ("normalized_power_w", "intensity_factor", "tss", "source_metadata"):
        assert getattr(row, name) == getattr(before, name)
    [(oldest, newest)] = provider.asked
    ridden = TODAY - timedelta(days=1)
    assert (oldest, newest) == (ridden - timedelta(days=92), ridden + timedelta(days=1))

    again = _Provider([_listed("i10")])
    await _run(monkeypatch, again)
    assert again.asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fields",
    [
        {"activity_source": "logged"},
        {"activity_source": "fit"},
        {"activity_source": "strava"},
        {"sport_type": "Ride"},
        {"perf_signals": {"power_curve": {"20": 236}}},
        {"tss_source": "provider"},
        {"source_metadata": {repair.REPAIR_KEY: repair.GAVE_UP}},
    ],
)
async def test_only_rides_from_the_activity_list_are_selected(monkeypatch, fields):
    user_id = await _athlete("type-others@example.com")
    await _ride(user_id, "i10", **fields)
    provider = _Provider([_listed("i10")])
    await _run(monkeypatch, provider)
    assert provider.asked == []
    row = (await _rows(user_id))["i10"]
    assert (row.sport_type, row.avg_power_w) == (
        fields.get("sport_type", "cycling"),
        236,
    )


@pytest.mark.asyncio
async def test_another_ride_in_the_window_is_left_alone(monkeypatch):
    user_id = await _athlete("type-neighbour@example.com")
    await _ride(user_id, "i10")
    await _ride(user_id, "typed", 2, activity_source="logged")
    await _run(monkeypatch, _Provider([_listed("i10"), _listed("typed")]))
    assert (await _rows(user_id))["typed"].sport_type == "cycling"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stored", "listed", "after"),
    [
        (236, 200, 200),
        (190, 200, 190),
        (236, None, 236),
        (236, 0, 236),
        (None, 200, None),
    ],
)
async def test_only_an_average_that_copies_the_np_is_replaced(
    monkeypatch, stored, listed, after
):
    user_id = await _athlete("type-average@example.com")
    await _ride(user_id, "i10", avg_power_w=stored)
    await _run(monkeypatch, _Provider([_listed("i10", avg=listed)]))
    row = (await _rows(user_id))["i10"]
    assert (row.sport_type, row.avg_power_w) == ("MountainBikeRide", after)


@pytest.mark.asyncio
async def test_an_id_that_lost_precision_still_matches(monkeypatch):
    user_id = await _athlete("type-float@example.com")
    lossy = int(float(intervals_service.intervals_activity_id("i10")))
    await _ride(user_id, str(lossy), strava_activity_id=lossy)
    await _run(monkeypatch, _Provider([_listed("i10")]))
    assert (await _rows(user_id))[str(lossy)].sport_type == "MountainBikeRide"


@pytest.mark.asyncio
@pytest.mark.parametrize("sport", [None, "", "Run", "cycling"])
async def test_a_ride_without_a_bike_type_is_marked_and_left_as_it_is(
    monkeypatch, sport
):
    user_id = await _athlete("type-none@example.com")
    await _ride(user_id, "i10")
    result = await _run(monkeypatch, _Provider([_listed("i10", sport)]))
    assert (result.repaired, result.marked) == (0, 1)
    row = (await _rows(user_id))["i10"]
    assert (row.sport_type, row.avg_power_w) == ("cycling", 236)
    assert row.source_metadata == {
        "intervals_activity_id": "i10",
        repair.REPAIR_KEY: repair.NO_BIKE_TYPE,
    }
    again = _Provider([])
    await _run(monkeypatch, again)
    assert again.asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [[], IntervalsAPIError("x", status_code=503)])
async def test_a_ride_not_listed_is_tried_on_three_days_then_marked(
    monkeypatch, answer
):
    user_id = await _athlete("type-gone@example.com")
    await _ride(user_id, "i10")
    provider = _Provider(answer)
    for day in range(repair.MAX_ATTEMPTS):
        for hour in (0, 1):  # the second run of a day asks nothing
            await _run(
                monkeypatch, provider, now=NOW + timedelta(days=day, minutes=hour)
            )
    await _run(monkeypatch, provider, now=NOW + timedelta(days=9))
    assert len(provider.asked) == repair.MAX_ATTEMPTS == 3
    row = (await _rows(user_id))["i10"]
    assert (row.sport_type, row.avg_power_w) == ("cycling", 236)
    assert row.source_metadata == {
        "intervals_activity_id": "i10",
        repair.REPAIR_KEY: repair.GAVE_UP,
    }


@pytest.mark.asyncio
async def test_a_ride_found_after_a_failed_day_drops_the_count(monkeypatch):
    user_id = await _athlete("type-late@example.com")
    await _ride(user_id, "i10")
    await _run(monkeypatch, _Provider([]))
    assert (await _rows(user_id))["i10"].source_metadata[repair.ATTEMPTS_KEY] == 1
    await _run(monkeypatch, _Provider([_listed("i10")]), now=NOW + timedelta(days=1))
    row = (await _rows(user_id))["i10"]
    assert row.sport_type == "MountainBikeRide"
    assert row.source_metadata == {"intervals_activity_id": "i10"}


# -- Bounds -------------------------------------------------------------------


def test_the_windows_cover_the_days_newest_first_and_are_bounded():
    day = date(2026, 12, 1)
    near, far = day - timedelta(days=91), day - timedelta(days=92)
    assert repair.windows_for([near, day, day], 4) == [(near, day)]
    assert repair.windows_for([far, day], 4) == [
        (near, day),
        (far - timedelta(days=91), far),
    ]
    assert repair.windows_for([far, day], 1) == [(near, day)]
    assert repair.windows_for([], 4) == []


@pytest.mark.asyncio
async def test_a_run_lists_at_most_a_year_and_the_next_goes_on(monkeypatch):
    user_id = await _athlete("type-years@example.com")
    ages = [10, 110, 210, 310, 410]
    for age in ages:
        await _ride(user_id, f"i{age}", age)
    pauses: list[float] = []
    everything = [_listed(f"i{age}") for age in ages[:4]]
    provider = _Provider(everything)

    result = await _run(monkeypatch, provider, pauses=pauses)

    assert (len(provider.asked), result.repaired) == (4, 4)
    assert pauses == [repair.PAUSE_BETWEEN_FETCHES_S] * 3
    # The ride no request reached has not used up an attempt.
    assert repair.ATTEMPTS_KEY not in (await _rows(user_id))["i410"].source_metadata
    second = await _run(monkeypatch, _Provider([_listed("i410")]))
    assert second.repaired == 1


@pytest.mark.asyncio
async def test_a_429_pauses_the_job_and_costs_no_attempt(monkeypatch):
    first = await _athlete("type-429-a@example.com")
    second = await _athlete("type-429-b@example.com")
    for user_id in (first, second):
        await _ride(user_id, "new", 5)
        await _ride(user_id, "old", 200)
    provider = _Provider([_listed("new")], IntervalsAPIError("x", status_code=429))

    result = await _run(monkeypatch, provider)

    # What came before the 429 is kept; no other athlete is asked about.
    assert result.rate_limited and result.repaired == 1
    assert len(provider.asked) == 2
    for user_id in (first, second):
        assert repair.ATTEMPTS_KEY not in (await _rows(user_id))["old"].source_metadata
    paused = _Provider([])
    later = NOW + timedelta(seconds=RATE_LIMIT_BACKOFF_S)
    result = await _run(monkeypatch, paused, now=later - timedelta(seconds=1))
    assert result.skipped_for_backoff and paused.asked == []
    await _run(monkeypatch, paused, now=later)
    assert paused.asked


@pytest.mark.asyncio
async def test_the_list_error_says_which_status(monkeypatch):
    class _Resp:
        status_code = 429
        is_success = False

    class _Client:
        def __init__(self, *_a, **_k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def get(self, *_a, **_k):
            return _Resp()

    monkeypatch.setattr(intervals_service.httpx, "AsyncClient", _Client)
    with pytest.raises(IntervalsAPIError) as caught:
        await intervals_service.fetch_recent_activities(
            "key", "0", oldest=TODAY, newest=TODAY
        )
    assert caught.value.status_code == 429


@pytest.mark.asyncio
async def test_one_athletes_rejected_key_does_not_stop_the_others(monkeypatch):
    ids = sorted(
        [
            await _athlete("type-auth-a@example.com"),
            await _athlete("type-auth-b@example.com"),
        ]
    )
    for user_id in ids:
        await _ride(user_id, "i10")
    result = await _run(
        monkeypatch, _Provider(IntervalsAuthError("rejected"), [_listed("i10")])
    )
    assert (result.failed, result.repaired) == (1, 1)
    assert (await _rows(ids[0]))["i10"].sport_type == "cycling"
    assert (await _rows(ids[1]))["i10"].sport_type == "MountainBikeRide"


@pytest.mark.asyncio
async def test_athletes_who_switched_the_sync_off_are_left_out(monkeypatch):
    user_id = await _athlete("type-off@example.com", intervals_auto_sync_enabled=False)
    await _ride(user_id, "i10")
    provider = _Provider([_listed("i10")])
    await _run(monkeypatch, provider)
    assert provider.asked == []


@pytest.mark.asyncio
async def test_a_repair_that_cannot_be_written_is_undone_and_given_up(monkeypatch):
    user_id = await _athlete("type-broken@example.com")
    await _ride(user_id, "i10")

    async def boom(*_args, **_kwargs):
        raise RuntimeError("no")

    monkeypatch.setattr(power_correction, "apply_power_corrections", boom)
    provider = _Provider([_listed("i10")])
    for day in range(5):
        await _run(monkeypatch, provider, now=NOW + timedelta(days=day))
    assert len(provider.asked) == repair.MAX_ATTEMPTS
    row = (await _rows(user_id))["i10"]
    assert (row.sport_type, row.avg_power_w) == ("cycling", 236)
    assert row.source_metadata[repair.REPAIR_KEY] == repair.GAVE_UP


def test_the_job_is_registered_and_runs_hourly():
    import main  # noqa: PLC0415

    source = inspect.getsource(main.lifespan)
    assert "register(ride_type_repair_job(async_session_maker))" in source
    job = repair.ride_type_repair_job(TestSessionLocal)
    assert [job.next_delay() for _ in range(3)] == [1200, 3600, 3600]


# -- The power-meter corrections ----------------------------------------------


@pytest.mark.asyncio
async def test_a_mountain_bike_entry_now_applies_once(monkeypatch):
    user_id = await _athlete("type-mtb@example.com")
    await _ride(user_id, "i10")
    await _correct(user_id, pc.RIDE_KIND_MOUNTAIN_BIKE)
    before = (await _rows(user_id))["i10"]
    assert before.power_correction is None

    await _run(monkeypatch, _Provider([_listed("i10")]))

    row = (await _rows(user_id))["i10"]
    assert (row.normalized_power_w, row.avg_power_w) == (200, 169)
    assert row.power_correction["raw"]["normalized_power_w"] == 236
    assert row.power_correction["raw"]["avg_power_w"] == 200
    assert row.tss == compute_ride_tss(3600, 236 / 1.18, FTP)
    assert before.ctl_after is None and row.ctl_after > 0  # the chain was replayed
    # Applied again, and by another run, it stays.
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        assert await power_correction.apply_power_corrections(db, user) == 0


@pytest.mark.asyncio
async def test_an_other_bike_entry_is_undone_from_what_was_measured(monkeypatch):
    user_id = await _athlete("type-undo@example.com")
    await _ride(user_id, "i10")
    await _correct(user_id, pc.RIDE_KIND_OTHER_BIKE)
    assert (await _rows(user_id))["i10"].normalized_power_w == 200

    await _run(monkeypatch, _Provider([_listed("i10")]))

    row = (await _rows(user_id))["i10"]
    assert (row.normalized_power_w, row.avg_power_w) == (236, 200)
    assert row.power_correction is None
    assert row.tss == compute_ride_tss(3600, 236, FTP)


@pytest.mark.asyncio
async def test_a_correction_that_stays_holds_the_repaired_average_once(monkeypatch):
    user_id = await _athlete("type-stay@example.com")
    await _ride(user_id, "i10")
    await _correct(user_id, pc.RIDE_KIND_OTHER_BIKE)

    await _run(monkeypatch, _Provider([_listed("i10", "GravelRide")]))

    row = (await _rows(user_id))["i10"]
    assert (row.sport_type, row.normalized_power_w) == ("GravelRide", 200)
    assert row.avg_power_w == 169  # 200 / 1.18
    assert row.power_correction["raw"]["avg_power_w"] == 200
    async with TestSessionLocal() as db:
        for entry in await crud.list_power_meter_corrections(db, user_id):
            await db.delete(entry)
        await db.flush()
        user = await crud.get_user_by_id(db, user_id)
        await power_correction.apply_power_corrections(db, user)
        await db.commit()
    row = (await _rows(user_id))["i10"]
    assert (row.normalized_power_w, row.avg_power_w) == (236, 200)


@pytest.mark.asyncio
async def test_what_follows_a_changed_load_runs_once_per_batch(monkeypatch):
    user_id = await _athlete("type-batch@example.com")
    for age in (1, 2, 3, 120):
        await _ride(user_id, f"i{age}", age)
    await _correct(user_id, pc.RIDE_KIND_MOUNTAIN_BIKE)
    calls: list[str] = []
    replay = metrics_service.replay_load_chain

    def counted_replay(rows):
        calls.append("chain")
        return replay(rows)

    async def counted_model(*_args, **_kwargs):
        calls.append("ftp")

    monkeypatch.setattr(metrics_service, "replay_load_chain", counted_replay)
    monkeypatch.setattr(
        athlete_model_inference, "refresh_performance_model", counted_model
    )

    result = await _run(
        monkeypatch, _Provider([_listed(f"i{age}") for age in (1, 2, 3, 120)])
    )

    assert result.repaired == 4
    assert calls == ["chain", "ftp"]


# -- The athlete notices nothing but the figures -------------------------------


@pytest.mark.asyncio
async def test_the_repair_leaves_every_text_and_message_as_it_was(monkeypatch):
    user_id = await _athlete("type-quiet@example.com")
    await _ride(user_id, "i10")
    await _correct(user_id, pc.RIDE_KIND_MOUNTAIN_BIKE)
    texts = dict(
        notes="Notes.",
        last_ride_feedback="Good ride.",
        login_summary="Six weeks in.",
        training_status_label="On track",
        training_status_tone="good",
        training_status_rationale="Because.",
    )
    async with TestSessionLocal() as db:
        db.add(
            models.RiderAssessment(user_id=user_id, rider_type="allrounder", **texts)
        )
        row = await db.scalar(
            select(models.RideMetric).where(models.RideMetric.user_id == user_id)
        )
        row.coach_note = "Well done."
        await db.commit()

    result = await _run(monkeypatch, _Provider([_listed("i10")]))

    assert result.repaired == 1
    row = (await _rows(user_id))["i10"]
    # The newest ride's load did change, which would normally rewrite them.
    assert row.power_correction is not None
    assert (row.coach_note, row.coach_reviewed_at) == ("Well done.", None)
    async with TestSessionLocal() as db:
        assessment = await crud.get_rider_assessment(db, user_id)
        assert {key: getattr(assessment, key) for key in texts} == texts
        messages = await db.scalar(
            select(func.count())
            .select_from(models.ChatMessage)
            .where(models.ChatMessage.user_id == user_id)
        )
        assert messages == 0
        assert (await crud.get_training_plan(db, user_id)).plan == []


@pytest.mark.asyncio
async def test_a_corrected_rides_own_average_is_kept(monkeypatch):
    user_id = await _athlete("type-own-average@example.com")
    await _ride(user_id, "i10", avg_power_w=190)
    await _correct(user_id, pc.RIDE_KIND_OTHER_BIKE)
    await _run(monkeypatch, _Provider([_listed("i10", "GravelRide")]))
    row = (await _rows(user_id))["i10"]
    assert row.power_correction["raw"]["avg_power_w"] == 190
    assert row.avg_power_w == 161  # 190 / 1.18


@pytest.mark.asyncio
async def test_a_second_request_on_one_day_costs_no_second_attempt(monkeypatch):
    user_id = await _athlete("type-same-day@example.com")
    await _ride(user_id, "i10", 1)
    await _run(monkeypatch, _Provider([]))
    # A ride that turns up later that day has its window listed again.
    await _ride(user_id, "i11", 0)
    provider = _Provider([_listed("i11")])
    await _run(monkeypatch, provider)
    assert len(provider.asked) == 1
    rows = await _rows(user_id)
    assert rows["i11"].sport_type == "MountainBikeRide"
    assert rows["i10"].source_metadata[repair.ATTEMPTS_KEY] == 1


@pytest.mark.asyncio
async def test_a_rejected_key_costs_no_attempt_so_a_new_key_still_repairs(monkeypatch):
    user_id = await _athlete("type-rekey@example.com")
    await _ride(user_id, "i10")
    rejected = _Provider(IntervalsAuthError("rejected"))
    for day in range(5):
        await _run(monkeypatch, rejected, now=NOW + timedelta(days=day))
    assert len(rejected.asked) == 5
    later = NOW + timedelta(days=6)
    result = await _run(monkeypatch, _Provider([_listed("i10")]), now=later)
    assert result.repaired == 1


@pytest.mark.asyncio
async def test_an_unreadable_answer_is_given_up_and_stops_nobody_else(monkeypatch):
    ids = sorted(
        [
            await _athlete("type-odd-a@example.com"),
            await _athlete("type-odd-b@example.com"),
        ]
    )
    for user_id in ids:
        await _ride(user_id, "i10")
    provider = _Provider(ValueError("no JSON"), [_listed("i10")])
    result = await _run(monkeypatch, provider)
    assert (result.repaired, result.provider_unavailable) == (1, False)
    broken = _Provider(ValueError("no JSON"))
    for day in range(1, 5):
        await _run(monkeypatch, broken, now=NOW + timedelta(days=day))
    row = (await _rows(ids[0]))["i10"]
    assert row.source_metadata[repair.REPAIR_KEY] == repair.GAVE_UP
    assert len(broken.asked) == 2  # with the first run's, three days


@pytest.mark.asyncio
async def test_an_outage_of_one_athlete_holds_the_next_up_for_one_run(monkeypatch):
    ids = sorted(
        [
            await _athlete("type-out-a@example.com"),
            await _athlete("type-out-b@example.com"),
        ]
    )
    for user_id in ids:
        await _ride(user_id, "i10")
    down = IntervalsAPIError("x", status_code=503)
    first = await _run(monkeypatch, _Provider(down))
    assert first.provider_unavailable and first.repaired == 0
    provider = _Provider([_listed("i10")])
    second = await _run(monkeypatch, provider, now=NOW + timedelta(minutes=1))
    assert (len(provider.asked), second.repaired) == (1, 1)
    assert (await _rows(ids[1]))["i10"].sport_type == "MountainBikeRide"
