"""What the coach's reply changes, after the model has answered (ai-trainer-ops#247).

ask_trainer did it in some 220 lines after the model call: the app's own notes
under the reply, the ride note and label the coach corrected, the athlete's and
the coach's chat rows, the arrangement the coach committed to, and the plan
writes. They live here now, in the same order, with the helpers that write the
notes. Nothing here knows HTTP, and nothing here commits: the route does.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date as _date
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain.availability import (
    AVAILABILITY_CLAIM_NOTE,
    absence_dates_note,
    claims_availability_change,
    NO_RIDING,
    SESSION_CAP,
    WEEKDAYS,
    weekday_label_for,
)
from domain import change_mode
from domain import (
    age_health,
    athlete_states,
    conditions,
    fatigue,
    injury,
    medical_line,
    plan_compliance,
    red_flags,
)
from services import ai_service
from services import chat_capture
from services import fever_plan
from services import metrics
from services import plan_commitments
from services import plan_pipeline
from services import recovery_week_limit
from services import reply_notes
from services import rest_days
from services.dates import app_today, app_today_iso
from services.prompts import PLAN_HORIZON_DAYS
from services.plan_constraints import (
    blocked_dates,
    day_session_cap,
    day_violates_constraint,
    describe_constraint_overrides,
    filter_plan_updates_for_constraints,
    has_session_cap,
    over_session_cap,
    ride_blocked_dates,
    session_cap_is_that_days_only,
    session_cap_minutes,
)

logger = logging.getLogger(__name__)


_RATIONALE_FIELDS = ("physiology_rationale", "context_rationale", "objective_rationale")


def _as_date(value: object) -> _date | None:
    """``value`` if it is a date, else ``None``: the reply's ``affectedUntil``
    is read into a date already (``ai_service._affected_until_of``)."""
    return value if isinstance(value, _date) else None


@dataclass
class ReplyOutcome:
    """What applying the reply produced, for the response."""

    notes: list[reply_notes.ReplyNote]
    updated_plan: list[dict] | None
    ride_label_updates: list[dict]
    # The coach's sentence per day the plan took (ai-trainer-ops#266).
    day_summaries: list[dict] = field(default_factory=list)
    # The stored reply's id, so its offers can be answered (ai-trainer-ops#338 T1).
    message_id: str | None = None
    # The coach's updates that changed a day. One that left its day as it was is
    # no change, and "1 day modified" under it was the app agreeing with a reply
    # that claimed a correction it never made (2026-11-29).
    plan_updates: list[dict] = field(default_factory=list)
    # The change the reply only offers, with its button (ai-trainer-ops#391 C8):
    # nothing of it is saved until the athlete taps it.
    plan_proposal: dict | None = None


def offers_for_storage(
    captured: chat_capture.Captured, plan_proposal: dict | None = None
) -> dict | None:
    """The offers under the reply as the response gives them, to store with it.

    camelCase like the response, plus ``resolved``, empty until the athlete
    answers one. A reload brings the buttons back from it (ai-trainer-ops#338
    T1). None when the reply offers nothing.
    """
    offers: dict = {}
    for key, value, schema in (
        ("raceOffer", captured.race_offer, schemas.RaceOfferSchema),
        ("raceProposal", captured.race_proposal, schemas.RaceProposalSchema),
        ("profileProposal", captured.profile_proposal, schemas.ProfileProposalSchema),
    ):
        if value:
            offers[key] = schema.model_validate(value).model_dump(
                mode="json", by_alias=True
            )
    if plan_proposal:
        offers["planProposal"] = plan_proposal
    if not offers:
        return None
    offers["resolved"] = {}
    return offers


async def apply_reply(
    db: AsyncSession,
    current_user: models.User,
    result: dict,
    captured: chat_capture.Captured,
    *,
    question: str,
    already_in_chat: bool,
    notes_in_german: bool,
    timezone_name: str | None,
) -> ReplyOutcome:
    """What ask_trainer did with the model's reply before it committed, in the
    same order (ai-trainer-ops#247): the notes, the ride note and label, the
    chat rows, the plan commitment and the plan writes.

    ``result`` is the model's reply. Its ride note and label corrections are
    taken out of it; the rest is left for the response.
    """
    plan = captured.plan
    availability_constraints = captured.availability_constraints
    lifted_constraints = captured.lifted_constraints
    new_location = captured.new_location
    illness_restored = captured.illness_restored
    illness_easy_until = captured.illness_easy_until
    heart_rate_stripped = captured.heart_rate_stripped

    # An illness the reply reports and the regex over the message missed
    # (ai-trainer-ops#391): stored and held before the notes and the plan
    # write, so its chip, the not-a-doctor line and the hold all apply.
    reported_chip, held_plan, reported_note = await chat_capture.record_reported_state(
        db,
        current_user,
        result.get("reported_state"),
        question=question,
        plan=plan,
        timezone_name=timezone_name,
    )
    if reported_chip is not None:
        captured.captured_states = [*captured.captured_states, reported_chip]
        if captured.not_a_doctor_note is None:
            captured.not_a_doctor_note = reported_note
    if held_plan is not None:
        plan = held_plan

    # A race the message named in words of its own (ai-trainer-ops#432).
    await chat_capture.offer_reported_race(
        db,
        current_user,
        result.get("reported_race"),
        captured,
        question=question,
        response=result.get("response") or "",
        timezone_name=timezone_name,
    )

    # The app's own notes under the reply, never in its text (ai-trainer-ops#262).
    # A warning sign or a heart-rate medication comes first, in fixed words: what
    # the model says about either is not left to chance (ai-trainer-ops#338).
    notes: list[reply_notes.ReplyNote] = []
    if captured.red_flag:
        notes.append(
            reply_notes.note(
                reply_notes.RED_FLAG_EMERGENCY, red_flags.emergency(notes_in_german)
            )
        )
        notes.append(
            reply_notes.note(reply_notes.RED_FLAG, red_flags.note(notes_in_german))
        )
    if captured.heart_rate_newly_off:
        notes.append(
            reply_notes.note(
                reply_notes.MEDICATION_DOCTOR, _medication_doctor_note(notes_in_german)
            )
        )
    if captured.condition_doctor_due:
        notes.append(
            reply_notes.note(
                reply_notes.CONDITION_DOCTOR, conditions.note(notes_in_german)
            )
        )
    if captured.fatigue_doctor_due:
        notes.append(
            reply_notes.note(reply_notes.FATIGUE_DOCTOR, fatigue.note(notes_in_german))
        )
    if captured.injury_physio_due:
        notes.append(
            reply_notes.note(reply_notes.INJURY_PHYSIO, injury.note(notes_in_german))
        )
    if captured.mono_note_due:
        notes.append(
            reply_notes.note(
                reply_notes.MONO_DOCTOR, medical_line.mono(notes_in_german)
            )
        )
    if captured.fever_return_due:
        notes.append(
            reply_notes.note(
                reply_notes.FEVER_RETURN_SIGNS,
                medical_line.fever_return(notes_in_german),
            )
        )
    # The coach is no doctor, once per health topic (ai-trainer-ops#387), right
    # after the health notes it frames.
    if captured.not_a_doctor_note:
        notes.append(
            reply_notes.note(
                captured.not_a_doctor_note,
                medical_line.not_a_doctor(
                    notes_in_german,
                    pain=captured.not_a_doctor_note == reply_notes.NOT_A_DOCTOR_INJURY,
                ),
            )
        )
    if captured.absence_dates_unclear:
        notes.append(
            reply_notes.note(
                reply_notes.ABSENCE_DATES, absence_dates_note(notes_in_german)
            )
        )
    if captured.age_unknown:
        notes.append(
            reply_notes.note(
                reply_notes.AGE_UNKNOWN, age_health.age_note(notes_in_german)
            )
        )
    notes.extend(
        await chat_capture.race_notes(
            db,
            current_user,
            captured,
            result.get("response") or "",
            german=notes_in_german,
            timezone_name=timezone_name,
        )
    )
    notes.extend(result.get("notes") or [])

    # The athlete's message at the time it came in, before the plan changes it
    # set off, so their lines in the chat follow it (ai-trainer-ops#391 U5).
    # The reply at the time it is stored, after them. The trade-off: a message
    # stored from another tab while the model answers sorts between this one
    # and its reply, where before it sorted after both; rare, and both still
    # show, in the order they were sent.
    now = datetime.now(timezone.utc)
    user_message_time = captured.received_at or now
    assistant_message_time = max(now, user_message_time + timedelta(microseconds=1))
    requested_updates = result.get("plan_updates") or []
    plan_updates = _filter_plan_updates_for_availability_constraints(
        requested_updates,
        availability_constraints,
    )
    persisted_updated_plan: list[dict] | None = None

    # A rest day is a gap in the plan, no row. An update that puts a session on
    # one adds that day (``plan_pipeline.gap_day_sessions``): the athlete moved
    # Tuesday's session to Monday, a rest day, and the move freed Tuesday and
    # lost the session, under a reply that said it had moved (ai-trainer-ops#376).
    # An update that makes one a rest day asks for what it already is. One that
    # names neither a session nor rest changes nothing and keeps the note below.
    # Read from what the coach asked, so a blocked rest day gets the
    # constraint's note.
    gap_dates: set[str] = set()
    if requested_updates and plan:
        gap_dates = {
            day["date"]
            for day in plan_pipeline.gap_day_sessions(
                plan,
                requested_updates,
                app_today_iso(None, timezone_name),
                horizon_days=PLAN_HORIZON_DAYS,
            )
            if not rest_days.is_rest(day) or _plain_rest(day)
        }

    # Coach honesty: an update for any other date the plan has no row for (a
    # past day that rolled off the window, a day beyond it) is a silent no-op.
    # Don't let the model claim success for a change that was never saved —
    # append a correction to the reply (also stored on the assistant message
    # below) and drop the dead update. Only do this when a plan exists; with no
    # plan at all there is no window to reason about. (#364)
    if plan_updates and plan:
        plan_dates = {d.get("date") for d in plan if isinstance(d, dict)} | gap_dates
        unresolved_dates = sorted(
            {u.get("date") for u in plan_updates if u.get("date")} - plan_dates
        )
        if unresolved_dates:
            joined = ", ".join(unresolved_dates)
            notes.append(
                reply_notes.note(
                    reply_notes.UNRESOLVED_DATES,
                    _unresolved_dates_note(joined, notes_in_german),
                )
            )
            plan_updates = [u for u in plan_updates if u.get("date") in plan_dates]

    # Coach honesty: hard availability constraints are enforced deterministically
    # by the plan pipeline, so a requested change to a constrained day never lands
    # as asked (a rest day on a required-session day is coerced back; training on
    # an unavailable day is dropped). Without a note the coach falsely confirms the
    # change (#414). Scope to days in the current plan window so dead dates stay
    # owned by the note above.
    flagged_constraint_dates: list[str] = []
    if plan and availability_constraints:
        plan_dates = {d.get("date") for d in plan if isinstance(d, dict)} | gap_dates
        overrides = describe_constraint_overrides(
            [u for u in requested_updates if u.get("date") in plan_dates],
            availability_constraints,
        )
        if overrides:
            notes.append(
                reply_notes.note(
                    reply_notes.CONSTRAINT_OVERRIDE,
                    _format_constraint_override_note(overrides, notes_in_german),
                )
            )
            # Remember which constraints blocked this turn so a follow-up "lift
            # that constraint" can resolve "that" to them (#437).
            flagged_constraint_dates = [o["date"] for o in overrides if o.get("date")]

    # A per-session limit holds for every stored session from now on, not only
    # for the days the coach changed: the write below shortens the others, even
    # when the coach changed nothing, and a note here says which (#185). The
    # note is written after the write, from what it shortened: the plan this
    # request read can be older than the one the write finds, when a rebuild
    # lands during the reply, and the note named the old plan's days
    # (ai-trainer-ops#332).
    session_cap_note_at = (
        len(notes) if plan and has_session_cap(availability_constraints) else None
    )

    # A day the athlete ruled out still holds a session the coach left in, or
    # changed without freeing it: the gate below frees it, and the note says so
    # (ai-trainer-ops#316). Twice an athlete said Thursday was out, and its
    # strength session stayed.
    if plan and availability_constraints:
        updates_by_date = {u.get("date"): u for u in plan_updates}
        ruled_out_dates = sorted(
            {
                str(d["date"])
                for d in plan
                if isinstance(d, dict)
                # A change the coach asked for there has its note above.
                and d.get("date") not in flagged_constraint_dates
                and day_violates_constraint(
                    {**d, **updates_by_date.get(d.get("date"), {})},
                    availability_constraints,
                )
            }
        )
        if ruled_out_dates:
            notes.append(
                reply_notes.note(
                    reply_notes.RULED_OUT_DAYS,
                    _ruled_out_note(ruled_out_dates, notes_in_german),
                )
            )

    # The illness's rest days came back before the coach answered; say which, in
    # fixed words (ai-trainer-ops#232).
    if illness_restored:
        notes.append(
            reply_notes.note(
                reply_notes.ILLNESS_RETURN,
                _illness_return_note(
                    illness_restored, illness_easy_until, notes_in_german
                )
                + _light_week_note(illness_restored, plan, notes_in_german),
            )
        )

    # The doctor's all-clear gave back the held sessions before the coach
    # answered; say which, in the same fixed words (ai-trainer-ops#338).
    if captured.clearance_restored:
        notes.append(
            reply_notes.note(
                reply_notes.CLEARANCE_RETURN,
                _illness_return_note(captured.clearance_restored, None, notes_in_german)
                + _light_week_note(captured.clearance_restored, plan, notes_in_german),
            )
        )

    # Coach honesty: confirm a lift deterministically, independent of the model's
    # prose, so "pls lift that constraint" is not silently ignored (#437).
    if lifted_constraints:
        notes.append(
            reply_notes.note(
                reply_notes.CONSTRAINT_LIFT,
                _format_constraint_lift_note(lifted_constraints, notes_in_german),
            )
        )

    # Coach honesty: the reply says a blocked day was made available, and
    # nothing was lifted. The coach cannot lift a block, so it said so falsely,
    # and the next change to that day was refused again (ai-trainer-ops#143).
    if (
        not lifted_constraints
        and (
            blocked_dates(availability_constraints)
            or ride_blocked_dates(availability_constraints)
        )
        and claims_availability_change(result.get("response") or "")
    ):
        notes.append(
            reply_notes.note(
                reply_notes.AVAILABILITY_CLAIM,
                AVAILABILITY_CLAIM_NOTE["German" if notes_in_german else "English"],
            )
        )

    # Coach honesty: the training location was moved by the capture, before the model
    # replied, so confirm it deterministically rather than hoping the prose does (#495).
    if new_location:
        notes.append(
            reply_notes.note(
                reply_notes.LOCATION, _location_note(new_location, notes_in_german)
            )
        )

    # Entered or only offered (ai-trainer-ops#391 C8). An offered change is
    # kept with the reply, after the same filters an entered one passes, and
    # saved only when the athlete taps it (``apply_plan_proposal``).
    mode = result.get("change_mode")
    plan_proposal: dict | None = None
    if plan_updates and change_mode.proposes(
        mode,
        (result.get("claims") or {}).get("plan_changed"),
        result.get("response") or "",
    ):
        plan_proposal = _plan_proposal(plan_updates, result.get("day_summaries"))
        plan_updates = []

    # --- Phase 7: Persist inferred user ride feedback ---
    ride_note_update = result.pop("ride_note_update", None)
    if ride_note_update and isinstance(ride_note_update, dict):
        note_date = ride_note_update.get("activity_date")
        note_text = ride_note_update.get("note")
        if note_date and note_text:
            target_metrics = await crud.get_ride_metrics_by_date(
                db, current_user.id, note_date
            )
            if len(target_metrics) == 1:
                target_metric = target_metrics[0]
                await crud.update_ride_metric_notes(
                    db,
                    current_user.id,
                    target_metric.strava_activity_id,
                    user_note=note_text,
                )

    # --- Phase 7b: Persist AI-issued label corrections ---
    ride_label_update = result.pop("ride_label_update", None)
    ride_label_updates: list[dict] = []
    if ride_label_update and isinstance(ride_label_update, dict):
        label_date = ride_label_update.get("activity_date")
        # One of the four rating levels, or nothing: a word the card cannot
        # place is not stored (ai-trainer-ops#391 U11).
        label_text = plan_compliance.match_level(ride_label_update.get("label"))
        if label_date and label_text:
            target_metrics = await crud.get_ride_metrics_by_date(
                db, current_user.id, label_date
            )
            # A rating needs a planned session: a ride without one is not
            # rated, by the coach either (U11).
            if len(target_metrics) == 1 and plan_compliance.has_planned_session(
                target_metrics[0]
            ):
                await crud.update_ride_metric_notes(
                    db,
                    current_user.id,
                    target_metrics[0].strava_activity_id,
                    label_override=label_text,
                )
                ride_label_updates = [
                    {
                        "stravaActivityId": target_metrics[0].strava_activity_id,
                        "labelOverride": label_text,
                    }
                ]

    # Persist user and assistant chat messages
    if not already_in_chat:
        await crud.create_chat_message(
            db,
            current_user.id,
            role="user",
            content=question,
            timestamp=user_message_time.isoformat(),
        )
    assistant_message = await crud.create_chat_message(
        db,
        current_user.id,
        role="assistant",
        content=result["response"],
        timestamp=assistant_message_time.isoformat(),
        plan_update_count=len(plan_updates) if plan_updates else None,
        flagged_constraint_dates=flagged_constraint_dates or None,
        # A copy: a note added after this write is stored only when the row's list
        # is not the one it was added to (ai-trainer-ops#446).
        notes=list(notes) or None,
    )
    assistant_message.offers_json = offers_for_storage(captured, plan_proposal)
    assistant_message.rationale_json = {
        name: text for name in _RATIONALE_FIELDS if (text := result.get(name))
    } or None
    # Why the reply was rewritten, and the span it gave (ai-trainer-ops#375).
    assistant_message.rewrite_reasons = result.get("rewrite_reasons") or None
    assistant_message.affected_until = _as_date(result.get("affected_until"))
    assistant_message.draft_affected_until = _as_date(
        result.get("draft_affected_until")
    )

    # Record the arrangement *before* the plan write, so the guard protecting a
    # committed day is already in force for the very write that agreed it — a
    # coach that reschedules Thursday and commits to it in one turn must not have
    # its own Thursday edit blocked, and commit_plan_updates does not respect
    # pins, so it goes through (#667).
    # An offered change commits to nothing yet.
    if plan_proposal is None:
        await _record_plan_commitment(
            db, current_user, result.get("planCommitment"), timezone_name
        )

    # Apply plan updates if any — through the shared constraint-respecting pipeline.
    changed_dates: set[str] = set()
    applied_changes: list[dict] = []
    if plan_updates:
        commit = await plan_pipeline.commit_plan_updates(
            db,
            current_user,
            plan_updates,
            base_plan=plan,
            source="coach_chat",
            timezone_name=timezone_name,
            gap_days_within=PLAN_HORIZON_DAYS,
            over_automatic_writes=True,
        )
        persisted_updated_plan = commit.plan
        applied_changes.extend(commit.applied_changes)
        changed_dates = {
            str(change["date"])
            for change in commit.applied_changes
            if change.get("applied")
        }
    effective_updates = [u for u in plan_updates if str(u.get("date")) in changed_dates]
    assistant_message.plan_update_count = len(effective_updates) or None
    # The coach's sentence per changed day goes under the reply, for the days the
    # plan took: a day a guard kept as it was says nothing (ai-trainer-ops#266).
    day_summaries = [
        item
        for item in result.get("day_summaries") or []
        if item.get("date") in changed_dates
    ]
    assistant_message.day_summaries_json = day_summaries or None
    # An entered change is not asked about: a question asking leave for it is
    # taken out of the reply, which then says it is entered (ai-trainer-ops#391
    # C8). The athlete read "Soll ich das so eintragen?" as nothing done.
    if changed_dates:
        response, stripped = change_mode.without_leave_question(
            result["response"],
            sorted(_date.fromisoformat(day) for day in changed_dates),
            today=app_today(None, timezone_name),
            german=notes_in_german,
        )
        metrics.record_prose_check(
            check="leave_question", prose=stripped, fields=mode or "absent"
        )
        if stripped:
            result["response"] = response
            assistant_message.content = response
    # The coach changed nothing, or changed nothing that went through, yet the
    # stored plan breaks the athlete's limit: the same gate shortens it (#185).
    # Keyed on the stored plan alone, so a rejected coach edit of an over-limit
    # day is shortened too (review 4 of #1000). A day the athlete ruled out is
    # freed the same way (ai-trainer-ops#316).
    if persisted_updated_plan is not None:
        stored = persisted_updated_plan
    elif plan and availability_constraints:
        # Read again, locked as the write reads it: a rebuild that landed during
        # the reply is the plan the gate must hold to the limit. Run on the plan
        # this request read, the gate kept the rebuild's longer days, since the
        # write keeps what changed since the read (ai-trainer-ops#332).
        row = await crud.get_training_plan_for_update(db, current_user.id)
        stored = row.plan if row is not None else plan
    else:
        stored = plan
    if any(
        isinstance(d, dict)
        and (
            over_session_cap(d, availability_constraints)
            or day_violates_constraint(d, availability_constraints)
        )
        for d in stored
    ):
        gated = await plan_pipeline.commit_plan(
            db,
            current_user,
            stored,
            base_plan=stored,
            source="coach_chat",
            timezone_name=timezone_name,
        )
        persisted_updated_plan = gated.plan
        applied_changes.extend(gated.applied_changes)

    # The sessions the writes shortened to the limit, besides the coach's own
    # days: the gate's own test on the day before and after, today included
    # (review 3 of #1000), so the note names exactly what the athlete will find.
    if session_cap_note_at is not None:
        updated_dates = {u.get("date") for u in requested_updates}
        capped_dates = sorted(
            {
                str(change["date"])
                for change in applied_changes
                if change.get("applied")
                and change.get("date") not in updated_dates
                and over_session_cap(
                    change.get("old_day") or {}, availability_constraints
                )
                and not over_session_cap(
                    change.get("new_day") or {}, availability_constraints
                )
            }
        )
        if capped_dates:
            notes.insert(
                session_cap_note_at,
                reply_notes.note(
                    reply_notes.SESSION_CAP,
                    _format_session_cap_note(
                        capped_dates, availability_constraints, notes_in_german
                    ),
                ),
            )
            assistant_message.notes_json = list(notes)

    # The reply was judged before these writes. A hold or a limit they put into the
    # plan can be the change it claims: the note is about the plan as it now is
    # (ai-trainer-ops#447).
    if any(note["kind"] == reply_notes.UNCARRIED_CLAIM for note in notes) and (
        ai_service.claim_holds(
            result,
            before=captured.plan_before,
            plan=plan if persisted_updated_plan is None else persisted_updated_plan,
            today=app_today(None, timezone_name),
        )
    ):
        notes[:] = [n for n in notes if n["kind"] != reply_notes.UNCARRIED_CLAIM]
        assistant_message.notes_json = list(notes) or None

    # A fever: until when the plan rests and what follows, read from the plan as
    # it stands after every write (ai-trainer-ops#446).
    fever_note = await _fever_note(
        db,
        current_user,
        persisted_updated_plan if persisted_updated_plan is not None else stored,
        question,
        german=notes_in_german,
        today=app_today(None, timezone_name),
    )
    if fever_note is not None:
        notes.append(fever_note)
        assistant_message.notes_json = list(notes)

    # The capture's heart-rate caution stripped the stored plan before the coach
    # saw it, and neither the coach nor the cap wrote it again: the reply carries
    # it. Without it the screen kept "Puls unter 130 bpm" under a reply that had
    # just set heart rate aside, until the next load (ai-trainer-ops#226).
    if persisted_updated_plan is None and (
        heart_rate_stripped
        or illness_restored
        or captured.clearance_restored
        or captured.plan_moved
        or held_plan is not None
    ):
        persisted_updated_plan = plan

    return ReplyOutcome(
        notes=notes,
        updated_plan=persisted_updated_plan,
        ride_label_updates=ride_label_updates,
        day_summaries=day_summaries,
        message_id=assistant_message.id,
        plan_updates=effective_updates,
        plan_proposal=plan_proposal,
    )


class ProposalNotFound(Exception):
    """The message is not the athlete's, or offers no plan change."""


class ProposalGone(Exception):
    """The offered change no longer applies: dismissed, or nothing of it
    would change the plan as it stands now."""


@dataclass
class ProposalApplied:
    """What the tap on an offered change entered (ai-trainer-ops#391 C8)."""

    plan: list[dict]
    offers: dict
    plan_update_count: int
    day_summaries: list[dict]


PROPOSAL = "planProposal"


async def apply_plan_proposal(
    db: AsyncSession,
    user: models.User,
    message_id: str,
    *,
    timezone_name: str | None,
) -> ProposalApplied:
    """Enter the change the coach offered under reply ``message_id``.

    The athlete tapped "Add to plan". The offer is checked again against the
    plan as it is now: a day that is over is left out, and the write goes
    through the same pipeline as a chat change, so the athlete's constraints
    and the health holds apply. When none of its days would change, nothing
    is entered (:class:`ProposalGone`). A second tap enters nothing twice.
    """
    message = await crud.get_chat_message_for_update(db, user.id, message_id)
    offers = message.offers_json if message is not None else None
    proposal = offers.get(PROPOSAL) if isinstance(offers, dict) else None
    if message is None or not isinstance(proposal, dict):
        raise ProposalNotFound(message_id)
    resolved = dict(offers.get("resolved") or {})
    row = await crud.get_training_plan(db, user.id)
    plan = row.plan if row is not None else []
    if resolved.get(PROPOSAL) == "accepted":
        return ProposalApplied(
            plan=plan,
            offers=offers,
            plan_update_count=message.plan_update_count or 0,
            day_summaries=list(message.day_summaries_json or []),
        )
    if PROPOSAL in resolved:
        raise ProposalGone(message_id)
    today = app_today_iso(None, timezone_name)
    updates = [
        update
        for update in proposal.get("updates") or []
        if isinstance(update, dict) and str(update.get("date") or "") >= today
    ]
    # In a savepoint of its own: a write that changes no day is undone here,
    # whatever the caller does with the 409 (review of #1457).
    async with db.begin_nested():
        commit = await plan_pipeline.commit_plan_updates(
            db,
            user,
            updates,
            base_plan=plan,
            source="coach_proposal",
            timezone_name=timezone_name,
            gap_days_within=PLAN_HORIZON_DAYS,
        )
        changed = {
            str(change["date"])
            for change in commit.applied_changes
            if change.get("applied")
        }
        if not changed:
            raise ProposalGone(message_id)
    resolved[PROPOSAL] = "accepted"
    # A new dict, so the JSON column sees the change.
    message.offers_json = {**offers, "resolved": resolved}
    count = len({str(u.get("date")) for u in updates} & changed)
    day_summaries = [
        item
        for item in proposal.get("daySummaries") or []
        if isinstance(item, dict) and item.get("date") in changed
    ]
    # The reply now reads as one that changed the plan, after a reload too.
    message.plan_update_count = count or None
    message.day_summaries_json = day_summaries or None
    await db.flush()
    return ProposalApplied(
        plan=commit.plan,
        offers=message.offers_json,
        plan_update_count=count,
        day_summaries=day_summaries,
    )


def _plan_proposal(updates: list[dict], summaries: object) -> dict:
    """An offered change as it is stored with the reply and shown under it:
    the updates the tap applies and the coach's sentence per day."""
    dates = {str(u.get("date")) for u in updates}
    return {
        "updates": [dict(u) for u in updates],
        "daySummaries": [
            item
            for item in summaries or []
            if isinstance(item, dict) and item.get("date") in dates
        ],
    }


# The app's own notes under a coach reply, in the athlete's language: an
# English "(Note: …)" under a German reply read as a system message, not as
# the coach (ai-trainer-ops#74 follow-up). Each returns the note's sentence;
# the reply carries it as a note beside its text (ai-trainer-ops#262).
_GERMAN_WEEKDAYS = {
    "monday": "Montag",
    "tuesday": "Dienstag",
    "wednesday": "Mittwoch",
    "thursday": "Donnerstag",
    "friday": "Freitag",
    "saturday": "Samstag",
    "sunday": "Sonntag",
}


_ENGLISH_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def _dated_day(iso: str, german: bool) -> str:
    """A plan day as the athlete says it: "Donnerstag 5.11.", "Thursday Nov 5".

    The notes printed "Donnerstag 2026-11-05", a bare ISO date, or for two
    Thursdays "Donnerstag, Donnerstag" (review of 2026-11-01, ai-trainer-ops#338).
    """
    try:
        day = _date.fromisoformat(iso)
    except ValueError:
        return iso
    weekday = _day_label({"weekday": weekday_label_for(iso)}, german)
    if german:
        return f"{weekday} {day.day}.{day.month}."
    return f"{weekday} {_ENGLISH_MONTHS[day.month - 1]} {day.day}"


def _override_day(override: dict, german: bool) -> str:
    """The day a constraint override names: dated when it has a date."""
    if override.get("date"):
        return _dated_day(str(override["date"]), german)
    return _day_label(override, german)


def _medication_doctor_note(german: bool) -> str:
    """Said once, when the athlete first names a medication that blunts the
    heart rate: how hard to train on it is a question for their doctor, and
    the plan now steers by feel (ai-trainer-ops#184, #338)."""
    if german:
        return (
            "Mit einem Medikament, das den Puls senkt, sprich bitte mit deiner "
            "Ärztin oder deinem Arzt ab, wie viel Belastung gerade passt. Dein Plan "
            "steuert ab jetzt nach Gefühl, nicht nach Puls."
        )
    return (
        "With a medication that lowers your heart rate, please ask your doctor "
        "how much training load suits you now. Your plan now steers by feel, not "
        "by heart rate."
    )


def _location_note(where: str, german: bool) -> str:
    if german:
        return (
            f"Ich habe deinen üblichen Trainingsort auf {where} gesetzt. "
            f"Wetter und wetterbedingte Planänderungen richten sich jetzt danach."
        )
    return (
        f"I've set your usual training location to {where}, so your weather "
        f"outlook and any weather-driven plan changes now use that."
    )


def _plain_rest(day: dict) -> bool:
    """A rest day as a rest day is written: rest or off, and no minutes."""
    kind = str(day.get("workoutType") or "").lower()
    return kind in ("rest", "off") and not day.get("durationMinutes")


def _unresolved_dates_note(joined: str, german: bool) -> str:
    if german:
        return (
            f"{joined} konnte ich nicht ändern — der Tag gehört nicht "
            f"zu deinem aktuellen Trainingsplan, es wurde nichts gespeichert."
        )
    return (
        f"I could not update {joined} — that day is not part of your "
        f"current training plan, so no change was saved."
    )


def _illness_return_note(
    restored: dict[tuple[str, int], dict], easy_until: _date | None, german: bool
) -> str:
    """Name the sessions an ended illness gave back, and which of them are easy
    (ai-trainer-ops#232). Fixed words: the router wrote them, not the coach.
    Without ``easy_until`` none is: the doctor's all-clear (ai-trainer-ops#338),
    or an illness the athlete took back (ai-trainer-ops#454)."""
    days = []
    for iso in sorted({key[0] for key in restored}):
        label = _dated_day(iso, german)
        if easy_until is not None and _date.fromisoformat(iso) <= easy_until:
            label += " (locker)" if german else " (easy)"
        days.append(label)
    # A German date ends on its own period: "… Donnerstag 5.11." takes no second.
    named = ", ".join(days)
    end = "" if named.endswith(".") else "."
    if german:
        return f"Diese Einheiten sind wieder in deinem Plan: {named}{end}"
    return f"These sessions are back in your plan: {named}{end}"


def _light_week_note(
    restored: dict[tuple[str, int], dict], plan: list[dict], german: bool
) -> str:
    """Why sessions are shorter in a week that got some back: it is one before a
    race or a recovery week, and the code holds it to its target
    (ai-trainer-ops#452). Empty where no day of these weeks was shortened for it."""

    def monday(iso: object) -> _date:
        when = _date.fromisoformat(str(iso))
        return when - timedelta(days=when.weekday())

    weeks = {monday(key[0]) for key in restored}
    said = {
        str(day.get(field))
        for day in plan
        if day.get("date") and monday(day["date"]) in weeks
        for field in ("workoutPurpose", "description")
    }
    texts = {
        recovery_week_limit.TAPER: (
            " Some sessions are shorter, so the weeks before your race stay light.",
            " Einige Einheiten sind kürzer, damit die Wochen vor deinem Rennen "
            "leicht bleiben.",
        ),
        recovery_week_limit.RECOVERY: (
            " Some sessions are shorter, so your recovery week stays light.",
            " Einige Einheiten sind kürzer, damit deine Erholungswoche leicht bleibt.",
        ),
    }
    return "".join(
        text[german]
        for words, text in texts.items()
        if said & {words.purpose, words.rest}
    )


def _fever_plan_note(facts: fever_plan.FeverPlan, german: bool) -> str:
    """Until when the fever rests the plan and what follows, from the stored
    days (ai-trainer-ops#446). A plan, never a promise that training is safe."""
    sessions = []
    for when, minutes, easy in facts.sessions:
        length = f"{minutes} {'Min.' if german else 'min'}"
        if easy:
            length += ", locker" if german else ", easy"
        sessions.append(f"{_dated_day(when.isoformat(), german)} ({length})")
    named = ", ".join(sessions)
    rest = _dated_day(facts.rest_until.isoformat(), german)
    hard = _dated_day((facts.easy_until + timedelta(days=1)).isoformat(), german)
    if german:
        follows = (
            f"Danach, nur wenn das Fieber weg ist und du dich gesund fühlst: {named}."
            if named
            else "Danach steht noch keine Einheit im Plan."
        )
        # The German date ends on its own period.
        return (
            f"So steht es jetzt in deinem Plan: Ruhetage bis einschließlich {rest} "
            f"{follows} Harte Einheiten kommen frühestens am {hard} Das ist eine "
            "vorsichtige Planung und keine Zusage, ab wann du wieder trainieren "
            "kannst: Hol dir dazu bitte ärztlichen Rat. Sag mir, wenn du früher "
            "gesund bist oder das Fieber länger dauert, dann passe ich die Tage an."
        )
    follows = (
        f"After that, only if the fever is gone and you feel well: {named}."
        if named
        else "After that the plan holds no session yet."
    )
    return (
        f"This is what your plan holds now: rest days up to and including {rest}. "
        f"{follows} Hard sessions come back on {hard} at the earliest. This is a "
        "cautious plan, not a promise of when you can train again: please get "
        "medical advice on that. Tell me if you are well sooner or the fever "
        "lasts longer, and I'll adjust the days."
    )


async def _fever_note(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    question: str,
    *,
    german: bool,
    today: _date,
) -> reply_notes.ReplyNote | None:
    """The note on a running fever's plan: when it says something the athlete has
    not been told, or when they ask about the plan (ai-trainer-ops#446).
    Best-effort: a failed read costs the note, not the reply."""
    try:
        async with db.begin_nested():
            states = await crud.list_relevant_states(db, user.id, today)
            if not any(s.kind == athlete_states.KIND_FEVER for s in states):
                return None
            dates = [str(d.get("date")) for d in plan if d.get("date")]
            done = set(await crud.get_recorded_activity_dates(db, user.id, dates))
            facts = fever_plan.read(plan, states, today=today, done=done)
            if facts is None:
                return None
            text = _fever_plan_note(facts, german)
            told = await crud.last_reply_note(db, user.id, reply_notes.FEVER_PLAN)
    except Exception:
        logger.warning("The fever's plan could not be read", exc_info=True)
        return None
    if text == told and not fever_plan.asks_about_plan(question):
        return None
    return reply_notes.note(reply_notes.FEVER_PLAN, text)


def _filter_plan_updates_for_availability_constraints(
    updates: list[dict], constraints: list[dict]
) -> list[dict]:
    return filter_plan_updates_for_constraints(updates, constraints)


def _day_label(override: dict, german: bool = False) -> str:
    """Human-friendly day label for a constraint override note."""
    weekday = override.get("weekday")
    if weekday:
        if german:
            return _GERMAN_WEEKDAYS.get(str(weekday).lower(), str(weekday).capitalize())
        return str(weekday).capitalize()
    return str(override.get("date") or ("diesen Tag" if german else "that day"))


def _format_constraint_override_note(
    overrides: list[dict], german: bool = False
) -> str:
    """Compose an honest note about coach-requested changes a constraint blocked.

    The plan pipeline enforces hard availability constraints deterministically,
    so these requests never land as asked. Without this, the coach would falsely
    confirm the change (#414).
    """
    required = [o for o in overrides if o.get("constraintType") == "required_workout"]
    unavailable = [o for o in overrides if o.get("constraintType") == "no_training"]
    no_bike = [o for o in overrides if o.get("constraintType") == NO_RIDING]
    capped = [o for o in overrides if o.get("constraintType") == SESSION_CAP]
    sentences: list[str] = []
    # One sentence per limit: a weekday may have its own (ai-trainer-ops#231).
    for cap in dict.fromkeys(o.get("capMinutes") for o in capped):
        days = ", ".join(
            _override_day(o, german) for o in capped if o.get("capMinutes") == cap
        )
        sentences.append(
            f"{days} habe ich auf {cap} min gekürzt: Das ist deine Grenze pro Einheit."
            if german
            else f"I kept {days} to {cap} min: that is your limit per session."
        )
    if required and german:
        days = ", ".join(_override_day(o, german) for o in required)
        sentences.append(
            f"{days} konnte ich nicht ändern: Eine deiner Verfügbarkeitsvorgaben legt "
            f"dort eine Pflichteinheit fest, also bleibt der Plan so. Sag Bescheid, "
            f"wenn ich die Vorgabe aufheben soll."
        )
    elif required:
        days = ", ".join(_override_day(o, False) for o in required)
        sentences.append(
            f"I couldn't change {days}: it's pinned as a required session by one of "
            f"your availability constraints, so the plan keeps it as-is. Let me know "
            f"if you'd like to lift that constraint."
        )
    if unavailable and german:
        days = ", ".join(_override_day(o, german) for o in unavailable)
        sentences.append(
            f"Für {days} konnte ich kein Training einplanen: Eine deiner "
            f"Verfügbarkeitsvorgaben markiert den Tag als nicht verfügbar."
        )
    elif unavailable:
        days = ", ".join(_override_day(o, False) for o in unavailable)
        sentences.append(
            f"I couldn't schedule training on {days}: it's marked unavailable by one "
            f"of your availability constraints."
        )
    if no_bike:
        days = ", ".join(_override_day(o, german) for o in no_bike)
        sentences.append(
            f"Für {days} konnte ich keine Fahrt einplanen: Du hast dort kein Rad "
            f"dabei. Gehen, Wandern oder Kraft passen weiter."
            if german
            else f"I couldn't schedule a ride on {days}: you don't have the bike "
            f"with you there. A walk, a hike or strength still fits."
        )
    return " ".join(sentences)


def _ruled_out_note(dates: list[str], german: bool = False) -> str:
    """Say which ruled-out days the app freed (ai-trainer-ops#316)."""
    if german:
        named = " und ".join(
            f"am {_day_label({'weekday': weekday_label_for(d)}, True)}, {d[8:10]}.{d[5:7]}."
            for d in dates
        )
        sessions = "die Einheit" if len(dates) == 1 else "die Einheiten"
        return f"Du hast gesagt, dass du {named} nicht kannst, deshalb habe ich {sessions} gestrichen."
    named = " and ".join(_dated_day(d, False) for d in dates)
    if len(dates) == 1:
        return f"You said {named} does not work, so I took that session out."
    return f"You said {named} do not work, so I took those sessions out."


def _format_session_cap_note(
    dates: list[str], constraints: list[dict], german: bool = False
) -> str:
    """Say which stored sessions a per-session limit shortened (#185), one
    sentence per limit: a weekday may have its own (ai-trainer-ops#231), and a
    limit said for one day says so, so the athlete can correct it (#295)."""
    every = session_cap_minutes(constraints)
    groups: dict[tuple[int | None, bool], list[str]] = {}
    for d in dates:
        once = session_cap_is_that_days_only({"date": d}, constraints)
        groups.setdefault((day_session_cap({"date": d}, constraints), once), []).append(
            d
        )
    sentences = []
    for (cap, once), group in groups.items():
        days = ", ".join(_dated_day(d, german) for d in group)
        if once:
            if german:
                named = " und ".join(
                    f"am {_day_label({'weekday': weekday_label_for(d)}, True)}, {d[8:10]}.{d[5:7]}."
                    for d in group
                )
                sessions = "die Einheit" if len(group) == 1 else "die Einheiten"
                sentences.append(
                    f"Nur {named} hast du höchstens {cap} min, deshalb habe ich {sessions} gekürzt."
                )
            else:
                named = " and ".join(_dated_day(d, False) for d in group)
                sessions = "that session" if len(group) == 1 else "those sessions"
                sentences.append(
                    f"Only on {named} you have at most {cap} min, so I shortened {sessions}."
                )
            continue
        if cap == every:
            sentences.append(
                f"Deine Grenze von {cap} min pro Einheit gilt jetzt für jede Einheit, "
                f"deshalb habe ich {days} gekürzt."
                if german
                else f"Your limit of {cap} min per session now applies to every session, "
                f"so I shortened {days}."
            )
            continue
        # In week order, as the athlete says them, not in the order the plan
        # reaches them: on a Tuesday the next Thursday comes first, and the
        # note said "Donnerstags und dienstags".
        weekdays = sorted(
            {weekday_label_for(d) or "" for d in group},
            key=lambda w: WEEKDAYS.get(w, len(WEEKDAYS)),
        )
        if german:
            named = " und ".join(
                _GERMAN_WEEKDAYS.get(w, w).lower() + "s" for w in weekdays
            )
            sentences.append(
                f"{named[:1].upper()}{named[1:]} hast du höchstens {cap} min, "
                f"deshalb habe ich {days} gekürzt."
            )
        else:
            named = " and ".join(f"{w.capitalize()}s" for w in weekdays)
            sentences.append(
                f"On {named} you have at most {cap} min, so I shortened {days}."
            )
    return " ".join(sentences)


def _format_constraint_lift_note(lifted: list[dict], german: bool = False) -> str:
    """Confirm, deterministically, which availability constraints were lifted.

    The lift is applied by the router before the plan pipeline runs, so this is
    the honest record of what happened — independent of whatever the model says
    in its prose (#437).
    """
    days = ", ".join(_day_label(c, german) for c in lifted)
    if german:
        return (
            f"Ich habe die Verfügbarkeitsvorgabe für {days} aufgehoben, "
            f"der Plan lässt sich dort jetzt ändern."
        )
    plural = "constraints" if len(lifted) > 1 else "constraint"
    return (
        f"I lifted the availability {plural} on {days}, so the plan can now "
        f"be changed there."
    )


async def _record_plan_commitment(
    db: AsyncSession,
    user: models.User,
    proposed: object,
    timezone_name: str | None,
) -> None:
    """Persist the arrangement the coach attached to a plan change (#667).

    Fail-safe by construction: an unusable window or a missing sentence is
    dropped and a storage failure is swallowed. A commitment makes later writes
    *safer*, so failing to record one must never cost the athlete the plan change
    it accompanied — that would trade a small loss for a large one.
    """
    if not isinstance(proposed, dict):
        return
    text = str(proposed.get("text") or "").strip()
    if not text:
        return
    window = plan_commitments.normalize_window(
        proposed.get("startDate"), proposed.get("endDate")
    )
    if window is None:
        return
    try:
        async with db.begin_nested():
            today = app_today_iso(timezone_name=timezone_name)
            await crud.deactivate_expired_plan_commitments(db, user.id, today=today)
            await crud.create_plan_commitment(
                db,
                user.id,
                start_date=window[0],
                end_date=window[1],
                text=text,
                source="coach_chat",
            )
    except Exception:  # noqa: BLE001 — never let this cost the plan change
        logger.warning("could not record plan commitment", exc_info=True)
