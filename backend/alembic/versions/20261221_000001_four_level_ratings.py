"""four rating levels in place of thirteen words, and no rating without a plan

ai-trainer-ops#391 U11. A ride's rating is now one of four levels, "As
planned", "Close to plan", "Different from plan" and "Very different", the same
for every kind of session. A ride without a planned session, or without the
figures to compare with it, gets no score and no label at all.

The stored ratings are brought in line here:

- Every ride with a plan snapshot is rescored through the function every match
  write uses (:func:`domain.plan_compliance.score_and_label`), from its own
  stored figures, sport type and match status. A ride without a snapshot keeps
  no score or label.
- ``label_override_auto`` is added: whether the matcher set the override,
  which it recomputes on every pass, or the coach, whose label stays. Since the
  two now speak the same four words, the word alone cannot tell them apart.
- Every override is moved to its nearest level (``plan_compliance.match_level``).
  The matcher's own labels were "OK", "Mismatch", "Additional" and "Too much":
  the first two become "As planned" and "Very different" and stay automatic;
  the last two marked a ride with no planned session and are cleared, as such a
  ride is not rated. An override no level can be found for is cleared too, so
  the computed rating shows.

Nothing to restore on a downgrade but the column: the old words are gone. After
a rollback the stored labels stay on the four levels until the next match write
rates each ride again on the older scorer, and an older frontend shows the four
words as they are; a coach label the matcher had marked automatic loses the
mark and is kept as the coach's.

Revision ID: 20261221_000001
Revises: 20261220_000005
Create Date: 2026-12-21 00:00:01
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import sqlalchemy as sa

from alembic import op
from domain import plan_compliance

revision = "20261221_000001"
down_revision = "20261220_000005"
branch_labels = None
depends_on = None

# The matcher's labels before U11, recomputed on every match pass.
OLD_MATCHER_LABELS = {
    "OK": plan_compliance.AS_PLANNED,
    "Mismatch": plan_compliance.VERY_DIFFERENT,
    "Additional": None,
    "Too much": None,
}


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


def new_override(old: str | None) -> tuple[str | None, bool]:
    """An old override as ``(level, set by the matcher)``."""
    if old is None:
        return None, False
    if old in OLD_MATCHER_LABELS:
        level = OLD_MATCHER_LABELS[old]
        return level, level is not None
    return plan_compliance.match_level(old), False


def rescore(bind) -> int:
    """Rate every ride on the four levels; returns how many rows changed."""
    rows = bind.execute(
        sa.text(
            "SELECT id, duration_seconds, normalized_power_w, avg_power_w, "
            "intensity_factor, tss, avg_heart_rate_bpm, distance_km, sport_type, "
            "plan_match_status, matched_plan_snapshot, match_score, match_label "
            "FROM ride_metrics WHERE matched_plan_snapshot IS NOT NULL "
            "OR match_score IS NOT NULL OR match_label IS NOT NULL"
        )
    ).fetchall()
    changed = 0
    for row in rows:
        snapshot = _as_dict(row.matched_plan_snapshot)
        ride = SimpleNamespace(
            duration_seconds=row.duration_seconds,
            normalized_power_w=row.normalized_power_w,
            avg_power_w=row.avg_power_w,
            intensity_factor=row.intensity_factor,
            tss=row.tss,
            avg_heart_rate_bpm=row.avg_heart_rate_bpm,
            distance_km=row.distance_km,
            sport_type=row.sport_type,
            plan_match_status=row.plan_match_status,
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


def move_overrides(bind) -> int:
    """Put every override on its level; returns how many rows changed."""
    rows = bind.execute(
        sa.text(
            "SELECT id, label_override FROM ride_metrics "
            "WHERE label_override IS NOT NULL"
        )
    ).fetchall()
    for row in rows:
        level, auto = new_override(row.label_override)
        bind.execute(
            sa.text(
                "UPDATE ride_metrics SET label_override = :label, "
                "label_override_auto = :auto WHERE id = :id"
            ),
            {"label": level, "auto": auto, "id": row.id},
        )
    return len(rows)


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("ride_metrics")}
    if "label_override_auto" not in columns:
        with op.batch_alter_table("ride_metrics") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "label_override_auto",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("false"),
                )
            )
    rescore(bind)
    move_overrides(bind)


def downgrade() -> None:
    """Drop the flag; the ratings stay on the four levels (see the docstring)."""
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("ride_metrics")}
    if "label_override_auto" in columns:
        with op.batch_alter_table("ride_metrics") as batch_op:
            batch_op.drop_column("label_override_auto")
