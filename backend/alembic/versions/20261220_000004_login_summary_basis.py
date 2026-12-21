"""keep the login summary with the inputs it was written from

ai-trainer-ops#391 (C14). The dashboard summary was cleared by every upstream
notification and written anew by the model on the next load, also when its
inputs had not changed. Three nullable columns keep the last summary, a digest
of its inputs and the athlete's day it was written on, so the same inputs get
the same text back without a model call. Existing rows start empty: their next
summary is written as before and kept from then on.

Revision ID: 20261220_000004
Revises: 20261220_000003
Create Date: 2026-12-20 00:00:04
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261220_000004"
down_revision = "20261220_000003"
branch_labels = None
depends_on = None

_TABLE = "rider_assessments"
_COLUMNS = (
    ("login_summary_kept", sa.Text()),
    ("login_summary_basis", sa.String(length=64)),
    ("login_summary_day", sa.Date()),
)


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    present = _columns()
    for name, kind in _COLUMNS:
        if name not in present:
            op.add_column(_TABLE, sa.Column(name, kind, nullable=True))


def downgrade() -> None:
    present = _columns()
    for name, _kind in reversed(_COLUMNS):
        if name in present:
            op.drop_column(_TABLE, name)
