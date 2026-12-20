"""The athlete model has no weaknesses or risk factors and reads the motivation
model (ai-trainer-ops#391).

The derivation asked for weaknesses and risk factors while the coach is told
never to describe how someone rides as a failing. The lists came back as
judgements the load data did not support. They are gone from the prompt, the
schema, the table and the API, and the derivation now reads what the athlete
enjoys and trains for.
"""

from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

import crud
import models
from schemas import AthleteModelRequest, AthleteModelSchema
from services import ai_service, insight_generation
from services.prompts import derive_athlete_model_system, derive_athlete_model_user
from tests.conftest import TestSessionLocal
from tests.test_insight_generation import _create_user_with_history

_GONE = ("weaknesses", "riskFactors", "risk_factors")

_MOTIVATION = {
    "primary_objective": "enjoy long technical trail rides",
    "primary_objective_source": "user_set",
    "utility_weights": {
        "enjoyment": 0.5,
        "adaptation": 0.2,
        "consistency": 0.15,
        "health": 0.1,
        "race_performance": 0.05,
    },
    "modality_affinity": {"mtb": 0.9, "indoor": 0.1},
}


# ---------------------------------------------------------------------------
# Prompt and schema
# ---------------------------------------------------------------------------


def test_the_derivation_prompt_asks_for_neither_list():
    system = derive_athlete_model_system()
    for name in _GONE:
        assert name not in system
    # The JSON contract the model is held to.
    contract = system[system.index("exactly these keys") :]
    assert '"strengths": [str]' in contract
    # Tendencies are preferences, not failings.
    assert "not a failing" in system
    assert "Do not infer overtraining" in system


def test_the_schemas_and_the_table_have_neither_field():
    for schema in (AthleteModelSchema, AthleteModelRequest):
        fields = set(schema.model_fields)
        aliases = {f.alias for f in schema.model_fields.values()}
        assert not (fields | aliases) & set(_GONE)
    columns = {c.name for c in models.AthleteModel.__table__.columns}
    assert not columns & set(_GONE)


@pytest.mark.asyncio
async def test_the_normaliser_drops_both_lists_from_a_model_reply(monkeypatch):
    async def fake_chat(provider, system, user, *, json_mode, task):
        return json.dumps(
            {
                "strengths": ["climbing"],
                "weaknesses": ["poor adherence"],
                "riskFactors": ["overtraining"],
                "summary": "Climber.",
            }
        )

    monkeypatch.setattr(ai_service, "_chat", fake_chat)
    result = await ai_service.derive_athlete_model("history")

    assert result["strengths"] == ["climbing"]
    assert not set(result) & set(_GONE)
    # What it returns is what the store accepts.
    async with TestSessionLocal() as db:
        user = models.User(email="norm391@example.com", name="N", hashed_password="x")
        db.add(user)
        await db.flush()
        await crud.upsert_athlete_model(db, user.id, **result)


@pytest.mark.asyncio
async def test_the_api_neither_shows_nor_stores_them(client, auth_headers):
    put = await client.put(
        "/api/v1/users/me/athlete-model",
        headers=auth_headers,
        json={
            "strengths": ["climbing"],
            "weaknesses": ["sprint"],
            "riskFactors": ["x"],
        },
    )
    assert put.status_code == 200
    got = await client.get("/api/v1/users/me/athlete-model", headers=auth_headers)
    body = got.json()
    assert body["strengths"] == ["climbing"]
    assert not set(body) & set(_GONE)


# ---------------------------------------------------------------------------
# The motivation model reaches the derivation
# ---------------------------------------------------------------------------


def test_the_user_prompt_carries_objective_weights_and_affinity():
    prompt = derive_athlete_model_user("history", None, _MOTIVATION)

    assert "enjoy long technical trail rides" in prompt
    # Weights highest first, so enjoyment leads.
    assert "weighted toward: enjoyment 0.50, adaptation 0.20" in prompt
    assert "mtb" in prompt and "0.90" in prompt
    assert prompt.index("mtb") < prompt.index("indoor")
    assert prompt.endswith("Return the updated long-term athlete model as specified.")


def test_the_user_prompt_is_unchanged_without_a_motivation_model():
    assert derive_athlete_model_user("history", None, None) == (
        derive_athlete_model_user("history", None)
    )
    assert "weighted toward" not in derive_athlete_model_user("history")


def test_bad_scores_are_skipped_not_fatal():
    prompt = derive_athlete_model_user(
        "history",
        None,
        {
            "utility_weights": {"enjoyment": "lots", "health": 0.0},
            "modality_affinity": "x",
        },
    )
    assert "weighted toward" not in prompt
    assert "way of riding" not in prompt


