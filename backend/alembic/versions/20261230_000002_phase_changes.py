"""the training phases the app noticed for an athlete

ai-trainer-ops#434. The coach announces a new phase once. A row per change keeps
a rebuild, a moved race or a second nightly run from saying it again.

Revision ID: 20261230_000002
Revises: 20261230_000001
Create Date: 2026-12-30 00:00:02
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261230_000002"
down_revision = "20261230_000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "phase_changes" in sa_inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "phase_changes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("week_start", sa.String(10), nullable=False),
        sa.Column("phase", sa.String(20), nullable=False),
        sa.Column("race_date", sa.String(10), nullable=True),
        sa.Column("announced", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "week_start", name="uq_phase_changes_user_week"),
    )


def downgrade() -> None:
    if "phase_changes" in sa_inspect(op.get_bind()).get_table_names():
        op.drop_table("phase_changes")
