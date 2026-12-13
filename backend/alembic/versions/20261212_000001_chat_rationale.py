"""the coach's reasons behind a reply, stored with it

ai-trainer-ops#354. A coach reply carries up to three reasons (physiology,
personal context, what it buys the athlete). The "Why this answer?" disclosure
that showed them is gone, and they were never stored, so nothing was left to
evaluate. They are kept beside the reply now, for evaluation only.

Revision ID: 20261212_000001
Revises: 20261204_000001
Create Date: 2026-12-12 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261212_000001"
down_revision = "20261204_000001"
branch_labels = None
depends_on = None


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns("chat_messages")}


def upgrade() -> None:
    if "rationale_json" not in _columns():
        op.add_column(
            "chat_messages",
            sa.Column("rationale_json", sa.JSON(), nullable=True),
        )


def downgrade() -> None:
    if "rationale_json" in _columns():
        op.drop_column("chat_messages", "rationale_json")
