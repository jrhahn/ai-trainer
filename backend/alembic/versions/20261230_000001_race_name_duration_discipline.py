"""a race has a name, a discipline and a duration, and may have no distance

ai-trainer-ops#429. A race over a fixed time ("6 h race") has no distance, and
the plan writer was never told what kind of race it is. The distance and the
climb become nullable; the name, the duration, whether the race is over that
time, and the discipline are new. Races on record keep their values: no name, no
duration, no discipline, not over a fixed time.

The version running while this is applied inserts none of the new columns, so
``fixed_time`` has a default in the database.

Revision ID: 20261230_000001
Revises: 20261223_000002
Create Date: 2026-12-30 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261230_000001"
down_revision = "20261223_000002"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("race_events")}


def upgrade() -> None:
    present = _columns()
    new = [
        sa.Column("name", sa.String(length=120), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column(
            "fixed_time", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("discipline", sa.String(length=30), nullable=True),
    ]
    with op.batch_alter_table("race_events") as batch_op:
        for column in new:
            if column.name not in present:
                batch_op.add_column(column)
        batch_op.alter_column("distance_km", existing_type=sa.Float(), nullable=True)
        batch_op.alter_column("elevation_m", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    present = _columns()
    # The old columns cannot be empty. 0 is what the old version can hold.
    op.execute("UPDATE race_events SET distance_km = 0 WHERE distance_km IS NULL")
    op.execute("UPDATE race_events SET elevation_m = 0 WHERE elevation_m IS NULL")
    with op.batch_alter_table("race_events") as batch_op:
        batch_op.alter_column("elevation_m", existing_type=sa.Integer(), nullable=False)
        batch_op.alter_column("distance_km", existing_type=sa.Float(), nullable=False)
        for name in ("discipline", "fixed_time", "duration_minutes", "name"):
            if name in present:
                batch_op.drop_column(name)
