"""The athlete's power-meter corrections (ai-trainer-ops#399)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import models


async def list_power_meter_corrections(
    db: AsyncSession, user_id: str
) -> list[models.PowerMeterCorrection]:
    """The athlete's corrections, newest period first."""
    result = await db.scalars(
        select(models.PowerMeterCorrection)
        .where(models.PowerMeterCorrection.user_id == user_id)
        .order_by(
            models.PowerMeterCorrection.end_date.desc(),
            models.PowerMeterCorrection.created_at.desc(),
        )
    )
    return list(result)


async def get_power_meter_correction(
    db: AsyncSession, user_id: str, correction_id: str
) -> models.PowerMeterCorrection | None:
    """One of the athlete's corrections, or ``None`` when it is not theirs."""
    return await db.scalar(
        select(models.PowerMeterCorrection).where(
            models.PowerMeterCorrection.user_id == user_id,
            models.PowerMeterCorrection.id == correction_id,
        )
    )


async def create_power_meter_correction(
    db: AsyncSession,
    user_id: str,
    *,
    ride_kind: str,
    start_date: str | None,
    end_date: str,
    deviation_pct: float,
) -> models.PowerMeterCorrection:
    row = models.PowerMeterCorrection(
        user_id=user_id,
        ride_kind=ride_kind,
        start_date=start_date,
        end_date=end_date,
        deviation_pct=deviation_pct,
    )
    db.add(row)
    await db.flush()
    return row


async def delete_power_meter_correction(
    db: AsyncSession, row: models.PowerMeterCorrection
) -> None:
    await db.delete(row)
    await db.flush()
