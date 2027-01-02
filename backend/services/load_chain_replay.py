"""Replay the stored loads and fitness of every account once after a rule changed.

A ride stores the CTL, ATL and TSB after it, and the chart stores them again per
ride. When a rule of :mod:`domain.fitness_ledger` changes, both are out of date
for every account (ai-trainer-ops#408: a second session on one day cost a day of
decay that never passed), and so they are when the ladder of
:mod:`domain.training_load` prices a session differently (ai-trainer-ops#466: a
provider's figure came first, unchecked). ``fitness_ledger.LOAD_CHAIN_VERSION`` names the current
rules and ``User.load_chain_version`` those an account's values stand on. This job
replays the accounts behind and raises their version in the same transaction.

**What is written.** First the loads that were a provider's figure, priced again
from what the row holds (:func:`reprice_provider_load`), with the ride's one-line
summary and plan badge, which quote them. Then the chain values of the rides and
of the chart's snapshots. Nothing the athlete said is touched: what the session
was, the notes, a label on the ride, a power-meter correction. No provider and no
model is asked. The last-ride feedback is rewritten only when the newest ride's
load changed; the login summary is then written again at the next visit, as after
any new ride. A snapshot on a day without a ride has nothing to be computed from
and stays.

**Once, and safely.** Until an account's turn is committed its old values stand.
One that fails keeps them and its version, is logged, and is tried again on the
next run; so is every account a restart cut off. With none behind, a run is one
query.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import crud
import models
from domain import power_correction as pc
from domain import run_model
from domain.activity_identity import power_model_applies
from domain.fitness_ledger import LOAD_CHAIN_VERSION
from domain.ride_summary import build_rule_based_summary
from domain.training_load import (
    LOAD_SOURCE_POWER,
    LOAD_SOURCE_PROVIDER,
    LoadSignals,
    session_load,
)
from services import heart_rate_caution, metrics_service, reported_effort
from services.analysis import compute_ride_tss
from services.scheduler import ScheduledJob

logger = logging.getLogger(__name__)

# Soon after the start: until then new rides continue from the old values.
FIRST_RUN_DELAY_S = 60
RUN_INTERVAL_S = 24 * 60 * 60


@dataclass(slots=True)
class ReplayResult:
    users: int = 0
    failed: int = 0


def _true_normalized_power(row: models.RideMetric) -> float | None:
    """The ride's NP, corrected once where a power-meter correction applies.

    Made from the measured figure, as the correction itself prices the ride
    (``services.power_correction``): the column holds it rounded.
    """
    block = row.power_correction if isinstance(row.power_correction, dict) else {}
    raw = block.get("raw")
    measured = raw.get(pc.RAW_NP) if isinstance(raw, dict) else None
    if measured is not None:
        return pc.true_power(measured, block.get("deviation_pct"))
    return float(row.normalized_power_w) if row.normalized_power_w else None


def reprice_provider_load(
    row: models.RideMetric,
    *,
    ftp: int | None,
    max_heart_rate: int | None,
    resting_heart_rate: int | None,
    threshold_speed_m_s: float | None,
    perceived_effort: int | float | None,
) -> bool:
    """Price a stored session whose load is a provider's figure by today's ladder.

    True when the load came to rest on another source. Power is held against the
    FTP stored with the ride, the one that applied then; ``ftp`` is for a row
    without one. A session the provider's figure is still the best answer for
    keeps it.
    """
    if row.tss_source != LOAD_SOURCE_PROVIDER or row.tss is None:
        return False
    by_power = power_model_applies(row.sport_type)
    np_w = _true_normalized_power(row) if by_power else None
    ftp = row.ftp_used or ftp
    load = session_load(
        LoadSignals(
            sport_type=row.sport_type,
            duration_seconds=row.duration_seconds,
            provider_load=row.tss,
            power_tss=(
                compute_ride_tss(float(row.duration_seconds or 0), np_w, float(ftp))
                if np_w and ftp
                else None
            ),
            power_recorded=by_power
            and (row.avg_power_w is not None or np_w is not None),
            gap_speed_m_s=run_model.mean_gap_speed(row.perf_signals),
            threshold_speed_m_s=threshold_speed_m_s,
            avg_hr_bpm=row.avg_heart_rate_bpm,
            max_heart_rate=max_heart_rate,
            resting_heart_rate=resting_heart_rate,
            perceived_effort=perceived_effort,
        )
    )
    if load is None or load.source == LOAD_SOURCE_PROVIDER:
        return False
    row.tss, row.tss_source = load.tss, load.source
    if load.source == LOAD_SOURCE_POWER:
        row.ftp_used = ftp
        row.intensity_factor = round(np_w / ftp, 3)
    return True


def _rewrite_summary(row: models.RideMetric) -> None:
    """The one-line summary with the row's load and where it came from."""
    if row.summary is None:
        return
    row.summary = build_rule_based_summary(
        row.ride_purpose or row.sport_type or "ride",
        float(row.duration_seconds or 0),
        float(row.normalized_power_w) if row.normalized_power_w else None,
        row.tss,
        pc.summary_intervals(row.summary, None),
        tss_source=row.tss_source,
    )


