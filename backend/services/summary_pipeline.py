"""Login-summary pipeline: keeps the dashboard "recent training summary" fresh.

The login summary is produced by an LLM from the rider assessment, the
current training plan and the newest ride, so it goes stale whenever one of
them changes. This module is a pipeline node that depends on the ``plan``,
``assessment`` and ``rides`` pipelines: when an upstream input changes the
summary is invalidated (cleared), and it is lazily regenerated on the next
dashboard load (the frontend re-requests it when it is missing).

Regeneration is an LLM call, so invalidation is intentionally cheap and the
expensive work is deferred to load time — this debounces the many rapid plan
edits that can happen during a coach conversation.
"""

from __future__ import annotations

import logging
from typing import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain import login_summary_reuse
from services import ai_service, assessment_pipeline, prompts
from services.dates import app_today
from services.athlete_language import athlete_language
from services.llm import resolve_user_provider
from services import rides_pipeline  # noqa: F401  (registers the "rides" node this one depends on)
from services.pipeline_graph import graph

logger = logging.getLogger(__name__)

PIPELINE_NAME = "summary"


async def regenerate(
    db: AsyncSession,
    user: models.User,
    *,
    provider: str | None = None,
    timezone_name: str | None = None,
    interface_language: str | None = None,
) -> str | None:
    """Regenerate and persist the login summary from current assessment + plan.

    Returns the new summary, or ``None`` when the user has no rider assessment.
    The stored summary comes back without a model call when it was written from
    the same inputs and is still true today (ai-trainer-ops#391,
    :mod:`domain.login_summary_reuse`).
    May raise ``AIRateLimitError`` from the provider; callers map that to HTTP.
    """
    assessment = await crud.get_rider_assessment(db, user.id)
    if assessment is None:
        return None

    existing_plan = await crud.get_training_plan(db, user.id)
    training_plan = existing_plan.plan if existing_plan is not None else None

    # The athlete's one-tap "how the legs felt" rating lives on the ride, not the
    # assessment. Read it at generation time so the summary reflects the real
    # signal rather than an inferred effort number.
    latest_ride = await crud.get_latest_ride_metric(db, user.id)
    feel_legs = latest_ride.feel_legs if latest_ride is not None else None

    inputs = dict(
        ride_insights=assessment.ride_insights,
        last_ride_feedback=assessment.last_ride_feedback,
        notes=assessment.notes,
        estimated_ftp=assessment.estimated_ftp,
        training_plan=training_plan or None,
        feel_legs=feel_legs,
        timezone_name=timezone_name,
        # Let the summary flag an unconfirmed auto-classification instead of
        # inventing a workout type from average power.
        latest_ride_purpose=(
            latest_ride.ride_purpose if latest_ride is not None else None
        ),
        latest_ride_confidence=(
            latest_ride.classification_confidence if latest_ride is not None else None
        ),
        latest_ride_reason=(
            latest_ride.classification_reason if latest_ride is not None else None
        ),
        # The sport, and which figures actually exist. Without them the summary
        # treated every activity as a ride and cited numbers that were NULL (#578).
        latest_ride_sport_type=(
            latest_ride.sport_type if latest_ride is not None else None
        ),
        latest_ride_avg_power_w=(
            latest_ride.avg_power_w if latest_ride is not None else None
        ),
        latest_ride_tss=(latest_ride.tss if latest_ride is not None else None),
        latest_ride_tss_source=(
            latest_ride.tss_source if latest_ride is not None else None
        ),
        latest_ride_date=(
            latest_ride.activity_date if latest_ride is not None else None
        ),
        # Their chat words first, the interface language next (ai-trainer-ops#121).
        reply_language=await athlete_language_of(db, user.id) or interface_language,
    )
    basis = login_summary_reuse.basis_of(
        {
            "surface": "refresh",
            "system": prompts.refresh_login_summary_system(inputs["reply_language"]),
            **inputs,
        }
    )

    async def write() -> str:
        return await ai_service.generate_login_summary(
            provider=provider or resolve_user_provider(user), **inputs
        )

    return await _reused_or_written(
        db,
        user,
        assessment,
        basis=basis,
        plan=training_plan,
        timezone_name=timezone_name,
        write=write,
    )


