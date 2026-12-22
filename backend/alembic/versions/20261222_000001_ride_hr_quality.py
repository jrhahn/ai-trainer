"""add ride_metrics.hr_quality for the Efficiency Factor backfill

Follows ai-trainer-ops#389. The background backfill measures the heart-rate
stream quality of rides analysed before the analysis stored it. Many of those
rides carry no ``perf_signals`` at all, and the performance-model inference
reads any non-empty ``perf_signals`` as a ride with a power envelope, so the
figures get a column of their own. Nullable, no data to move.

Revision ID: 20261222_000001
Revises: 20261221_000003
Create Date: 2026-12-22 00:00:01
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261222_000001"
down_revision = "20261221_000003"
branch_labels = None
depends_on = None

_TABLE = "ride_metrics"
_COLUMN = "hr_quality"


def _columns() -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    if _COLUMN not in _columns():
        op.add_column(_TABLE, sa.Column(_COLUMN, sa.JSON(), nullable=True))


def downgrade() -> None:
    if _COLUMN in _columns():
        op.drop_column(_TABLE, _COLUMN)
