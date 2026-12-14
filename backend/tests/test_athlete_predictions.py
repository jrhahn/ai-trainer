"""Router tests for prediction management endpoints (#383)."""

from __future__ import annotations

from datetime import date

import pytest

import crud
from tests.conftest import TestSessionLocal

_EMPTY = {"evaluated": 0, "correct": 0, "accuracy": None, "hitRateFrom": 20}


async def _current_user_id(client, auth_headers) -> str:
    response = await client.get("/api/v1/users/me", headers=auth_headers)
    return response.json()["id"]


async def _seed_prediction(user_id: str, **kwargs) -> str:
    kwargs.setdefault("prediction", "The athlete will be fully recovered tomorrow.")
    kwargs.setdefault("expected_outcome", "Resting HR back to baseline.")
    async with TestSessionLocal() as db:
        prediction = await crud.record_athlete_prediction(db, user_id, **kwargs)
        await db.commit()
        return prediction.id


@pytest.mark.asyncio
async def test_list_returns_open_predictions_with_accuracy(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    await _seed_prediction(
        user_id,
        prediction="Fatigue will force an easier week within 10 days.",
        expected_outcome="A drop in weekly TSS.",
        horizon="within 10 days",
        confidence=0.6,
    )

    response = await client.get("/api/v1/users/me/predictions", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    predictions = body["predictions"]
    assert len(predictions) == 1
    assert predictions[0]["expectedOutcome"] == "A drop in weekly TSS."
    assert predictions[0]["status"] == "pending"
    assert body["accuracy"] == _EMPTY


@pytest.mark.asyncio
async def test_mark_correct_reduces_from_open_and_raises_confidence(
    client, auth_headers
):
    user_id = await _current_user_id(client, auth_headers)
    prediction_id = await _seed_prediction(user_id, confidence=0.5)

    response = await client.patch(
        f"/api/v1/users/me/predictions/{prediction_id}",
        headers=auth_headers,
        json={"status": "correct", "actualOutcome": "Recovered as expected."},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "correct"
    assert body["actualOutcome"] == "Recovered as expected."
    assert body["confidence"] == pytest.approx(0.7)

    open_list = await client.get("/api/v1/users/me/predictions", headers=auth_headers)
    assert open_list.json()["predictions"] == []
    # A free-text prediction marked by hand counts towards no hit rate
    # (ai-trainer-ops#383).
    assert open_list.json()["accuracy"] == _EMPTY


@pytest.mark.asyncio
async def test_mark_incorrect_reduces_confidence(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    prediction_id = await _seed_prediction(user_id, confidence=0.5)

    response = await client.patch(
        f"/api/v1/users/me/predictions/{prediction_id}",
        headers=auth_headers,
        json={"status": "incorrect", "actualOutcome": "Still fatigued."},
    )
    assert response.status_code == 200
    assert response.json()["confidence"] == pytest.approx(0.3)

    with_resolved = await client.get(
        "/api/v1/users/me/predictions?includeResolved=true",
        headers=auth_headers,
    )
    body = with_resolved.json()
    assert len(body["predictions"]) == 1
    assert body["accuracy"] == _EMPTY


@pytest.mark.asyncio
async def test_delete_prediction(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    prediction_id = await _seed_prediction(user_id)

    response = await client.delete(
        f"/api/v1/users/me/predictions/{prediction_id}",
        headers=auth_headers,
    )
    assert response.status_code == 204

    missing = await client.delete(
        f"/api/v1/users/me/predictions/{prediction_id}",
        headers=auth_headers,
    )
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_update_missing_prediction_is_404(client, auth_headers):
    response = await client.patch(
        "/api/v1/users/me/predictions/does-not-exist",
        headers=auth_headers,
        json={"status": "correct"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_empty_prediction_edit_is_422(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    prediction_id = await _seed_prediction(user_id)

    response = await client.patch(
        f"/api/v1/users/me/predictions/{prediction_id}",
        headers=auth_headers,
        json={"prediction": "   "},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_export_includes_predictions(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    await _seed_prediction(
        user_id,
        prediction="Power will improve after the recovery block.",
        expected_outcome="Higher 20-minute power on the next test.",
    )

    response = await client.get("/api/v1/users/me/memory-export", headers=auth_headers)
    assert response.status_code == 200
    texts = [p["prediction"] for p in response.json()["predictions"]]
    assert "Power will improve after the recovery block." in texts


# ---------------------------------------------------------------------------
# Checkable predictions (ai-trainer-ops#383)
# ---------------------------------------------------------------------------


async def _seed_checked(
    user_id: str, *, hits: int, misses: int, unverifiable: int = 0
) -> None:
    """Checkable predictions the app has already checked."""
    async with TestSessionLocal() as db:
        outcomes = [True] * hits + [False] * misses + [None] * unverifiable
        for index, correct in enumerate(outcomes):
            row = await crud.record_athlete_prediction(
                db,
                user_id,
                prediction=f"Cycling CTL at least {40 + index}.0 on 2027-01-10",
                expected_outcome="Cycling CTL at least",
                confidence=0.6,
                metric="ctl",
                sport="cycling",
                comparison="at_least",
                target_value=40.0 + index,
                due_date=date(2027, 1, 10),
            )
            await crud.evaluate_athlete_prediction(
                db,
                user_id,
                row.id,
                correct=correct,
                actual_outcome="Cycling CTL was 45.0",
                actual_value=None if correct is None else 45.0,
            )
        await db.commit()


@pytest.mark.asyncio
async def test_no_hit_rate_below_twenty_checked_predictions(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    # 19 checked, plus an unverifiable one and an old free-text hit: still 19.
    await _seed_checked(user_id, hits=12, misses=7, unverifiable=1)
    legacy = await _seed_prediction(user_id)
    await client.patch(
        f"/api/v1/users/me/predictions/{legacy}",
        headers=auth_headers,
        json={"status": "correct"},
    )

    response = await client.get(
        "/api/v1/users/me/predictions?includeResolved=true", headers=auth_headers
    )

    body = response.json()
    assert body["accuracy"] == {
        "evaluated": 19,
        "correct": 12,
        "accuracy": None,
        "hitRateFrom": 20,
    }
    assert len(body["predictions"]) == 21


@pytest.mark.asyncio
async def test_hit_rate_from_twenty_checked_predictions(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    await _seed_checked(user_id, hits=15, misses=5)

    response = await client.get(
        "/api/v1/users/me/predictions?includeResolved=true", headers=auth_headers
    )

    accuracy = response.json()["accuracy"]
    assert accuracy["evaluated"] == 20
    assert accuracy["correct"] == 15
    assert accuracy["accuracy"] == pytest.approx(0.75)


@pytest.mark.asyncio
async def test_a_checkable_prediction_carries_its_fields(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    await _seed_checked(user_id, hits=1, misses=0)

    response = await client.get(
        "/api/v1/users/me/predictions?includeResolved=true", headers=auth_headers
    )

    (prediction,) = response.json()["predictions"]
    assert prediction["metric"] == "ctl"
    assert prediction["sport"] == "cycling"
    assert prediction["comparison"] == "at_least"
    assert prediction["targetValue"] == 40.0
    assert prediction["dueDate"] == "2027-01-10"
    assert prediction["actualValue"] == 45.0
    assert prediction["statedConfidence"] == pytest.approx(0.6)
    assert prediction["status"] == "correct"


@pytest.mark.asyncio
async def test_a_checkable_prediction_takes_no_verdict_by_hand(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    async with TestSessionLocal() as db:
        row = await crud.record_athlete_prediction(
            db,
            user_id,
            prediction="Estimated FTP at least 260 W on 2027-01-10",
            expected_outcome="Estimated FTP at least 260 W on 2027-01-10",
            metric="ftp",
            comparison="at_least",
            target_value=260.0,
            due_date=date(2027, 1, 10),
        )
        await db.commit()
        prediction_id = row.id

    response = await client.patch(
        f"/api/v1/users/me/predictions/{prediction_id}",
        headers=auth_headers,
        json={"status": "correct"},
    )

    assert response.status_code == 422
    listed = await client.get("/api/v1/users/me/predictions", headers=auth_headers)
    assert listed.json()["predictions"][0]["status"] == "pending"


@pytest.mark.asyncio
async def test_unverifiable_is_not_a_verdict_by_hand(client, auth_headers):
    user_id = await _current_user_id(client, auth_headers)
    prediction_id = await _seed_prediction(user_id)

    response = await client.patch(
        f"/api/v1/users/me/predictions/{prediction_id}",
        headers=auth_headers,
        json={"status": "unverifiable"},
    )

    assert response.status_code == 422
