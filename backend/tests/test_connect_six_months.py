"""Connecting intervals.icu imports six months of rides.

With six weeks the fitness value started from zero at the window's edge and
stayed at two thirds of what it should be: a trained athlete read as untrained
and very tired in the first weeks.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import date, timedelta

import httpx
import pytest
from sqlalchemy import delete, select

import crud
import models
from routers import intervals as intervals_router
from services import (
    activity_sync,
    ai_service,
    coach_summary,
    history_review,
    import_jobs,
    intervals_service,
    opening_message,
    plan_generation,
    plan_inputs,
    ride_ingest,
)
from services.dates import app_today
from services.intervals_service import IntervalsDataUnavailable
from tests.conftest import TestSessionLocal
from tests.test_activity_sync import _create_user

HOUR = {"watts": [200] * 61, "time": list(range(0, 3601, 60))}


class Provider:
    """intervals.icu with a ride every other day for two years, newest first."""

    def __init__(self, monkeypatch) -> None:
        today = app_today()
        self.rides = [
            {
                "id": f"i{n}",
                "name": f"Ride {n}",
                "type": "Ride",
                "start_date_local": f"{today - timedelta(days=n)}T08:00:00",
                "moving_time": 3600,
            }
            for n in range(1, 730, 2)
        ]
        self.fetched: list[str] = []
        self.failures: dict[str, list[BaseException]] = {}
        self.running = self.most_at_once = 0
        monkeypatch.setattr(intervals_router, "fetch_recent_activities", self.listing)
        monkeypatch.setattr(intervals_router, "fetch_activity_detail", self.detail)
        monkeypatch.setattr(intervals_router, "fetch_activity_streams", self.streams)
        monkeypatch.setattr(intervals_router, "FETCH_PAUSE_S", 0)

    async def listing(self, *_args, oldest: date, newest: date):
        return [
            ride
            for ride in self.rides
            if oldest.isoformat() <= ride["start_date_local"][:10] <= newest.isoformat()
        ]

    async def detail(self, _api_key, raw_id):
        self.fetched.append(raw_id)
        self.running += 1
        self.most_at_once = max(self.most_at_once, self.running)
        await asyncio.sleep(0)
        self.running -= 1
        if self.failures.get(raw_id):
            raise self.failures[raw_id].pop(0)
        return {"average_watts": 200}

    async def streams(self, *_args):
        return dict(HOUR)


@pytest.fixture
def provider(monkeypatch):
    intervals_router._intervals_import_progress.clear()
    return Provider(monkeypatch)


async def _import(user_id: str, days: int, **kwargs) -> dict:
    today = app_today()
    await intervals_router.run_intervals_import(
        user_id=user_id,
        api_key="secret",
        athlete_id="0",
        oldest=today - timedelta(days=days),
        newest=today + timedelta(days=1),
        ftp=250,
        **kwargs,
    )
    return intervals_router._intervals_import_progress[user_id]


async def _fitness(user_id: str) -> tuple[float, int]:
    async with TestSessionLocal() as db:
        rows = await crud.get_all_ride_metrics_ordered(db, user_id)
    return rows[-1].ctl_after, len(rows)


@pytest.mark.asyncio
async def test_the_connect_window_gives_the_fitness_of_the_whole_history(provider):
    whole = await _create_user(email="whole@example.com")
    connect = await _create_user(email="connect@example.com")
    six_weeks = await _create_user(email="six-weeks@example.com")

    await _import(whole, 730)
    await _import(connect, intervals_router.CONNECT_IMPORT_DAYS)
    await _import(six_weeks, 42)

    true_ctl, _ = await _fitness(whole)
    ctl, rides = await _fitness(connect)
    assert rides > 90
    assert ctl == pytest.approx(true_ctl, rel=0.03)
    # What the window was before: the reason for this one.
    assert (await _fitness(six_weeks))[0] < 0.7 * true_ctl


@pytest.mark.asyncio
async def test_rides_are_fetched_side_by_side_and_counted(provider):
    user_id = await _create_user(email="parallel@example.com")

    progress = await _import(user_id, 183)

    assert 1 < provider.most_at_once <= intervals_router.IMPORT_PARALLEL
    listed = len(provider.fetched)
    assert listed == len(set(provider.fetched)) > 90
    assert (progress["total"], progress["processed"], progress["imported"]) == (
        listed,
        listed,
        listed,
    )


@pytest.mark.asyncio
async def test_a_passing_failure_is_asked_again(provider):
    user_id = await _create_user(email="again@example.com")
    provider.failures["i5"] = [
        IntervalsDataUnavailable("busy", status_code=429, retry_after=1),
        IntervalsDataUnavailable("down", status_code=503),
    ]

    progress = await _import(user_id, 21)

    assert progress["status"] == "done"
    assert progress["failed_activities"] == []
    assert provider.fetched.count("i5") == 3


@pytest.mark.asyncio
async def test_an_outage_of_one_ride_skips_it_as_before(provider):
    user_id = await _create_user(email="outage@example.com")
    provider.failures["i5"] = [
        IntervalsDataUnavailable("down", status_code=503) for _ in range(3)
    ]

    progress = await _import(user_id, 21)

    assert progress["status"] == "done"
    assert progress["skipped"] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("retry_after", "asked"), [(1, 3), (36_000, 1)])
async def test_a_rate_limit_that_stays_ends_the_import_and_the_next_goes_on(
    provider, monkeypatch, retry_after, asked
):
    """What is stored is not fetched again, and the counts are of the whole."""
    monkeypatch.setattr(intervals_router, "IMPORT_BATCH", 10)
    user_id = await _create_user(email=f"limit-{asked}@example.com")
    # The 15th ride back: the first batch is stored, the second is cut short.
    provider.failures["i29"] = [
        IntervalsDataUnavailable("limit", status_code=429, retry_after=retry_after)
        for _ in range(3)
    ]

    progress = await _import(user_id, 60)

    assert progress["status"] == "error"
    assert progress["error"] == import_jobs.IMPORT_ERRORS["unavailable"]
    assert progress["imported"] == 10
    assert provider.fetched.count("i29") == asked

    provider.failures.clear()
    provider.fetched.clear()
    progress = await _import(user_id, 60)

    assert progress["status"] == "done"
    assert (progress["total"], progress["processed"], progress["imported"]) == (
        30,
        30,
        30,
    )
    assert len(provider.fetched) == 20
    continued = await _fitness(user_id)

    # As one import in one go leaves it, and a finished one fetches all again.
    at_once = await _create_user(email=f"once-{asked}@example.com")
    provider.fetched.clear()
    await _import(at_once, 60)
    assert await _fitness(at_once) == continued
    await _import(at_once, 60)
    assert len(provider.fetched) == 60


@pytest.fixture
def clock(monkeypatch):
    """A clock that only the pace's own sleeps, or the test, move on."""
    now = [100.0]

    async def sleep(seconds):
        now[0] += seconds

    monkeypatch.setattr(intervals_service.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(intervals_service.asyncio, "sleep", sleep)
    return now


@pytest.mark.asyncio
async def test_the_calls_keep_their_distance_and_wait_when_told(clock):
    pace = intervals_service.Pace(calls_per_second=8)
    starts = []
    for _ in range(3):
        await pace.turn()
        starts.append(clock[0])
    assert starts == [100, 100.125, 100.25]

    pace.hold(30)
    await pace.turn()
    assert clock[0] == 130.25


@pytest.mark.asyncio
@pytest.mark.parametrize("stall", [0, 5])
async def test_calls_waiting_through_a_stall_or_a_hold_do_not_start_at_once(
    monkeypatch, stall
):
    """Every waiting call wakes at the same moment; one goes, the others wait on."""
    now, wake = [100.0], asyncio.Event()
    pace = intervals_service.Pace(calls_per_second=8)
    starts: list[float] = []

    async def sleep(_seconds):
        await wake.wait()

    monkeypatch.setattr(intervals_service.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(intervals_service.asyncio, "sleep", sleep)

    async def call():
        await pace.turn()
        starts.append(now[0])

    calls = [asyncio.ensure_future(call()) for _ in range(4)]
    for _ in range(10):
        await _tick()
    assert starts == [100]
    pace.hold(10)
    now[0] += 1
    wake.set()
    wake.clear()
    for _ in range(10):
        await _tick()
    assert starts == [100], "a hold reaches the calls already waiting"
    now[0] += 9 + stall
    while len(starts) < 4:
        before = len(starts)
        wake.set()
        wake.clear()
        for _ in range(10):
            await _tick()
        assert len(starts) == before + 1
        now[0] += 0.125
    await asyncio.gather(*calls)


async def _tick():
    """One pass of the event loop, whatever ``asyncio.sleep`` is patched to."""
    loop = asyncio.get_running_loop()
    done = loop.create_future()
    loop.call_soon(done.set_result, None)
    await done


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "seconds"),
    [({"Retry-After": "7"}, 7), ({}, 1), ({"Retry-After": "soon"}, 1)],
)
async def test_a_refused_call_holds_the_others(monkeypatch, headers, seconds):
    held: list[float] = []
    monkeypatch.setattr(intervals_service.PACE, "hold", held.append)

    async def refuse(*_args, **_kwargs):
        return httpx.Response(429, headers=headers)

    monkeypatch.setattr(httpx.AsyncClient, "get", refuse)
    with pytest.raises(IntervalsDataUnavailable) as caught:
        await intervals_service.fetch_activity_detail("key", "i1")

    assert caught.value.retry_after == seconds
    assert held == [seconds]


