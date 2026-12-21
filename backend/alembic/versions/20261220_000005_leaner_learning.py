"""expiry for learned facts and hypotheses, and a cleanup of the stored ones

ai-trainer-ops#391 (C12). Facts and hypotheses get ``expires_at`` and
``retired_reason``. Then the stored learning layer is cleaned by the rules of
:mod:`domain.learning_cleanup`, the same ones every new write follows: junk and
health-derived traits leave, every fact and hypothesis is dated, items whose
date has passed expire, duplicates and contradictions keep one row per item,
and open questions the athlete answered are closed.

Nothing is deleted: a row only changes status, with the reason beside it, so
each step can be undone. A downgrade drops the two columns and leaves the
statuses as they are.

Revision ID: 20261220_000005
Revises: 20261220_000004
Create Date: 2026-12-20 00:00:05
"""

from __future__ import annotations

from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy import inspect as sa_inspect

from alembic import op
from domain import learning_cleanup

revision = "20261220_000005"
down_revision = "20261220_000004"
branch_labels = None
depends_on = None

_NEW_COLUMNS = {
    "athlete_memory_facts": (
        ("expires_at", sa.DateTime(timezone=True)),
        ("retired_reason", sa.String(length=20)),
    ),
    "athlete_hypotheses": (
        ("expires_at", sa.DateTime(timezone=True)),
        ("retired_reason", sa.String(length=20)),
    ),
}

_when = sa.DateTime(timezone=True)

facts = sa.table(
    "athlete_memory_facts",
    sa.column("id", sa.String),
    sa.column("user_id", sa.String),
    sa.column("fact", sa.Text),
    sa.column("kind", sa.String),
    sa.column("category", sa.String),
    sa.column("source_snippet", sa.Text),
    sa.column("status", sa.String),
    sa.column("first_observed_at", _when),
    sa.column("last_confirmed_at", _when),
    sa.column("expires_at", _when),
    sa.column("retired_reason", sa.String),
)
hypotheses = sa.table(
    "athlete_hypotheses",
    sa.column("id", sa.String),
    sa.column("user_id", sa.String),
    sa.column("statement", sa.Text),
    sa.column("category", sa.String),
    sa.column("status", sa.String),
    sa.column("first_proposed_at", _when),
    sa.column("updated_at", _when),
    sa.column("expires_at", _when),
    sa.column("retired_reason", sa.String),
)
questions = sa.table(
    "athlete_open_questions",
    sa.column("id", sa.String),
    sa.column("user_id", sa.String),
    sa.column("question", sa.Text),
    sa.column("status", sa.String),
    sa.column("resolution", sa.Text),
    sa.column("evidence_count", sa.Integer),
    sa.column("first_asked_at", _when),
)
inquiries = sa.table(
    "athlete_inquiries",
    sa.column("user_id", sa.String),
    sa.column("question", sa.Text),
    sa.column("answer", sa.Text),
    sa.column("status", sa.String),
)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa_inspect(op.get_bind()).get_columns(table)}


def _by_user(conn, table, *columns) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for row in conn.execute(sa.select(*columns)).mappings():
        grouped.setdefault(row["user_id"], []).append(dict(row))
    return grouped


def clean(conn, now: datetime | None = None) -> dict[str, int]:
    """Apply the cleanup to every athlete; return how many rows changed, by rule."""
    reference = now or datetime.now(timezone.utc)
    all_facts = _by_user(conn, facts, *facts.c)
    all_hypotheses = _by_user(conn, hypotheses, *hypotheses.c)
    all_questions = _by_user(conn, questions, *questions.c)
    all_inquiries = _by_user(conn, inquiries, *inquiries.c)
    users = set(all_facts) | set(all_hypotheses) | set(all_questions)
    tally: dict[str, int] = {}
    for user_id in sorted(users):
        planned = learning_cleanup.plan(
            facts=all_facts.get(user_id, []),
            hypotheses=all_hypotheses.get(user_id, []),
            questions=all_questions.get(user_id, []),
            inquiries=all_inquiries.get(user_id, []),
            now=reference,
        )
        for table, changes in (
            (facts, planned.facts),
            (hypotheses, planned.hypotheses),
            (questions, planned.questions),
        ):
            for row_id, values in changes.items():
                conn.execute(
                    sa.update(table).where(table.c.id == row_id).values(**values)
                )
        for key, count in planned.counts().items():
            tally[key] = tally.get(key, 0) + count
    return tally


def upgrade() -> None:
    for table, columns in _NEW_COLUMNS.items():
        present = _columns(table)
        for name, kind in columns:
            if name not in present:
                op.add_column(table, sa.Column(name, kind, nullable=True))
    clean(op.get_bind())


def downgrade() -> None:
    for table, columns in _NEW_COLUMNS.items():
        present = _columns(table)
        for name, _kind in reversed(columns):
            if name in present:
                op.drop_column(table, name)
