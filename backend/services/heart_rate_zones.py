"""Keeps the athlete's heart-rate zones up to date with their rides
(ai-trainer-ops#449). The rules are in :mod:`domain.heart_rate_zones`.

Read once a night, before a full rebuild and before an analysis, not after every
ride: a zone that moved between two rides of a day would leave the plan on the
screen behind the coach. When the zones moved, the coming sessions move with
them in the same step, whatever moved them: the rides, a new FTP or a new
maximum heart rate.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from domain import heart_rate_zones
from domain.heart_rate_zones import WINDOW_DAYS
from services import plan_pipeline
from services.dates import app_today

logger = logging.getLogger(__name__)

SOURCE = "heart_rate_zones"

# Far above what twelve weeks hold; it bounds the memory of an absurd history.
ROW_LIMIT = 500
MESSAGE_LIMIT = 5000


async def refresh(
    db: AsyncSession,
    user: models.User,
    *,
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> list[dict] | None:
    """Read the rides again and bring the coming sessions to the zones.

    Returns the plan when a session changed, else ``None``. Best-effort: a
    failure leaves the zones and the plan as they were.
    """
    if user.heart_rate_targets_off:
        return None
    today = app_today(now, timezone_name)
    try:
        async with db.begin_nested():
            rows = await crud.get_ride_metrics_history(
                db,
                user.id,
                limit=ROW_LIMIT,
                since=today - timedelta(days=WINDOW_DAYS - 1),
            )
            line = heart_rate_zones.measured_line(
                rows, today, ftp=user.current_ftp, previous=user.heart_rate_line
            )
            if not heart_rate_zones.own_read(line):
                # Once, for what they wrote before the chat kept it: a doctor's
                # limit from last month holds too.
                written = await crud.get_athlete_messages_since(
                    db,
                    user.id,
                    datetime(2000, 1, 1, tzinfo=timezone.utc),
                    limit=MESSAGE_LIMIT,
                )
                line = heart_rate_zones.with_own_stated(
                    line,
                    any(
                        heart_rate_zones.gives_own_heart_rate(text or "")
                        for _at, text in written
                    ),
                )
            if line != user.heart_rate_line:
                user.heart_rate_line = line
                await db.flush()
        async with db.begin_nested():
            plan = await _align_plan(db, user, today, now, timezone_name)
    except Exception:
        logger.warning("Heart-rate zones failed user_id=%s", user.id, exc_info=True)
        return None
    # Every caller asks the model next: not with the plan row locked (C2,
    # ai-trainer-ops#338).
    if plan is not None:
        await plan_pipeline.release_plan_lock(db)
    return plan


async def _align_plan(
    db: AsyncSession,
    user: models.User,
    today: date,
    now: datetime | None,
    timezone_name: str | None,
) -> list[dict] | None:
    row = await crud.get_training_plan(db, user.id)
    plan = row.plan if row is not None else []
    aligned = [
        plan_pipeline.with_zone_heart_rate(day, user)
        # Today is not touched: the athlete has read it (jrhahn/ai-trainer#651).
        # Nor is a day they set.
        if str(day.get("date") or "") > today.isoformat()
        and day.get("source") != plan_pipeline.USER_SOURCE
        and not day.get("completed")
        else day
        for day in plan
    ]
    if aligned == plan:
        return None
    commit = await plan_pipeline.commit_plan(
        db,
        user,
        aligned,
        base_plan=plan,
        source=SOURCE,
        now=now,
        timezone_name=timezone_name,
    )
    return commit.plan if commit.applied_changes else None
