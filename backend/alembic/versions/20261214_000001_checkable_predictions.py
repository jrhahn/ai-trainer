"""coach predictions the code can check

ai-trainer-ops#383. A prediction was a sentence, and a second model call
decided whether it came true. A checkable prediction names a metric the app
computes, a comparison, a target value and a due date, and code checks it on
that date; ``actual_value`` keeps what it found. All six columns are nullable
and nothing is backfilled: a row from before is a free-text prediction, keeps
its NULLs, and no hit rate counts it.

Revision ID: 20261214_000001
Revises: 20261213_000001
Create Date: 2026-12-14 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261214_000001"
down_revision = "20261213_000001"
branch_labels = None
depends_on = None

_TABLE = "athlete_predictions"
_COLUMNS = (
    ("metric", lambda: sa.String(40)),
    ("sport", lambda: sa.String(30)),
    ("comparison", lambda: sa.String(20)),
    ("target_value", sa.Float),
    ("due_date", sa.Date),
    ("actual_value", sa.Float),
)


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    present = _columns()
    for name, type_ in _COLUMNS:
        if name not in present:
            op.add_column(_TABLE, sa.Column(name, type_(), nullable=True))


def downgrade() -> None:
    present = _columns()
    for name, _type in reversed(_COLUMNS):
        if name in present:
            op.drop_column(_TABLE, name)
