"""rescore stored plan-match badges on the gentler curve

ai-trainer-ops#390. A part of a plan-match score no longer loses points within
5 % of its planned window, and past that the deduction eases in instead of
starting at full rate. The score and its label are stored on each matched ride,
while the per-part breakdown the card and the coach read is computed on read
from the current scorer. Left alone, an old ride would show "Solid (85 %)"
above parts that now score 92 and 100.

This rescores every matched ride through the same function every match write
uses (:func:`domain.plan_compliance.score_and_label`), from the ride's own
stored figures and the plan snapshot it was matched to, and writes only the
rows whose score or label changes. An explicit ``label_override`` is a separate
column and stays as it was. There is nothing to restore on a downgrade: the
next match write would rescore the ride on whichever curve is deployed.

Revision ID: 20261220_000002
Revises: 20261220_000001
Create Date: 2026-12-20 00:00:02
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import sqlalchemy as sa

from alembic import op
from domain import plan_compliance

revision = "20261220_000002"
down_revision = "20261220_000001"
branch_labels = None
depends_on = None


def _as_dict(value: object) -> dict | None:
    """The snapshot column reads back as a dict on Postgres, a str on SQLite."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def rescore(bind) -> int:
    """Rescore every matched ride; returns how many rows changed."""
    rows = bind.execute(
        sa.text(
            "SELECT id, duration_seconds, normalized_power_w, avg_power_w, "
            "intensity_factor, tss, avg_heart_rate_bpm, distance_km, "
            "matched_plan_snapshot, match_score, match_label FROM ride_metrics "
            "WHERE matched_plan_snapshot IS NOT NULL"
        )
    ).fetchall()
    changed = 0
    for row in rows:
        snapshot = _as_dict(row.matched_plan_snapshot)
        if snapshot is None:
            continue
        ride = SimpleNamespace(
            duration_seconds=row.duration_seconds,
            normalized_power_w=row.normalized_power_w,
            avg_power_w=row.avg_power_w,
            intensity_factor=row.intensity_factor,
            tss=row.tss,
            avg_heart_rate_bpm=row.avg_heart_rate_bpm,
            distance_km=row.distance_km,
        )
        score, label = plan_compliance.score_and_label(ride, snapshot)
        if (score, label) == (row.match_score, row.match_label):
            continue
        bind.execute(
            sa.text(
                "UPDATE ride_metrics SET match_score = :score, match_label = :label "
                "WHERE id = :id"
            ),
            {"score": score, "label": label, "id": row.id},
        )
        changed += 1
    return changed


def upgrade() -> None:
    rescore(op.get_bind())


def downgrade() -> None:
    """Nothing to undo: the scores are derived, and the old curve is gone."""
