"""Storing a ride's bike and power meter (ai-trainer-ops#403).

A new ride brings them through the ingest. A stored one gets them from answers
intervals.icu gives anyway: the activity lists the sync, the duration refresh and
the type repair ask for, and the detail the sync fetches to classify a ride.
Nothing here asks the provider, and nothing here logs a value.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from domain.ride_equipment import merged_equipment, reported_equipment
from services.intervals_service import intervals_activity_id

logger = logging.getLogger(__name__)


def fill_row(row: models.RideMetric, activity: Mapping[str, Any]) -> bool:
    """Write what ``activity`` names onto its ride. True when that changed it."""
    reported = reported_equipment(activity)
    if reported is None:
        return False
    equipment = merged_equipment(row.equipment, reported)
    if equipment == row.equipment:
        return False
    row.equipment = equipment
    return True


async def store_listed(
    db: AsyncSession, user_id: str, activities: Iterable[Mapping[str, Any]]
) -> int:
    """Fill the stored rides an intervals.icu list names. Best-effort: how many.

    Compared as floats, so a ride stored under the number a browser rounded is
    found too (#429, ``services.duration_refresh``).
    """
    listed = {
        float(intervals_activity_id(activity["id"])): activity
        for activity in activities
        if activity.get("id") is not None and reported_equipment(activity)
    }
    if not listed:
        return 0
    try:
        async with db.begin_nested():
            changed = sum(
                fill_row(row, listed[float(row.strava_activity_id)])
                for row in await crud.get_all_ride_metrics_ordered(db, user_id)
                if row.activity_source == "intervals"
                and float(row.strava_activity_id) in listed
            )
    except Exception:
        logger.warning(
            "Could not store the equipment of listed rides for user %s",
            user_id,
            exc_info=True,
        )
        return 0
    return changed
