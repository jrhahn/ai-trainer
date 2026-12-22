"""Applying the athlete's power-meter corrections to their rides (ai-trainer-ops#399).

The athlete enters it for a period, or on one ride, where it wins over every
period (ai-trainer-ops#403). Two ways a ride meets a correction:

- on its way in (:func:`prepare_ride_inputs`, called by the ride ingest): the
  ride is priced once as measured, to keep the measured figures, and then at
  true power, so its NP, load, purpose, intervals, summary and power-duration
  envelope are all made from true watts;
- when the athlete creates, edits or deletes a correction, or changes the choice
  on a ride
  (:func:`apply_power_corrections`): each stored ride whose deviation changed
  is derived again from its measured figures, and the steps that follow a
  changed load run as they do elsewhere. The load chain is replayed
  (``metrics_service.replay_load_chain``, the one ledger loop), the badges are
  scored again, the last-ride feedback is rewritten when the newest ride
  changed, the rides node is told (summary, status badge), and the performance
  model, which holds the FTP estimate, is inferred again.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from domain import power_correction as pc
from domain.ride_summary import build_rule_based_summary
from domain.training_load import LOAD_SOURCE_POWER, LOAD_SOURCE_PROVIDER
from services import athlete_model_inference, metrics_service, rides_pipeline
from services.analysis import compute_ride_tss

logger = logging.getLogger(__name__)

# The key a ride input carries once :func:`prepare_ride_inputs` looked at it:
# the block to store on ``RideMetric.power_correction``, or ``None``.
RIDE_INPUT_KEY = "_power_correction"
# The choice the athlete made on the stored ride this input is, if any.
RIDE_CHOICE_KEY = "_power_deviation_choice_pct"


def period_from_row(row: models.PowerMeterCorrection) -> pc.CorrectionPeriod:
    return pc.CorrectionPeriod(
        ride_kind=row.ride_kind,
        start_date=date.fromisoformat(row.start_date) if row.start_date else None,
        end_date=date.fromisoformat(row.end_date),
        deviation_pct=float(row.deviation_pct),
    )


async def load_periods(db: AsyncSession, user_id: str) -> list[pc.CorrectionPeriod]:
    return [
        period_from_row(row)
        for row in await crud.list_power_meter_corrections(db, user_id)
    ]


def stored_block(deviation_pct: float, raw: Mapping[str, Any]) -> dict:
    return {"deviation_pct": float(deviation_pct), "raw": dict(raw)}


# ---------------------------------------------------------------------------
# A ride on its way in
# ---------------------------------------------------------------------------


async def annotate_ride_choices(
    db: AsyncSession, user_id: str, rides: Iterable[dict]
) -> bool:
    """Put the athlete's choice on each ride that is stored already (#403).

    A ride is imported and analysed again, and has to be priced by the choice
    made on the row it will be written to. Returns whether any ride has one.
    """
    rides = list(rides)
    if await crud.has_ride_power_choices(db, user_id):
        for ride in rides:
            if ride.get(RIDE_CHOICE_KEY) is not None:
                continue
            row = await crud.find_stored_ride(db, user_id, ride)
            if row is not None:
                ride[RIDE_CHOICE_KEY] = row.power_deviation_choice_pct
    return any(ride.get(RIDE_CHOICE_KEY) is not None for ride in rides)


def prepare_ride_inputs(
    rides: Iterable[dict],
    periods: list[pc.CorrectionPeriod],
    price_as_measured: Callable[[dict], dict | None],
) -> int:
    """Put the rides a correction covers at true power, in place.

    ``price_as_measured`` prices one ride as it came in; its figures are what
    the meter measured. The ride's watts are then replaced, and the block to
    store on the row is left on the ride under :data:`RIDE_INPUT_KEY`. A ride
    already prepared is left alone, so a ride handed over twice is not
    corrected twice. Returns how many rides were corrected.
    """
    corrected = 0
    for ride in rides:
        if RIDE_INPUT_KEY in ride:
            continue
        ride[RIDE_INPUT_KEY] = None
        deviation = pc.deviation_for(
            periods,
            sport_type=ride.get("sport_type"),
            activity_date=ride.get("activity_date"),
            activity_source=ride.get("activity_source"),
            ride_choice=ride.get(RIDE_CHOICE_KEY),
        )
        if deviation is None or not pc.ride_input_has_power(ride):
            continue
        measured = price_as_measured(ride)
        if measured is None:
            continue
        raw = pc.raw_power_figures(measured)
        if not pc.raw_has_power(raw):
            continue
        ride.update(pc.corrected_ride_input(ride, deviation))
        ride[RIDE_INPUT_KEY] = stored_block(deviation, raw)
        corrected += 1
    return corrected


# ---------------------------------------------------------------------------
# A stored ride
# ---------------------------------------------------------------------------


def _row_figures(row: models.RideMetric) -> dict:
    return {
        "avg_power_w": row.avg_power_w,
        "normalized_power_w": row.normalized_power_w,
        "tss": row.tss,
        "tss_source": row.tss_source,
        "perf_signals": row.perf_signals,
        "summary": row.summary,
    }


def _derive_row(
    row: models.RideMetric,
    raw: Mapping[str, Any],
    deviation_pct: float | None,
    ftp_fallback: int | None,
) -> None:
    """Write the row's power figures from what was measured, at ``deviation_pct``.

    ``None`` writes them as measured. The power load is priced as the FTP
    recalculation prices it (``compute_ride_tss`` against the ride's FTP); a
    provider's load is scaled, since only the provider knows how it priced it.
    A load from heart rate or effort is not about power and stays.
    """
    np_true = (
        pc.true_power(raw[pc.RAW_NP], deviation_pct)
        if raw.get(pc.RAW_NP) is not None
        else None
    )
    row.avg_power_w = pc.true_watts(raw.get(pc.RAW_AVG), deviation_pct)
    row.normalized_power_w = round(np_true) if np_true is not None else None
    row.perf_signals = pc.corrected_signals(row.perf_signals, raw, deviation_pct)

    ftp = row.ftp_used or ftp_fallback
    duration_s = row.duration_seconds or 0
    if np_true is not None and ftp:
        row.intensity_factor = round(np_true / ftp, 3)
    if (
        row.tss_source == LOAD_SOURCE_PROVIDER
        and raw.get(pc.RAW_PROVIDER_TSS) is not None
    ):
        row.tss = pc.corrected_provider_tss(raw[pc.RAW_PROVIDER_TSS], deviation_pct)
    elif row.tss_source in (None, LOAD_SOURCE_POWER) and np_true and ftp:
        tss = compute_ride_tss(float(duration_s), np_true, float(ftp))
        if tss is not None:
            row.tss = tss
            row.tss_source = LOAD_SOURCE_POWER
            row.ftp_used = ftp

    if row.summary is not None or raw.get(pc.RAW_SUMMARY) is not None:
        row.summary = build_rule_based_summary(
            row.ride_purpose or row.sport_type or "ride",
            float(duration_s),
            np_true,
            row.tss,
            pc.summary_intervals(raw.get(pc.RAW_SUMMARY), deviation_pct),
            tss_source=row.tss_source,
        )


def reapply_to_row(
    row: models.RideMetric,
    periods: list[pc.CorrectionPeriod],
    ftp_fallback: int | None,
) -> bool:
    """Bring one stored ride in line with the corrections. True when it changed."""
    stored = row.power_correction if isinstance(row.power_correction, dict) else None
    raw = (
        stored["raw"]
        if stored is not None and isinstance(stored.get("raw"), dict)
        else pc.raw_power_figures(_row_figures(row))
    )
    deviation = (
        pc.deviation_for(
            periods,
            sport_type=row.sport_type,
            activity_date=row.activity_date,
            activity_source=row.activity_source,
            ride_choice=row.power_deviation_choice_pct,
        )
        if pc.raw_has_power(raw)
        else None
    )
    was = stored.get("deviation_pct") if stored is not None else None
    if deviation == was:
        return False
    _derive_row(row, raw, deviation, ftp_fallback)
    row.power_correction = (
        stored_block(deviation, raw) if deviation is not None else None
    )
    return True


async def apply_power_corrections(
    db: AsyncSession, user: models.User, *, quiet: bool = False
) -> int:
    """Derive every stored ride again whose correction changed, and what follows.

    Returns how many rides changed. Called after a correction was created,
    edited or deleted, after the choice on a ride changed, and after stored rides
    were given their real sport type (:mod:`services.ride_type_repair`); the
    caller commits.

    ``quiet`` leaves out the two steps the athlete would notice: the last-ride
    feedback, and the rides node, which clears the summary and the status badge
    so that the next visit has the model write them again. For a repair nobody
    asked for; the figures themselves are derived the same.
    """
    periods = await load_periods(db, user.id)
    all_metrics = await crud.get_all_ride_metrics_ordered(db, user.id)
    ftp = metrics_service.get_effective_ftp(user)
    changed = [row for row in all_metrics if reapply_to_row(row, periods, ftp)]
    if not changed:
        return 0

    metrics_service.rescore_compliance_badges(changed)
    # A changed load invalidates every chain value after it (#713).
    metrics_service.replay_load_chain(all_metrics)
    await db.flush()

    newest = all_metrics[-1]
    if not quiet and any(row is newest for row in changed):
        await metrics_service.refresh_rider_assessment_feedback(
            db, user, newest, int(newest.ftp_used or ftp or 0)
        )
    if not quiet:
        await rides_pipeline.notify_changed(db, user)

    # The FTP estimate is the performance model's, read from the power-duration
    # envelope the rides now carry at true power. Best-effort: the corrected
    # rides stand without it, and the next learning step infers it anyway.
    try:
        async with db.begin_nested():
            await athlete_model_inference.refresh_performance_model(db, user)
    except Exception:  # noqa: BLE001
        logger.warning(
            "Could not refresh the performance model after a power correction "
            "for user %s",
            user.id,
            exc_info=True,
        )
    logger.info(
        "Power corrections derived %s rides again for user %s", len(changed), user.id
    )
    return len(changed)


def intervals_at_true_power(intervals: list[dict], stored: Any) -> list[dict]:
    """A stored ride's provider intervals, corrected when its row is."""
    if not isinstance(stored, Mapping) or stored.get("deviation_pct") is None:
        return intervals
    corrected = pc.corrected_ride_input(
        {"_provider_intervals": intervals}, float(stored["deviation_pct"])
    )
    return corrected.get("_provider_intervals", intervals)
