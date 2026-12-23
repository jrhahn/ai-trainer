"""an account remembers which rules its stored fitness was computed with

ai-trainer-ops#408. A second session on one day cost a day of decay that never
passed. The rule is corrected, so the stored chain values and the chart's
snapshots of every existing account are out of date. ``load_chain_version`` is 0
for them: ``services.load_chain_replay`` replays each account below the current
version once, after the app has started, and until then the old values stand.

Revision ID: 20261223_000002
Revises: 20261223_000001
Create Date: 2026-12-23 00:00:02
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20261223_000002"
down_revision = "20261223_000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "load_chain_version" not in columns:
        with op.batch_alter_table("users") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "load_chain_version",
                    sa.Integer(),
                    nullable=False,
                    server_default="0",
                )
            )


def downgrade() -> None:
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    if "load_chain_version" in columns:
        with op.batch_alter_table("users") as batch_op:
            batch_op.drop_column("load_chain_version")
