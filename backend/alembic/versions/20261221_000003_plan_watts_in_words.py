"""bring the watts in the words of stored coming rides in line with their target

ai-trainer-ops#398. The class watts of ai-trainer-ops#391 C1 rewrote a range in
a day's words only where that day already had a ``targetPower`` quoting the
same range. A ride whose writer put its watts in the words alone got the class
target and kept the old figure in its text: the plan showed one range, the
description another, and the coach quoted the plan.

Every write now sets a field's one watt range to the class target
(``domain.power_targets.with_class_target``). The sessions already stored are
brought in line once, here: each coming, open ride is aligned with the new
rule, and a prose field that quotes exactly one range other than the day's
``targetPower`` is set to it (``domain.power_targets.with_words_at_target``).
A field with two ranges or none, a range in a sentence that names a part of
the ride ("die letzten 10 Minuten 200–250 W", a warm-up, sprints, a climb),
an interval session, a past or completed day
and a terrain ride (its watts go on its next write, ai-trainer-ops#391 C3) are
left as they are. Nothing to restore on a downgrade: the words then agree with
the target the athlete is shown.

Revision ID: 20261221_000003
Revises: 20261221_000002
Create Date: 2026-12-21 00:00:03
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import sqlalchemy as sa

import schemas
from alembic import op
from domain import power_targets, ride_terrain

revision = "20261221_000003"
down_revision = "20261221_000002"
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


def _aligned_day(day: dict, ftp: float | None) -> dict:
    if schemas.day_sport(day) != schemas.DEFAULT_PLAN_SPORT:
        return day
    if ride_terrain.is_terrain_day(day):
        return day
    day = power_targets.with_class_target(day, ftp, ride=True)
    return power_targets.with_words_at_target(day)


def aligned_plan(plan: list, ftp: float | None, today: str) -> list:
    """``plan`` with the words of each coming, open ride at its target."""
    return [
        _aligned_day(day, ftp)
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
            "FROM training_plans JOIN users ON users.id = training_plans.user_id"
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
    """Nothing to undo: the words now agree with the target shown."""
