"""The athlete's power-meter corrections, an expert-mode setting (ai-trainer-ops#399).

A period in the settings, or a choice on one ride (ai-trainer-ops#403).

Each create, edit or delete derives the rides it touches again and runs what
follows a changed load; see :mod:`services.power_correction`.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

import auth
import crud
import models
import schemas
from database import get_db
from domain import power_correction as pc
from services import power_correction

router = APIRouter(prefix="/users/me", tags=["users"])

OVERLAP_DETAIL = (
    "This period overlaps another correction for the same kind of ride. "
    "Change that one instead."
)
NOT_FOUND_DETAIL = "No such power meter correction."
NOT_CORRECTABLE_DETAIL = "Only a recorded bike ride with power can be corrected."


def _schema(row: models.PowerMeterCorrection) -> schemas.PowerMeterCorrectionSchema:
    return schemas.PowerMeterCorrectionSchema.model_validate(row, from_attributes=True)


async def _response(
    db: AsyncSession, user: models.User, recomputed: int = 0
) -> schemas.PowerMeterCorrectionsResponse:
    rows = await crud.list_power_meter_corrections(db, user.id)
    return schemas.PowerMeterCorrectionsResponse(
        corrections=[_schema(row) for row in rows], recomputed_rides=recomputed
    )


def _period(body: schemas.PowerMeterCorrectionInput) -> pc.CorrectionPeriod:
    return pc.CorrectionPeriod(
        ride_kind=body.ride_kind,
        start_date=body.start_date,
        end_date=body.end_date,
        deviation_pct=body.deviation_pct,
    )


async def _refuse_overlap(
    db: AsyncSession,
    user: models.User,
    body: schemas.PowerMeterCorrectionInput,
    *,
    except_id: str | None = None,
) -> None:
    wanted = _period(body)
    for row in await crud.list_power_meter_corrections(db, user.id):
        if row.id == except_id:
            continue
        if pc.periods_overlap(wanted, power_correction.period_from_row(row)):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=OVERLAP_DETAIL
            )


@router.get("/power-corrections", response_model=schemas.PowerMeterCorrectionsResponse)
async def list_power_corrections(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.PowerMeterCorrectionsResponse:
    return await _response(db, current_user)


@router.post(
    "/power-corrections",
    response_model=schemas.PowerMeterCorrectionsResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_power_correction(
    body: schemas.PowerMeterCorrectionInput,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.PowerMeterCorrectionsResponse:
    await _refuse_overlap(db, current_user, body)
    await crud.create_power_meter_correction(
        db,
        current_user.id,
        ride_kind=body.ride_kind,
        start_date=body.start_date.isoformat() if body.start_date else None,
        end_date=body.end_date.isoformat(),
        deviation_pct=float(body.deviation_pct),
    )
    recomputed = await power_correction.apply_power_corrections(db, current_user)
    await db.commit()
    return await _response(db, current_user, recomputed)


@router.put(
    "/power-corrections/{correction_id}",
    response_model=schemas.PowerMeterCorrectionsResponse,
)
async def update_power_correction(
    correction_id: str,
    body: schemas.PowerMeterCorrectionInput,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.PowerMeterCorrectionsResponse:
    row = await crud.get_power_meter_correction(db, current_user.id, correction_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL
        )
    await _refuse_overlap(db, current_user, body, except_id=row.id)
    row.ride_kind = body.ride_kind
    row.start_date = body.start_date.isoformat() if body.start_date else None
    row.end_date = body.end_date.isoformat()
    row.deviation_pct = float(body.deviation_pct)
    await db.flush()
    recomputed = await power_correction.apply_power_corrections(db, current_user)
    await db.commit()
    return await _response(db, current_user, recomputed)


@router.delete(
    "/power-corrections/{correction_id}",
    response_model=schemas.PowerMeterCorrectionsResponse,
)
async def delete_power_correction(
    correction_id: str,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.PowerMeterCorrectionsResponse:
    row = await crud.get_power_meter_correction(db, current_user.id, correction_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=NOT_FOUND_DETAIL
        )
    await crud.delete_power_meter_correction(db, row)
    recomputed = await power_correction.apply_power_corrections(db, current_user)
    await db.commit()
    return await _response(db, current_user, recomputed)


@router.put(
    "/ride-power-correction/{strava_activity_id}",
    response_model=schemas.RidePowerCorrectionResponse,
)
async def choose_ride_power_correction(
    strava_activity_id: int,
    body: schemas.RidePowerCorrectionRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.RidePowerCorrectionResponse:
    """Set, change or remove the correction of one ride (ai-trainer-ops#403).

    The choice wins over the periods. The ride is derived again from what was
    measured, and what a changed load means for the rest follows once.
    """
    row = await crud.get_ride_metric_by_identity(
        db, current_user.id, strava_activity_id, body.external_activity_id
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Ride not found"
        )
    # A choice can always be taken back, whatever the ride has become since.
    if body.rule != "period" and not (
        pc.is_metered_bike_ride(row.sport_type, row.activity_source)
        and (row.avg_power_w is not None or row.normalized_power_w is not None)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=NOT_CORRECTABLE_DETAIL
        )
    row.power_deviation_choice_pct = {
        "period": None,
        "ride": body.deviation_pct,
        "off": pc.NOT_CORRECTED,
    }[body.rule]
    await db.flush()
    recomputed = await power_correction.apply_power_corrections(db, current_user)
    await db.commit()
    return schemas.RidePowerCorrectionResponse(
        strava_activity_id=strava_activity_id,
        ride=schemas.RideMetricSchema.model_validate(row, from_attributes=True),
        recomputed_rides=recomputed,
    )