async def _state(user_id: str, *, plan: bool, onboarded: bool) -> None:
    async with TestSessionLocal() as db:
        user = await db.get(models.User, user_id)
        user.is_onboarded = onboarded
        await db.execute(
            delete(models.TrainingPlan).where(models.TrainingPlan.user_id == user_id)
        )
        if plan:
            await crud.upsert_training_plan(
                db, user_id, [{"date": app_today().isoformat(), "workoutType": "rest"}]
            )
        await db.commit()


@pytest.mark.asyncio
async def test_the_rebuild_waits_for_the_first_plan_and_message(monkeypatch):
    """An import that ends while the first plan is written rebuilds it after
    the onboarding, instead of finding no plan and leaving the partial one."""
    user_id = await _create_user(email="waits@example.com")
    await _state(user_id, plan=False, onboarded=False)
    monkeypatch.setattr(plan_generation, "_generating", Counter([user_id]))
    looks = 0

    async def sleep(_seconds):
        nonlocal looks
        looks += 1
        if looks == 3:
            plan_generation._generating.clear()
            await _state(user_id, plan=True, onboarded=False)
        if looks == 5:
            await _state(user_id, plan=True, onboarded=True)

    monkeypatch.setattr(history_review.asyncio, "sleep", sleep)
    await history_review.let_onboarding_finish(TestSessionLocal, user_id)
    assert looks == 5


