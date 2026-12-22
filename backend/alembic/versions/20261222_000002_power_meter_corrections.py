"""power-meter corrections, and the measured figures of the rides they cover

ai-trainer-ops#399. A power meter can read wrong for a period. The athlete
enters the period, the kind of ride and the deviation in
``power_meter_corrections``; each ride it covers keeps what the meter measured
in ``ride_metrics.power_correction`` while its power columns take the corrected
figures. Existing rides have no correction: NULL, nothing to backfill.

Delete the corrections in the app before a downgrade: the downgrade drops the
measured figures, and the rides keep the corrected ones.

Revision ID: 20261222_000002
Revises: 20261222_000001
Create Date: 2026-12-22 00:00:02
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261222_000002"
down_revision = "20261222_000001"
branch_labels = None
depends_on = None

TABLE = "power_meter_corrections"
INDEX = "ix_power_meter_corrections_user_id"


def _tables() -> set[str]:
    return set(sa_inspect(op.get_bind()).get_table_names())


def _ride_columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns("ride_metrics")}


def upgrade() -> None:
    if TABLE not in _tables():
        op.create_table(
            TABLE,
            sa.Column("id", sa.String(length=36), primary_key=True),
            sa.Column(
                "user_id",
                sa.String(length=36),
                sa.ForeignKey("users.id"),
                nullable=False,
            ),
            sa.Column("ride_kind", sa.String(length=20), nullable=False),
            sa.Column("start_date", sa.String(length=10), nullable=True),
            sa.Column("end_date", sa.String(length=10), nullable=False),
            sa.Column("deviation_pct", sa.Float(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(INDEX, TABLE, ["user_id"])
    if "power_correction" not in _ride_columns():
        with op.batch_alter_table("ride_metrics") as batch_op:
            batch_op.add_column(sa.Column("power_correction", sa.JSON(), nullable=True))


def downgrade() -> None:
    if "power_correction" in _ride_columns():
        with op.batch_alter_table("ride_metrics") as batch_op:
            batch_op.drop_column("power_correction")
    if TABLE in _tables():
        op.drop_index(INDEX, table_name=TABLE)
        op.drop_table(TABLE)
