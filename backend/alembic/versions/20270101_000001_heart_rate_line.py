"""what an athlete's rides say about their heart rate at a given power

ai-trainer-ops#449. The heart-rate zones are drawn through this point. NULL until
the rides were read once; the zones are then fixed shares of the maximum.

Revision ID: 20270101_000001
Revises: 20261230_000002
Create Date: 2027-01-01 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20270101_000001"
down_revision = "20261230_000002"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns("users")}


def upgrade() -> None:
    if "heart_rate_line" not in _columns():
        op.add_column("users", sa.Column("heart_rate_line", sa.JSON(), nullable=True))


def downgrade() -> None:
    if "heart_rate_line" in _columns():
        with op.batch_alter_table("users") as batch:
            batch.drop_column("heart_rate_line")
