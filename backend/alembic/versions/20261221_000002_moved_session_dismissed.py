"""a ride remembers that the athlete dismissed its moved-session offer

ai-trainer-ops#391 C6. A ride that clearly was a session planned on a nearby day
offers to count it as that session. The offer is worked out when the rides are
read, so only the athlete's "no" needs a column: ``moved_session_dismissed``,
false for every existing ride.

Revision ID: 20261221_000002
Revises: 20261221_000001
Create Date: 2026-12-21 00:00:02
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261221_000002"
down_revision = "20261221_000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("ride_metrics")}
    if "moved_session_dismissed" not in columns:
        with op.batch_alter_table("ride_metrics") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "moved_session_dismissed",
                    sa.Boolean(),
                    nullable=False,
                    server_default=sa.text("false"),
                )
            )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {c["name"] for c in sa.inspect(bind).get_columns("ride_metrics")}
    if "moved_session_dismissed" in columns:
        with op.batch_alter_table("ride_metrics") as batch_op:
            batch_op.drop_column("moved_session_dismissed")
