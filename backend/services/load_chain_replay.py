"""Replay the stored fitness of every account once after its rules changed.

A ride stores the CTL, ATL and TSB after it, and the chart stores them again per
ride. When a rule of :mod:`domain.fitness_ledger` changes, both are out of date
for every account (ai-trainer-ops#408: a second session on one day cost a day of
decay that never passed). ``fitness_ledger.LOAD_CHAIN_VERSION`` names the current
rules and ``User.load_chain_version`` those an account's values stand on. This job
replays the accounts behind and raises their version in the same transaction.

**What is written.** The chain values of the rides and of the chart's snapshots,
each from the loads as they stand. No load changes, no feedback is rewritten, the
summary is not cleared, and no provider and no model is asked: nobody asked for
this. A snapshot on a day without a ride has nothing to be computed from and
stays.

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
from domain.fitness_ledger import LOAD_CHAIN_VERSION
from services import metrics_service
from services.scheduler import ScheduledJob

logger = logging.getLogger(__name__)

# Soon after the start: until then new rides continue from the old values.
FIRST_RUN_DELAY_S = 60
RUN_INTERVAL_S = 24 * 60 * 60


@dataclass(slots=True)
class ReplayResult:
    users: int = 0
    failed: int = 0


async def replay_user(db: AsyncSession, user: models.User) -> None:
    """Replay one account's chain and chart; the caller commits."""
    rides = await crud.get_all_ride_metrics_ordered(db, user.id)
    metrics_service.replay_load_chain(rides)
    await metrics_service.refresh_fitness_chart(db, user.id, rides, since="")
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
