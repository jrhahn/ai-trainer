"""The plan in the language the athlete reads the app in (ai-trainer-ops#121).

Plan days are written and stored in English, and stay so: ``ride_matching`` and
the plan checks read English words in titles and descriptions. The owner's
choice (2026-10-18) was a display text next to them. The athlete's interface
language decides, and only German is translated so far.

Translations are keyed by the English text, not by the day. The web app sends
the whole plan back on every edit, so anything stored in a day would come back
from the client; and a day rewritten in English has no translation until one is
written, so a stale German text can never be shown for it.

The coach's own texts the athlete reads go the same way (ai-trainer-ops#215):
hypotheses, open questions, experiments and learned traits are stored in
English because the engine reads them.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import date, timedelta

import crud
import models
import schemas
from services import (
    ai_service,
    clearance_hold,
    illness_guard,
    illness_return,
    plan_constraints,
    rest_days,
    session_structure,
    starting_hypotheses,
    recovery_week_limit,
    training_day_moves,
    workout_curiosity,
)
from services.llm import resolve_user_provider
from services.prompts import PLAN_TEXT_MAX_CHARS
from services.token_accounting import track_llm_usage

logger = logging.getLogger(__name__)

# The interface languages a plan is translated into, by the name the
# ``X-App-Language`` header resolves to, with the code they are stored under.
LANGUAGE_CODES = {"German": "de"}

# Texts the app writes itself, translated once by hand rather than by the model.
FIXED = {
    "de": {
        **starting_hypotheses.GERMAN,
        **rest_days.GERMAN,
        **training_day_moves.GERMAN,
        **recovery_week_limit.GERMAN,
        **illness_return.GERMAN,
        **clearance_hold.GERMAN,
        **illness_guard.GERMAN,
        **workout_curiosity.GERMAN,
        **plan_constraints.GERMAN,
        **session_structure.GERMAN,
    }
}

# The days whose texts are translated: the ones the dashboard, the week strip
# and the calendar's current weeks show. Older days stay English.
PAST_DAYS = 14

# The most texts one call translates. A fortnight of days with descriptions,
# purposes and focus points fits; the rest is asked for on the next call.
MAX_TEXTS_PER_CALL = 60


def source_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _strings(value: object) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        return [text for item in value for text in _strings(item)]
    return []


def plan_texts(plan: list, today: date) -> list[str]:
    """The texts the athlete reads in the plan's current days, each once, in plan order.

    Title, description, purpose, focus points and exercise names. The coach's
    feedback on a session is left out: it is written in the athlete's language
    already.
    """
    first = (today - timedelta(days=PAST_DAYS)).isoformat()
    texts: dict[str, None] = {}
    for day in plan:
        if not isinstance(day, dict) or str(day.get("date") or "") < first:
            continue
        found = _strings(
            [
                day.get("title"),
                day.get("description"),
                day.get("workoutPurpose"),
                day.get("keyFocusPoints"),
            ]
        )
        for exercise in day.get("strengthExercises") or []:
            if isinstance(exercise, dict):
                found += _strings(exercise.get("exercise"))
        for text in found:
            if len(text) <= PLAN_TEXT_MAX_CHARS:
                texts.setdefault(text)
    return list(texts)


async def stored_translations(
    db, user_id: str, code: str, texts: list[str]
) -> dict[str, str]:
    """The stored translations of ``texts``, keyed by the English text."""
    by_hash = {source_hash(text): text for text in texts}
    stored = await crud.get_plan_text_translations(db, user_id, code, list(by_hash))
    return {by_hash[digest]: text for digest, text in stored.items()}


# The plan-history rows the coach timeline reads (routers/users/coach_timeline.py).
TIMELINE_HISTORY_ROWS = 200

# The long-term athlete model's texts the athlete reads in Settings (#384).
ATHLETE_MODEL_TEXTS = (
    "pacing_quality",
    "recovery_ability",
    "threshold_durability",
    "heat_tolerance",
    "preferred_training_style",
    "strengths",
    "summary",
)


async def coach_texts(db, user_id: str) -> list[str]:
    """The coach's texts the athlete reads: the open hypotheses with their
    rationale as the API shows it and their evidence and alternatives, the open
    questions with what they rest on and need, the suggested experiments, the
    learned traits with a contradiction noted on them, the predictions with
    their outcomes and horizon, the day titles the timeline's plan changes
    name, and the long-term athlete and motivation models Settings shows.

    The page asks for them whenever it receives new ones, not only when a plan
    text changes (ai-trainer-ops#215), and :func:`missing_key` keeps it from
    asking twice for the same texts. Inside they stay English; what the athlete
    reads passes this one pipeline (ai-trainer-ops#258).
    """
    found = []
    for hypothesis in await crud.list_athlete_hypotheses(db, user_id):
        found += [
            hypothesis.statement,
            schemas.without_issue_reference(hypothesis.rationale or ""),
            # Shown one by one on the performance card (ai-trainer-ops#258).
            hypothesis.evidence or [],
            hypothesis.alternative_explanations or [],
        ]
    for question in await crud.list_athlete_open_questions(db, user_id):
        found += [question.question, question.evidence, question.needs]
    for experiment in await crud.list_athlete_experiments(db, user_id):
        found += [experiment.question, experiment.protocol, experiment.rationale]
    found += await crud.visible_athlete_memory_fact_texts(db, user_id)
    for prediction in await crud.list_athlete_predictions(
        db, user_id, include_resolved=True
    ):
        found += [
            prediction.prediction,
            prediction.expected_outcome,
            prediction.actual_outcome,
            prediction.horizon,
        ]
    # A replaced day is no longer in the plan, but its title is in the line that
    # says what replaced it (ai-trainer-ops#258).
    for row in await crud.list_plan_day_history(
        db, user_id, limit=TIMELINE_HISTORY_ROWS
    ):
        for day in (row.old_day, row.new_day):
            if isinstance(day, dict):
                found.append(day.get("title"))
    # The two expert models in Settings, edited in place: a field the athlete
    # leaves alone shows its translation, one they type is theirs
    # (ai-trainer-ops#258).
    athlete_model = await crud.get_athlete_model(db, user_id)
    if athlete_model is not None:
        found += [getattr(athlete_model, field) for field in ATHLETE_MODEL_TEXTS]
    motivation = crud.motivation_model_as_dict(
        await crud.get_athlete_motivation_model(db, user_id)
    )
    found.append(motivation["primary_objective"])
    for entry in motivation["secondary_objectives"] + motivation["constraints"]:
        found += [entry["text"], entry.get("contradiction_note")]
    return [text for text in _strings(found) if len(text) <= PLAN_TEXT_MAX_CHARS]


def missing_key(missing: list[str]) -> str | None:
    """A short key for the texts still untranslated: the same texts, the same
    key, whatever their order (ai-trainer-ops#215).

    The page asks for a write once per key. A text the model keeps leaving out
    then costs no further call until another text joins it, however often the
    page reads the translations again.
    """
    if not missing:
        return None
    return source_hash("\n".join(sorted(set(missing))))[:16]


async def current_translations(
    db, user_id: str, code: str, today: date
) -> tuple[dict[str, str], list[str]]:
    """The translated texts of the stored plan and of the coach's texts, and
    the texts still untranslated. No model call."""
    stored_plan = await crud.get_training_plan(db, user_id)
    texts = list(
        dict.fromkeys(
            plan_texts(stored_plan.plan if stored_plan is not None else [], today)
            + await coach_texts(db, user_id)
        )
    )
    fixed = FIXED.get(code, {})
    known = {
        **await stored_translations(db, user_id, code, texts),
        **{text: fixed[text] for text in texts if text in fixed},
    }
    return known, [text for text in texts if text not in known]


async def ensure_translations(
    db, user: models.User, language: str, today: date, *, source: str
) -> tuple[dict[str, str], list[str]]:
    """The translations of the stored plan's texts, writing the missing ones,
    and the texts still missing afterwards.

    Empty for a language that is not translated. One model call at most; the
    texts past :data:`MAX_TEXTS_PER_CALL`, and any the model left out, are still
    missing, and the page asks again.
    """
    code = LANGUAGE_CODES.get(language)
    if code is None:
        return {}, []
    known, missing = await current_translations(db, user.id, code, today)
    if not missing:
        return known, []
    async with track_llm_usage(db, user, source=source):
        written = await ai_service.translate_plan_texts(
            missing[:MAX_TEXTS_PER_CALL], language, provider=resolve_user_provider(user)
        )
    await crud.save_plan_text_translations(
        db, user.id, code, {source_hash(text): written[text] for text in written}
    )
    return {**known, **written}, [text for text in missing if text not in written]


async def translate_texts(
    db, user: models.User, language: str, texts: list[str], *, source: str
) -> dict[str, str]:
    """The translations of texts the athlete reads before anything stores
    them, writing the missing ones in one model call (ai-trainer-ops#258).

    The candidates of an imported conversation are shown for review before the
    athlete keeps any of them. Their translations are stored like every other,
    so a candidate kept as a trait is already translated.

    Empty for a language that is not translated. Best-effort, in a savepoint
    like :func:`translate_new_plan`: a failed call leaves the texts in English.
    """
    code = LANGUAGE_CODES.get(language)
    if code is None:
        return {}
    wanted = [
        text
        for text in dict.fromkeys(_strings(texts))
        if len(text) <= PLAN_TEXT_MAX_CHARS
    ]
    fixed = FIXED.get(code, {})
    known = {
        **await stored_translations(db, user.id, code, wanted),
        **{text: fixed[text] for text in wanted if text in fixed},
    }
    missing = [text for text in wanted if text not in known][:MAX_TEXTS_PER_CALL]
    if not missing:
        return known
    try:
        async with db.begin_nested():
            async with track_llm_usage(db, user, source=source):
                written = await ai_service.translate_plan_texts(
                    missing, language, provider=resolve_user_provider(user)
                )
            await crud.save_plan_text_translations(
                db,
                user.id,
                code,
                {source_hash(text): written[text] for text in written},
            )
    except Exception:
        logger.warning("Translating texts for the screen failed", exc_info=True)
        return known
    return {**known, **written}


async def translate_new_plan(
    db, user: models.User, language: str, today: date, *, source: str
) -> None:
    """Write the missing translations of a plan just written while the athlete
    waits for it, so that it comes up in their language at once rather than
    in English until the page asks (ai-trainer-ops#271).

    Best-effort: the plan is what was asked for. A failed call leaves the texts
    missing, and the page asks for them as before. In a savepoint, so a failed
    statement in it cannot leave the request's transaction unusable (AGENTS.md,
    ai-trainer-ops#281).
    """
    try:
        async with db.begin_nested():
            await ensure_translations(db, user, language, today, source=source)
    except Exception:
        logger.warning("Translating the new plan's texts failed", exc_info=True)
