"""Backend-owned periodic generation of durable athlete insights.

Once a week this job reviews each onboarded athlete's accumulated training
history and asks the coach model to infer durable patterns — e.g. "performs
best after one recovery day" or "tolerates heat well". A value the history
measures is stored as a fact through :func:`crud.observe_athlete_memory_fact`;
a pattern the model inferred is its speculation and is stored as a hypothesis
through :func:`crud.propose_athlete_hypothesis`, for the evidence or the
athlete to settle (ai-trainer-ops#391). Both strengthen when re-observed on a
later run with new rides, and end when they stop recurring.
"""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from domain import learning_hygiene, uncertainty_lifecycle
from services import ai_service
from services.llm import resolve_user_provider
from schemas import AthleteModelSchema
from services.prompts import ride_metrics_context_section
from services.token_accounting import track_llm_usage
from services.per_user_jobs import PerUserJob

logger = logging.getLogger(__name__)

# Run early on Monday, after the nightly plan-maintenance window, so a fresh
# week of training history is available before insights are re-derived.
INSIGHT_GENERATION_WEEKDAY = 0  # Monday
INSIGHT_GENERATION_HOUR = 3
# The history window fed to the model, and the floor below which there is not
# enough signal to infer a durable pattern.
INSIGHT_HISTORY_LIMIT = 60
INSIGHT_MIN_ACTIVITIES = 8
# An inferred pattern stored as a hypothesis carries no more confidence than the
# hypothesis generator may give one (its prompt caps it at 0.6).
INSIGHT_HYPOTHESIS_MAX_CONFIDENCE = 0.6


async def generate_user_insights(
    db: AsyncSession,
    user: models.User,
    *,
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> int:
    """Infer and store durable insights for one athlete.

    Returns the number of insights observed (created or strengthened). Returns 0
    when the athlete has too little history or the model finds no durable
    pattern.
    """
    if not user.is_onboarded:
        return 0

    metrics = await crud.get_ride_metrics_history(
        db, user.id, limit=INSIGHT_HISTORY_LIMIT
    )
    if len(metrics) < INSIGHT_MIN_ACTIVITIES:
        return 0

    metrics_section = ride_metrics_context_section(metrics, timezone_name)
    if not metrics_section.strip():
        return 0

    existing = await crud.list_athlete_memory_facts(db, user.id, now=now)
    existing_facts = [fact.fact for fact in existing]
    # What the coach already tracks as a hypothesis is "on file" too: the
    # model names the line it restates instead of writing it again.
    existing_facts += [
        hypothesis.statement
        for hypothesis in await crud.list_athlete_hypotheses(db, user.id)
        if uncertainty_lifecycle.governs_hypothesis_category(hypothesis.category)
    ]
    # The newest ride this pass reads: a pass over nothing newer than what a
    # stored item was confirmed by is no new evidence (ai-trainer-ops#391).
    evidence_at = learning_hygiene.newest([m.created_at for m in metrics])

    provider = resolve_user_provider(user)
    async with track_llm_usage(db, user, source="step:insight-generation"):
        candidates = await ai_service.generate_athlete_insights(
            metrics_section,
            existing_facts=existing_facts,
            provider=provider,
        )

    observed = 0
    for candidate in candidates:
        if await _store_insight(db, user, candidate, now=now, evidence_at=evidence_at):
            observed += 1

    # Refresh the long-term structured athlete model (#384). Best-effort: a
    # failure here must never discard the insights observed above.
    await _refresh_athlete_model(db, user, metrics_section, provider)

    return observed


async def _store_insight(
    db: AsyncSession,
    user: models.User,
    candidate: dict,
    *,
    now: datetime | None,
    evidence_at: datetime | None,
) -> bool:
    """Store one inferred insight where it belongs (ai-trainer-ops#391).

    A value the history measures is a fact. A pattern the model inferred is its
    speculation: a hypothesis, for the evidence or the athlete to settle. Junk
    and anything about the athlete's health are not stored at all.
    """
    text = candidate["fact"]
    if learning_hygiene.rejection(text) is not None:
        return False
    if learning_hygiene.is_measured_fact(text, candidate.get("kind")):
        await crud.observe_athlete_memory_fact(
            db,
            user.id,
            fact=text,
            kind="fact",
            category=candidate["category"],
            source_snippet=candidate["source_snippet"],
            confidence=candidate["confidence"],
            observed_at=now,
            evidence_at=evidence_at,
        )
        return True
    row = await crud.propose_athlete_hypothesis(
        db,
        user.id,
        statement=text,
        category=candidate["category"],
        rationale=candidate["source_snippet"],
        confidence=min(candidate["confidence"], INSIGHT_HYPOTHESIS_MAX_CONFIDENCE),
        observed_at=now,
        max_open=uncertainty_lifecycle.HYPOTHESIS_POLICY.ceiling,
        evidence_at=evidence_at,
        same_as=candidate.get("same_as"),
    )
    return row is not None


async def derivation_motivation(db: AsyncSession, user: models.User) -> dict | None:
    """The motivation model the athlete-model derivation reads (#391).

    Gated on the memory switch, as the coach's own copy is: an athlete who
    turned memory off does not want their objective recalled anywhere. None
    when nothing has been learned yet.
    """
    if not user.memory_updates_enabled:
        return None
    row = await crud.get_athlete_motivation_model(db, user.id)
    return crud.motivation_model_as_dict(row) if row is not None else None


async def _refresh_athlete_model(
    db: AsyncSession,
    user: models.User,
    metrics_section: str,
    provider: str,
) -> None:
    """Derive and persist the long-term athlete model, swallowing failures."""
    motivation = await derivation_motivation(db, user)
    existing_model_row = await crud.get_athlete_model(db, user.id)
    current_model = (
        AthleteModelSchema.model_validate(
            existing_model_row, from_attributes=True
        ).model_dump(by_alias=True, mode="json")
        if existing_model_row is not None
        else None
    )

    async with track_llm_usage(db, user, source="step:athlete-model-derivation"):
        try:
            derived_model = await ai_service.derive_athlete_model(
                metrics_section,
                current_model=current_model,
                provider=provider,
                motivation=motivation,
            )
        except Exception:
            logger.warning(
                "Athlete model derivation failed for user_id=%s", user.id, exc_info=True
            )
            return

    if derived_model is not None:
        await crud.upsert_athlete_model(db, user.id, **derived_model)


# Run for every athlete with a plan by the shared loop (ai-trainer-ops#252). The
# step is looked up when the job runs, so a test can replace it.
JOB = PerUserJob(
    name="athlete-insight-generation",
    label="Athlete insight generation",
    step=lambda db, user, **when: generate_user_insights(db, user, **when),
    counts=("generated",),
    weekday=INSIGHT_GENERATION_WEEKDAY,
    hour=INSIGHT_GENERATION_HOUR,
)
run_insight_generation = JOB.run