async def summarise_ride_feedbacks(
    db: AsyncSession,
    user: models.User,
    activity_ids: list[int],
    *,
    provider: str | None = None,
    timezone_name: str | None = None,
    interface_language: str | None = None,
) -> str:
    """The summary after a batch of rides with new athlete feedback.

    Kept like :func:`regenerate`: a second device, or a browser that forgot it
    had asked, asks again for the same ride, and the same rides, plan and
    assessment get the stored summary back (ai-trainer-ops#391).
    """
    rides = await crud.get_ride_metrics_by_activity_ids(db, user.id, activity_ids)
    existing_plan = await crud.get_training_plan(db, user.id)
    training_plan = existing_plan.plan if existing_plan is not None else None
    assessment = user.rider_assessment
    assessment_dict: dict | None = None
    if assessment is not None:
        assessment_dict = schemas.RiderAssessmentSchema.model_validate(
            assessment, from_attributes=True
        ).model_dump(by_alias=True)
    reply_language = await athlete_language_of(db, user.id) or interface_language

    async def write() -> str:
        return await ai_service.generate_summary_from_ride_feedbacks(
            rides=rides,
            assessment=assessment_dict,
            training_plan=training_plan or None,
            provider=provider or resolve_user_provider(user),
            timezone_name=timezone_name,
            reply_language=reply_language,
        )

    if assessment is None:
        return await write()
    basis = login_summary_reuse.basis_of(
        {
            "surface": "ride_feedbacks",
            "system": prompts.process_pending_feedbacks_system(reply_language),
            "rides": [_row_values(ride) for ride in rides],
            "assessment": {
                key: value
                for key, value in (assessment_dict or {}).items()
                if not key.startswith(("loginSummary", "trainingStatus", "updatedAt"))
            },
            "plan": training_plan or None,
            "timezone": timezone_name,
            "language": reply_language,
        }
    )
    return await _reused_or_written(
        db,
        user,
        assessment,
        basis=basis,
        plan=training_plan,
        timezone_name=timezone_name,
        write=write,
    )


def _row_values(row: object) -> dict:
    """Every stored column of a ride, which is what its prompt is built from,
    but the bookkeeping times (``created_at``, ``coach_reviewed_at``, ...): no
    prompt reads them, and a pass that only stamps one is no news."""
    table = getattr(row, "__table__", None)
    if table is None:
        return dict(vars(row))
    return {
        column.key: getattr(row, column.key, None)
        for column in table.columns
        if not column.key.endswith("_at")
    }


async def _reused_or_written(
    db: AsyncSession,
    user: models.User,
    assessment: models.RiderAssessment,
    *,
    basis: str,
    plan: list | None,
    timezone_name: str | None,
    write: Callable[[], Awaitable[str]],
) -> str:
    today = app_today(timezone_name=timezone_name)
    kept = assessment.login_summary or assessment.login_summary_kept
    if login_summary_reuse.can_reuse(
        text=kept,
        stored_basis=assessment.login_summary_basis,
        stored_day=assessment.login_summary_day,
        basis=basis,
        today=today,
        plan=plan,
    ):
        logger.info("Login summary reused user_id=%s", user.id)
        if assessment.login_summary != kept:
            assessment.login_summary = kept
            await db.flush()
        return kept or ""
    login_summary = await write()
    if login_summary:
        # This node's own output: a notification would clear it again.
        await assessment_pipeline.record(
            db,
            user,
            notify=False,
            estimated_ftp=assessment.estimated_ftp,
            login_summary=login_summary,
            login_summary_basis=basis,
            login_summary_day=today,
        )
    return login_summary


async def athlete_language_of(db: AsyncSession, user_id: str) -> str | None:
    """The language of the athlete's own recent chat messages, for the summary.

    "German", "English" or ``None`` when they have said too little to tell.
    """
    said = await crud.get_recent_athlete_messages(db, user_id, limit=10)
    return athlete_language(said[-1], said[:-1]) if said else None


async def invalidate(db: AsyncSession, user: models.User) -> bool:
    """Mark the login summary stale by clearing it (lazy regeneration on load)."""
    return await crud.invalidate_login_summary(db, user.id)


async def _on_upstream_changed(
    *, db: AsyncSession, user: models.User, **_: object
) -> None:
    """Pipeline hook: an upstream input (plan, assessment or rides) changed, so
    the summary is now stale."""
    await invalidate(db, user)


graph.register(
    PIPELINE_NAME,
    depends_on=("plan", "assessment", "rides"),
    on_upstream_changed=_on_upstream_changed,
)
