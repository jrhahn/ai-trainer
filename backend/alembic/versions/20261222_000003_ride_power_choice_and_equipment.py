"""a ride's own power correction, and the bike and power meter it was ridden with

ai-trainer-ops#403. ``ride_metrics.power_deviation_choice_pct`` is what the
athlete chose for one ride (0: count it as measured), ``ride_metrics.equipment``
what intervals.icu names as bike, power meter and head unit. Existing rides have
neither: NULL, nothing to backfill.

A downgrade drops the choices. The rides keep their figures and, in
``power_correction``, what was measured; the next change of a period brings them
in line with the periods.

Revision ID: 20261222_000003
Revises: 20261222_000002
Create Date: 2026-12-22 00:00:03
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261222_000003"
down_revision = "20261222_000002"
branch_labels = None
depends_on = None

TABLE = "ride_metrics"


def _missing(name: str) -> bool:
    columns = sa_inspect(op.get_bind()).get_columns(TABLE)
    return name not in {column["name"] for column in columns}


def upgrade() -> None:
    for name, type_ in (
        ("power_deviation_choice_pct", sa.Float()),
        ("equipment", sa.JSON()),
    ):
        if _missing(name):
            with op.batch_alter_table(TABLE) as batch_op:
                batch_op.add_column(sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name in ("equipment", "power_deviation_choice_pct"):
        if not _missing(name):
            with op.batch_alter_table(TABLE) as batch_op:
                batch_op.drop_column(name)
