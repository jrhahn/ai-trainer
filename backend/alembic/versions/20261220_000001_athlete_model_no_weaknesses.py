"""the athlete model loses weaknesses and risk factors

ai-trainer-ops#391. The derivation asked for the rider's weaknesses and risk
factors while the coach is told never to describe how someone rides as a
failing. The two lists came back as judgements the load data did not support,
and the coach repeated them. Both columns are dropped, with what they held: a
derived list is not the athlete's own data, and the next regular derivation
rebuilds the model without them. A downgrade brings the columns back empty.

Revision ID: 20261220_000001
Revises: 20261214_000001
Create Date: 2026-12-20 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261220_000001"
down_revision = "20261214_000001"
branch_labels = None
depends_on = None

_TABLE = "athlete_model"
_COLUMNS = ("weaknesses", "risk_factors")


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    present = _columns()
    for name in _COLUMNS:
        if name in present:
            op.drop_column(_TABLE, name)


def downgrade() -> None:
    present = _columns()
    for name in _COLUMNS:
        if name not in present:
            op.add_column(
                _TABLE,
                sa.Column(name, sa.JSON(), nullable=False, server_default="[]"),
            )
