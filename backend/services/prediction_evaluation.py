"""Backend-owned periodic check of the coach's own predictions.

Once a week this job closes the coaching-quality loop for each onboarded
athlete. Since ai-trainer-ops#383 it does two things, and only the second
involves a model:

1. **Check** the checkable predictions that are due: read the metric each one
   names for its due date (:mod:`services.prediction_checks`) and compare it
   with the target (:func:`domain.prediction_claims.holds`). A hit is
   ``correct``, a miss ``incorrect``, and a metric the app cannot compute for
   that day ``unverifiable``. No model sees the prediction again: a hit rate
   the coach grades itself would earn no trust.
2. **Make** new checkable predictions: the model proposes metric, comparison,
   target and due date from the latest history and the current values, and
   :class:`schemas.PredictionCandidate` validates each proposal before it is
   stored.

Free-text predictions from before #383 are left as they are: nothing checks
them any more, and no hit rate counts them.

Predictions are stored through :func:`crud.record_athlete_prediction` (keyed on
their claim, so a repeat is refreshed, not duplicated) and resolved through
:func:`crud.evaluate_athlete_prediction`. The job runs after the weekly
validation-experiment pass so it works from the athlete's freshest data.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from domain import prediction_claims
from services import ai_service, prediction_checks
from services.dates import app_today
from services.llm import resolve_user_provider
from services.prompts import ride_metrics_context_section
from services.token_accounting import track_llm_usage
from services.per_user_jobs import PerUserJob

logger = logging.getLogger(__name__)

# Run after the validation-experiment window (Monday 06:00) so predictions are
# checked and made against the athlete's freshest training data.
PREDICTION_EVALUATION_WEEKDAY = 0  # Monday
PREDICTION_EVALUATION_HOUR = 7
# The history window fed to the model, and the floor below which there is not
# enough signal to make a prediction.
PREDICTION_HISTORY_LIMIT = 60
PREDICTION_MIN_ACTIVITIES = 8
# Open checkable predictions an athlete has at most. The model is asked only
# for what is missing, so weeks of predictions do not pile up unchecked.
MAX_PENDING_PREDICTIONS = 10


async def check_due_predictions(
    db: AsyncSession,
    user_id: str,
    *,
    today: date,
    now: datetime | None = None,
) -> int:
    """Check every due checkable prediction of one athlete; return how many.

    Due means the due date lies :data:`prediction_claims.CHECK_DELAY_DAYS`
    or more in the past, so sessions that sync a day late still count.
    """
    due = await crud.list_due_checkable_predictions(
        db,
        user_id,
        due_on_or_before=today - timedelta(days=prediction_claims.CHECK_DELAY_DAYS),
    )
    checked = 0
    for prediction in due:
        actual = await prediction_checks.metric_value(
            db, user_id, prediction.metric, prediction.sport, prediction.due_date
        )
        correct = (
            None
            if actual is None
            else prediction_claims.holds(
                prediction.comparison, actual, prediction.target_value
            )
        )
        await crud.evaluate_athlete_prediction(
            db,
            user_id,
            prediction.id,
            correct=correct,
            actual_outcome=prediction_claims.outcome_text(
                prediction.metric, prediction.sport, actual, prediction.due_date
            ),
            actual_value=actual,
            evaluated_at=now,
        )
        checked += 1
    return checked


async def evaluate_user_predictions(
    db: AsyncSession,
    user: models.User,
    *,
    now: datetime | None = None,
    timezone_name: str | None = None,
) -> tuple[int, int]:
    """Check due predictions and make new ones for one athlete.

    Returns ``(evaluated, generated)``: how many due predictions were checked
    and how many new ones were recorded. Checking needs neither a model nor a
    long history, so it runs for every onboarded athlete; making new ones
    needs :data:`PREDICTION_MIN_ACTIVITIES` sessions.
    """
    if not user.is_onboarded:
        return 0, 0

    today = app_today(now, timezone_name)
    evaluated = await check_due_predictions(db, user.id, today=today, now=now)

    metrics = await crud.get_ride_metrics_history(
        db, user.id, limit=PREDICTION_HISTORY_LIMIT
    )
    if len(metrics) < PREDICTION_MIN_ACTIVITIES:
        return evaluated, 0

    metrics_section = ride_metrics_context_section(metrics, timezone_name)
    if not metrics_section.strip():
        return evaluated, 0

    existing = await crud.list_athlete_predictions(db, user.id, include_resolved=True)
    open_checkable = sum(
        1 for p in existing if p.metric is not None and p.status == "pending"
    )
    room = MAX_PENDING_PREDICTIONS - open_checkable
    if room <= 0:
        return evaluated, 0
    current = await prediction_checks.current_values(db, user.id, today)

    generated = 0
    async with track_llm_usage(db, user, source="step:prediction-evaluation"):
        candidates = await ai_service.generate_athlete_predictions(
            metrics_section,
            current_values=current,
            today=today,
            existing_predictions=[p.prediction for p in existing],
            provider=resolve_user_provider(user),
            limit=min(room, ai_service.MAX_GENERATED_PREDICTIONS),
        )
        for candidate in candidates:
            claim = prediction_claims.claim_text(
                candidate.metric,
                candidate.sport,
                candidate.comparison,
                candidate.target_value,
                candidate.due_date,
            )
            await crud.record_athlete_prediction(
                db,
                user.id,
                prediction=claim,
                expected_outcome=claim,
                horizon=candidate.due_date.isoformat(),
                category=candidate.category,
                confidence=candidate.confidence,
                observed_at=now,
                metric=candidate.metric,
                sport=candidate.sport,
                comparison=candidate.comparison,
                target_value=candidate.target_value,
                due_date=candidate.due_date,
            )
            generated += 1

    return evaluated, generated


# Run for every athlete with a plan by the shared loop (ai-trainer-ops#252). The
# step is looked up when the job runs, so a test can replace it.
JOB = PerUserJob(
    name="prediction-evaluation",
    label="Prediction evaluation",
    step=lambda db, user, **when: evaluate_user_predictions(db, user, **when),
    counts=("evaluated", "generated"),
    weekday=PREDICTION_EVALUATION_WEEKDAY,
    hour=PREDICTION_EVALUATION_HOUR,
)
run_prediction_evaluation = JOB.run
