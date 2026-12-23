"""give the fitness snapshots of one day the order of the day's activities

ai-trainer-ops#406. A recalculation stamped every snapshot with midnight of the
ride's day, so on a day with several activities nothing said which one came last,
and a reader could take a value from the middle of the day for the day's end.
New snapshots are stamped a microsecond apart. This does the same once for the
stored ones.

Only ``recorded_at`` changes, by microseconds, so every snapshot stays on its
day and keeps its figures. Which ride a snapshot belongs to is read off its
CTL, ATL and TSB. The chain may have been replayed since the recalculation, which
moves a day's values together, so on a day with as many snapshots as rides the
two sets are compared relative to their means. A snapshot no ride is left for
goes before the others.

Idempotent: a snapshot that shares its timestamp with no other is not looked at.
A downgrade leaves the microseconds; the previous version reads them as well.

Revision ID: 20261223_000001
Revises: 20261222_000003
Create Date: 2026-12-23 00:00:01
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op

revision = "20261223_000001"
down_revision = "20261222_000003"
branch_labels = None
depends_on = None

SNAPSHOTS = sa.table(
    "athlete_metric_snapshots",
    sa.column("id", sa.String()),
    sa.column("user_id", sa.String()),
    sa.column("recorded_at", sa.DateTime(timezone=True)),
    sa.column("source", sa.String()),
    sa.column("ctl", sa.Float()),
    sa.column("atl", sa.Float()),
    sa.column("tsb", sa.Float()),
)
RIDES = sa.table(
    "ride_metrics",
    sa.column("id", sa.String()),
    sa.column("user_id", sa.String()),
    sa.column("activity_date", sa.String()),
    sa.column("activity_start_datetime", sa.String()),
    sa.column("created_at", sa.DateTime(timezone=True)),
    sa.column("ctl_after", sa.Float()),
    sa.column("atl_after", sa.Float()),
    sa.column("tsb_after", sa.Float()),
)

Values = tuple[float, ...]


def _utc_day(recorded_at: datetime) -> str:
    # SQLite reads back the UTC time without its zone.
    if recorded_at.tzinfo is not None:
        recorded_at = recorded_at.astimezone(timezone.utc)
    return recorded_at.date().isoformat()


def _values(*figures: float | None) -> Values:
    return tuple(round(figure or 0.0, 1) for figure in figures)


def _centred(rows: Sequence[Values]) -> list[Values]:
    means = [sum(column) / len(rows) for column in zip(*rows)]
    return [tuple(v - mean for v, mean in zip(row, means)) for row in rows]


def _ride_positions(snapshots: list[Values], rides: list[Values]) -> dict[int, int]:
    """Which ride of the day each snapshot is of, the closest pairs first."""
    if len(snapshots) == len(rides):
        snapshots, rides = _centred(snapshots), _centred(rides)
    pairs = sorted(
        (round(sum((a - b) ** 2 for a, b in zip(snapshot, ride)), 6), i, j)
        for i, snapshot in enumerate(snapshots)
        for j, ride in enumerate(rides)
    )
    position: dict[int, int] = {}
    for _distance, i, j in pairs:
        if i not in position and j not in position.values():
            position[i] = j
    return position


def upgrade() -> None:
    bind = op.get_bind()
    if not {SNAPSHOTS.name, RIDES.name} <= set(sa_inspect(bind).get_table_names()):
        return

    recalculated = SNAPSHOTS.c.source == "manual_recalculate"
    shared = (
        sa.select(SNAPSHOTS.c.user_id, SNAPSHOTS.c.recorded_at)
        .where(recalculated)
        .group_by(SNAPSHOTS.c.user_id, SNAPSHOTS.c.recorded_at)
        .having(sa.func.count() > 1)
        .subquery()
    )
    days = defaultdict(list)
    for row in bind.execute(
        sa.select(SNAPSHOTS)
        .join(
            shared,
            sa.and_(
                SNAPSHOTS.c.user_id == shared.c.user_id,
                SNAPSHOTS.c.recorded_at == shared.c.recorded_at,
            ),
        )
        .where(recalculated)
        .order_by(SNAPSHOTS.c.id)
    ):
        days[row.user_id, row.recorded_at].append(row)

    for (user_id, recorded_at), snapshots in days.items():
        # The order of crud.get_all_ride_metrics_ordered.
        rides = bind.execute(
            sa.select(RIDES)
            .where(
                RIDES.c.user_id == user_id,
                sa.func.substr(RIDES.c.activity_date, 1, 10) == _utc_day(recorded_at),
            )
            .order_by(
                RIDES.c.activity_date,
                RIDES.c.activity_start_datetime.asc().nulls_first(),
                RIDES.c.created_at,
                RIDES.c.id,
            )
        ).all()
        position = _ride_positions(
            [_values(s.ctl, s.atl, s.tsb) for s in snapshots],
            [_values(r.ctl_after, r.atl_after, r.tsb_after) for r in rides],
        )
        in_order = sorted(
            range(len(snapshots)), key=lambda index: position.get(index, -1)
        )
        for microseconds, index in enumerate(in_order):
            bind.execute(
                sa.update(SNAPSHOTS)
                .where(SNAPSHOTS.c.id == snapshots[index].id)
                .values(recorded_at=recorded_at + timedelta(microseconds=microseconds))
            )


def downgrade() -> None:
    pass
