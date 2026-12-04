"""thumbs up or down on a coach reply or a planned day

The owner, 2026-12-04: "this is wrong" under every reply implied that something
was wrong. It becomes a thumbs up and a thumbs down. Both are kept in
``wrong_flags``: ``verdict`` says which, and every row before this is a
thumbs down.

Revision ID: 20261204_000001
Revises: 20261128_000001
Create Date: 2026-12-04 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261204_000001"
down_revision = "20261128_000001"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns("wrong_flags")}


def upgrade() -> None:
    if "verdict" not in _columns():
        op.add_column(
            "wrong_flags",
            sa.Column("verdict", sa.String(8), nullable=False, server_default="wrong"),
        )


def downgrade() -> None:
    if "verdict" in _columns():
        with op.batch_alter_table("wrong_flags") as batch:
            batch.drop_column("verdict")
