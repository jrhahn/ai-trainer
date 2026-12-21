"""set the watts of stored coming sessions from their class and the profile FTP

ai-trainer-ops#391 C1. A ride's ``targetPower`` is now set by the code from the
session's class (``workoutType``) and the profile FTP, on every plan write
(``domain.power_targets.with_class_target``). The sessions already stored were
written with the model's own watts, which had drifted from the app's zones: an
endurance ride at 135–180 W where the app's zone 2 is 165–225 W.

Left to the next write, each of those days would show up as a change of that
write, and the coach would narrate a dozen target corrections nobody asked
for. So the coming sessions are brought in line once, here, through the same
function every write uses. Only days from today (UTC) on and not completed: a
past day keeps the target the athlete rode to (ai-trainer-ops#315), and its
ride keeps the plan snapshot it was scored against. An athlete without an FTP
has no watts set. Nothing to restore on a downgrade: the next write would set
the same watts again.

Revision ID: 20261220_000003
Revises: 20261220_000002
Create Date: 2026-12-20 00:00:03
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import sqlalchemy as sa

import schemas
from alembic import op
from domain import power_targets

revision = "20261220_000003"
down_revision = "20261220_000002"
branch_labels = None
depends_on = None


def _as_list(value: object) -> list | None:
    """The plan column reads back as a list on Postgres, a str on SQLite."""
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value:
        try:
            parsed = json.loads(value)
        except ValueError:
            return None
        return parsed if isinstance(parsed, list) else None
    return None


def aligned_plan(plan: list, ftp: float | None, today: str) -> list:
    """``plan`` with each coming, open session's watts set from its class."""
    return [
        power_targets.with_class_target(
            day, ftp, ride=schemas.day_sport(day) == schemas.DEFAULT_PLAN_SPORT
        )
        if isinstance(day, dict)
        and str(day.get("date") or "") >= today
        and not day.get("completed")
        else day
        for day in plan
    ]


def align(bind, today: str | None = None) -> int:
    """Align every stored plan; returns how many plans changed."""
    today = today or datetime.now(timezone.utc).date().isoformat()
    rows = bind.execute(
        sa.text(
            "SELECT training_plans.id, training_plans.plan, users.current_ftp "
            "FROM training_plans JOIN users ON users.id = training_plans.user_id "
            "WHERE users.current_ftp IS NOT NULL AND users.current_ftp > 0"
        )
    ).fetchall()
    update = sa.text(
        "UPDATE training_plans SET plan = :plan WHERE id = :id"
    ).bindparams(sa.bindparam("plan", type_=sa.JSON()))
    changed = 0
    for row in rows:
        plan = _as_list(row.plan)
        if plan is None:
            continue
        aligned = aligned_plan(plan, row.current_ftp, today)
        if aligned == plan:
            continue
        bind.execute(update, {"plan": aligned, "id": row.id})
        changed += 1
    return changed


def upgrade() -> None:
    align(op.get_bind())


def downgrade() -> None:
    """Nothing to undo: the next plan write sets the same watts."""