@pytest.mark.asyncio
async def test_with_no_plan_on_the_way_there_is_nothing_to_wait_for(monkeypatch):
    user_id = await _create_user(email="nothing@example.com")
    await _state(user_id, plan=False, onboarded=False)
    looks = 0

    async def sleep(_seconds):
        nonlocal looks
        looks += 1

    monkeypatch.setattr(history_review.asyncio, "sleep", sleep)
    await history_review.let_onboarding_finish(TestSessionLocal, user_id)
    assert looks == 1


@pytest.mark.asyncio
async def test_an_onboarding_left_open_does_not_hold_the_import_for_ever(monkeypatch):
    user_id = await _create_user(email="left@example.com")
    await _state(user_id, plan=True, onboarded=False)
    monkeypatch.setattr(history_review, "ONBOARDING_WAIT_S", 0.05)
    monkeypatch.setattr(history_review, "ONBOARDING_LOOK_S", 0.01)
    await asyncio.wait_for(
        history_review.let_onboarding_finish(TestSessionLocal, user_id), 5
    )


@pytest.mark.asyncio
async def test_a_generation_is_known_while_it_runs(monkeypatch):
    user = models.User(id="u-generating")
    seen = []

    async def rebuild(*_args, **_kwargs):
        seen.append(plan_generation.is_generating(user.id))
        raise RuntimeError("model down")

    monkeypatch.setattr(plan_generation, "rebuild_plan", rebuild)
    with pytest.raises(RuntimeError):
        await plan_generation.generate_plan_for_user(None, user, None)
    assert seen == [True]
    assert not plan_generation.is_generating(user.id)


@pytest.mark.asyncio
async def test_the_sync_and_the_longer_import_add_no_ride_twice(provider, monkeypatch):
    provider.rides = provider.rides[:110]
    user_id = await _create_user(
        email="twice@example.com",
        intervals=True,
        intervals_cursor=intervals_service.intervals_activity_id("before all"),
    )

    async def listed(*_args, oldest: date, newest: date):
        return await provider.listing(oldest=oldest, newest=newest)

    async def review(*_args, **_kwargs):
        return "ok", []

    monkeypatch.setattr(activity_sync, "fetch_recent_intervals_activities", listed)
    monkeypatch.setattr(
        activity_sync, "fetch_intervals_activity_detail", provider.detail
    )
    monkeypatch.setattr(
        activity_sync, "fetch_intervals_activity_streams", provider.streams
    )
    monkeypatch.setattr(ride_ingest, "review_matched_ride_and_adapt", review)

    async def sync() -> int:
        async with TestSessionLocal() as db:
            user = await crud.get_user_by_id(db, user_id)
            result = await activity_sync.sync_intervals_for_user(db, user)
            await db.commit()
        return result.imported

    assert await sync() == 15
    await _import(user_id, intervals_router.CONNECT_IMPORT_DAYS)
    assert (await _fitness(user_id))[1] == 92
    assert await sync() == 0

    await _import(user_id, 730)

    ctl, rides = await _fitness(user_id)
    assert rides == len(provider.rides)
    at_once = await _create_user(email="at-once@example.com")
    await _import(at_once, 730)
    assert (ctl, rides) == await _fitness(at_once)


