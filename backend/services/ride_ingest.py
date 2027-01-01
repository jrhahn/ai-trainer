"""One way in for rides, whichever door they arrive through (ai-trainer-ops#248).

The chain that turns fetched activities into stored rides was written out once
per door: the background sync, the activity analysis, a .fit upload and the two
history imports. The copies drifted. #714 (the athlete's logged effort), #716
(the threshold pace), #745 (hand-logged sessions) and #245 (the rides node) each
had to be applied to every copy. The analysis also missed the replay of a late
ride (#278), and it reviewed every matched ride against the plan as it stood
before the first review (#452).

A door now maps what it fetched to ride inputs and hands them to
:func:`ingest_rides`, which runs the steps in one fixed order. The history imports
hand them over a batch at a time, each batch in its own transaction. Which optional
steps a door runs is its :class:`IngestPolicy`. The policies are named below,
next to each other, so the differences between the doors are written down in
one place, and tests/test_ride_ingest_248.py pins them.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from config import settings
from services import (
    heart_rate_caution,
    logged_sessions,
    metrics_service,
    plan_pipeline,
    power_correction,
    reported_effort,
    rides_pipeline,
)
from services.analysis import build_ride_metrics_chain
from domain.fitness_ledger import LoadLedger, ledger_from_metric, ledger_from_row
from services.intervals_service import apply_summary_fallback
from services.learning_pipeline import learn_from_completed_workouts
from services.llm import resolve_user_provider
from services.ride_matching import (
    apply_ride_plan_matches,
    mark_matched_days_completed,
    review_matched_ride_and_adapt,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestPolicy:
    """The optional steps a door runs. Their order is fixed in :func:`ingest_rides`."""

    # When to replay the load chain over every stored ride (#156, #278):
    # "late"   when a ride arrived dated on or before the newest stored one;
    # "always" whenever rides were stored. A chain continued from a stored row is
    #          close to, not the same as, the replay, so a history import that
    #          stores batch after batch replays each one to leave the chain one
    #          import would (#284);
    # "never"  the caller replays: a .fit upload does, once per request.
    replay: str = "late"
    # Rewrite the last-ride feedback the summary reads, when the newest ride
    # changed. The analysis writes that feedback itself.
    refresh_last_ride_feedback: bool = False
    # Mark the plan days the rides matched as completed, which protects them
    # from an automated regenerate.
    complete_matched_days: bool = False
    # Review each matched ride against the plan and adapt it: a model call per ride.
    review: bool = False
    # One continuous-learning step (#388).
    learn: bool = False
    # Price the rides one at a time, carrying the load ledger, so one ride that
    # cannot be priced is skipped instead of sinking a whole history import.
    price_each_ride_alone: bool = False


SYNC = IngestPolicy(
    refresh_last_ride_feedback=True, complete_matched_days=True, review=True, learn=True
)
# The analysis and an upload mark the matched days as the sync does, and learn
# once per request, after the answer has left (learning_pipeline.
# learn_in_own_session): an upload stores file by file, and the step asks the
# model several times (ai-trainer-ops#301).
ANALYSIS = IngestPolicy(complete_matched_days=True, review=True)
FIT_UPLOAD = IngestPolicy(replay="never", complete_matched_days=True)
# The Strava and intervals.icu history imports: months of rides, no model calls.
HISTORY = IngestPolicy(replay="always", price_each_ride_alone=True)


@dataclass
class IngestResult:
    stored: int = 0
    matched: list[models.RideMetric] = field(default_factory=list)
    adapted: int = 0
    # The rides that could not be priced (``price_each_ride_alone``).
    unpriced: list[dict] = field(default_factory=list)


# The version of the rules a stored ride's type was read by, on its
# ``source_metadata``: a ride without the current one is read again by the sync
# (``activity_sync._reclassify_unknown_intervals_rides``, ai-trainer-ops#464).
TYPE_RULES_KEY = "type_rules"
TYPE_RULES = 2


def type_is_checked(row: models.RideMetric) -> bool:
    return (row.source_metadata or {}).get(TYPE_RULES_KEY) == TYPE_RULES


def type_checked(source_metadata: dict | None) -> dict:
    """The ride's ``source_metadata`` with the mark of today's rules."""
    return {**(source_metadata or {}), TYPE_RULES_KEY: TYPE_RULES}


def _price(
    rides: list[dict],
    ftp: float,
    *,
    ledger: LoadLedger,
    ledger_date: str | None,
    one_at_a_time: bool,
    **athlete,
) -> tuple[list[dict], list[dict]]:
    """The rides as priced metrics, and the rides that could not be priced."""
    if not one_at_a_time:
        return build_ride_metrics_chain(
            rides, ftp, initial_ledger=ledger, initial_date=ledger_date, **athlete
        ), []
    metrics: list[dict] = []
    unpriced: list[dict] = []
    for ride in sorted(rides, key=lambda r: r["activity_date"]):
        try:
            chunk = build_ride_metrics_chain(
                [ride], ftp, initial_ledger=ledger, initial_date=ledger_date, **athlete
            )
        except Exception:  # noqa: BLE001 - one bad ride must not sink the import
            logger.warning(
                "Could not price ride %s; skipping it",
                ride.get("strava_activity_id"),
                exc_info=True,
            )
            unpriced.append(ride)
            continue
        if not chunk:
            continue
        metric = chunk[0]
        # The whole per-sport ledger, not one CTL: read back as the next ride's
        # seed, a run's CTL would otherwise feed the following ride (#713).
        ledger = ledger_from_row(
            metric.get("ctl_by_sport"),
            ctl_after=metric.get("ctl_after"),
            atl_after=metric.get("atl_after"),
        )
        ledger_date = metric.get("activity_date")
        metrics.append(metric)
    return metrics, unpriced


def _price_as_measured(ride: dict, ftp: float, athlete: dict) -> dict | None:
    """One ride priced as it came in, for the figures its meter measured (#399)."""
    try:
        priced = build_ride_metrics_chain([ride], ftp, **athlete)
    except Exception:  # noqa: BLE001 - the main pricing reports the ride
        return None
    return priced[0] if priced else None


async def replay_load_chain(db: AsyncSession, user_id: str) -> None:
    """Rewrite every stored ride's fitness and fatigue in date order (#156, #278)."""
    metrics_service.replay_load_chain(
        await crud.get_all_ride_metrics_ordered(db, user_id)
    )
    await db.flush()


async def ingest_rides(
    db: AsyncSession,
    user: models.User,
    rides: list[dict],
    *,
    ftp: float,
    policy: IngestPolicy,
) -> IngestResult:
    """Price and store ``rides``, then run what follows a new ride, in this order:

    1. annotate the rides with the effort the athlete logged for them (#714);
    2. price them into the load chain, seeded from the newest stored ride, with
       the athlete's heart-rate bounds and threshold pace (#579, #716);
    3. fill what a provider's summary has where the streams were missing;
    4. store them;
    5. replay the chain when one arrived late, or always (policy);
    6. reconcile the sessions the athlete logged by hand (#745);
    7. rewrite the last-ride feedback when the newest ride changed (policy);
    8. match them to the plan;
    9. tell the rides node, so the summary and the badge go stale (#245);
    10. mark the matched days completed (policy, best-effort);
    11. review each matched ride and adapt the plan (policy);
    12. run one learning step (policy).
    """
    if not rides:
        return IngestResult()

    await reported_effort.annotate_from_logs(db, user.id, rides)

    athlete = dict(
        max_heart_rate=heart_rate_caution.analysis_max_heart_rate(
            user.max_heart_rate, user.heart_rate_targets_off
        ),
        resting_heart_rate=user.resting_heart_rate,
        threshold_pace_seconds_per_km=await metrics_service.get_effective_threshold_pace(
            db, user
        ),
    )

    # A ride a power-meter correction covers is priced at true power, after its
    # measured figures were kept (ai-trainer-ops#399). The ride's watts are
    # replaced in place, so what reads the rides after the ingest (the history
    # import's FTP estimate, the review of a matched ride) reads them corrected.
    # What the athlete chose on a stored ride wins over the periods (#403).
    periods = await power_correction.load_periods(db, user.id)
    chosen = await power_correction.annotate_ride_choices(db, user.id, rides)
    if periods or chosen:
        power_correction.prepare_ride_inputs(
            rides,
            periods,
            lambda ride: _price_as_measured(ride, ftp, athlete),
        )

    latest = await crud.get_latest_ride_metric(db, user.id)
    metrics, unpriced = _price(
        rides,
        ftp,
        ledger=ledger_from_metric(latest),
        # The seed stands after the newest stored ride, on its date: the days
        # since then decay it (ai-trainer-ops#342).
        ledger_date=str(latest.activity_date)[:10] if latest is not None else None,
        one_at_a_time=policy.price_each_ride_alone,
        **athlete,
    )
    rides_by_id = {ride["strava_activity_id"]: ride for ride in rides}
    for metric in metrics:
        ride = rides_by_id.get(metric["strava_activity_id"])
        if ride is not None:
            apply_summary_fallback(metric, ride)
        metric["power_correction"] = (
            ride.get(power_correction.RIDE_INPUT_KEY) if ride is not None else None
        )
        metric["equipment"] = ride.get("equipment") if ride is not None else None
        if metric.get("activity_source") == "intervals" and metric.get("perf_signals"):
            # Classified from its stream just now; nothing left to check.
            metric["source_metadata"] = type_checked(metric.get("source_metadata"))
        row = await crud.upsert_ride_metric(db, user.id, **metric)
        choice = ride.get(power_correction.RIDE_CHOICE_KEY) if ride else None
        if choice is not None:
            # Already there, unless an import replaced the rows (routers.strava).
            row.power_deviation_choice_pct = choice

    # The chain was seeded from the newest stored row. A ride dated on or before
    # that row was chained as if it came after it, and the rows after it never
    # counted it (#278).
    arrived_late = latest is not None and any(
        str(metric["activity_date"])[:10] <= str(latest.activity_date)[:10]
        for metric in metrics
    )
    if metrics and (
        policy.replay == "always" or (policy.replay == "late" and arrived_late)
    ):
        await replay_load_chain(db, user.id)

    # Now that the rows exist: one of these may be the recording of a session the
    # athlete logged by hand, which has been standing in for itself until now.
    await logged_sessions.reconcile_logged_sessions(db, user)

    if not metrics:
        return IngestResult(unpriced=unpriced)

    if policy.refresh_last_ride_feedback:
        # The stored last-ride feedback is what the training summary reads as the
        # most recent activity. A newer ride left it describing the one before.
        newest = await crud.get_latest_ride_metric(db, user.id)
        if newest is not None and (latest is None or newest.id != latest.id):
            await metrics_service.refresh_rider_assessment_feedback(
                db, user, newest, int(ftp)
            )

    plan_row = await crud.get_training_plan(db, user.id)
    training_plan = plan_row.plan if plan_row is not None else []
    matched = await apply_ride_plan_matches(
        db, user.id, training_plan, [metric["strava_activity_id"] for metric in metrics]
    )
    await rides_pipeline.notify_changed(db, user)

    if policy.complete_matched_days:
        # A matched ride is proof the athlete did that day. Nothing else sets the
        # flag automatically, and an unflagged day is not protected against an
        # automated regenerate. Best-effort: it must never undo the import.
        try:
            async with db.begin_nested():
                await mark_matched_days_completed(db, user, training_plan, matched)
        except Exception:
            logger.warning("Failed to mark matched plan days completed", exc_info=True)

    if (policy.review and matched) or policy.learn:
        # The marking above, or the reconciling of a logged session, locked the
        # plan row, and each review below calls the model twice before it
        # writes, as the learning step does: commit, so a chat or a second sync
        # is not held behind them (C2, ai-trainer-ops#338).
        await plan_pipeline.release_plan_lock(db)

    adapted = 0
    if policy.review:
        streams_by_id = {
            ride["strava_activity_id"]: ride.get("streams") or {} for ride in rides
        }
        for ride_metric in matched:
            # The plan as the previous review left it: the same snapshot for every
            # ride made a later adaptation to an already-changed day look like a
            # concurrent edit, and it was dropped (#452).
            current_row = await crud.get_training_plan(db, user.id)
            current_plan = (
                current_row.plan if current_row is not None else training_plan
            )
            await review_matched_ride_and_adapt(
                db,
                user,
                ride_metric,
                current_plan,
                provider=resolve_user_provider(user),
                streams=streams_by_id.get(ride_metric.strava_activity_id),
            )
            adapted += 1

    if policy.learn:
        # Continuous learning (#388): one step now that completed workouts are on
        # file, instead of waiting for the weekly batch. Best-effort by itself.
        await learn_from_completed_workouts(
            db, user, timezone_name=settings.app_timezone
        )

    return IngestResult(
        stored=len(metrics), matched=matched, adapted=adapted, unpriced=unpriced
    )