@pytest.mark.asyncio
async def test_derive_sends_the_motivation_model_to_the_llm(monkeypatch):
    seen: list[str] = []

    async def fake_chat(provider, system, user, *, json_mode, task):
        seen.append(user)
        return "{}"

    monkeypatch.setattr(ai_service, "_chat", fake_chat)
    await ai_service.derive_athlete_model("history", motivation=_MOTIVATION)

    assert "enjoy long technical trail rides" in seen[0]
    assert "enjoyment 0.50" in seen[0]


async def _store_motivation(user_id: str) -> None:
    async with TestSessionLocal() as db:
        await crud.upsert_athlete_motivation_model(
            db, user_id, updates=_MOTIVATION, source="user_set"
        )
        await db.commit()


async def _set_memory(user_id: str, enabled: bool) -> None:
    async with TestSessionLocal() as db:
        user = await db.get(models.User, user_id)
        user.memory_updates_enabled = enabled
        await db.commit()


@pytest.mark.parametrize("memory", [True, False])
@pytest.mark.asyncio
async def test_the_weekly_derivation_reads_the_motivation_model(monkeypatch, memory):
    user_id = await _create_user_with_history(
        email=f"weekly391-{memory}@example.com", activity_count=10
    )
    await _store_motivation(user_id)
    await _set_memory(user_id, memory)
    seen: list[object] = []

    async def fake_generate(metrics_section, *, existing_facts, provider):
        return []

    async def fake_derive(metrics_section, *, current_model, provider, motivation):
        seen.append(motivation)
        return None

    monkeypatch.setattr(
        insight_generation.ai_service, "generate_athlete_insights", fake_generate
    )
    monkeypatch.setattr(
        insight_generation.ai_service, "derive_athlete_model", fake_derive
    )

    await insight_generation.run_insight_generation(
        TestSessionLocal,
        now=datetime(2026, 6, 8, 3, 5, tzinfo=timezone.utc),
        timezone_name="UTC",
    )

    assert len(seen) == 1
    if memory:
        assert seen[0]["primary_objective"] == "enjoy long technical trail rides"
        assert seen[0]["modality_affinity"]["mtb"] == 0.9
    else:
        # Memory off: the objective is not recalled here either.
        assert seen[0] is None


@pytest.mark.asyncio
async def test_no_motivation_row_means_none(monkeypatch):
    user_id = await _create_user_with_history(
        email="none391@example.com", activity_count=1
    )
    async with TestSessionLocal() as db:
        user = await db.get(models.User, user_id)
        assert await insight_generation.derivation_motivation(db, user) is None


@pytest.mark.asyncio
async def test_the_refresh_button_reads_the_motivation_model(
    client, auth_headers, monkeypatch
):
    me = await client.get("/api/v1/users/me", headers=auth_headers)
    await _store_motivation(me.json()["id"])
    seen: list[object] = []

    async def fake_derive(metrics_section, *, current_model, provider, motivation):
        seen.append(motivation)
        return None

    monkeypatch.setattr(ai_service, "derive_athlete_model", fake_derive)
    response = await client.post(
        "/api/v1/ai/refresh-athlete-model", headers=auth_headers
    )

    assert response.status_code == 200
    assert seen[0]["primary_objective"] == "enjoy long technical trail rides"


# ---------------------------------------------------------------------------
# The migration
# ---------------------------------------------------------------------------

MIGRATION_PATH = (
    Path(__file__).parent.parent
    / "alembic"
    / "versions"
    / "20261220_000001_athlete_model_no_weaknesses.py"
)


def _run(engine, direction: str) -> None:
    spec = importlib.util.spec_from_file_location("_no_weaknesses", MIGRATION_PATH)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            getattr(migration, direction)()


def _columns(engine) -> set[str]:
    return {c["name"] for c in sa.inspect(engine).get_columns("athlete_model")}


def test_the_migration_drops_both_columns_and_keeps_the_row(tmp_path):
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'model.db'}")
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE athlete_model (user_id VARCHAR(36) PRIMARY KEY, "
                "strengths JSON NOT NULL, weaknesses JSON NOT NULL, "
                "risk_factors JSON NOT NULL, summary TEXT NOT NULL)"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO athlete_model VALUES ('u1', '[\"climbing\"]', "
                "'[\"poor adherence\"]', '[\"overtraining\"]', 'Climber.')"
            )
        )

    _run(engine, "upgrade")
    _run(engine, "upgrade")  # idempotent

    assert _columns(engine) == {"user_id", "strengths", "summary"}
    with engine.connect() as conn:
        row = conn.execute(
            sa.text("SELECT strengths, summary FROM athlete_model")
        ).one()
    assert json.loads(row[0]) == ["climbing"]
    assert row[1] == "Climber."

    _run(engine, "downgrade")
    _run(engine, "downgrade")  # idempotent

    assert {"weaknesses", "risk_factors"} <= _columns(engine)
    with engine.connect() as conn:
        row = conn.execute(
            sa.text("SELECT weaknesses, risk_factors FROM athlete_model")
        ).one()
    # They come back empty: the judgements are not restored.
    assert [json.loads(value) for value in row] == [[], []]
