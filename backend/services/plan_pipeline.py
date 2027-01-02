"""Single constraint-respecting pipeline for all training-plan mutations.

Every code path that changes a user's training plan must route through
``commit_plan`` (a full proposed plan) or ``commit_plan_updates`` (a list of
per-day updates). Centralising the commit half of plan generation guarantees
that, no matter which trigger fired (nightly maintenance, coach chat, ride
review, activity sync, manual edit):

1. hard availability constraints are loaded from the dedicated store,
2. the proposed plan is checked against those constraints,
3. constraints are enforced deterministically (non-negotiable),
4. concurrent user edits are preserved (fixes the reload-revert, #339),
5. the result is persisted exactly once.

The "plan the available days optimally" step (the AI call) stays in the
individual triggers — they have different inputs — but they all hand the
result to this module, which owns enforcement and persistence. See #340.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain import athlete_states
from services import clearance_hold, illness_guard
from services import heart_rate_caution
from services import interference
from services import plan_inputs
from domain import day_preference, heart_rate_zones, power_targets, ride_terrain
from domain.duration_range import duration_range
from services import rest_days
from services import plan_coherence
from services import plan_commitments
from services import plan_context
from services import plan_priors
from services import recovery_week_limit
from services import run_durability
from services import season_plan
from services import stale_mentions
from services import training_day_moves
from services import training_phase
from domain import untrusted_text
from services import zone_label
from domain.activity_identity import SPORT_CYCLING, SPORT_STRENGTH
from services.dates import app_today_iso
from services.pipeline_graph import graph as pipeline_graph
from services.plan_constraints import (
    day_violates_constraint,
    filter_plan_updates_for_constraints,
    sanitize_plan_for_constraints,
)

# Importing these registers the downstream nodes on the "plan" node, so any plan
# write — wherever it originates — fans out to them: summary_pipeline invalidates
# the login summary, ride_match_pipeline refreshes ride↔plan snapshots for the
# changed dates (#364), status_pipeline invalidates the dashboard status badge
# (#499). The assessment_pipeline import registers the "assessment" source node
# that summary_pipeline also depends on, so validate() at startup can resolve
# every edge. Neither module imports this one at load time, so the imports stay
# acyclic (ride_match_pipeline defers its ride_matching import, and
# status_pipeline defers its ai_service import).
from services import assessment_pipeline  # noqa: F401
from services import ride_match_pipeline  # noqa: F401
from services import status_pipeline  # noqa: F401
from services import summary_pipeline  # noqa: F401

logger = logging.getLogger(__name__)

# Register this pipeline as the root "plan" node in the DAG.
pipeline_graph.register("plan")


# Value stamped onto a day the user set directly (manual edit or coach chat).
# A day carrying this source is "pinned": automated triggers must not overwrite it.
USER_SOURCE = "user"


class PlanCommitResult(list):
    """The persisted plan, augmented with the run's batch metadata (#439).

    Subclasses ``list`` (of plan-day dicts) so every existing caller that treats
    a commit's result as the plan keeps working unchanged, while narrated
    triggers additionally read ``batch_id`` and ``applied_changes`` to explain
    the run in one chat message. ``batch_id`` identifies the ``PlanDayHistory``
    rows written by this commit (``None`` when nothing was recorded);
    ``applied_changes`` is the ``applied=True`` subset as
    ``{"date", "old_day", "new_day"}`` dicts — what actually changed for the
    athlete. ``plan`` is an explicit alias for the list payload. ``told`` is the
    chat message a rebuild wrote about them, if it did (ai-trainer-ops#442).
    """

    told: schemas.ChatMessageSchema | None = None

    def __init__(
        self,
        plan: list[dict],
        batch_id: str | None,
        applied_changes: list[dict],
    ) -> None:
        super().__init__(plan)
        self.batch_id = batch_id
        self.applied_changes = applied_changes

    @property
    def plan(self) -> list[dict]:
        return list(self)


@dataclass(frozen=True)
class PlanSource:
    """Describes the behaviour of one trigger that mutates the plan.

    ``trigger`` is the call-site identifier, recorded verbatim in the plan-day
    history (#343). ``name`` is stamped onto the days this trigger actually
    changes (so future triggers can see who last set a day) and pins the day when
    it equals ``"user"``. ``respect_pins`` is True for automated triggers, which
    must never overwrite a user-pinned, not-yet-completed day.
    """

    trigger: str
    name: str
    respect_pins: bool


# (stamp name, respect_pins) per trigger; the trigger key is injected below so it
# is recorded in history without being duplicated. Keeping this in one place makes
# the pin policy for every trigger auditable at a glance. See #342 / #343.
_SOURCE_POLICY: dict[str, tuple[str, bool]] = {
    # User-authored: stamp days "user" (pinning them). They created the intent.
    "user_edit": (USER_SOURCE, False),
    "coach_chat": (USER_SOURCE, False),
    # User-requested, on-demand: authoritative, may reset existing pins. Fired only
    # by an explicit user request for a recommendation ("recommend my next ride").
    "next_ride": ("next_ride", False),
    # Background/automatic: must respect user pins, never themselves pinned. These
    # are the triggers that caused the silent revert in #342. Note generate/adapt live
    # here despite once being labelled "user-requested": they have no manual UI caller —
    # the frontend fires them automatically (adapt on stale-plan dashboard load, generate
    # during activity sync), so treating them as authoritative let an on-load/on-sync
    # write clobber coach-chat/manual pins. See #359.
    "generate": ("generate", True),
    "adapt": ("adapt", True),
    "auto_adapt": ("auto_adapt", True),
    "nightly_maintenance": ("nightly_maintenance", True),
    "ride_review": ("ride_review", True),
    # The coach's one look at the rides an intervals.icu connect imported
    # (ai-trainer-ops#306): automatic, so it respects pins like the ride review.
    # Plan history from before #306 (c) still carries it.
    "history_review": ("history_review", True),
    # The whole plan rebuilt from the rides an intervals.icu connect imported,
    # in place of that look (ai-trainer-ops#306, the owner's (c) on #136): a
    # generation, so it keeps pinned days as "generate" does, and told in the chat.
    "history_rebuild": ("history_rebuild", True),
    # Activity sync marking an auto-matched day completed. Respects pins like any
    # automated trigger, so it never touches a user-owned day.
    "activity_import": ("activity_import", True),
    # The athlete resolving an ambiguous ride↔session match, which marks the session
    # they named completed (#574). Athlete-initiated, but it only ever sets that one
    # flag — so it respects pins rather than claiming the day, and reads back in the
    # change history as itself instead of hiding behind "activity_import".
    "manual_match": ("manual_match", True),
    # The athlete logging a planned session by hand (ai-trainer-ops#111). Like a
    # manual match it only ever sets the completion flag, so it respects pins
    # rather than claiming the day. Before it existed nothing marked a
    # hand-logged session done, so the nightly job read every one as missed
    # and copied it forward.
    "workout_log": ("workout_log", True),
    # The athlete tapping "count it as done" under a ride that was a session
    # planned on a nearby day (ai-trainer-ops#391 C6): that session moves to the
    # ride's day and the two days trade places. The athlete's own change, so it
    # pins both days and does not respect pins, like ``user_edit``; unlike it,
    # a health hold still applies to what the move puts on the free day.
    "moved_session": (USER_SOURCE, False),
    # The athlete tapping "Add to plan" under a change the coach only offered
    # (ai-trainer-ops#391 C8): their own change, like a chat edit they asked
    # for, so it pins its days. The health holds and the constraints apply as
    # in every write.
    "coach_proposal": (USER_SOURCE, False),
    # The athlete said a medication blunts their heart rate (ai-trainer-ops#184):
    # every heart-rate target goes, pinned days included, because a pinned bpm
    # target is the very thing that is unsafe now.
    "heart_rate_caution": ("heart_rate_caution", False),
    # The heart-rate zones moved (ai-trainer-ops#449): the coming sessions' bpm
    # follow, except on days the athlete set.
    "heart_rate_zones": ("heart_rate_zones", True),
    # The athlete is well again: the days the illness turned into rest get their
    # sessions back (ai-trainer-ops#232). Those rest days came from the chat and
    # are pinned as the athlete's, so this does not respect pins either.
    "illness_return": ("illness_return", False),
    # The athlete named a warning sign (chest pain, fainting, …): the plan as it
    # stands is held at once, pinned days included, before the coach answers
    # (ai-trainer-ops#338, A1). The hold itself runs in every write.
    "clearance_hold": ("clearance_hold", False),
    # The athlete said they are ill: the plan as it stands is guarded at once
    # (ai-trainer-ops#384), pinned days included, like the warning sign's hold:
    # a fever rests every session, an illness without one takes the intensity out.
    "illness_hold": ("illness_hold", False),
    # The doctor's all-clear: the sessions the hold took come back (ai-trainer-ops#338).
    # The hold's rest days are no pins of the athlete's, and the hold ignored pins.
    "clearance_return": ("clearance_return", False),
}
PLAN_SOURCES: dict[str, PlanSource] = {
    key: PlanSource(trigger=key, name=name, respect_pins=respect)
    for key, (name, respect) in _SOURCE_POLICY.items()
}


def _resolve_source(source: str) -> PlanSource:
    try:
        return PLAN_SOURCES[source]
    except KeyError:
        raise ValueError(
            f"Unknown plan-change source {source!r}; expected one of "
            f"{sorted(PLAN_SOURCES)}"
        ) from None


# A plan session's identity, ``(date, slot)`` — date alone stopped being unique
# when a day gained the ability to hold two-a-days (#496). Every map, merge and
# sort in this module keys on this, so a pin protects one *session* and the
# morning yoga can be completed while the evening ride stays pending.
_key = schemas.session_key


def _sorted_by_session(plan: list[dict]) -> list[dict]:
    """Plan ordered by ``(date, slot)`` — chronological, AM before PM."""
    return sorted(plan, key=_key)


# The hard planning priors a day breaks, as the persist gate last judged them
# (ai-trainer-ops#87). Read by the dashboard; never part of a day's content, so
# refreshing them is neither a change to narrate nor one a pin guards against.
PRIOR_NOTES = "priorNotes"


def _without_notes(plan: list[dict]) -> list[dict]:
    return [{k: v for k, v in day.items() if k != PRIOR_NOTES} for day in plan]


async def _with_prior_notes(
    db: AsyncSession, user: models.User, plan: list[dict], today: str
) -> list[dict]:
    """``plan`` with each day's ``priorNotes`` set from the priors it breaks.

    What a writer's rewrite did not fix reaches the athlete this way: as a note
    on the day, not a block (ai-trainer-ops#87, the owner's yes to #81 Q26). The
    athlete's states count too (ai-trainer-ops#112): intensity in a stated
    illness is worth a note whoever wrote it.
    """
    # A note is a hint, never a reason to lose the write it rides on.
    # In a savepoint: a failed read must not leave the plan write's
    # transaction unusable (ai-trainer-ops#338 C9).
    try:
        async with db.begin_nested():
            check = await plan_context.prior_check_for_user(
                db, user.id, date.fromisoformat(today)
            )
        departures = check(plan) if check is not None else []
    except Exception:
        logger.warning("Could not judge planning priors for the notes", exc_info=True)
        return plan
    notes: dict[date, set[str]] = {}
    # A week over its hours is noted on its sessions, not on every day.
    session_days = set()
    for day in plan:
        if isinstance(day, dict) and plan_priors.planned_minutes(day) > 0:
            try:
                session_days.add(date.fromisoformat(str(day.get("date") or "")[:10]))
            except ValueError:
                pass
    for departure in departures:
        if departure.prior in plan_priors.NOTED_PRIORS:
            for day in departure.dates:
                if (
                    departure.prior in plan_priors.WEEK_HOURS_PRIORS
                    and day not in session_days
                ):
                    continue
                notes.setdefault(day, set()).add(departure.prior)
    noted = []
    for day in _without_notes(plan):
        try:
            on = date.fromisoformat(str(day.get("date") or "")[:10])
        except ValueError:
            on = None
        if on in notes:
            day[PRIOR_NOTES] = sorted(notes[on])
        noted.append(day)
    return noted


def _day_content(day: dict) -> dict:
    """A day's content without the ``source`` / ``slot`` markers, for change detection.

    ``source`` is metadata about *who* set the day, not part of the workout, so
    it must be excluded when deciding whether a day actually changed (otherwise
    re-stamping would look like a change and cause needless churn). ``slot`` is
    excluded for a stronger reason: it is half the session *key*, so two days
    being compared already share it — and leaving it in would make the canonical
    gate's newly-emitted ``slot: 0`` look like a content change on every legacy
    day the first time #496 ships.

    The data markers are left out for the same reason: the gate strips them
    from a stored «title» on the next write, and that cleanup is not a change
    the coach should narrate.
    """
    return untrusted_text.unmark(
        {k: v for k, v in day.items() if k not in ("source", "slot", PRIOR_NOTES)}
    )


def _without_completion(day: dict) -> dict:
    """A day's content, leaving out whether it was done."""
    return {k: v for k, v in _day_content(day).items() if k != "completed"}


def _protect_user_pinned_days(
    proposed: list[dict], current_plan: list[dict]
) -> list[dict]:
    """Revert automated changes to user-pinned, not-yet-completed sessions.

    For any session whose *current* value is ``source == "user"`` and not completed,
    an automated proposal that would change its content is dropped in favour of
    the user's version. This is the core fix for the post-ride revert (#342).

    Ticking it done is not a change to its content. A synced ride that matched a
    session the athlete had set through the chat used to be refused here, so the
    week strip showed that day open while the dashboard called it done.
    """
    current_by_date = {_key(d): d for d in current_plan}
    result: list[dict] = []
    for day in proposed:
        current = current_by_date.get(_key(day))
        if (
            current is not None
            and current.get("source") == USER_SOURCE
            and not current.get("completed")
            and _without_completion(day) != _without_completion(current)
        ):
            result.append(current)
        else:
            result.append(day)
    return result


def _preserve_completed_days(plan: list[dict], current_plan: list[dict]) -> list[dict]:
    """Restore every completed session from the current plan, unchanged.

    A completed session is historical fact and must never be rewritten or dropped
    by an automated trigger (#345). The per-day update path already skips completed
    sessions (see ``apply_plan_updates``); this closes the same gap on the full-plan
    path, where the LLM can return a different version of a completed session, or omit
    it entirely (which ``merge_preserving_user_edits`` would then drop). User edits
    are not routed through here, so they can still set/correct completed sessions.

    Keyed per session, so ticking the morning yoga freezes *that* session while the
    evening ride stays open to automated adjustment (#496).
    """
    completed_by_date = {
        _key(d): d for d in current_plan if d.get("completed") and d.get("date")
    }
    if not completed_by_date:
        return plan
    result: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for day in plan:
        key = _key(day)
        result.append(completed_by_date[key] if key in completed_by_date else day)
        if day.get("date") is not None:
            seen.add(key)
    for key, day in completed_by_date.items():
        if key not in seen:
            result.append(day)
    return _sorted_by_session(result)


def _preserve_pinned_days(plan: list[dict], current_plan: list[dict]) -> list[dict]:
    """Restore user-pinned, not-yet-completed sessions the proposal dropped entirely.

    ``_protect_user_pinned_days`` only guards pinned sessions the proposal still
    *contains*; a full regenerate can shift the date window and omit a pinned
    future session altogether (#359). This closes that gap on the full-plan path by
    re-appending any ``source == "user"``, not-completed session that ``plan`` lost.
    Completed pinned sessions are already covered by ``_preserve_completed_days``.
    """
    pinned_by_date = {
        _key(d): d
        for d in current_plan
        if d.get("source") == USER_SOURCE and not d.get("completed") and d.get("date")
    }
    if not pinned_by_date:
        return plan
    present = {_key(d) for d in plan if d.get("date") is not None}
    missing = [day for key, day in pinned_by_date.items() if key not in present]
    if not missing:
        return plan
    return _sorted_by_session(plan + missing)


def _preserve_activity_days(
    plan: list[dict], current_plan: list[dict], activity_dates: set[str]
) -> list[dict]:
    """Restore current-plan days the athlete actually trained, unchanged.

    ``_preserve_completed_days`` only guards days carrying the ``completed`` flag,
    but that flag is set solely when the athlete ticks a workout by hand — a synced
    activity never sets it. So a day the athlete rode but never ticked is protected
    by neither the pin guard nor the completed guard, and a full regenerate whose
    window starts today drops yesterday's ridden day entirely. The ride↔plan
    snapshot then has nothing to point at and the dashboard shows "No planned
    workout found" for a completed ride. Keying on recorded activity dates closes
    that gap without depending on the manual flag; the matched day's *workout* already
    belongs to the completed ride and must not be rewritten or dropped by an automated
    trigger (mirrors ``_preserve_completed_days``).

    A protected day's ``completed`` / ``feedback`` markers are the one legitimate
    post-activity change, so an update that sets them is carried through onto the
    preserved workout — otherwise this guard would revert the very completion that
    activity sync marks on the matched day (the ``activity_import`` trigger).

    ``activity_dates`` is a set of *dates* (an activity is recorded against a date,
    not a slot), so every session on a trained date is protected — the athlete may
    have ridden either of a two-a-day's sessions, and neither should be dropped.
    """
    return _preserve_dated_workouts(plan, current_plan, activity_dates)


def _preserve_dated_workouts(
    plan: list[dict], current_plan: list[dict], dates: set[str]
) -> list[dict]:
    """Freeze the workouts on *dates* against an automated rewrite.

    The shared body of :func:`_preserve_activity_days` and
    :func:`_preserve_today`: restore each protected session's workout from the
    current plan, re-append it if the proposal dropped it, and let completion
    markers through (see :func:`_preserve_workout_carry_completion`).
    """
    protected = {
        _key(d): d for d in current_plan if d.get("date") and d["date"] in dates
    }
    if not protected:
        return plan
    result: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for day in plan:
        key = _key(day)
        result.append(
            _preserve_workout_carry_completion(protected[key], day)
            if key in protected
            else day
        )
        if day.get("date") is not None:
            seen.add(key)
    for key, day in protected.items():
        if key not in seen:
            result.append(day)
    return _sorted_by_session(result)


def _preserve_today(
    plan: list[dict],
    current_plan: list[dict],
    today: str,
    constraints: list[dict],
) -> list[dict]:
    """Freeze today's sessions against unattended automated rewrites (#651).

    The existing guards protect days that are pinned, completed, or already
    ridden. Today at 02:00 is none of those by definition, so it was the one day
    maximally exposed to the trigger the athlete can least see coming: the
    nightly job rewrote a Saturday long ride into a 45-minute recovery spin at
    02:00 that same Saturday, hours after the coach had confirmed the ride and
    hours before the athlete got up.

    A plan the athlete read last night and shaped their morning around must not
    change under them while they sleep. Only ``respect_pins`` (automated)
    triggers are held back — the athlete asking the coach to change today still
    works, because ``coach_chat`` and ``user_edit`` do not respect pins.

    An active hard constraint still wins: if the athlete is unavailable today,
    the constraint sanitizer's rest day is the correct outcome and restoring the
    session would reschedule training they already said they cannot do.
    """
    unconstrained = {
        d["date"]
        for d in current_plan
        if d.get("date") == today and not day_violates_constraint(d, constraints)
    }
    return _preserve_dated_workouts(plan, current_plan, unconstrained)


def _preserve_committed_days(
    plan: list[dict],
    current_plan: list[dict],
    commitments: list[dict],
    constraints: list[dict],
) -> list[dict]:
    """Hold automated writes out of a window the athlete agreed to (#667).

    Every guard above protects a day *somebody touched*: pinned, completed,
    ridden, today. An arrangement covers days nobody touched — the coach set
    Wednesday to strength precisely so that Thursday could hold the intervals,
    and Thursday, unclaimed, was rewritten into a second gym day. The pin worked
    exactly as designed and the athlete still lost the arrangement.

    Only ``respect_pins`` (automated) triggers are held back, like
    :func:`_preserve_today`: the athlete asking the coach to change a committed
    day still works, and the coach replaces the commitment when it does.

    An active hard constraint still wins. If the athlete has since said they are
    unavailable, the sanitizer's rest day is correct and restoring the agreed
    session would reschedule training they already ruled out.
    """
    if not commitments:
        return plan
    committed = plan_commitments.committed_dates(commitments)
    if not committed:
        return plan
    protected = {
        d["date"]
        for d in current_plan
        if d.get("date") in committed and not day_violates_constraint(d, constraints)
    }
    return _preserve_dated_workouts(plan, current_plan, protected)


def _preserve_workout_carry_completion(current: dict, proposed: dict) -> dict:
    """Keep ``current``'s workout but adopt ``proposed``'s completion markers.

    Freezes the trained day's workout content against an automated rewrite while
    letting a completion/feedback update land — the only change that legitimately
    happens to a day after the athlete trained it.
    """
    restored = dict(current)
    for marker in ("completed", "feedback"):
        if proposed.get(marker) is not None:
            restored[marker] = proposed[marker]
    return restored


def _stamp_source(
    plan: list[dict],
    current_plan: list[dict],
    source: PlanSource,
    *,
    asked: set[tuple[str, int]] | None = None,
) -> list[dict]:
    """Mark days whose content changed with this trigger's source.

    Unchanged days keep their existing source so the no-op check and the
    concurrent-edit merge stay stable (no spurious writes / summary refreshes).
    With ``asked``, a stored day the trigger did not ask to change keeps its
    source too, even where a pass on the way adjusted it: for a chat edit the
    source is "user", which pins the day against every automatic writer.
    """
    current_by_date = {_key(d): d for d in current_plan}
    stamped: list[dict] = []
    for day in plan:
        current = current_by_date.get(_key(day))
        unasked = asked is not None and _key(day) not in asked
        if current is not None and (
            unasked or _day_content(day) == _day_content(current)
        ):
            preserved = current.get("source")
            new_day = {k: v for k, v in day.items() if k != "source"}
            if preserved is not None:
                new_day["source"] = preserved
            stamped.append(new_day)
        else:
            stamped.append({**day, "source": source.name})
    return stamped


def _default_slot_for_date(plan: list[dict], date: str) -> int:
    """The slot a slot-less update for ``date`` targets: the day's first session.

    Every caller that predates two-a-days (and every single-session day) resolves
    to the legacy slot 0 through this. Picking the *lowest existing* slot rather
    than a hardcoded 0 means an update still lands when a day's only session sits
    at a higher slot — e.g. after the morning session was deleted (#496).
    """
    slots = [schemas.day_slot(d) for d in plan if str(d.get("date") or "") == date]
    return min(slots) if slots else 0


def _updates_by_session(
    plan: list[dict], plan_updates: list[dict]
) -> dict[tuple[str, int], dict]:
    """Key ``plan_updates`` by the session ``(date, slot)`` each one targets."""
    keyed: dict[tuple[str, int], dict] = {}
    for update in plan_updates:
        date = update.get("date")
        if not date:
            continue
        date = str(date)
        slot = update.get("slot")
        resolved = (
            schemas.day_slot(update)
            if slot is not None
            else _default_slot_for_date(plan, date)
        )
        keyed[(date, resolved)] = update
    return keyed


def apply_plan_updates(
    plan: list[dict], plan_updates: list[dict] | None
) -> list[dict] | None:
    """Merge per-session ``plan_updates`` into ``plan`` through the canonical model.

    Each changed session is validated as a ``PlanDay``, the update applied via
    ``schemas.merge_update`` (which keeps duration coherent and drops stale
    duration siblings, #422), and dumped back to a canonical camelCase dict.
    Completed sessions are never modified. Returns ``None`` when there is nothing
    to apply, so callers can cheaply detect a no-op.

    An update carrying a ``slot`` targets exactly that session; one without a slot
    targets the date's first session, which is how every pre-#496 caller keeps
    behaving unchanged on a single-session day.
    """
    if not plan_updates:
        return None
    updates_by_date = _updates_by_session(plan, plan_updates)
    if not updates_by_date:
        return None
    result: list[dict] = []
    for day in plan:
        key = schemas.session_key(day)
        if key in updates_by_date and not day.get("completed"):
            try:
                merged = schemas.merge_update(
                    schemas.PlanDay.model_validate(day),
                    schemas.PlanDayUpdateSchema.model_validate(updates_by_date[key]),
                )
            except Exception:  # noqa: BLE001 — drop one bad update, keep the day
                logger.warning(
                    "dropping invalid plan update for %s; keeping current day",
                    key,
                    exc_info=True,
                )
                result.append(day)
            else:
                result.append(merged.model_dump(by_alias=True, exclude_none=True))
        else:
            result.append(day)
    return result


# What the athlete trains on a day: its sport and kind, when, how long, at what
# targets, in what blocks and with which lifts. A day that differs from the
# stored one in none of these is the same session, however it is worded
# (ai-trainer-ops#391 C5). A field added to ``PlanDay`` that changes what the
# athlete trains belongs here too, or a change to it alone is dropped as a
# rewording.
_SESSION_SHAPE_KEYS = (
    "timeOfDay",
    "durationMinutes",
    "durationMinMinutes",
    "durationMaxMinutes",
    "targetPower",
    "targetHeartRate",
    "intervals",
    "strengthExercises",
)

# Kinds of session a heart rate does not steer: nothing is trained, or the
# work is sets and reps (ai-trainer-ops#391 C5).
_NO_HEART_RATE_TYPES = frozenset(
    {"rest", "off", "strength", "mobility", "yoga", "stretching"}
)


def holds_heart_rate_target(day: dict) -> bool:
    """Whether a heart-rate target can mean anything on ``day``: an endurance
    session, not a gym, mobility or rest day."""
    kind = str(day.get("workoutType") or day.get("workout_type") or "").strip()
    return (
        kind.lower() not in _NO_HEART_RATE_TYPES
        and schemas.day_sport(day) != SPORT_STRENGTH
    )


def without_misplaced_heart_rate(day: dict) -> dict:
    """``day`` without a heart-rate target when it is no endurance session.

    The nightly writer gave a strength day "111 bis 130 bpm" (ai-trainer-ops#391
    C5). The target goes from the field, the intervals and the words, as when a
    medication blunts the heart rate (#184); a day that names none is returned
    as it is.
    """
    if (
        not isinstance(day, dict)
        or holds_heart_rate_target(day)
        or not heart_rate_caution.sets_heart_rate_target(day)
    ):
        return day
    return heart_rate_caution.without_heart_rate_targets(day)


def session_shape(day: dict) -> dict:
    """What ``day`` has the athlete do, without the words that describe it.

    Title, description, purpose and focus points are left out: a run that only
    rewords them changes nothing the athlete trains.
    """
    canonical = without_misplaced_heart_rate(schemas.canonical_plan_day(day))
    shape = {key: canonical.get(key) for key in _SESSION_SHAPE_KEYS}
    shape["sport"] = schemas.day_sport(canonical)
    shape["workoutType"] = str(canonical.get("workoutType") or "").strip().lower()
    return shape


def material_updates(
    plan: list[dict], plan_updates: list[dict] | None
) -> tuple[list[dict], list[dict]]:
    """Split ``plan_updates`` into those that change a session and those that
    leave it as it is: ``(kept, dropped)``.

    The nightly run sent days back reworded with the session unchanged, a third
    of its changes over a month, each one a plan-history row and a chat message
    saying the day stays where it belongs (ai-trainer-ops#391 C5). The prompt
    asks it not to (#666); this holds it in code. An update is compared, merged
    as it would be stored, with the session it targets by :func:`session_shape`.
    A session not in the plan is an addition and always kept. Of several
    updates for one session only the last is applied (``apply_plan_updates``),
    so only the last is judged; the earlier ones are dropped.

    A pure rewording is dropped, not stored silently: the plan stays as the
    athlete read it unless what they train changes.
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    sessions = {
        schemas.session_key(day): day
        for day in plan
        if isinstance(day, dict) and day.get("date")
    }
    targets = [list(_updates_by_session(plan, [u])) for u in plan_updates or []]
    last = {t[0]: i for i, t in enumerate(targets) if t and t[0] in sessions}
    for index, update in enumerate(plan_updates or []):
        target = targets[index][0] if targets[index] else None
        current = sessions.get(target)
        if current is not None and last[target] != index:
            dropped.append(update)
            continue
        if current is None:
            kept.append(update)
            continue
        merged = apply_plan_updates([current], [update])
        after = merged[0] if merged else current
        if session_shape(after) == session_shape(current):
            dropped.append(update)
        else:
            kept.append(update)
    return kept, dropped


def valid_additions(additions: list[dict]) -> list[dict]:
    """The additions that are real days, each with a slot of its own.

    Patches go through the canonical merge; additions went into the plan raw
    (ai-trainer-ops#113). "2026-13-45" compares as a string inside the window,
    fractional watts were kept as written, and two additions on one new date
    both took slot 0, one session identity for two sessions.
    """
    valid: list[dict] = []
    taken: dict[str, set[int]] = {}
    for addition in additions:
        try:
            date.fromisoformat(str(addition.get("date") or ""))
            day = schemas.PlanDay.model_validate(addition)
        except ValueError:  # pydantic's ValidationError is one too
            logger.warning("Dropping an invalid addition for %r", addition.get("date"))
            continue
        used = taken.setdefault(day.date, set())
        if day.slot in used:
            day.slot = max(used) + 1
        used.add(day.slot)
        valid.append(day.model_dump(by_alias=True, exclude_none=True))
    return valid


def gap_day_sessions(
    plan: list[dict],
    plan_updates: list[dict] | None,
    today: str,
    *,
    horizon_days: int,
) -> list[dict]:
    """What ``plan_updates`` ask of the days the plan has no row for, as days.

    A rest day is a gap in the plan: no row. ``apply_plan_updates`` patches the
    rows there are, so a coach that moved Tuesday's session to Monday, a rest
    day, freed Tuesday and dropped the Monday half: the session was gone, and
    the reply said it had moved. Only a day in ``[today, today + horizon_days]``
    counts, the window the nightly job extends the plan in: last week, or a day
    three months out, is not a rest day of this plan.

    A rest day among them asks for what the day already is; ``commit_plan_updates``
    adds the others.
    """
    if not plan_updates:
        return []
    try:
        horizon = (date.fromisoformat(today) + timedelta(days=horizon_days)).isoformat()
    except (TypeError, ValueError):
        return []
    planned = {
        str(day.get("date"))
        for day in plan
        if isinstance(day, dict) and day.get("date")
    }
    return valid_additions(
        [
            u
            for u in plan_updates
            if isinstance(u, dict)
            and str(u.get("date") or "") not in planned
            and today <= str(u.get("date") or "") <= horizon
        ]
    )


def update_prior_check(
    prior_check: Callable[[list[dict] | None], list[plan_priors.PriorDeparture]] | None,
    plan: list[dict],
    today: date | None = None,
    constraints: list[dict] | None = None,
) -> Callable[[list[dict] | None], list[plan_priors.PriorDeparture]] | None:
    """Hold ``plan_updates`` to the priors on the days they change (ai-trainer-ops#87).

    The check merges the updates the way a commit does and returns the
    departures of the result that concern a date the updates name. ``None`` when
    there is no ``prior_check`` to build on.

    Without ``today`` the caller is a writer nobody watches (the nightly job,
    an automatic adaptation, a ride review), held to the hard priors, the
    athlete's states, the stated hours and a recovery week's target hours
    (``plan_priors.UNATTENDED_PRIORS``, ai-trainer-ops#112, #321, #419).

    With ``today`` it holds the updates to the same priors
    (``plan_priors.REPLY_PRIORS``, ai-trainer-ops#103 Q37), and also returns the
    race and state departures the result still has in the coming week, on any
    day and with no updates at all (``plan_priors.standing_departures``). The
    chat coach passes it: it is to make that protective change without being
    asked (ai-trainer-ops#103 Q33).

    With ``constraints`` it judges the plan the commit would store: the updates
    merged, then the gate (``sanitize_plan_for_constraints``). A limit per
    session said in the same message shortens the week before its hours are
    counted. Without them a reply was rewritten, and then noted, for 3.2 h
    against 3 stated, in a week the commit stored at 2.5 h
    (ai-trainer-ops#336). The availability filter a commit applies first drops
    training on a blocked date, which the gate turns into rest as well, so it
    changes nothing here.

    With ``today``, a recovery week over its target is returned only when the
    updates make it longer than it was: what the reply says about it
    (ai-trainer-ops#419). A change that shortens such a week, or moves a session
    inside it, needs no remark.
    """
    if prior_check is None:
        return None

    def as_stored(days: list[dict]) -> list[dict]:
        return sanitize_plan_for_constraints(days, constraints) if constraints else days

    def check(plan_updates: list[dict] | None) -> list[plan_priors.PriorDeparture]:
        merged = apply_plan_updates(plan, plan_updates)
        # A day the plan holds no entry for is held to the priors too: the
        # fill writes nothing else (ai-trainer-ops#391 C4).
        planned = {str(day.get("date")) for day in plan if isinstance(day, dict)}
        added = valid_additions(
            [
                u
                for u in plan_updates or []
                if isinstance(u, dict) and str(u.get("date") or "") not in planned
            ]
        )
        if merged is None and not added:
            if today is None:
                return []
            merged = plan
        merged = [*(merged if merged is not None else plan), *added]
        merged = as_stored(merged)
        dates = [u.get("date") for u in plan_updates or [] if isinstance(u, dict)]
        departures = prior_check(merged)
        priors = (
            plan_priors.UNATTENDED_PRIORS if today is None else plan_priors.REPLY_PRIORS
        )
        held = plan_priors.hard_departures_on(departures, dates, priors)
        if today is not None:
            stored = as_stored(plan)
            held += [
                d
                for d in departures
                if d.prior in plan_priors.LIGHT_WEEK_PRIORS
                and _lengthened(d, stored, merged)
            ]
            held += [
                d
                for d in plan_priors.standing_departures(departures, today)
                if d not in held
            ]
        return held

    return check


def _lengthened(
    departure: plan_priors.PriorDeparture, before: list[dict], after: list[dict]
) -> bool:
    """Whether ``after`` plans more minutes than ``before`` on the departure's days."""
    dates = {day.isoformat() for day in departure.dates}

    def minutes(plan: list[dict]) -> int:
        return sum(
            plan_priors.planned_minutes(day)
            for day in plan
            if isinstance(day, dict) and str(day.get("date")) in dates
        )

    return minutes(after) > minutes(before)


def full_plan_prior_check(
    prior_check: Callable[[list[dict] | None], list[plan_priors.PriorDeparture]] | None,
) -> Callable[[list[dict]], list[plan_priors.PriorDeparture]] | None:
    """Hold a whole new plan to the hard priors, the athlete's states and the
    stated hours on every day it has (ai-trainer-ops#87, #112, #321), and a
    recovery week to its target hours (#419)."""
    if prior_check is None:
        return None

    def check(plan: list[dict]) -> list[plan_priors.PriorDeparture]:
        dates = [d.get("date") for d in plan or [] if isinstance(d, dict)]
        return plan_priors.hard_departures_on(
            prior_check(plan), dates, plan_priors.UNATTENDED_PRIORS
        )

    return check


def merge_preserving_user_edits(
    base_plan: list[dict],
    proposed_plan: list[dict],
    current_plan: list[dict],
) -> list[dict]:
    """Combine a proposed plan with the current DB plan, protecting user edits.

    ``base_plan`` is the plan the trigger started from; ``proposed_plan`` is the
    (already constraint-enforced) plan it wants to write; ``current_plan`` is a
    fresh read from the database. A session the user changed concurrently — i.e.
    the current DB value differs from ``base_plan`` — is kept as-is and never
    overwritten by the proposal. Comparison is per session ``(date, slot)``, so a
    concurrent edit to the evening ride does not freeze the morning yoga (#496).
    """
    original_by_date = {_key(d): d for d in base_plan}
    current_by_date = {_key(d): d for d in current_plan}

    merged: list[dict] = []
    proposed_dates: set[tuple[str, int]] = set()
    for day in proposed_plan:
        key = _key(day)
        proposed_dates.add(key)
        original = original_by_date.get(key)
        current = current_by_date.get(key)
        if original is not None and current is not None and original == current:
            # Unchanged since the trigger read it — apply the proposal.
            merged.append(day)
        elif current is not None and original != current:
            # User edited this session concurrently — keep their version.
            merged.append(current)
        else:
            # Proposal added a brand-new session, or user deleted it — apply.
            merged.append(day)

    for key, current_day in current_by_date.items():
        if key not in proposed_dates:
            original_day = original_by_date.get(key)
            if original_day is None:
                # User added a session the proposal doesn't know about — keep it.
                merged.append(current_day)
            elif current_day != original_day:
                # User edited a session the proposal removed/rescheduled — keep it.
                merged.append(current_day)
            # else: unchanged and dropped by the proposal — let the proposal win.

    return _sorted_by_session(merged)


async def load_active_constraints(
    db: AsyncSession, user_id: str, *, today: str
) -> list[dict]:
    """Expire stale constraints and return the active hard constraints as dicts."""
    await crud.deactivate_expired_availability_constraints(db, user_id, today=today)
    rows = await crud.list_active_availability_constraints(db, user_id, today=today)
    return [
        schemas.AthleteAvailabilityConstraintSchema.model_validate(
            row, from_attributes=True
        ).model_dump(by_alias=True, mode="json")
        for row in rows
    ]


def _content_differs(a: dict | None, b: dict | None) -> bool:
    """Whether two day dicts differ in workout content (ignoring ``source``).

    One side missing counts as a change (a day added or removed).
    """
    if a is None or b is None:
        return a is not b
    return _day_content(a) != _day_content(b)


def _plan_day_changes(
    current_plan: list[dict],
    merged: list[dict],
    proposal: list[dict],
    source: PlanSource,
    reasons: dict[tuple[str, int], str] | None = None,
) -> list[dict]:
    """Build per-session history records for one plan write (#343).

    Emits an ``applied=True`` record for every session whose content actually
    changed, and — for pin-respecting (automated) triggers — an
    ``applied=False`` record for every existing session the proposal wanted to
    change but that was kept unchanged (blocked by a user pin or a completed
    session). ``source`` re-stamps alone never count as a change.

    Records are per session, not per date: a two-a-day whose PM ride was retuned
    logs one row for that session rather than one conflated row for the date, so
    the history stays a faithful diff of what the athlete actually saw (#496).

    ``reasons`` carries a deterministic rationale per session for a correction a
    guard made itself — the interference reverts (#715). It is recorded so the
    correction is attributable from the history alone; the athlete hears the rule
    through the coach's prompt, not through the narrator (see below).

    A guard revert lands on the ``applied=False`` record, never the
    ``applied=True`` one, and that is structural rather than incidental:
    reverting a session restores content already in the plan, so there is no
    diff to report. What the history has to say about it is that the trigger
    *wanted* a change and a rule stopped it — which is exactly what an
    ``applied=False`` row means (#343), now with the rule attached. Which is
    also why the narrator never sees it: it is handed ``applied=True`` changes
    only, and a revert produces none.
    """
    reasons = reasons or {}
    current_by = {_key(d): d for d in current_plan if d.get("date")}
    merged_by = {_key(d): d for d in merged if d.get("date")}
    changes: list[dict] = []
    for day_date, slot in sorted(set(current_by) | set(merged_by)):
        cur, new = current_by.get((day_date, slot)), merged_by.get((day_date, slot))
        if _content_differs(cur, new):
            change = {
                "date": day_date,
                "slot": slot,
                "old_day": cur,
                "new_day": new,
                "applied": True,
            }
            # A rest day a guard put in itself (#178, #189) is a change of its
            # own and says why. A revert never lands here: it leaves no diff.
            if reasons.get((day_date, slot)):
                change["reason"] = reasons[(day_date, slot)]
            changes.append(change)
    if source.respect_pins:
        for day in proposal:
            if not day.get("date"):
                continue
            key = _key(day)
            cur = current_by.get(key)
            if cur is None:
                continue
            if _content_differs(cur, day) and not _content_differs(
                cur, merged_by.get(key)
            ):
                blocked = {
                    "date": key[0],
                    "slot": key[1],
                    "old_day": cur,
                    "new_day": day,
                    "applied": False,
                }
                reason = reasons.get(key)
                if reason:
                    blocked["reason"] = reason
                changes.append(blocked)
    return changes


def _move_signature(day: dict | None) -> tuple | None:
    """Identify a workout well enough to recognise it on another date.

    Deliberately narrow — title, type and duration must *all* be present and
    equal. A looser match (title alone) would start reverting unrelated edits
    that happen to share a name, and this guard's whole value is that it fires
    only when a session genuinely relocated.

    A rest day has none. Every rest day carries the same title and no minutes,
    so any two of them looked like one session that had moved, and a day the
    writer had turned from rest into a ride went back to rest.
    """
    if not day or rest_days.is_rest(day):
        return None
    title = str(day.get("title") or "").strip().lower()
    workout_type = str(day.get("workoutType") or "").strip().lower()
    duration = day.get("durationMinutes")
    if not title or not workout_type or duration is None:
        return None
    return (title, workout_type, duration)


def _revert_orphaned_moves(
    merged: list[dict], current_plan: list[dict], proposal: list[dict], today: str
) -> list[dict]:
    """Undo the surviving half of a move whose other half was refused (#651).

    The guards above filter session by session, with no notion that two changes
    in one batch belong together. So when the nightly job moved a long ride from
    Saturday to Sunday, the Sunday half hit the athlete's pinned rest day and was
    correctly reverted — while the Saturday half applied anyway, and the ride
    existed on neither day. The pin did its job and still produced the worst
    possible outcome.

    Two halves can be refused:

    - The day the session was to go to. The move did not happen, so the day it
      came from keeps it.
    - The day it was to leave, for a rest day. It is still there, so the day
      that traded its rest for it gets the rest back, or it is ridden twice.

    Only a session that really changed days counts, by :func:`_move_signature`.
    A refused day that was to keep its session under other words brought nothing
    new, and a rebuild may use one title for several rides: a day the writer
    rewrote is given back only while the coming days hold fewer of that session
    than before (or, for the second half, more of it than the writer asked for).
    """
    current_by = {_key(d): d for d in current_plan if d.get("date")}
    merged_by = {_key(d): d for d in merged if d.get("date")}
    proposed_by = {_key(d): d for d in proposal if d.get("date")}
    refused = sorted(
        key
        for key, day in proposed_by.items()
        if key in current_by
        and _content_differs(current_by[key], day)
        and not _content_differs(current_by[key], merged_by.get(key))
    )

    def coming(by_key: dict, signature: tuple) -> int:
        return sum(
            key[0] >= today and _move_signature(day) == signature
            for key, day in by_key.items()
        )

    def days_from(key: tuple[str, int], other: tuple[str, int]) -> tuple:
        apart = date.fromisoformat(other[0]) - date.fromisoformat(key[0])
        return abs(apart.days), other

    given_back: set[tuple[str, int]] = set()
    for key in refused:
        stays = _move_signature(current_by[key])
        arriving = _move_signature(proposed_by[key])
        if arriving is not None and arriving != stays:
            missing = coming(current_by, arriving) > coming(merged_by, arriving)
            halves = [
                other
                for other, day in current_by.items()
                if missing
                and other[0] >= today
                and _move_signature(day) == arriving
                and _move_signature(merged_by.get(other)) != arriving
            ]
        elif stays is not None and rest_days.is_rest(proposed_by[key]):
            wanted = coming(proposed_by, stays)
            twice = (
                wanted <= coming(current_by, stays)
                and coming(merged_by, stays) > wanted
            )
            halves = [
                other
                for other, day in current_by.items()
                if twice
                and other[0] >= today
                and rest_days.is_rest(day)
                and _move_signature(merged_by.get(other)) == stays
            ]
        else:
            continue
        if halves:
            nearest = min(halves, key=lambda other: days_from(key, other))
            merged_by[nearest] = current_by[nearest]
            given_back.add(nearest)
    if not given_back:
        return merged
    restored = [
        current_by[_key(day)] if _key(day) in given_back else day for day in merged
    ]
    present = {_key(d) for d in restored if d.get("date") is not None}
    restored.extend(current_by[key] for key in given_back if key not in present)
    return _sorted_by_session(restored)


# Reverting one day can expose a collision with its other neighbour, so the
# check repeats. Bounded rather than looped to convergence: a plan that still
# collides after three passes is not one more revert away from being coherent,
# and grinding through the whole week day by day would be an automated writer
# quietly deleting a fortnight of training.
_MAX_COHERENCE_PASSES = 3


def _revert_new_incoherences(
    merged: list[dict], current_plan: list[dict], today: str
) -> list[dict]:
    """Undo an automated write that put colliding sessions on adjacent days (#665).

    Every other guard here asks whether *this* day may be written. None asks what
    the write did to the day next to it, which is how 2026-09-08 ended with
    strength on Wednesday and Thursday: the coach had pinned Wednesday and said
    in the day itself that it was protecting Thursday's intervals, then an
    automated write turned Thursday into a second gym day. The pin worked. Nobody
    had claimed Thursday, so nothing else looked.

    Only collisions this write *created* are reverted — one already present in
    ``current_plan`` is pre-existing, and undoing an unrelated edit over it would
    punish the write for someone else's mess. Of the two days, the later one is
    given back: the earlier is nearer to being ridden and more likely the one the
    athlete and coach just agreed on.

    A day with no previous version cannot be restored, so a collision created by
    *appending* to the plan is left alone and reported by the prompt instead.
    Deleting it would cost the athlete a session, which is the #651 mistake.
    """
    current_by = {_key(d): d for d in current_plan if d.get("date")}
    if not current_by:
        return merged
    before = plan_coherence.collision_keys(current_plan, today)
    result = merged
    for _ in range(_MAX_COHERENCE_PASSES):
        created = plan_coherence.collision_keys(result, today) - before
        if not created:
            break
        result_by = {_key(d): d for d in result if d.get("date")}
        # Only days this write actually changed can be handed back, and only to
        # the content that was there before it ran.
        changed = {
            key
            for key, day in result_by.items()
            if key in current_by and _content_differs(current_by[key], day)
        }
        restore: set[tuple] = set()
        for key in sorted(created):
            dates = plan_coherence.collision_dates(key)
            candidates = [k for k in changed if k[0] in dates]
            if candidates:
                restore.add(max(candidates))
        if not restore:
            break
        result = [
            current_by[_key(day)] if _key(day) in restore else day for day in result
        ]
    return result


# Reverting one session can expose a second interference pair, for the same
# reason the coherence gate repeats. Bounded for the same reason too: a plan that
# still interferes after three reverts is not one more revert away from being
# coachable, and grinding on would be an automated writer deleting a week.
_MAX_INTERFERENCE_PASSES = 3

# Which session a revert gives back, and how that reads in the history row. The
# gym session by preference: it is the companion load, and the key endurance
# session is what the week is built around — reverting the quality session to
# protect the lifting would be the trade backwards.
_INTERFERENCE_REVERTED_STRENGTH = (
    " The gym session was reverted to what the plan held before this write."
)
# Two wordings for the key side rather than one, because "the gym session was not
# this write's to give back" is true for two different reasons and the recorded
# rationale has to say which. Conflating them put a false sentence in
# ``plan_day_history`` whenever the gym session was the newly appended one.
_INTERFERENCE_REVERTED_KEY_UNCHANGED = (
    " This write did not change the gym session, so it was not this write's to"
    " give back; the session it clashes with was reverted instead."
)
_INTERFERENCE_REVERTED_KEY_NEW = (
    " The gym session is new and has no earlier version to restore, so the"
    " session it clashes with was reverted instead."
)


def _revert_new_interference(
    merged: list[dict], current_plan: list[dict], today: str
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """Undo a write that put a gym session where it costs a key session (#715).

    The same discipline as :func:`_revert_new_incoherences`, one step further
    into coaching: only interference *this write created* is reverted, and only
    to content that was already in the plan. A pair already sitting in
    ``current_plan`` is pre-existing, and undoing an unrelated edit over it would
    punish this write for someone else's mess.

    What differs is which of the two sessions is given back. The coherence gate
    hands back the later day, because its two days are interchangeable — either
    could be the duplicate. Here they are not: one is a key endurance session and
    one is the gym work scheduled around it, so the gym session is reverted by
    preference and the key session only when the gym session predates this write
    and there is nothing to give back on that side. A pair where neither session
    has a previous version is left alone entirely and reported to the coach
    instead; deleting an appended session to resolve it would cost the athlete a
    session, which is the #651 mistake.

    Returns the plan and the rationale per reverted session, so the correction is
    attributable in ``plan_day_history`` whether or not the narrator runs.
    """
    current_by = {_key(d): d for d in current_plan if d.get("date")}
    if not current_by:
        return merged, {}
    before = set(interference.interference_keys(current_plan, today))
    result = merged
    reasons: dict[tuple[str, int], str] = {}
    for _ in range(_MAX_INTERFERENCE_PASSES):
        created = {
            key: finding
            for key, finding in interference.interference_keys(result, today).items()
            if key not in before
        }
        if not created:
            break
        result_by = {_key(d): d for d in result if d.get("date")}
        # Only sessions this write actually changed can be handed back, and only
        # to the content that was there before it ran.
        changed = {
            key
            for key, day in result_by.items()
            if key in current_by and _content_differs(current_by[key], day)
        }
        restore: dict[tuple[str, int], str] = {}
        # Heaviest first, so when two findings compete for one session the
        # heavier one decides which side of its pair is given back.
        for finding in sorted(created.values(), key=lambda f: -f["weight"]):
            strength_key = (finding["strength_date"], finding["strength_slot"])
            sides = (
                (strength_key, _INTERFERENCE_REVERTED_STRENGTH),
                (
                    (finding["key_date"], finding["key_slot"]),
                    _INTERFERENCE_REVERTED_KEY_UNCHANGED
                    if strength_key in current_by
                    else _INTERFERENCE_REVERTED_KEY_NEW,
                ),
            )
            for candidate, suffix in sides:
                if candidate in changed and candidate not in restore:
                    restore[candidate] = (
                        interference.finding_statement(finding) + suffix
                    )
                    break
        if not restore:
            break
        result = [
            current_by[_key(day)] if _key(day) in restore else day for day in result
        ]
        reasons.update(restore)
    return result, reasons


# Reverting one run can leave the week still over its ceiling, so the detection
# repeats — and is bounded for the reason every other repeat here is: a plan still
# over the ceiling after three reverts is not one more revert away from being
# coachable, and grinding on would be an automated writer deleting a running
# block the athlete may have asked for.
_MAX_RUN_OVERLOAD_PASSES = 3

_RUN_OVERLOAD_REVERTED = (
    " The run was reverted to the duration the plan held before this write."
)


def _run_minutes_added(previous: dict | None, proposed: dict | None) -> float:
    """How much running ``proposed`` adds to this session over ``previous``.

    Negative or zero when the write left the session alone or made it shorter —
    and that sign is load-bearing. A write that shortens Tuesday's run while
    lengthening Saturday's puts Tuesday in the same overloaded window, and
    "reverting" Tuesday would hand back the *longer* version and raise the week's
    volume. The guard would then have made the thing it fired on worse.
    """
    before = run_durability.planned_run_minutes(previous) or 0.0
    after = run_durability.planned_run_minutes(proposed) or 0.0
    return after - before


def _revert_new_run_overload(
    merged: list[dict],
    current_plan: list[dict],
    today: str,
    exposure: run_durability.RunExposure,
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """Undo a write that pushed running past what the athlete's legs have met (#717).

    The same discipline as :func:`_revert_new_interference`: only an overload
    *this write created*, only by restoring content the plan already held, and
    never by deleting a session. A week that was already over the ceiling is not
    this write's doing, and a run appended with no previous version is left in
    place and reported to the coach — shortening it to fit would be the silent
    clamp #717 explicitly rules out, and deleting it would be #651.

    Which session is handed back is decided by two facts in order: the finding
    with the largest excess goes first, and within it the longest run that this
    write actually lengthened. The longest run is both the biggest contributor to
    the excess and the most concentrated exposure in the window, so it is the one
    revert that does the most to bring the week back.

    Note what this guard cannot do, and why that is the right shape: it runs only
    for pin-respecting (automated) triggers, so an athlete who asks the coach for
    a bigger running week gets it. The ceiling brakes the writer that cannot feel
    the athlete's shins, not the athlete.
    """
    current_by = {_key(d): d for d in current_plan if d.get("date")}
    if not current_by:
        return merged, {}
    ceiling = run_durability.run_volume_ceiling(exposure)
    before = set(
        run_durability.run_overload_keys(current_plan, exposure, ceiling, today)
    )
    result = merged
    reasons: dict[tuple[str, int], str] = {}
    for _ in range(_MAX_RUN_OVERLOAD_PASSES):
        created = {
            key: finding
            for key, finding in run_durability.run_overload_keys(
                result, exposure, ceiling, today
            ).items()
            if key not in before
        }
        if not created:
            break
        result_by = {_key(d): d for d in result if d.get("date")}
        # Only sessions this write made *longer* can be handed back, and only to
        # the content that was there before it ran.
        lengthened = {
            key
            for key, day in result_by.items()
            if key in current_by
            and _content_differs(current_by[key], day)
            and _run_minutes_added(current_by[key], day) > 0
        }
        restore: dict[tuple[str, int], str] = {}
        for finding in sorted(created.values(), key=lambda f: -f["excess_minutes"]):
            for session in sorted(finding["sessions"], key=lambda s: -s["minutes"]):
                candidate = (session["date"], session["slot"])
                if candidate in lengthened and candidate not in restore:
                    restore[candidate] = (
                        run_durability.finding_statement(finding)
                        + _RUN_OVERLOAD_REVERTED
                    )
                    break
        if not restore:
            break
        result = [
            current_by[_key(day)] if _key(day) in restore else day for day in result
        ]
        reasons.update(restore)
    return result, reasons


def _with_the_athletes_sport(day: dict, sports) -> dict:
    """``day`` with the athlete's only sport when it names none (ai-trainer-ops#117).

    No plan prompt asked for a sport, and a day without one is cycling. So a
    running-only athlete's "Easy run 45 min" was stored as a ride: no run ever
    matched it, the run-volume guard never ran, and its description was told to
    use watts. Only when the athlete plans exactly one sport besides strength,
    and only for a day that names none and is no gym or rest day.
    """
    if not isinstance(day, dict) or day.get("sport") or day.get("sportType"):
        return day
    kind = str(day.get("workoutType") or day.get("workout_type") or "").strip().lower()
    if kind in ("", "rest", "off", "strength"):
        return day
    endurance = {
        schemas.normalise_plan_sport(sport)
        for sport in sports or []
        if schemas.normalise_plan_sport(sport) != SPORT_STRENGTH
    }
    if len(endurance) != 1:
        return day
    (only,) = endurance
    return day if only == schemas.DEFAULT_PLAN_SPORT else {**day, "sport": only}


def _without_unearned_watts(day: dict, ftp: float | None) -> dict:
    """``day`` without watts nobody can ride to (ai-trainer-ops#117).

    Watts are a target only for a ride at a known FTP. For an athlete with no
    FTP they are invented, and a run in watts cannot be executed. The words of
    the session stay; the numbers that cannot be meant go.
    """
    if not isinstance(day, dict):
        return day
    if ftp and ftp > 0 and schemas.day_sport(day) == schemas.DEFAULT_PLAN_SPORT:
        return day
    cleaned = {k: v for k, v in day.items() if k != "targetPower"}
    intervals = day.get("intervals")
    if isinstance(intervals, list):
        cleaned["intervals"] = [
            {k: v for k, v in interval.items() if k != "power"}
            if isinstance(interval, dict)
            else interval
            for interval in intervals
        ]
    return cleaned


def _with_class_watts(day: dict, ftp: float | None) -> dict:
    """``day`` with the watts its class sets at the profile ``ftp``
    (:func:`domain.power_targets.with_class_target`, ai-trainer-ops#391 C1).

    Only a ride has watts: a run, a walk or a gym day is left as it is. A
    terrain ride (MTB, gravel) has none either: power swings with the ground
    there, and it is guided by feel and heart rate (ai-trainer-ops#391 C3).
    """
    if not isinstance(day, dict):
        return day
    return power_targets.with_class_target(
        day,
        ftp,
        ride=schemas.day_sport(day) == schemas.DEFAULT_PLAN_SPORT,
        terrain=ride_terrain.is_terrain_day(day),
    )


# The writers whose sessions a long-ride day widens (ai-trainer-ops#391 C3):
# the plan's own writers. Not the athlete's edit of a day (their length is
# theirs), nor the chat, where the reply has just named a length: a ride made
# easy on a sore knee came back half an hour longer at its upper end
# (ai-trainer-ops#427). And not the writers that only hold, restore or mark
# sessions, whose changed days would otherwise be lengthened on the way.
LONG_RIDE_WRITERS = frozenset(
    {
        "generate",
        "history_rebuild",
        "history_review",
        "nightly_maintenance",
        "adapt",
        "auto_adapt",
        "ride_review",
        "next_ride",
    }
)


# The writers whose sessions get the heart rate of their class from the athlete's
# zones (ai-trainer-ops#449). Not the chat: an athlete who names a heart rate of
# their own, from a lab test say, gets it as the reply promised. Nor their edits.
ZONE_HEART_RATE_WRITERS = LONG_RIDE_WRITERS | {"heart_rate_zones"}


def with_zone_heart_rate(day: dict, user: models.User) -> dict:
    """``day`` with its heart rate from the athlete's zones, when it is a ride
    (:func:`domain.heart_rate_zones.with_class_heart_rate`)."""
    if (
        not isinstance(day, dict)
        or schemas.day_sport(day) != SPORT_CYCLING
        or not heart_rate_zones.sets_targets(user)
    ):
        return day
    return heart_rate_zones.with_class_heart_rate(day, heart_rate_zones.for_user(user))


async def _with_long_ride_windows(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    *,
    asked: set,
    base_by_key: dict,
    today: str,
) -> list[dict]:
    """``plan`` with the endurance rides this write asks for on a long-ride day
    set to the long-ride window (``domain.ride_terrain``, ai-trainer-ops#391 C3).

    Not a session this write made shorter than it was: a ride cut for time
    stays cut. Nor in a week that is meant to be light, or past the hours the
    athlete stated for the week (``ride_terrain.with_long_ride_windows``). The
    athlete's history is read only when a session is left to widen on a weekend.
    """

    def upper(day: dict) -> int | None:
        return duration_range(day)[1]

    def shortened(day: dict) -> bool:
        before = base_by_key.get(_key(day))
        now = upper(day)
        return (
            now is not None and isinstance(before, dict) and (upper(before) or 0) > now
        )

    widen = {
        _key(day)
        for day in plan
        if isinstance(day, dict)
        and _key(day) in asked
        and str(day.get("date") or "") >= today
        and ride_terrain.weekday_name(day.get("date")) in ride_terrain.WEEKEND
        and not shortened(day)
    }
    if not widen:
        return plan
    rides = await crud.get_ride_metrics_history(db, user.id, limit=120)
    day_names = ride_terrain.long_ride_days(
        rides,
        training_days=user.training_days,
        today=date.fromisoformat(today),
    )
    if not day_names:
        return plan
    now = date.fromisoformat(today)
    weeks = await plan_context.season_weeks_for_user(db, user.id, now)
    windows = season_plan.ride_windows(weeks)
    return ride_terrain.with_long_ride_windows(
        plan,
        widen=widen,
        days=day_names,
        window=ride_terrain.long_ride_window(rides, today=now),
        targets=windows,
        week_limits=season_plan.week_limits(weeks),
        light_weeks=frozenset(
            week.start
            for week in weeks
            if week.light
            # Where the season gives the long ride a length, a week without one
            # has a reason, an illness say (ai-trainer-ops#433).
            or (
                windows
                and week.start not in windows
                and week.phase != training_phase.HEALTH
            )
        ),
        weekly_minutes=round(user.weekly_hours * 60) if user.weekly_hours else None,
        done_minutes=plan_priors.recorded_minutes_by_date(rides, now),
        today=now,
    )


# The writers of a whole new plan. Their recovery weeks, and the two weeks before a
# race (ai-trainer-ops#452), are brought to the target
# by code when the one rewrite was not enough (ai-trainer-ops#445). Not the
# writers of single days: the athlete's own change stays as they asked for it.
WHOLE_PLAN_WRITERS = frozenset({"generate", "history_rebuild"})
# The writers that give back what an illness or a warning sign took. The week was
# planned around the gap meanwhile, so a session handed back whole can lift it over
# its target: only the weeks they give something back to are brought to it.
GIVING_BACK_WRITERS = frozenset({"illness_return", "clearance_return"})


async def _with_recovery_week_limits(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    *,
    current_plan: list[dict],
    activity_dates: set[str],
    constraints: list[dict],
    commitments: list[dict],
    today: str,
    changed_only: bool = False,
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """``plan`` with its recovery weeks, and the two weeks before a race, inside
    their target (``recovery_week_limit``), and why, per session changed.
    ``changed_only``: of these, the weeks with a session this write changes.

    Closed are the days done or ridden, set by the athlete, asked for by them
    (a required session), agreed on in the chat, and today where the stored plan
    has it already.
    """
    now = date.fromisoformat(today)
    # In a savepoint, as the notes: a failed read costs the limit, not the plan.
    try:
        async with db.begin_nested():
            rows = await plan_context.athlete_activity_history(db, user.id)
            inputs = await plan_context.prior_inputs(db, user.id, now, rows)
    except Exception:
        logger.warning("Could not read the recovery weeks' targets", exc_info=True)
        return plan, {}
    if not inputs or not (inputs["recovery_weeks"] or inputs["taper_weeks"]):
        return plan, {}
    done = inputs["done_minutes_by_date"]
    closed = (
        set(activity_dates)
        | {when.isoformat() for when, minutes in done.items() if minutes}
        | {
            str(d.get("date"))
            for d in current_plan
            if d.get("completed")
            or d.get("source") == USER_SOURCE
            or str(d.get("date")) == today
        }
        | plan_commitments.committed_dates(commitments)
        | {
            str(c.get("constraintDate"))
            for c in constraints
            if c.get("constraintType") == "required_workout"
        }
    )
    stored = {_key(day): day for day in current_plan}
    changed = {
        when - timedelta(days=when.weekday())
        for day in plan
        if day.get("date") and _content_differs(stored.get(_key(day)), day)
        for when in [date.fromisoformat(str(day["date"]))]
    }
    held, reasons = plan, {}
    for targets, hard_sessions, words in (
        (
            inputs["recovery_weeks"],
            season_plan.RECOVERY_HARD_SESSIONS[1],
            recovery_week_limit.RECOVERY,
        ),
        # The last two weeks before a race (ai-trainer-ops#452).
        (
            inputs["taper_weeks"],
            season_plan.HARD_SESSIONS[training_phase.TAPER][1],
            recovery_week_limit.TAPER,
        ),
    ):
        held, why = recovery_week_limit.within_limits(
            held,
            plan_priors.recovery_week_loads(
                held,
                now,
                {
                    monday: hours
                    for monday, hours in targets.items()
                    if not changed_only or monday in changed
                },
                done,
                inputs["last_week_minutes"],
            ),
            inputs["long_sessions"],
            today=now,
            closed=closed,
            hard_sessions=hard_sessions,
            words=words,
        )
        reasons |= why
    # A hard ride made easy gets the watts and the heart rate of an easy one: those
    # of each class were set before this step.
    return [
        with_zone_heart_rate(_with_class_watts(day, user.current_ftp), user)
        if day.get("workoutType") != before.get("workoutType")
        # An endurance ride with steps counts as hard, and keeps its class.
        or (before.get("intervals") and not day.get("intervals"))
        else day
        for before, day in zip(plan, held)
    ], reasons


def _open_where_a_session_left(
    written: list[dict], moved: list[dict]
) -> set[tuple[str, int]]:
    """The sessions of the weeks in which one left its day, for the second look at
    the long ride.

    The long-ride window is set on the plan as written. A ride that then moves
    from a day off to a training day (ai-trainer-ops#438) came after that: a
    Friday ride kept its length on Saturday, below the week's target, and one
    that was long enough on Friday kept Saturday's short, before a weekday cut
    it to two hours (ai-trainer-ops#433).
    """

    def week(day: dict) -> date:
        when = date.fromisoformat(str(day["date"])[:10])
        return when - timedelta(days=when.weekday())

    sessions = {_key(d) for d in moved if not rest_days.is_rest(d)}
    left = {
        week(d)
        for d in written
        if d.get("date") and not rest_days.is_rest(d) and _key(d) not in sessions
    }
    return {_key(d) for d in moved if d.get("date") and week(d) in left}


def _to_canonical_day(day: dict) -> dict:
    """This module's name for :func:`schemas.canonical_plan_day`.

    The implementation moved to ``schemas`` so the constraint gate could reach
    it without importing the pipeline (ai-trainer-ops#38). The name is kept
    because this is the persist gate's vocabulary and its call sites read better
    for it.
    """
    return schemas.canonical_plan_day(day)


async def _held_for_health(
    db: AsyncSession, user: models.User, plan: list[dict], today: str
) -> tuple[list[dict], dict[tuple[str, int], str]]:
    """``clearance_hold.hold``, then ``illness_guard.guard``, over the athlete's
    states, with the days done or ridden left as they are. One query when no
    warning sign or illness is open."""
    day = date.fromisoformat(today)
    states = await crud.list_relevant_states(db, user.id, day)
    if not any(
        s.kind in (athlete_states.KIND_CLEARANCE, athlete_states.KIND_MONO)
        or athlete_states.is_ill(s.kind)
        for s in states
    ):
        return plan, {}
    dates = [str(d.get("date")) for d in plan if d.get("date")]
    done = set(await crud.get_recorded_activity_dates(db, user.id, dates))
    plan, reasons = clearance_hold.hold(plan, states, today=day, done=done)
    plan, ill_reasons = illness_guard.guard(plan, states, today=day, done=done)
    return plan, {**reasons, **ill_reasons}


async def _enforce_and_persist(
    db: AsyncSession,
    user: models.User,
    proposed_plan: list[dict],
    *,
    base_plan: list[dict],
    constraints: list[dict],
    commitments: list[dict],
    source: PlanSource,
    today: str,
) -> PlanCommitResult:
    # The sessions this trigger asked to change: where its proposal differs from
    # the plan it read. Only these take its source when stamped below. A pass
    # that adjusts another day on the way (the FTP and zone alignment, the
    # canonical backfill, a struck sentence) does not make that day the
    # trigger's: a chat edit pinned such days as the athlete's own, and no
    # automatic writer could adapt them again (review of 2026-11-01,
    # ai-trainer-ops#338 C1).
    base_by_key = {_key(d): d for d in base_plan}
    asked = {
        _key(d)
        for d in proposed_plan
        if _day_content(d) != _day_content(base_by_key.get(_key(d), {}))
    }
    # The athlete's only sport for a day that names none, before the canonical
    # gate fills in cycling (ai-trainer-ops#117).
    proposed_plan = [
        _with_the_athletes_sport(day, user.sports) for day in proposed_plan
    ]
    # Give every proposed day coherent, canonical fields before anything reads
    # them: the PlanDay gate reconciles the duration scalar vs min/max window and
    # preserves unknown keys (#368, #422).
    proposed_plan = [_to_canonical_day(day) for day in proposed_plan]

    # The passes below rewrite a day's targets and words. From today on only: a
    # past day keeps what the athlete was given and rode to, or every chat edit
    # rewrites months of sessions and the change log books them under the
    # reply (ai-trainer-ops#315).
    def coming(day: dict) -> bool:
        return str(day.get("date") or today) >= today

    proposed_plan = [
        _without_unearned_watts(day, user.current_ftp) if coming(day) else day
        for day in proposed_plan
    ]
    # No heart-rate target on a gym, mobility or rest day (ai-trainer-ops#391 C5).
    proposed_plan = [
        without_misplaced_heart_rate(day) if coming(day) else day
        for day in proposed_plan
    ]
    # No heart-rate target while a medication blunts the heart rate (#184).
    if getattr(user, "heart_rate_targets_off", False):
        proposed_plan = [
            heart_rate_caution.without_heart_rate_targets(day) if coming(day) else day
            for day in proposed_plan
        ]
    # The words and the watts of a session must say the same thing (ops#75), and
    # the FTP the words name is the one the watts come from (ops#147). The
    # session's class sets its watts last, from the profile FTP and the one
    # zone table, whatever the writer gave (ai-trainer-ops#391 C1): on the
    # sessions this write asks to change. A session it leaves alone keeps its
    # watts; changed on the way, each would read as a change this write wanted,
    # be narrated, and count as half of a move the guards then revert. The
    # stored sessions were aligned once by a migration, and a new FTP rebuilds
    # the plan (#206).
    proposed_plan = [
        zone_label.with_profile_ftp(
            _with_class_watts(
                zone_label.align_target_to_named_zone(day, user.current_ftp),
                user.current_ftp,
            )
            if _key(day) in asked
            else zone_label.align_target_to_named_zone(day, user.current_ftp),
            user.current_ftp,
        )
        if coming(day)
        else day
        for day in proposed_plan
    ]
    # And its heart rate, from the one set of zones (ai-trainer-ops#449).
    if source.trigger in ZONE_HEART_RATE_WRITERS:
        proposed_plan = [
            with_zone_heart_rate(day, user)
            if coming(day) and _key(day) in asked
            else day
            for day in proposed_plan
        ]
    # An endurance ride on a long-ride day is a window of two to four hours
    # (ai-trainer-ops#391 C3), before the gate: a cap the athlete set wins.
    if source.trigger in LONG_RIDE_WRITERS:
        proposed_plan = await _with_long_ride_windows(
            db,
            user,
            proposed_plan,
            asked=asked,
            base_by_key=base_by_key,
            today=today,
        )
    enforced = sanitize_plan_for_constraints(proposed_plan, constraints)
    # Locked and read fresh (#282): the merge below protects whatever changed
    # since the trigger read the plan, which only works if this is the plan as
    # it stands now, and no other writer replaces it before the upsert.
    current_row = await crud.get_training_plan_for_update(db, user.id)
    current_plan = current_row.plan if current_row is not None else []
    # The sanitized proposal before edit-protection — what the trigger "wanted",
    # used to log automated changes that a pin/completed-day then blocked.
    proposal = enforced
    # Rationales a guard recorded for a correction it made itself. Empty for
    # user-driven triggers, which skip the guards entirely.
    guard_reasons: dict[tuple[str, int], str] = {}
    if source.respect_pins:
        enforced = _protect_user_pinned_days(enforced, current_plan)
    merged = merge_preserving_user_edits(base_plan, enforced, current_plan)
    if source.respect_pins:
        merged = _preserve_completed_days(merged, current_plan)
        merged = _preserve_pinned_days(merged, current_plan)
        # A synced activity never sets the manual ``completed`` flag, so protect
        # every current-plan day the athlete actually trained from being dropped
        # or rewritten by this automated trigger (#468 follow-up).
        activity_dates = await crud.get_recorded_activity_dates(
            db, user.id, [d["date"] for d in current_plan if d.get("date")]
        )
        merged = _preserve_activity_days(merged, current_plan, activity_dates)
        # Today is not pinned, completed or ridden at 02:00, so none of the
        # guards above covered the day the athlete is about to ride (#651).
        merged = _preserve_today(merged, current_plan, today, constraints)
        # An arrangement covers days nobody pinned — that is the point of it,
        # and why every guard above missed it (#667).
        merged = _preserve_committed_days(
            merged, current_plan, commitments, constraints
        )
        # A move is one decision across two days; applying only the half that
        # cleared the guards deletes the session outright (#651).
        merged = _revert_orphaned_moves(merged, current_plan, proposal, today)
        # Then the two week-shaped guards, because they read the finished week:
        # every guard above protects a day in isolation, and a write can satisfy
        # all of them while still stacking two gym days back to back (#665) or
        # dropping heavy squats the day before the intervals (#715).
        merged = _revert_new_incoherences(merged, current_plan, today)
        merged, guard_reasons = _revert_new_interference(merged, current_plan, today)
        # The durability ceiling is the one week-shaped guard that needs history
        # rather than the plan: how much running the athlete's legs have actually
        # met is not written anywhere in the week being enforced (#717). Asked
        # only when the enforced week actually contains a run, so a pure
        # cyclist's nightly write does not pay for a history query that could not
        # change its outcome — every finding names a planned run session, and
        # there are none.
        if run_durability.plan_has_running(merged, today):
            exposure = await plan_context.athlete_run_exposure(db, user.id, today)
            merged, run_reasons = _revert_new_run_overload(
                merged, current_plan, today, exposure
            )
            # No key can appear in both: a session the interference guard handed
            # back now matches ``current_plan``, so the durability guard no
            # longer sees it as lengthened by this write.
            guard_reasons.update(run_reasons)
        # All of those guards hand a session back, and a session handed back can
        # be one half of a move whose other half already applied — exactly the
        # #651 failure mode, re-entered from a guard that runs after the repair.
        # So the repair runs again over the finished week.
        merged = _revert_orphaned_moves(merged, current_plan, proposal, today)
        # Rest days and training days, last, on the finished week (#178, #189):
        # only the automatic writers, and only days nothing above protects.
        if source.trigger in rest_days.GUARDED_TRIGGERS:
            activities = await db.scalar(
                select(func.count())
                .select_from(models.RideMetric)
                .where(models.RideMetric.user_id == user.id)
            )
            # A day this write leaves as it was is not this write's to judge:
            # the nightly run that only appends days must not reshape the rest.
            before: dict[str, list[dict]] = {}
            for d in current_plan:
                before.setdefault(str(d.get("date")), []).append(_without_notes([d])[0])
            after: dict[str, list[dict]] = {}
            for d in merged:
                after.setdefault(str(d.get("date")), []).append(_without_notes([d])[0])
            settled = set(activity_dates) | {
                str(d.get("date"))
                for d in current_plan
                if d.get("completed") or d.get("source") == USER_SOURCE
            }
            protected = settled | {
                iso for iso, days in after.items() if before.get(iso) == days
            }
            no_data_yet = int(activities or 0) < plan_inputs.COLD_START_ACTIVITIES
            # First a session on another day than the athlete's goes to a free
            # training day of its week. The guard alone took the session and
            # left the rest day the writer had put there: an empty week
            # (ai-trainer-ops#438).
            written = merged
            merged, move_reasons = training_day_moves.onto_training_days(
                merged,
                training_days=user.training_days,
                no_data_yet=no_data_yet,
                today=today,
                protected=protected,
                closed=settled | plan_commitments.committed_dates(commitments),
                allows=lambda day: not day_violates_constraint(day, constraints),
            )
            guard_reasons.update(move_reasons)
            merged, rest_reasons = rest_days.guard(
                merged,
                training_days=user.training_days,
                no_data_yet=no_data_yet,
                today=today,
                protected=protected,
                # Nothing stored before this write: the sign-up plan, whose
                # first day is today (ai-trainer-ops#234).
                first_plan=not current_plan,
            )
            guard_reasons.update(rest_reasons)
            if source.trigger in LONG_RIDE_WRITERS:
                merged = await _with_long_ride_windows(
                    db,
                    user,
                    merged,
                    asked=_open_where_a_session_left(written, merged)
                    & {_key(d) for d in merged if str(d.get("date")) not in protected}
                    & (asked | set(move_reasons)),
                    # What stood on the day a session came to says nothing about
                    # whether that session was cut.
                    base_by_key={
                        k: d for k, d in base_by_key.items() if k not in move_reasons
                    },
                    today=today,
                )
            # A day the athlete prefers over another gets the week's key or long
            # session first (ai-trainer-ops#204), on the same days the rest-day
            # rule may change.
            merged, preference_reasons = day_preference.apply(
                merged,
                preferences=getattr(user, "day_preferences", None),
                training_days=user.training_days,
                today=today,
                protected=protected,
            )
            guard_reasons.update(preference_reasons)
        # Every guard above hands a session back without asking the constraints:
        # a pinned day, half of a move, gym work the interference guard restored
        # or a key session a preference moved could land on a date the athlete
        # ruled out, and the run's message then calls that day free while it
        # trains (ai-trainer-ops#316). The gate again, last; a day already ridden
        # or done stays as it is.
        done = set(activity_dates) | {
            str(d.get("date")) for d in merged if d.get("completed")
        }
        merged = [
            day if str(day.get("date")) in done else gated
            for day, gated in zip(
                merged, sanitize_plan_for_constraints(merged, constraints)
            )
        ]
    # A warning sign holds every session until a doctor has checked it, whoever
    # writes, but the athlete's own edit (ai-trainer-ops#338, A1, the owner's
    # decision of 2026-11-02). A fever rests every session and an illness
    # without one takes the intensity out, the same way (ai-trainer-ops#384, the
    # owner's decision of 2026-12-15). Last, so no guard above hands a session
    # back.
    hold_reasons: dict[tuple[str, int], str] = {}
    if source.trigger != "user_edit":
        merged, hold_reasons = await _held_for_health(db, user, merged, today)
        guard_reasons.update(hold_reasons)
    # After every step that moves, lengthens or hands back a session, so nothing
    # makes the week longer again: the long-ride windows, the training-day moves
    # and the second look at the long ride (#433, #438), the preferred day and the
    # athlete's limits. This one only shortens, so their limits still hold.
    if source.trigger in WHOLE_PLAN_WRITERS | GIVING_BACK_WRITERS:
        if not source.respect_pins:
            activity_dates = await crud.get_recorded_activity_dates(
                db, user.id, [d["date"] for d in current_plan if d.get("date")]
            )
        merged, limit_reasons = await _with_recovery_week_limits(
            db,
            user,
            merged,
            current_plan=current_plan,
            activity_dates=set(activity_dates),
            constraints=constraints,
            commitments=commitments,
            today=today,
            changed_only=source.trigger in GIVING_BACK_WRITERS,
        )
        # A session the fever eased keeps the fever's reason, as it keeps its words
        # (ai-trainer-ops#446); a rest day says why it is one.
        guard_reasons.update(
            {
                key: reason
                for key, reason in limit_reasons.items()
                if key not in hold_reasons or reason in recovery_week_limit.REST_REASONS
            }
        )
    # A sentence that points at a session the plan no longer has is struck
    # (ai-trainer-ops#235, the owner's decision of 2026-10-31). The days the
    # athlete set keep their words, and so do the days the athlete or the
    # coach writes now: those were written with the new plan in view. A
    # sentence that was stale before this write stays where the write leaves
    # the words as they were, so a run that changes nothing else changes no text.
    kept_words = {
        str(d.get("date")) for d in current_plan if d.get("source") == USER_SOURCE
    }
    if not source.respect_pins:
        kept_words |= {str(when) for when, _slot in asked}
    merged = stale_mentions.without_stale_mentions(
        merged, today, protected=kept_words, before=current_plan
    )
    merged = _stamp_source(merged, current_plan, source, asked=asked)
    # Final canonicalization: preserved pins / completed days re-inject *stored*
    # days that bypassed the gate above, so run every day through PlanDay once
    # more before persist. Comparing against the raw ``current_plan`` means a
    # previously-incoherent stored day is rewritten here (lazy backfill) instead
    # of being masked as a no-op.
    merged = [_to_canonical_day(day) for day in merged]
    merged = await _with_prior_notes(db, user, merged, today)
    # Record per-day history (append-only) before the early no-op return so that
    # a fully-blocked automated write still logs its attempted corrections.
    changes = _plan_day_changes(
        current_plan, merged, proposal, source, reasons=guard_reasons
    )
    batch_id: str | None = None
    if changes:
        rows = await crud.record_plan_day_changes(db, user.id, changes, source.trigger)
        batch_id = rows[0].batch_id if rows else None
    # The applied=True subset is what actually changed for the athlete; the coach
    # narrator turns it into one summary + per-day reasons (#439).
    applied_changes = [c for c in changes if c.get("applied")]
    # After the change log: the sentence follows the plan, it is no change of the
    # athlete's day.
    merged = rest_days.with_current_first_session(merged, today)
    # Notes alone are no write: they follow the plan, and a day nobody touched
    # keeps the ones it has until the next change judges it again.
    if current_row is not None and _without_notes(merged) == _without_notes(
        current_plan
    ):
        return PlanCommitResult(current_plan, batch_id, applied_changes)
    await crud.upsert_training_plan(db, user.id, merged)
    # The plan changed: cascade to downstream pipelines (invalidate the login
    # summary so it regenerates from the new plan, and refresh ride↔plan snapshots
    # for the days whose content actually changed). ``changes`` also carries
    # applied=False (blocked) records, which are not real content changes, so
    # filter to applied ones.
    changed_dates = sorted(
        {c["date"] for c in changes if c.get("applied") and c.get("date")}
    )
    await pipeline_graph.notify_changed("plan", db=db, user=user, dates=changed_dates)
    return PlanCommitResult(merged, batch_id, applied_changes)


async def _load_active_commitments(
    db: AsyncSession, user_id: str, *, today: str
) -> list[dict]:
    """Active arrangements for this athlete, as the plain dicts the guard wants.

    Failure is non-fatal on purpose: commitments make plan writes *safer*, and a
    read error here must not be able to block one. The deploy of #667 also runs
    with the table absent until the migration lands, which this covers.
    """
    # In a savepoint: on Postgres a failed read (the table absent) aborts the
    # transaction, and the fallback could not work (ai-trainer-ops#338 C9).
    try:
        async with db.begin_nested():
            rows = await crud.list_active_plan_commitments(db, user_id, today=today)
    except Exception:  # noqa: BLE001 — never let this block a plan write
        logger.warning(
            "could not load plan commitments; proceeding without them", exc_info=True
        )
        return []
    return [plan_commitments.commitment_to_dict(row) for row in rows]


def _as_dicts(items) -> list[dict]:
    """Coerce a list of typed models (PlanDay / PlanDayUpdateSchema) or dicts to
    plain camelCase dicts, so builders may pass either into the commit API."""
    coerced: list[dict] = []
    for item in items or []:
        if isinstance(item, schemas.CamelModel):
            coerced.append(item.model_dump(by_alias=True, exclude_none=True))
        else:
            coerced.append(item)
    return coerced


async def commit_plan(
    db: AsyncSession,
    user: models.User,
    proposed_plan: "list[schemas.PlanDay | dict]",
    *,
    base_plan: "list[schemas.PlanDay | dict]",
    source: str,
    now=None,
    timezone_name: str | None = None,
) -> PlanCommitResult:
    """Enforce constraints, protect user edits, and persist a full proposed plan.

    ``source`` names the trigger (see ``PLAN_SOURCES``); it decides whether the
    change is pinned as a user edit and whether it must respect existing pins.
    Accepts typed ``PlanDay`` days or raw dicts. Returns a ``PlanCommitResult``
    whose ``plan`` is what was actually persisted (or the unchanged current plan
    when the proposal collapses to a no-op).
    """
    resolved = _resolve_source(source)
    today = app_today_iso(now, timezone_name)
    constraints = await load_active_constraints(db, user.id, today=today)
    commitments = await _load_active_commitments(db, user.id, today=today)
    return await _enforce_and_persist(
        db,
        user,
        _as_dicts(proposed_plan),
        base_plan=_as_dicts(base_plan),
        constraints=constraints,
        commitments=commitments,
        source=resolved,
        today=today,
    )


async def release_plan_lock(db: AsyncSession) -> None:
    """Commit, so the plan row lock (#282) ends before a model call.

    ``get_training_plan_for_update`` holds the row to the end of the
    transaction; a savepoint ending does not release it. A model call after a
    plan write then kept every other writer of that athlete's plan waiting for
    as long as the model took: a chat reply stood behind a sync's ride review
    (review of 2026-11-01, C2, ai-trainer-ops#338). Inside a savepoint it does
    nothing: the caller owns that transaction.
    """
    if db.in_nested_transaction():
        return
    await db.commit()


def _read_over_automatic_writes(
    base_plan: list[dict], current_plan: list[dict], dates: set[str]
) -> list[dict]:
    """``base_plan`` with the days in ``dates`` as they are stored now, where an
    automatic writer changed them since it was read.

    ``merge_preserving_user_edits`` takes any day that changed since the read for
    the athlete's own edit and keeps it. A rebuild that landed while the coach
    answered was kept that way too: the athlete asked for intervals on Thursday,
    the reply said they were entered, and Thursday stayed the rebuild's rest day.
    What the athlete asked for in this message is newer than the rebuild. A day
    the athlete set or finished meanwhile is left to the merge, which keeps it.
    """
    stored = {
        _key(day): day
        for day in current_plan
        if str(day.get("date")) in dates
        and day.get("source") != USER_SOURCE
        and not day.get("completed")
    }
    known = {_key(day) for day in base_plan}
    return [stored.get(_key(day), day) for day in base_plan] + [
        day for key, day in stored.items() if key not in known
    ]


async def commit_plan_updates(
    db: AsyncSession,
    user: models.User,
    plan_updates: "list[schemas.PlanDayUpdateSchema | dict] | None",
    *,
    base_plan: "list[schemas.PlanDay | dict]",
    source: str,
    now=None,
    timezone_name: str | None = None,
    gap_days_within: int | None = None,
    over_automatic_writes: bool = False,
) -> PlanCommitResult:
    """Apply per-day updates through the same constraint-respecting pipeline.

    Updates that would violate a hard constraint are dropped before they are
    applied; completed days are never touched. ``source`` names the trigger
    (see ``PLAN_SOURCES``). Returns a ``PlanCommitResult`` (see ``commit_plan``).

    With ``gap_days_within`` an update for a day the plan has no row for, a
    rest day, adds that session when the day is at most that many days ahead
    (``gap_day_sessions``). Without it such an update changes nothing.

    With ``over_automatic_writes`` an update also holds on a day an automatic
    writer changed since ``base_plan`` was read (``_read_over_automatic_writes``).
    """
    resolved = _resolve_source(source)
    today = app_today_iso(now, timezone_name)
    constraints = await load_active_constraints(db, user.id, today=today)
    base_dicts = _as_dicts(base_plan)
    filtered = filter_plan_updates_for_constraints(_as_dicts(plan_updates), constraints)
    proposed = apply_plan_updates(base_dicts, filtered)
    additions = (
        [
            day
            for day in gap_day_sessions(
                base_dicts, filtered, today, horizon_days=gap_days_within
            )
            if not rest_days.is_rest(day)
        ]
        if gap_days_within is not None
        else []
    )
    if additions:
        proposed = [*(proposed if proposed is not None else base_dicts), *additions]
    if proposed is None:
        return PlanCommitResult(base_dicts, None, [])
    if over_automatic_writes:
        row = await crud.get_training_plan_for_update(db, user.id)
        base_dicts = _read_over_automatic_writes(
            base_dicts,
            row.plan if row is not None else [],
            {str(update.get("date")) for update in filtered},
        )
    commitments = await _load_active_commitments(db, user.id, today=today)
    return await _enforce_and_persist(
        db,
        user,
        proposed,
        base_plan=base_dicts,
        constraints=constraints,
        commitments=commitments,
        source=resolved,
        today=today,
    )