# The import ends before, during or after the first plan is written: the plan that
# stands in the end has read every ride, and the chat says once that they are in.


@pytest.fixture
def first_plan(monkeypatch):
    """The plan generation and the narration without a model."""
    plans: list[int] = []

    async def generate(_profile, **_kwargs):
        plans.append(1)
        return _fortnight(60 if len(plans) > 1 else 45)

    async def narrate(*_args, **_kwargs):
        return {"summary": "Your rides are in, and I rebuilt the plan.", "days": []}

    monkeypatch.setattr(ai_service, "generate_training_plan", generate)
    monkeypatch.setattr(coach_summary.ai_service, "summarize_plan_changes", narrate)
    monkeypatch.setattr(history_review, "ONBOARDING_LOOK_S", 0.02)
    return plans


def _fortnight(minutes: int) -> list[dict]:
    return [
        {
            "date": (app_today() + timedelta(days=n)).isoformat(),
            "workoutType": "endurance",
            "title": "Easy ride",
            "description": "Steady.",
            "durationMinutes": minutes,
        }
        for n in (1, 3, 5)
    ]


async def _generate(user_id: str) -> None:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await plan_generation.generate_plan_for_user(db, user, None)
        await db.commit()


async def _finish_onboarding(user_id: str, language: str = "English") -> None:
    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        opening = await opening_message.compose_opening_message(
            db, user, language=language, today=app_today()
        )
        user.is_onboarded = True
        await opening_message.post_opening_message(db, user, opening)
        await db.commit()


async def _chat(user_id: str) -> list[str]:
    async with TestSessionLocal() as db:
        return list(
            await db.scalars(
                select(models.ChatMessage.content)
                .where(models.ChatMessage.user_id == user_id)
                .order_by(models.ChatMessage.timestamp)
            )
        )


async def _plan_read_all(user_id: str) -> bool:
    async with TestSessionLocal() as db:
        row = await crud.get_training_plan(db, user_id)
        return await plan_inputs.read_every_ride(db, row)


IN = opening_message._RIDES_ARE_IN
COMING = opening_message._RIDES_COMING_IN


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["English", "German"])
async def test_an_import_done_before_the_plan_is_told_by_the_opening(
    provider, first_plan, language
):
    user_id = await _create_user(email=f"before-{language}@example.com")
    await _state(user_id, plan=False, onboarded=False)

    progress = await _import(user_id, 30, analyse=True)
    await _generate(user_id)
    await _finish_onboarding(user_id, language)

    assert progress["analysed"] is False
    assert len(first_plan) == 1
    assert await _plan_read_all(user_id)
    [opening] = await _chat(user_id)
    assert IN[language] in opening and COMING[language] not in opening


@pytest.mark.asyncio
async def test_a_plan_written_during_the_import_is_provisional_and_rebuilt_once(
    provider, first_plan, monkeypatch
):
    monkeypatch.setattr(intervals_router, "IMPORT_BATCH", 5)
    user_id = await _create_user(email="during@example.com")
    await _state(user_id, plan=False, onboarded=False)
    stored_some, go_on = asyncio.Event(), asyncio.Event()
    listed_detail = provider.detail

    async def detail(api_key, raw_id):
        # The second batch waits until the test lets it in.
        if len(provider.fetched) >= 5:
            stored_some.set()
            await go_on.wait()
        return await listed_detail(api_key, raw_id)

    monkeypatch.setattr(intervals_router, "fetch_activity_detail", detail)
    importing = asyncio.create_task(_import(user_id, 30, analyse=True))
    await asyncio.wait_for(stored_some.wait(), 20)
    await _generate(user_id)
    await _finish_onboarding(user_id)
    go_on.set()
    progress = await asyncio.wait_for(importing, 30)

    assert progress["analysed"] is True
    assert len(first_plan) == 2
    assert await _plan_read_all(user_id)
    opening, told = await _chat(user_id)
    assert COMING["English"] in opening
    assert told == "Your rides are in, and I rebuilt the plan."