async def _reprice(
    db: AsyncSession, user: models.User, rides: list[models.RideMetric]
) -> list[models.RideMetric]:
    """Price the provider-priced sessions again; returns those that changed."""
    from_provider = [row for row in rides if row.tss_source == LOAD_SOURCE_PROVIDER]
    if not from_provider:
        return []
    inputs = [
        {"activity_date": row.activity_date, "sport_type": row.sport_type}
        for row in from_provider
    ]
    await reported_effort.annotate_from_logs(db, user.id, inputs)
    signals = dict(
        ftp=metrics_service.get_effective_ftp(user),
        max_heart_rate=heart_rate_caution.analysis_max_heart_rate(
            user.max_heart_rate, user.heart_rate_targets_off
        ),
        resting_heart_rate=user.resting_heart_rate,
        threshold_speed_m_s=run_model.speed_from_pace_seconds(
            await metrics_service.get_effective_threshold_pace(db, user)
        ),
    )
    changed = [
        row
        for row, ride in zip(from_provider, inputs)
        if reprice_provider_load(
            row, perceived_effort=ride.get("_reported_effort"), **signals
        )
    ]
    metrics_service.rescore_compliance_badges(changed)
    # Also where the figure stayed: it no longer reads as a measured one.
    for row in from_provider:
        _rewrite_summary(row)
    return changed


async def replay_user(db: AsyncSession, user: models.User) -> None:
    """Bring one account's loads, chain and chart up to date; the caller commits."""
    rides = await crud.get_all_ride_metrics_ordered(db, user.id)
    changed = await _reprice(db, user, rides)
    metrics_service.replay_load_chain(rides)
    await metrics_service.refresh_fitness_chart(db, user.id, rides, since="")
    if any(row is rides[-1] for row in changed):
        newest = rides[-1]
        ftp = newest.ftp_used or metrics_service.get_effective_ftp(user) or 0
        await metrics_service.refresh_rider_assessment_feedback(
            db, user, newest, int(ftp)
        )
    user.load_chain_version = LOAD_CHAIN_VERSION


async def run_load_chain_replay(
    session_factory: async_sessionmaker[AsyncSession],
) -> ReplayResult:
    """One run over every account whose stored values stand on older rules."""
    result = ReplayResult()
    async with session_factory() as db:
        user_ids = await crud.get_user_ids_behind_load_chain(db, LOAD_CHAIN_VERSION)

    for user_id in user_ids:
        # A transaction per account: one that fails leaves the others' done.
        try:
            async with session_factory() as db:
                user = await crud.get_user_by_id(db, user_id)
                if user is None:
                    continue
                await replay_user(db, user)
                await db.commit()
        except Exception:
            result.failed += 1
            logger.warning("Load chain replay failed user=%s", user_id, exc_info=True)
            continue
        result.users += 1

    if user_ids:
        logger.info(
            "Load chain replay finished version=%s users=%s failed=%s",
            LOAD_CHAIN_VERSION,
            result.users,
            result.failed,
        )
    return result


def load_chain_replay_job(
    session_factory: async_sessionmaker[AsyncSession],
) -> ScheduledJob:
    """The daily job; its first run comes :data:`FIRST_RUN_DELAY_S` after start."""
    started = False

    def next_delay() -> float:
        nonlocal started
        if not started:
            started = True
            return FIRST_RUN_DELAY_S
        return RUN_INTERVAL_S

    async def _run() -> object:
        return await run_load_chain_replay(session_factory)

    return ScheduledJob(name="load-chain-replay", run=_run, next_delay=next_delay)
