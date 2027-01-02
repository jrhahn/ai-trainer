"""Training metrics recalculation service.

Extracts the CTL/ATL/TSB chain-rebuild logic from ``routers/users.py`` so it
can be tested and reused independently of the HTTP layer.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date as _date
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from services import assessment_pipeline
from domain import plan_compliance, run_model
from services.analysis import compute_ride_tss
from domain.activity_identity import power_model_applies
from domain.fitness_ledger import (
    LoadLedger,
    days_between,
    ledger_from_metric,
    ledger_sport,
)
from domain.training_load import LOAD_SOURCE_PACE, LOAD_SOURCE_POWER, format_load

logger = logging.getLogger(__name__)


def get_effective_ftp(user: models.User, ftp_override: int | None = None) -> int | None:
    """Return the best available FTP value for *user*.

    Priority order: explicit *ftp_override* → manual profile.
    Returns ``None`` when no FTP is known.
    """
    if ftp_override is not None and ftp_override > 0:
        return ftp_override
    if user.current_ftp:
        return user.current_ftp
    return None


def threshold_pace_from_attributes(attributes: object) -> float | None:
    """The inferred threshold pace in s/km, if it is good enough to price runs.

    Reads the ``threshold_pace`` attribute of the Athlete Performance Model
    (#475), which #716 fills from the Critical Speed fit over the athlete's run
    history. ``None`` below :data:`run_model.MIN_CS_CONFIDENCE_FOR_LOAD`, which
    is the whole discipline of the thing: an rTSS computed against a threshold
    pace we are guessing at is not a better figure than an hrTSS, it only looks
    like one, and the ladder's next rung can answer honestly instead.
    """
    if not isinstance(attributes, dict):
        return None
    attribute = attributes.get("threshold_pace")
    if not isinstance(attribute, dict):
        return None
    estimate = attribute.get("estimate")
    confidence = attribute.get("confidence")
    if not isinstance(estimate, (int, float)) or isinstance(estimate, bool):
        return None
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        return None
    if estimate <= 0 or confidence < run_model.MIN_CS_CONFIDENCE_FOR_LOAD:
        return None
    return float(estimate)


async def get_effective_threshold_pace(
    db: AsyncSession, user: models.User
) -> float | None:
    """The athlete's running threshold pace in s/km, or ``None``.

    Priority order: what the athlete set → what the Critical Speed fit over
    their runs inferred, when confident. The same shape as
    :func:`get_effective_ftp`, and for the same reason: the athlete owns their
    thresholds, and an inference only fills a gap they left.

    Reads the performance model with a query rather than through
    ``user.athlete_performance_model``, because that relationship is not among
    the ones eagerly loaded on the authenticated user and a lazy load here would
    raise rather than return a pace.
    """
    stored = getattr(user, "threshold_pace_seconds_per_km", None)
    if isinstance(stored, (int, float)) and not isinstance(stored, bool) and stored > 0:
        return float(stored)
    model = await crud.get_athlete_performance_model(db, user.id)
    return threshold_pace_from_attributes(getattr(model, "attributes", None))


def _last_ride_recommendation(ride_purpose: str | None, tsb_after: float | None) -> str:
    if ride_purpose == "recovery":
        return "Keep the next session easy so the recovery intent stays intact."
    if ride_purpose in {
        "interval_threshold",
        "interval_vo2max",
        "interval_sprints",
        "mixed",
    }:
        return "Plan the next hard session only once your legs feel fresh again."
    if ride_purpose == "interval_sweetspot":
        return "Use the next ride to absorb the work before stacking more tempo or threshold time."
    if tsb_after is not None and tsb_after < -10:
        return "Fatigue is elevated after this ride, so prioritise recovery before adding intensity."
    if tsb_after is not None and tsb_after > 10:
        return "You are carrying good freshness, so a quality session next would be well timed."
    return "Follow up with an aerobic ride or rest day depending on how your legs feel."


def build_last_ride_feedback(metric: models.RideMetric, ftp_value: int) -> str:
    parts: list[str] = []

    if metric.summary:
        parts.append(f"{metric.summary}.")
    else:
        parts.append("Most recent activity.")

    details: list[str] = []
    if metric.avg_power_w is not None:
        details.append(f"avg power {metric.avg_power_w} W")
    if metric.normalized_power_w is not None:
        details.append(f"NP {metric.normalized_power_w} W")
    if metric.intensity_factor is not None:
        details.append(f"IF {metric.intensity_factor:.2f}")
    if metric.tss is not None:
        details.append(format_load(metric.tss, metric.tss_source))

    # Written by a recalculation and by a sync alike, so it says what the figures
    # are, not that anything was recalculated. A sync may know no FTP at all.
    if details:
        at_ftp = f" at FTP {ftp_value} W" if ftp_value else ""
        parts.append(f"Scored{at_ftp}: {' · '.join(details)}.")

    load_bits: list[str] = []
    if metric.ctl_after is not None:
        # Named, because CTL is one sport's fitness while ATL is the athlete's
        # aggregate (#713) — an unqualified "CTL 61.4" next to it reads as a
        # claim about the whole athlete.
        load_bits.append(
            f"{ledger_sport(metric.sport_type)} CTL {metric.ctl_after:.1f}"
        )
    if metric.atl_after is not None:
        load_bits.append(f"ATL {metric.atl_after:.1f}")
    if metric.tsb_after is not None:
        # The athlete's form, named by its sport: on a gym row the CTL above is
        # strength, and an unqualified TSB beside it reads as strength form.
        form_sport = ledger_from_metric(metric).form_sport()
        load_bits.append(f"{form_sport} TSB {metric.tsb_after:.1f}")
    if load_bits:
        parts.append(f"Post-ride load is {' · '.join(load_bits)}.")

    parts.append(_last_ride_recommendation(metric.ride_purpose, metric.tsb_after))
    return " ".join(parts)


async def _rebuild_metric_snapshots(
    db: AsyncSession,
    user: models.User,
    all_metrics: list[models.RideMetric],
    ftp_value: int,
) -> None:
    # RideMetric rows carry no power-duration data, so a rebuild cannot
    # recompute the MAP proxy.  Carry the last known value across the wipe and
    # re-attach it to the newest snapshot, otherwise a manual recalculation
    # would silently disable the FTP-vs-MAP plausibility check until the next
    # Strava import.
    preserved_map_5min = await crud.get_latest_map_5min(db, user.id)

    await crud.delete_athlete_metric_snapshots(db, user.id)
    newest_snapshot: models.AthleteMetricSnapshot | None = None
    newest_recorded_at: datetime | None = None
    # The rides carry a date and no time, so those of one day would share one
    # timestamp and be read in any order. ``all_metrics`` holds a day's rides in
    # the order of the load chain: each is stamped a microsecond after the one
    # before, which keeps the order and the day (ai-trainer-ops#406).
    stamped: Counter[datetime] = Counter()
    for metric in all_metrics:
        if metric.activity_date:
            try:
                ride_dt = datetime.fromisoformat(metric.activity_date).replace(
                    tzinfo=timezone.utc
                )
            except ValueError:
                logger.warning(
                    "Could not parse activity_date %r for ride metric %s; "
                    "snapshot will use current timestamp.",
                    metric.activity_date,
                    getattr(metric, "strava_activity_id", "unknown"),
                )
                ride_dt = datetime.now(timezone.utc)
        else:
            ride_dt = datetime.now(timezone.utc)
        position = stamped[ride_dt]
        stamped[ride_dt] += 1
        ride_dt += timedelta(microseconds=position)

        snapshot = await crud.create_athlete_metric_snapshot(
            db,
            user.id,
            ftp=ftp_value,
            ctl=round(metric.ctl_after, 1) if metric.ctl_after is not None else None,
            atl=round(metric.atl_after, 1) if metric.atl_after is not None else None,
            tsb=round(metric.tsb_after, 1) if metric.tsb_after is not None else None,
            ctl_by_sport=metric.ctl_by_sport,
            source="manual_recalculate",
            recorded_at=ride_dt,
        )
        # ``all_metrics`` is not guaranteed to be date-ordered, so track the
        # newest by timestamp rather than by iteration order.
        if newest_recorded_at is None or ride_dt > newest_recorded_at:
            newest_snapshot = snapshot
            newest_recorded_at = ride_dt

    if newest_snapshot is not None and preserved_map_5min is not None:
        newest_snapshot.map_5min = preserved_map_5min
        await db.flush()


def _show_ride(snapshot: models.AthleteMetricSnapshot, ride: models.RideMetric) -> None:
    snapshot.ctl = round(ride.ctl_after, 1)
    snapshot.atl = round(ride.atl_after, 1)
    snapshot.tsb = round(ride.tsb_after, 1)
    snapshot.ctl_by_sport = ride.ctl_by_sport


async def refresh_fitness_chart(
    db: AsyncSession, user_id: str, rides: Iterable[models.RideMetric], since: str
) -> None:
    """Bring the chart's stored fitness values from ``since`` on up to the chain.

    A recalculation writes one snapshot per ride, on the ride's day. A day that
    has more of them than rides now loses the surplus. The day's last snapshot
    always holds the values after its last ride (ai-trainer-ops#406): a day with
    a ride added since shows its last rides.
    """
    by_day: dict[_date, list[models.RideMetric]] = defaultdict(list)
    for ride in rides:
        if ride.activity_date < since:
            continue
        try:
            day = _date.fromisoformat(ride.activity_date[:10])
        except ValueError:
            # No day to show it on; the other days still follow the chain.
            continue
        by_day[day].append(ride)
    snapshots: dict[_date, list[models.AthleteMetricSnapshot]] = defaultdict(list)
    for snapshot in await crud.get_recalculated_metric_snapshots(db, user_id):
        snapshots[snapshot.recorded_at.date()].append(snapshot)
    for day, day_rides in by_day.items():
        stored = snapshots.get(day, [])
        for snapshot, ride in zip(stored, day_rides[-len(stored) :]):
            _show_ride(snapshot, ride)
        for surplus in stored[len(day_rides) :]:
            # The 5-minute power the plausibility check reads is on one of them.
            if surplus.map_5min is None:
                await db.delete(surplus)
            else:
                _show_ride(surplus, day_rides[-1])


async def refresh_rider_assessment_feedback(
    db: AsyncSession,
    user: models.User,
    latest_metric: models.RideMetric,
    ftp_value: int,
) -> None:
    if user.rider_assessment is None:
        return

    # last_ride_feedback feeds the login summary; record() marks it stale.
    await assessment_pipeline.record(
        db,
        user,
        estimated_ftp=user.rider_assessment.estimated_ftp,
        rider_type=user.rider_assessment.rider_type,
        notes=user.rider_assessment.notes,
        hr_zones=user.rider_assessment.hr_zones,
        ride_insights=user.rider_assessment.ride_insights,
        last_ride_feedback=build_last_ride_feedback(latest_metric, ftp_value),
    )


def replay_load_chain(all_metrics: list[models.RideMetric]) -> None:
    """Rewrite every row's CTL/ATL/TSB from the loads as they now stand.

    Date order, rebuilt from zero across every sport, so it produces the same
    ledger ``build_ride_metrics_chain`` would (#713).

    Extracted so there is one ledger loop rather than one per caller (#714).
    Anything that changes a stored load has to call this: a load that changes
    invalidates every chain value after it, which is the same reason the two
    alembic revisions that rewrote loads replayed the chain afterwards.
    """
    ledger = LoadLedger()
    prev_date_str: str | None = None

    for metric in all_metrics:
        sport = ledger_sport(metric.sport_type)
        ledger = ledger.advance(
            sport=sport,
            load=metric.tss if metric.tss is not None else 0.0,
            days_since_previous=days_between(prev_date_str, metric.activity_date),
        )
        prev_date_str = metric.activity_date

        metric.ctl_after = round(ledger.ctl(sport), 2)
        metric.atl_after = round(ledger.atl, 2)
        metric.tsb_after = round(ledger.form(), 2)
        metric.ctl_by_sport = ledger.as_dict()


def _recalculate_metric_chain(
    all_metrics: list[models.RideMetric],
    ftp_value: int,
    threshold_pace_seconds_per_km: float | None = None,
) -> int:
    ftp_float = float(ftp_value)
    threshold_speed = run_model.speed_from_pace_seconds(threshold_pace_seconds_per_km)
    updated = 0

    for metric in all_metrics:
        np_w = metric.normalized_power_w
        duration_s = metric.duration_seconds or 0
        new_tss: float | None = None
        new_if: float | None = None
        new_source: str | None = metric.tss_source

        if np_w and duration_s > 0:
            new_if = round(float(np_w) / ftp_float, 3)

        # A new FTP moves power-derived load and nothing else. Recomputing every
        # row from power alone would silently delete the loads the ladder
        # established for sessions that never had a power meter, and put those
        # activities back to entering the chain as rest days (#579).
        #
        # The pace rung gets the same treatment from its own side (#716): a new
        # threshold pace moves every rTSS figure, exactly as a new FTP moves
        # every TSS one, and a runner who corrects their threshold and finds
        # their history unchanged has been given a button that does not do what
        # it says. Only rows the pace rung actually priced are touched, and only
        # when a threshold pace is available — clearing the pace must not wipe a
        # load, which would be #579 again by a different route.
        pace_speed = (
            run_model.mean_gap_speed(metric.perf_signals)
            if metric.tss_source == LOAD_SOURCE_PACE and threshold_speed is not None
            else None
        )
        # A ride with normalized power belongs on the power rung, also one priced
        # from something else while the athlete had no FTP (ai-trainer-ops#466).
        if (
            np_w
            and duration_s > 0
            and (
                metric.tss_source in (None, LOAD_SOURCE_POWER)
                or power_model_applies(metric.sport_type)
            )
        ):
            new_tss = compute_ride_tss(float(duration_s), float(np_w), ftp_float)
            new_source = LOAD_SOURCE_POWER if new_tss is not None else None
        elif pace_speed is not None:
            repriced = run_model.run_training_load(
                duration_seconds=duration_s,
                gap_speed_m_s=pace_speed,
                threshold_speed_m_s=threshold_speed,
            )
            new_tss = repriced if repriced is not None else metric.tss
        else:
            new_tss = metric.tss

        metric.tss = round(new_tss, 1) if new_tss is not None else None
        metric.tss_source = new_source if new_tss is not None else None
        metric.intensity_factor = new_if
        metric.ftp_used = ftp_value
        updated += 1

    # The loads are final; now the chain over them.
    replay_load_chain(all_metrics)
    return updated


def rescore_compliance_badges(all_metrics: list[models.RideMetric]) -> None:
    """Re-derive each matched ride's badge from its freshly recomputed metrics.

    An FTP change or a duration correction moves TSS and intensity factor, which
    are exactly what the badge is scored from. Without this the stored badge —
    and therefore what the coach is told the athlete is looking at — would keep
    describing the old numbers (#551).
    """
    for metric in all_metrics:
        snapshot = metric.matched_plan_snapshot
        if not isinstance(snapshot, dict):
            continue
        metric.match_score, metric.match_label = plan_compliance.score_and_label(
            metric, snapshot
        )


async def recalculate_metrics_for_user(
    db: AsyncSession,
    user: models.User,
    ftp_override: int | None = None,
) -> tuple[int, int]:
    """Recompute TSS/CTL/ATL/TSB for all stored rides.

    When *ftp_override* is given the user's ``current_ftp`` profile field is
    updated before the recalculation so subsequent analyses use the new value.

    Runs are re-priced against the athlete's current threshold pace at the same
    time (#716). There is no pace override to match ``ftp_override``: a
    threshold pace is set on the profile and this rebuild reads whatever is
    there, which is the same thing the FTP path does when no override is given.

    Returns ``(updated_count, ftp_used)``.

    Raises ``ValueError`` when no FTP value is available.
    """
    ftp_value = get_effective_ftp(user, ftp_override)
    if not ftp_value or ftp_value <= 0:
        raise ValueError(
            "No FTP value available. Provide ftp_override or set current_ftp first."
        )

    if ftp_override is not None:
        user.current_ftp = ftp_override

    all_metrics = await crud.get_all_ride_metrics_ordered(db, user.id)
    if not all_metrics:
        await db.flush()
        return 0, ftp_value

    threshold_pace = await get_effective_threshold_pace(db, user)
    updated = _recalculate_metric_chain(all_metrics, ftp_value, threshold_pace)
    rescore_compliance_badges(all_metrics)

    await _rebuild_metric_snapshots(db, user, all_metrics, ftp_value)
    await refresh_rider_assessment_feedback(db, user, all_metrics[-1], ftp_value)

    await db.flush()
    return updated, ftp_value
