"""The moved-session offer under a ride, and the move the athlete's tap makes.

ai-trainer-ops#391 C6. The athlete rode Wednesday's session on Tuesday, a rest
day; the ride stayed unmatched and Wednesday kept the session. Now the card
offers to count the ride as Wednesday's session, and only a tap moves it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

import crud
import models
from auth import decode_token
from services.dates import app_today
from tests.conftest import TestSessionLocal

HISTORY = "/api/v1/users/me/ride-metrics-history"


def _iso(offset: int) -> str:
    return (app_today() + timedelta(days=offset)).isoformat()


def _endurance(when: str, title: str = "Endurance ride", minutes: int = 120) -> dict:
    return {
        "date": when,
        "slot": 0,
        "workoutType": "endurance",
        "title": title,
        "description": "Steady",
        "durationMinutes": minutes,
    }


def _rest(when: str) -> dict:
    return {
        "date": when,
        "slot": 0,
        "workoutType": "rest",
        "title": "Rest day",
        "description": "Rest",
        "durationMinutes": 0,
    }


async def _seed(auth_headers, plan: list[dict], rides: list[dict]) -> str:
    user_id = decode_token(auth_headers["Authorization"].split(" ", 1)[1])
    async with TestSessionLocal() as db:
        await crud.upsert_training_plan(db, user_id, plan)
        for ride in rides:
            activity_id = ride.pop("id")
            db.add(
                models.RideMetric(
                    user_id=user_id,
                    strava_activity_id=activity_id,
                    activity_source="strava",
                    external_activity_id=str(activity_id),
                    activity_start_datetime=f"{ride['activity_date']}T08:00:00",
                    activity_name="Ride",
                    sport_type="Ride",
                    tss=80.0,
                    **ride,
                )
            )
        await db.commit()
    return user_id


async def _rides(client, auth_headers) -> dict[int, dict]:
    response = await client.get(HISTORY, headers=auth_headers)
    assert response.status_code == 200
    return {r["stravaActivityId"]: r for r in response.json()["rides"]}


async def _plan(user_id: str) -> dict[str, dict]:
    async with TestSessionLocal() as db:
        row = await crud.get_training_plan(db, user_id)
        return {d["date"]: d for d in row.plan}


def _answer(ride_id: int, from_date: str, accept: bool) -> dict:
    return {
        "fromDate": from_date,
        "fromSlot": 0,
        "accept": accept,
        "externalActivityId": str(ride_id),
    }


@pytest.mark.asyncio
async def test_the_reported_case_offers_the_next_days_session(client, auth_headers):
    yesterday, today = _iso(-1), _iso(0)
    user_id = await _seed(
        auth_headers,
        [_rest(yesterday), _endurance(today)],
        [{"id": 7001, "activity_date": yesterday, "duration_seconds": 7200}],
    )

    ride = (await _rides(client, auth_headers))[7001]

    assert ride["planMatchStatus"] == "unmatched"
    assert ride["movedSessionOffer"] == {
        "fromDate": today,
        "fromSlot": 0,
        "title": "Endurance ride",
        "workoutType": "endurance",
        "level": "As planned",
        "score": 100,
        "swappedTitle": None,
    }
    # Nothing changes without the athlete's tap: reading the rides moved nothing.
    plan = await _plan(user_id)
    assert plan[yesterday]["workoutType"] == "rest"
    assert plan[today]["title"] == "Endurance ride"


@pytest.mark.asyncio
async def test_accepting_moves_the_session_and_rates_the_ride(client, auth_headers):
    yesterday, today = _iso(-1), _iso(0)
    user_id = await _seed(
        auth_headers,
        [_rest(yesterday), _endurance(today)],
        [{"id": 7002, "activity_date": yesterday, "duration_seconds": 7200}],
    )
    await _rides(client, auth_headers)

    response = await client.post(
        "/api/v1/users/me/moved-session/7002",
        headers=auth_headers,
        json=_answer(7002, today, True),
    )

    assert response.status_code == 200
    ride = response.json()["ride"]
    assert ride["planMatchStatus"] == "manual_matched"
    assert ride["matchedPlanDate"] == yesterday
    assert ride["matchedPlanSnapshot"]["title"] == "Endurance ride"
    assert ride["matchLabel"] == "As planned"
    plan = await _plan(user_id)
    assert plan[yesterday]["title"] == "Endurance ride"
    assert plan[yesterday]["completed"] is True
    # The athlete's own change: pinned against the automatic writers.
    assert plan[yesterday]["source"] == "user"
    assert plan[today]["workoutType"] == "rest"
    assert not plan[today].get("completed")

    # The offer is gone once the ride is that session, and stays gone.
    again = (await _rides(client, auth_headers))[7002]
    assert again["movedSessionOffer"] is None
    assert again["planMatchStatus"] == "manual_matched"
    assert again["matchLabel"] == "As planned"

    async with TestSessionLocal() as db:
        history = await crud.list_plan_day_history(db, user_id, limit=50)
    assert {row.source for row in history if row.applied} >= {"moved_session"}


@pytest.mark.asyncio
async def test_a_session_ridden_on_a_day_with_its_own_session_trades_places(
    client, auth_headers
):
    # Yesterday a 45-min tempo was planned; the athlete rode today's two hours
    # instead. The matcher put the ride on the tempo, "Very different".
    yesterday, today = _iso(-1), _iso(0)
    tempo = {**_endurance(yesterday, "Short tempo", 45), "workoutType": "tempo"}
    user_id = await _seed(
        auth_headers,
        [tempo, _endurance(today)],
        [{"id": 7003, "activity_date": yesterday, "duration_seconds": 7200}],
    )

    ride = (await _rides(client, auth_headers))[7003]
    assert ride["planMatchStatus"] == "auto_matched"
    assert ride["matchLabel"] == "Very different"
    assert ride["movedSessionOffer"]["fromDate"] == today
    assert ride["movedSessionOffer"]["swappedTitle"] == "Short tempo"

    response = await client.post(
        "/api/v1/users/me/moved-session/7003",
        headers=auth_headers,
        json=_answer(7003, today, True),
    )
    assert response.status_code == 200
    assert response.json()["ride"]["matchLabel"] == "As planned"
    plan = await _plan(user_id)
    assert plan[yesterday]["title"] == "Endurance ride"
    assert plan[today]["title"] == "Short tempo"
    assert not plan[today].get("completed")


@pytest.mark.asyncio
async def test_a_ride_that_fits_its_own_day_offers_nothing(client, auth_headers):
    yesterday, today = _iso(-1), _iso(0)
    await _seed(
        auth_headers,
        [_endurance(yesterday, "Yesterday's ride"), _endurance(today)],
        [{"id": 7004, "activity_date": yesterday, "duration_seconds": 7200}],
    )
    ride = (await _rides(client, auth_headers))[7004]
    assert ride["planMatchStatus"] == "auto_matched"
    assert ride["movedSessionOffer"] is None


@pytest.mark.asyncio
async def test_a_session_already_ridden_on_its_own_day_is_not_offered(
    client, auth_headers
):
    two_days_ago, yesterday = _iso(-2), _iso(-1)
    await _seed(
        auth_headers,
        [_rest(two_days_ago), _endurance(yesterday)],
        [
            {"id": 7005, "activity_date": two_days_ago, "duration_seconds": 7200},
            {"id": 7006, "activity_date": yesterday, "duration_seconds": 7200},
        ],
    )
    rides = await _rides(client, auth_headers)
    assert rides[7006]["planMatchStatus"] == "auto_matched"
    assert rides[7005]["movedSessionOffer"] is None


@pytest.mark.asyncio
async def test_a_ride_outside_the_dashboards_window_still_counts(
    client, auth_headers, monkeypatch
):
    # The card's window may not hold the ride that took the nearby session;
    # the offer is judged on the rides around its day, as the tap judges it
    # (review of PR #1455).
    two_days_ago, yesterday = _iso(-2), _iso(-1)
    await _seed(
        auth_headers,
        [_rest(two_days_ago), _endurance(yesterday)],
        [
            {"id": 7013, "activity_date": two_days_ago, "duration_seconds": 7200},
            {"id": 7014, "activity_date": yesterday, "duration_seconds": 7200},
        ],
    )
    await _rides(client, auth_headers)  # matches 7014 to yesterday's session
    real_history = crud.get_ride_metrics_history

    async def window_without_7014(db, user_id, limit=60):
        rows = await real_history(db, user_id, limit=limit)
        return [r for r in rows if r.strava_activity_id != 7014]

    monkeypatch.setattr(crud, "get_ride_metrics_history", window_without_7014)
    rides = await _rides(client, auth_headers)
    assert 7014 not in rides
    assert rides[7013]["movedSessionOffer"] is None


@pytest.mark.asyncio
async def test_a_session_ridden_a_day_late_is_offered_too(client, auth_headers):
    # Yesterday's session, not ridden yesterday, ridden today on a rest day.
    yesterday, today = _iso(-1), _iso(0)
    user_id = await _seed(
        auth_headers,
        [_endurance(yesterday), _rest(today)],
        [{"id": 7007, "activity_date": today, "duration_seconds": 7200}],
    )
    ride = (await _rides(client, auth_headers))[7007]
    assert ride["movedSessionOffer"]["fromDate"] == yesterday

    response = await client.post(
        "/api/v1/users/me/moved-session/7007",
        headers=auth_headers,
        json=_answer(7007, yesterday, True),
    )
    assert response.status_code == 200
    plan = await _plan(user_id)
    assert plan[today]["title"] == "Endurance ride"
    assert plan[yesterday]["workoutType"] == "rest"


@pytest.mark.asyncio
async def test_an_old_ride_offers_nothing(client, auth_headers):
    await _seed(
        auth_headers,
        [_rest(_iso(-9)), _endurance(_iso(-8))],
        [{"id": 7008, "activity_date": _iso(-9), "duration_seconds": 7200}],
    )
    assert (await _rides(client, auth_headers))[7008]["movedSessionOffer"] is None


@pytest.mark.asyncio
async def test_dismissing_keeps_the_plan_and_ends_the_offer(client, auth_headers):
    yesterday, today = _iso(-1), _iso(0)
    user_id = await _seed(
        auth_headers,
        [_rest(yesterday), _endurance(today)],
        [{"id": 7009, "activity_date": yesterday, "duration_seconds": 7200}],
    )
    before = await _plan(user_id)

    response = await client.post(
        "/api/v1/users/me/moved-session/7009",
        headers=auth_headers,
        json=_answer(7009, today, False),
    )

    assert response.status_code == 200
    assert response.json()["ride"]["planMatchStatus"] == "unmatched"
    assert await _plan(user_id) == before
    assert (await _rides(client, auth_headers))[7009]["movedSessionOffer"] is None
    async with TestSessionLocal() as db:
        row = await db.scalar(
            select(models.RideMetric).where(
                models.RideMetric.strava_activity_id == 7009
            )
        )
        assert row.moved_session_dismissed is True


@pytest.mark.asyncio
async def test_an_offer_that_no_longer_holds_moves_nothing(client, auth_headers):
    yesterday, today = _iso(-1), _iso(0)
    user_id = await _seed(
        auth_headers,
        [_rest(yesterday), _endurance(today)],
        [{"id": 7010, "activity_date": yesterday, "duration_seconds": 7200}],
    )
    before = await _plan(user_id)

    response = await client.post(
        "/api/v1/users/me/moved-session/7010",
        headers=auth_headers,
        json=_answer(7010, _iso(1), True),
    )

    assert response.status_code == 409
    assert await _plan(user_id) == before


@pytest.mark.asyncio
async def test_an_unknown_ride_is_a_404(client, auth_headers):
    response = await client.post(
        "/api/v1/users/me/moved-session/999",
        headers=auth_headers,
        json=_answer(999, _iso(0), True),
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_move_the_match_cannot_follow_is_rolled_back(
    client, auth_headers, monkeypatch
):
    from services import moved_session

    async def nothing(*_args, **_kwargs):
        return None

    monkeypatch.setattr(moved_session, "resolve_manual_match", nothing)
    yesterday, today = _iso(-1), _iso(0)
    user_id = await _seed(
        auth_headers,
        [_rest(yesterday), _endurance(today)],
        [{"id": 7011, "activity_date": yesterday, "duration_seconds": 7200}],
    )
    before = await _plan(user_id)

    response = await client.post(
        "/api/v1/users/me/moved-session/7011",
        headers=auth_headers,
        json=_answer(7011, today, True),
    )

    assert response.status_code == 409
    assert await _plan(user_id) == before


@pytest.mark.asyncio
async def test_a_caller_that_carries_on_keeps_the_plan_as_it_was(
    client, auth_headers, monkeypatch
):
    # The move and the match are one savepoint: a caller that catches the
    # refusal and commits must not commit half a move.
    from services import moved_session

    async def nothing(*_args, **_kwargs):
        return None

    monkeypatch.setattr(moved_session, "resolve_manual_match", nothing)
    yesterday, today = _iso(-1), _iso(0)
    user_id = await _seed(
        auth_headers,
        [_rest(yesterday), _endurance(today)],
        [{"id": 7012, "activity_date": yesterday, "duration_seconds": 7200}],
    )
    before = await _plan(user_id)

    async with TestSessionLocal() as db:
        user = await db.get(models.User, user_id)
        ride = await crud.get_ride_metric_by_identity(db, user_id, 7012, "7012")
        with pytest.raises(moved_session.OfferGone):
            await moved_session.accept(db, user, ride, from_date=today, from_slot=0)
        await db.commit()

    assert await _plan(user_id) == before
