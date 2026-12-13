"""why a coach reply was rewritten, and its affectedUntil, stored with it

ai-trainer-ops#375. The reason a coach reply was written a second time went
only into ``coach_rewrites_total``, which names no athlete, and the reply's
``affectedUntil`` was not kept at all. So one athlete's rewrites could not be
read back. Both are kept beside the reply now, all three columns nullable: a
row from before, or a reply that was not rewritten, holds none.

Revision ID: 20261213_000001
Revises: 20261212_000001
Create Date: 2026-12-13 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261213_000001"
down_revision = "20261212_000001"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("rewrite_reasons", sa.JSON),
    ("affected_until", sa.Date),
    ("draft_affected_until", sa.Date),
)


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns("chat_messages")}


def upgrade() -> None:
    present = _columns()
    for name, type_ in _COLUMNS:
        if name not in present:
            op.add_column("chat_messages", sa.Column(name, type_(), nullable=True))


def downgrade() -> None:
    present = _columns()
    for name, _type in reversed(_COLUMNS):
        if name in present:
            op.drop_column("chat_messages", name)
