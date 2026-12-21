"""The one-off cleanup of the stored learning layer (ai-trainer-ops#391).

The rules of :mod:`domain.learning_hygiene` apply to every new write. The rows
written before them still hold duplicates, contradictions, items whose date has
passed, junk, health remarks turned into traits, and questions the athlete has
answered. This plans their cleanup for one athlete, from plain rows, so the
migration that applies it and the tests read one copy.

Nothing is deleted. A fact leaves the set as ``archived`` with a
``retired_reason``; a hypothesis as ``expired`` with a ``retired_reason``; an
open question as ``answered`` or ``expired`` with a ``resolution``. Each is a
status change a later write, or a hand, can undo.

The rules, in order:

Facts (all but ``rejected`` and ``archived``):

1. ``junk``: a bare number, a unit, a single word or an empty phrase.
2. ``health``: a remark about illness, injury, pain or treatment, unless the
   athlete confirmed it or gave it as an answer.
3. Every fact gets ``expires_at``: its time to live by kind after its last
   confirmation, or the end of the date it names; a confirmed fact only the
   latter. ``expired`` when that has passed.
4. Of the facts still in use, one per item: a confirmed fact first, then the
   most recently confirmed. A later one that restates it is ``duplicate``; one
   on the same topic slot that leans the other way is ``superseded``.

Hypotheses (the free-form ones the lifecycle governs; the deterministic
writers re-derive and retire their own):

5. ``junk`` and ``health`` as for facts, for the open ones.
6. Every one gets ``expires_at`` from a date it names; an open one whose date
   has passed is ``dated``.
7. Of the open ones, one per item, the athlete's verdicts (confirmed, refuted)
   ranking first, then the most recently updated: a restatement is
   ``duplicate``, the opposite on the same slot ``superseded``.

Open questions:

8. An open question on the topic slot of an answer the athlete gave (an
   answered inquiry, a confirmed fact or a fact given as an answer) is
   ``answered``, with what they said.
9. An open question that restates an answered one is ``answered`` with the
   same resolution: it was asked again after the athlete had answered.
10. Of the open ones that restate each other, the best-evidenced (then the
    oldest) stays; the others are ``expired`` as duplicates of it.

Pure: no database, no model call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from domain import learning_hygiene as hygiene
from domain.uncertainty_lifecycle import DETERMINISTIC_HYPOTHESIS_CATEGORIES

_FACT_LIVE = ("active", "stale", "user_confirmed", "needs_validation")
_ANSWERED_WHEN_ASKED = "Answered when asked"


@dataclass
class CleanupPlan:
    """Column updates by row id, per table."""

    facts: dict[str, dict[str, Any]] = field(default_factory=dict)
    hypotheses: dict[str, dict[str, Any]] = field(default_factory=dict)
    questions: dict[str, dict[str, Any]] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        tally: dict[str, int] = {}
        for table, rows in (
            ("facts", self.facts),
            ("hypotheses", self.hypotheses),
            ("questions", self.questions),
        ):
            for change in rows.values():
                reason = (
                    change.get("retired_reason") or change.get("status") or "expires_at"
                )
                key = f"{table}:{reason}"
                tally[key] = tally.get(key, 0) + 1
        return tally


def _aware(value: Any) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _athlete_said(fact: dict) -> bool:
    return fact["status"] == "user_confirmed" or str(
        fact.get("source_snippet") or ""
    ).startswith(_ANSWERED_WHEN_ASKED)


def _one_per_item(rows: list[dict], text_key: str) -> dict[str, str]:
    """Walk rows in priority order; return ``{id: reason}`` for each row a
    higher-ranked row already covers."""
    kept: list[dict] = []
    dropped: dict[str, str] = {}
    for row in rows:
        verdict = None
        for keeper in kept:
            verdict = hygiene.relation(keeper[text_key], row[text_key])
            if verdict is not None:
                break
        if verdict == hygiene.SAME:
            dropped[row["id"]] = "duplicate"
        elif verdict == hygiene.CONTRADICTS:
            dropped[row["id"]] = "superseded"
        else:
            kept.append(row)
    return dropped


def plan_facts(facts: list[dict], now: datetime) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {}
    live: list[dict] = []
    for fact in facts:
        if fact["status"] not in _FACT_LIVE:
            continue
        reason = hygiene.rejection(fact["fact"])
        if reason == hygiene.HEALTH and _athlete_said(fact):
            reason = None
        if reason is not None and fact["status"] != "user_confirmed":
            changes[fact["id"]] = {"status": "archived", "retired_reason": reason}
            continue
        end = hygiene.expires_at(
            fact["fact"],
            kind=fact.get("kind") or "observation",
            category=fact.get("category"),
            evidence_at=_aware(fact["last_confirmed_at"]),
            observed_at=_aware(fact["first_observed_at"]),
            vetted=fact["status"] == "user_confirmed",
        )
        change: dict[str, Any] = {"expires_at": end}
        if hygiene.has_expired(end, now):
            change.update(status="archived", retired_reason="expired")
        else:
            live.append(fact)
        changes[fact["id"]] = change
    live.sort(
        key=lambda fact: (
            fact["status"] == "user_confirmed",
            _aware(fact["last_confirmed_at"]),
            fact["id"],
        ),
        reverse=True,
    )
    for fact_id, reason in _one_per_item(live, "fact").items():
        changes[fact_id].update(status="archived", retired_reason=reason)
    return changes


def plan_hypotheses(rows: list[dict], now: datetime) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {}
    governed = [
        row
        for row in rows
        if (row.get("category") or "general") not in DETERMINISTIC_HYPOTHESIS_CATEGORIES
    ]
    ranked: list[dict] = []
    for row in governed:
        is_open = row["status"] == "proposed"
        reason = hygiene.rejection(row["statement"])
        if is_open and reason is not None:
            changes[row["id"]] = {"status": "expired", "retired_reason": reason}
            continue
        end = hygiene.date_bound_end(row["statement"], _aware(row["first_proposed_at"]))
        change: dict[str, Any] = {"expires_at": end} if end is not None else {}
        if is_open and hygiene.has_expired(end, now):
            change.update(status="expired", retired_reason="dated")
        elif row["status"] in ("proposed", "confirmed", "refuted"):
            ranked.append(row)
        if change:
            changes[row["id"]] = change
    ranked.sort(
        key=lambda row: (
            row["status"] != "proposed",
            _aware(row["updated_at"]),
            row["id"],
        ),
        reverse=True,
    )
    kept: list[dict] = []
    for row in ranked:
        reason = None
        for keeper in kept:
            verdict = hygiene.relation(keeper["statement"], row["statement"])
            if verdict == hygiene.CONTRADICTS and keeper["status"] == "refuted":
                # Saying the opposite of a refuted claim agrees with the athlete.
                continue
            if verdict is not None:
                reason = "duplicate" if verdict == hygiene.SAME else "superseded"
                break
        if reason is None or row["status"] != "proposed":
            # A verdict is never retired by a rule.
            kept.append(row)
            continue
        changes.setdefault(row["id"], {}).update(
            status="expired", retired_reason=reason
        )
    return changes


def _same_question(a: str, b: str) -> bool:
    topic = hygiene.topic_of(a)
    if topic is not None and topic == hygiene.topic_of(b):
        return True
    return hygiene.word_overlap(a, b) > 0


def plan_questions(
    questions: list[dict], answers: list[tuple[str, str]]
) -> dict[str, dict[str, Any]]:
    """``answers`` are ``(text, resolution)`` pairs of what the athlete said."""
    changes: dict[str, dict[str, Any]] = {}
    answered = [row for row in questions if row["status"] == "answered"]
    still_open: list[dict] = []
    for row in questions:
        if row["status"] != "open":
            continue
        topic = hygiene.topic_of(row["question"])
        resolution = None
        if topic is not None:
            resolution = next(
                (said for text, said in answers if hygiene.topic_of(text) == topic),
                None,
            )
        if resolution is None:
            earlier = next(
                (
                    other
                    for other in answered
                    if _same_question(other["question"], row["question"])
                ),
                None,
            )
            if earlier is not None:
                resolution = earlier.get("resolution") or (
                    f"Already answered: {earlier['question']}"
                )
        if resolution is not None:
            changes[row["id"]] = {"status": "answered", "resolution": resolution[:500]}
        else:
            still_open.append(row)
    still_open.sort(
        key=lambda row: (
            -int(row.get("evidence_count") or 1),
            _aware(row["first_asked_at"]),
            row["id"],
        )
    )
    kept: list[dict] = []
    for row in still_open:
        keeper = next(
            (
                other
                for other in kept
                if _same_question(other["question"], row["question"])
            ),
            None,
        )
        if keeper is None:
            kept.append(row)
            continue
        changes[row["id"]] = {
            "status": "expired",
            "resolution": f"Duplicate of: {keeper['question']}"[:500],
        }
    return changes


def athlete_answers(facts: list[dict], inquiries: list[dict]) -> list[tuple[str, str]]:
    """What the athlete said, as ``(text to match, resolution)``."""
    answers = [
        (
            f"{inquiry['question']} {inquiry.get('answer') or ''}",
            f"{_ANSWERED_WHEN_ASKED}: {inquiry.get('answer') or inquiry['question']}",
        )
        for inquiry in inquiries
        if inquiry["status"] == "answered"
    ]
    answers += [
        (fact["fact"], f"The athlete's own word: {fact['fact']}")
        for fact in facts
        if fact["status"] in ("active", "user_confirmed") and _athlete_said(fact)
    ]
    return answers


def plan(
    *,
    facts: list[dict],
    hypotheses: list[dict],
    questions: list[dict],
    inquiries: list[dict],
    now: datetime,
) -> CleanupPlan:
    """The cleanup of one athlete's learning layer."""
    reference = _aware(now)
    fact_changes = plan_facts(facts, reference)
    remaining = [{**fact, **fact_changes.get(fact["id"], {})} for fact in facts]
    return CleanupPlan(
        facts=fact_changes,
        hypotheses=plan_hypotheses(hypotheses, reference),
        questions=plan_questions(questions, athlete_answers(remaining, inquiries)),
    )