@pytest.mark.asyncio
async def test_rides_stored_while_the_model_writes_are_not_in_the_plan(
    provider, first_plan, monkeypatch
):
    user_id = await _create_user(email="meanwhile@example.com")
    await _import(user_id, 30)
    counted = iter([5])

    async def count(db, user_id):
        # Five when the plan reads them, all of them ever after.
        return next(counted, None) or 15

    monkeypatch.setattr(plan_inputs, "count_rides", count)
    await _generate(user_id)
    assert not await _plan_read_all(user_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("onboarded_before_the_import_ends", [True, False])
async def test_a_rebuild_that_fails_keeps_the_promise_to_write(
    provider, first_plan, monkeypatch, onboarded_before_the_import_ends
):
    ended, onboarded = asyncio.Event(), asyncio.Event()
    wait = history_review.let_onboarding_finish

    async def let_finish(session_maker, user_id):
        ended.set()
        if onboarded_before_the_import_ends:
            await onboarded.wait()
        return await wait(session_maker, user_id)

    monkeypatch.setattr(history_review, "let_onboarding_finish", let_finish)
    user_id = await _create_user(email="fails@example.com")
    await _state(user_id, plan=False, onboarded=False)
    await _generate(user_id)

    async def fail(*_args, **_kwargs):
        raise ai_service.AIResponseFormatError("no JSON")

    monkeypatch.setattr(ai_service, "generate_training_plan", fail)
    importing = asyncio.create_task(_import(user_id, 30, analyse=True))
    await asyncio.wait_for(ended.wait(), 20)
    await _finish_onboarding(user_id, "German")
    onboarded.set()
    progress = await asyncio.wait_for(importing, 30)

    assert progress["status"] == "done" and progress["analysed"] is False
    opening, told = await _chat(user_id)
    assert COMING["German"] in opening
    assert told == history_review.NOT_REBUILT["German"]


@pytest.mark.asyncio
@pytest.mark.parametrize("an_earlier_import_was_promised", [False, True])
async def test_a_failed_rebuild_that_nobody_was_promised_stays_quiet(
    provider, first_plan, monkeypatch, an_earlier_import_was_promised
):
    user_id = await _create_user(email="quiet@example.com")
    if an_earlier_import_was_promised:
        await _state(user_id, plan=True, onboarded=False)
        async with TestSessionLocal() as db:
            job = await import_jobs.start(db, user_id, import_jobs.INTERVALS)
            await db.commit()
            await _finish_onboarding(user_id)
            await import_jobs.record(db, job, status="done", imported=3)
            await db.commit()
        assert COMING["English"] in (await _chat(user_id))[0]
    else:
        await _state(user_id, plan=True, onboarded=True)
    before = await _chat(user_id)

    async def fail(*_args, **_kwargs):
        raise ai_service.AIResponseFormatError("no JSON")

    monkeypatch.setattr(ai_service, "generate_training_plan", fail)
    progress = await _import(user_id, 30, analyse=True)
    assert progress["analysed"] is False
    assert await _chat(user_id) == before


@pytest.mark.asyncio
async def test_a_promised_rebuild_comes_though_the_plan_had_read_every_ride(
    provider, first_plan
):
    # The opening message was written while the import was in its last seconds.
    user_id = await _create_user(email="last-seconds@example.com")
    await _state(user_id, plan=False, onboarded=False)
    await _import(user_id, 30)
    await _generate(user_id)
    async with TestSessionLocal() as db:
        await import_jobs.start(db, user_id, import_jobs.INTERVALS)
        await db.commit()
    await _finish_onboarding(user_id)
    assert await _plan_read_all(user_id)

    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        review = await history_review.rebuild_from_imported_rides(
            db,
            user,
            [{"id": 1, "start_date_local": app_today().isoformat()}],
            timezone_name=None,
            language=None,
            in_onboarding=True,
        )
        await db.commit()

    assert review.analysed is True
    opening, told = await _chat(user_id)
    assert COMING["English"] in opening and "rebuilt" in told


@pytest.mark.asyncio
async def test_an_import_cut_short_promises_nothing(provider, first_plan):
    user_id = await _create_user(email="cut@example.com")
    await _state(user_id, plan=True, onboarded=False)
    async with TestSessionLocal() as db:
        job = await import_jobs.start(db, user_id, import_jobs.INTERVALS)
        await import_jobs.record(db, job, status="error", imported=3)
        await db.commit()
    await _finish_onboarding(user_id)
    [opening] = await _chat(user_id)
    assert IN["English"] not in opening and COMING["English"] not in opening
