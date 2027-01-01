"""What the athlete's chat message says, read before the coach is asked (ai-trainer-ops#247).

ask_trainer read it in seven helpers and some sixty lines of its own: the days
the athlete cannot train, a location or a goal stated in passing, an illness
and its end, heart-rate medication, a race, the profile changes it offers
(hours, days, an FTP) and a preferred weekday. They live here now, moved as
they were, and ``capture_from_message`` runs them in the same order. Nothing
here knows HTTP.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date as _date
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
import schemas
from domain import age_health, day_preference, heart_rate_zones
from services import motivation_inference
from services import (
    goal_progress,
    illness_return,
    profile_intent,
    race_intent,
    stated_ftp,
)
from domain import athlete_states
from domain import conditions, fatigue, injury, red_flags
from services import clearance_hold, heart_rate_caution, plan_context, reply_notes
from services import plan_pipeline
from services.dates import app_today, app_today_iso
from domain.availability import (
    absence_without_dates,
    constraint_label,
    extract_availability_constraints,
    extract_constraint_lift,
)
from services import home_location, weather_preference
from services.weather_service import clear_forecast_cache

logger = logging.getLogger(__name__)

# As in routers/ai.py: the chat reads the athlete's active constraints the way
# the planner does, and puts them into the profile the same way.
_active_availability_constraints_for_prompt = (
    plan_context.active_availability_constraints
)
_profile_with_availability_constraints = (
    plan_context.profile_with_availability_constraints
)


@dataclass
class Captured:
    """What the athlete's message says, read before the model is asked.

    ``plan`` and ``profile`` are the ones the rest of the turn works with: an
    illness that ended gives its rest days back, heart-rate medication strips
    heart-rate targets, and a kept day preference and the availability go
    into the profile the prompts read.
    """

    plan: list[dict]
    profile: dict
    availability_constraints: list[dict]
    lifted_constraints: list[dict]
    captured_constraints: list[dict]
    new_location: str | None
    captured_goals: list[models.AthleteGoal]
    captured_states: list[dict]
    illness_restored: dict[tuple[str, int], dict]
    illness_easy_until: _date | None
    heart_rate_stripped: bool
    # The warning sign the message states, if any (ai-trainer-ops#338).
    red_flag: str | None
    # The message said, for the first time, that a medication blunts the
    # heart rate: the reply then names a doctor (ai-trainer-ops#338).
    heart_rate_newly_off: bool
    race_proposal: dict | None
    race_offer: dict | None
    profile_proposal: dict | None
    captured_day_preferences: list[dict]
    # The message names a condition of the athlete's own, and no doctor note
    # was under an earlier reply (ai-trainer-ops#338 training A2). Last, with a
    # default: a Captured built without it owes no note.
    condition_doctor_due: bool = False
    # Tiredness that lasts weeks or comes with lower performance, and no
    # fatigue note was under an earlier reply (ai-trainer-ops#338 training A7).
    fatigue_doctor_due: bool = False
    # Pain said again after two weeks, or said to have lasted weeks, and no
    # physio note was under an earlier reply (ai-trainer-ops#338 training A6).
    injury_physio_due: bool = False
    # The sessions a warning sign's hold took, back after the doctor's
    # all-clear in this message (ai-trainer-ops#338, the owner's yes of 2026-11-02).
    clearance_restored: dict[tuple[str, int], dict] = field(default_factory=dict)
    # An absence said with no dates to block: the reply asks for them
    # (ai-trainer-ops#143, the owner's rule of 2026-11-05).
    absence_dates_unclear: bool = False
    # What the app has to ask about a race in this message: ``(note kind, texts by
    # language)`` (ai-trainer-ops#432).
    race_question: tuple[str, dict[str, str]] | None = None
    # Age brought up ("in meinem Alter") with none said or stored (#182).
    age_unknown: bool = False
    # Glandular fever said, and no such note under a reply in its month
    # (ai-trainer-ops#387): hard training waits, and a doctor's OK first.
    mono_note_due: bool = False
    # A fever just over, its return ahead: the warning signs to stop for
    # (ai-trainer-ops#387).
    fever_return_due: bool = False
    # The not-a-doctor line's note kind for this reply's health topic, or None
    # when the message has none or the line was under a reply on it lately
    # (ai-trainer-ops#387).
    not_a_doctor_note: str | None = None
    # When the message came in, before anything it set off was written: the
    # athlete's chat row carries this time, so a plan change the message made
    # (a warning sign's hold, an illness) sorts after the message, not before
    # it (ai-trainer-ops#391 U5). None for a Captured built elsewhere.
    received_at: datetime | None = None
    # The plan before the message: what the capture changed in it (a fever's rest
    # days) is a change of this turn too (ai-trainer-ops#447). None for a Captured
    # built elsewhere.
    plan_before: list[dict] | None = None

    @property
    def plan_moved(self) -> bool:
        """The capture changed what the athlete sees of the plan: the screen needs
        it, though the coach may change nothing (ai-trainer-ops#446)."""
        before = self.plan_before
        return before is not None and _plan_content(self.plan) != _plan_content(before)


def _plan_content(plan: list[dict]) -> list[tuple]:
    """What the athlete sees of each day, for whether a write moved the plan."""
    return [
        (
            schemas.session_key(day),
            day.get("workoutType"),
            day.get("durationMinutes") or 0,
            day.get("description"),
        )
        for day in plan
        if isinstance(day, dict)
    ]


async def capture_from_message(
    db: AsyncSession,
    current_user: models.User,
    question: str,
    *,
    plan: list[dict],
    profile: dict,
    timezone_name: str | None,
) -> Captured:
    """Everything the chat reads from the athlete's own words before it asks the
    model, in the order ask_trainer always read it (ai-trainer-ops#247)."""
    received_at = datetime.now(timezone.utc)
    plan_before = plan
    (
        availability_constraints,
        lifted_constraints,
        captured_constraints,
    ) = await _capture_availability_constraints_from_message(
        db, current_user.id, question, timezone_name
    )
    # Capture weather self-reports before the forecast is read, so a location the
    # athlete states in this very message anchors this turn's outlook (#495).
    new_location, captured_goals = await _capture_self_reported_signals_from_message(
        db, current_user.id, question
    )
    (
        captured_states,
        ended_illness,
        cleared,
        fever_return,
        withdrawn_at,
    ) = await _capture_athlete_states(db, current_user.id, question, timezone_name)
    plan, clearance_restored = await _restore_held_days(
        db, current_user, plan, cleared, timezone_name
    )
    if withdrawn_at is not None:
        plan, illness_restored = await restore_withdrawn_illness(
            db, current_user, plan, withdrawn_at, timezone_name
        )
        illness_easy_until = None
    else:
        plan, illness_restored, illness_easy_until = await _restore_illness_days(
            db, current_user, plan, ended_illness, timezone_name
        )
    plan = await _hold_for_warning_sign(db, current_user, plan, question, timezone_name)
    heart_rate_was_off = bool(current_user.heart_rate_targets_off)
    heart_rate_chips, plan, heart_rate_stripped = await _capture_heart_rate_caution(
        db, current_user, plan, question, timezone_name
    )
    captured_states = [
        *captured_states,
        *heart_rate_chips,
        *_capture_own_heart_rate(current_user, question),
    ]
    # No max HR to build zones from while a medication blunts it (#184).
    profile = heart_rate_caution.prompt_profile(
        profile, current_user.heart_rate_targets_off
    )
    # Offered, never applied: the athlete confirms in the chat (ops#71, #63 Q21).
    race_proposal, race_question = await _race_proposal(
        db, current_user, question, timezone_name
    )
    # A race said to be coming is offered for the calendar (ai-trainer-ops#175);
    # never in the same reply that offers to clear the races.
    race_offer = None
    if not race_proposal and not race_question:
        race_offer, race_question = await _race_offer(
            db, current_user, question, timezone_name
        )
    # Hours, days, sports, level or max heart rate said in chat: offered, never
    # applied (ops#43, #39, #202).
    profile_proposal = profile_intent.propose_profile_change(
        question,
        weekly_hours=current_user.weekly_hours,
        training_days=current_user.training_days,
        sports=current_user.sports,
        fitness_level=current_user.fitness_level,
        max_heart_rate=current_user.max_heart_rate,
        resting_heart_rate=current_user.resting_heart_rate,
    )
    # An FTP said in chat is offered too, not set (ai-trainer-ops#129, the owner's
    # choice of 2026-10-18). It moves every power target in the plan, so a
    # sentence read wrongly must not change them without a tap; it was set at
    # once with a note before (#70).
    # An age said in chat is offered as the birth year (ai-trainer-ops#182).
    age = age_health.stated_age(question)
    if age is not None:
        year = age_health.birth_year_from_age(
            age, app_today(timezone_name=timezone_name)
        )
        if year != current_user.birth_year:
            profile_proposal = {**(profile_proposal or {}), "birth_year": year}
    stated_ftp_watts = stated_ftp.extract_stated_ftp(question)
    if stated_ftp_watts is not None and stated_ftp_watts != current_user.current_ftp:
        profile_proposal = {**(profile_proposal or {}), "ftp": stated_ftp_watts}
    # A weekday preferred over another (ai-trainer-ops#204). Kept when the plan
    # can act on it, both days being training days; offered as a swap of the
    # training days when it is general ("generally", "meistens") and the
    # preferred day is not one. Shown under the reply either way.
    profile, profile_proposal, captured_day_preferences = _capture_day_preferences(
        current_user, question, profile, profile_proposal
    )
    profile = _profile_with_availability_constraints(profile, availability_constraints)
    heart_rate_newly_off = not heart_rate_was_off and bool(
        current_user.heart_rate_targets_off
    )
    return Captured(
        plan=plan,
        plan_before=plan_before,
        profile=profile,
        availability_constraints=availability_constraints,
        lifted_constraints=lifted_constraints,
        captured_constraints=captured_constraints,
        new_location=new_location,
        captured_goals=captured_goals,
        captured_states=captured_states,
        illness_restored=illness_restored,
        illness_easy_until=illness_easy_until,
        clearance_restored=clearance_restored,
        heart_rate_stripped=heart_rate_stripped,
        red_flag=red_flags.red_flag(question),
        heart_rate_newly_off=heart_rate_newly_off,
        condition_doctor_due=await _condition_doctor_due(
            db, current_user, question, heart_rate_newly_off
        ),
        fatigue_doctor_due=await _fatigue_doctor_due(
            db, current_user, question, timezone_name
        ),
        injury_physio_due=await _injury_physio_due(
            db, current_user, question, timezone_name
        ),
        race_proposal=race_proposal,
        race_offer=race_offer,
        race_question=race_question,
        profile_proposal=profile_proposal,
        captured_day_preferences=captured_day_preferences,
        absence_dates_unclear=absence_without_dates(
            question, today=app_today(timezone_name=timezone_name)
        ),
        age_unknown=age_health.age_unasked(question, current_user.birth_year),
        mono_note_due=await _mono_note_due(db, current_user, question, timezone_name),
        fever_return_due=fever_return
        and not await crud.has_reply_note(
            db,
            current_user.id,
            {reply_notes.FEVER_RETURN_SIGNS},
            since=datetime.now(timezone.utc) - timedelta(days=NOT_A_DOCTOR_REPEAT_DAYS),
        ),
        not_a_doctor_note=await _not_a_doctor_note(
            db,
            current_user,
            question,
            timezone_name,
            ill=bool(ended_illness) or fever_return,
        ),
        received_at=received_at,
    )


# How long the not-a-doctor line stays said for a topic, and the warning signs
# after a fever (ai-trainer-ops#387): a conversation about one illness hears
# them once, the next illness again.
NOT_A_DOCTOR_REPEAT_DAYS = 7


def health_topic(message: str, today: _date) -> str | None:
    """The note kind of the health topic ``message`` raises, if any
    (ai-trainer-ops#387): a warning sign or a doctor's word on one, an illness
    (with or without fever, glandular fever, well again), or pain. The first
    that applies: a warning sign outranks the illness it comes with."""
    if red_flags.red_flag(message) or athlete_states.says_cleared(message):
        return reply_notes.NOT_A_DOCTOR_WARNING
    kinds = {state.kind for state in athlete_states.extract_states(message, today)}
    if kinds & (athlete_states.ILL_KINDS | {athlete_states.KIND_MONO}):
        return reply_notes.NOT_A_DOCTOR_ILLNESS
    if athlete_states.KIND_INJURY in kinds:
        return reply_notes.NOT_A_DOCTOR_INJURY
    return None


async def _not_a_doctor_note(
    db: AsyncSession,
    current_user: models.User,
    question: str,
    timezone_name: str | None,
    *,
    ill: bool,
) -> str | None:
    """The not-a-doctor line's kind for this reply, once per topic in
    ``NOT_A_DOCTOR_REPEAT_DAYS`` (the owner's rule of 2026-12-20,
    ai-trainer-ops#387). ``ill``: the message ended an illness or a fever."""
    today = app_today(timezone_name=timezone_name)
    kind = health_topic(question, today)
    if kind is None and ill:
        kind = reply_notes.NOT_A_DOCTOR_ILLNESS
    if kind is None:
        return None
    return await _not_a_doctor_due(db, current_user, kind)


async def _not_a_doctor_due(
    db: AsyncSession, current_user: models.User, kind: str
) -> str | None:
    """``kind``, unless the line on it was under a reply in the last
    ``NOT_A_DOCTOR_REPEAT_DAYS``."""
    since = datetime.now(timezone.utc) - timedelta(days=NOT_A_DOCTOR_REPEAT_DAYS)
    if await crud.has_reply_note(db, current_user.id, {kind}, since=since):
        return None
    return kind


async def _mono_note_due(
    db: AsyncSession,
    current_user: models.User,
    question: str,
    timezone_name: str | None,
) -> bool:
    """Whether this reply carries the glandular-fever note: the message names
    it, and no such note was under a reply in its month (ai-trainer-ops#387)."""
    today = app_today(timezone_name=timezone_name)
    if not any(
        state.kind == athlete_states.KIND_MONO
        for state in athlete_states.extract_states(question, today)
    ):
        return False
    since = datetime.now(timezone.utc) - timedelta(days=athlete_states.MONO_HOLD_DAYS)
    return not await crud.has_reply_note(
        db, current_user.id, {reply_notes.MONO_DOCTOR}, since=since
    )


async def _condition_doctor_due(
    db: AsyncSession,
    current_user: models.User,
    question: str,
    heart_rate_newly_off: bool,
) -> bool:
    """Whether this reply carries the doctor note for a known condition: the
    athlete names one, no warning sign or medication note says "doctor" in this
    reply already, and no doctor note was under an earlier one."""
    if heart_rate_newly_off or red_flags.red_flag(question):
        return False
    if conditions.names_condition(question) is None:
        return False
    return not await crud.has_reply_note(
        db,
        current_user.id,
        {reply_notes.CONDITION_DOCTOR, reply_notes.MEDICATION_DOCTOR},
    )


async def _fatigue_doctor_due(
    db: AsyncSession,
    current_user: models.User,
    question: str,
    timezone_name: str | None,
) -> bool:
    """Whether this reply carries the blood-check note: the message says the
    athlete has been tired for days, and it has lasted weeks (said so, or first
    said ``fatigue.LASTING_DAYS`` ago) or comes with lower performance. Once,
    and not beside a warning sign, whose note says "doctor" already."""
    if red_flags.red_flag(question):
        return False
    today = app_today(timezone_name=timezone_name)
    if not any(
        state.kind == athlete_states.KIND_TIRED
        for state in athlete_states.extract_states(question, today)
    ):
        return False
    first = await crud.first_tired_on(
        db, current_user.id, today - timedelta(days=fatigue.LOOKBACK_DAYS)
    )
    lasting = (
        fatigue.says_weeks(question)
        or fatigue.says_performance_down(question)
        or (first is not None and (today - first).days >= fatigue.LASTING_DAYS)
    )
    if not lasting:
        return False
    return not await crud.has_reply_note(
        db, current_user.id, {reply_notes.FATIGUE_DOCTOR}
    )


async def _injury_physio_due(
    db: AsyncSession,
    current_user: models.User,
    question: str,
    timezone_name: str | None,
) -> bool:
    """Whether this reply carries the physio note: the message states pain in a
    joint, and it has lasted weeks (said so, or first said
    ``injury.LASTING_DAYS`` ago). Once, and not beside a warning sign."""
    if red_flags.red_flag(question):
        return False
    today = app_today(timezone_name=timezone_name)
    if not any(
        state.kind == athlete_states.KIND_INJURY
        for state in athlete_states.extract_states(question, today)
    ):
        return False
    first = await crud.current_state_start(
        db, current_user.id, athlete_states.KIND_INJURY, today
    )
    lasting = fatigue.says_weeks(question) or (
        first is not None and (today - first).days >= injury.LASTING_DAYS
    )
    if not lasting:
        return False
    return not await crud.has_reply_note(
        db, current_user.id, {reply_notes.INJURY_PHYSIO}
    )


async def _capture_availability_constraints_from_message(
    db: AsyncSession,
    user_id: str,
    message: str,
    timezone_name: str | None,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Sync availability constraints with the athlete's message.

    Lifts requested constraints first so a same-message re-proposed edit sees the
    post-lift state, then captures any newly stated constraints. Returns the
    active constraints for the prompt, the constraints that were lifted (#437),
    and the ones this message stated, as chips to keep or remove
    (ai-trainer-ops#110).
    """
    today = app_today(timezone_name=timezone_name)

    # Lift before capture: honour "lift that constraint" so the coach's edit to a
    # previously blocked day can finally land in the same turn (#437).
    lift = extract_constraint_lift(message, today=today)
    lifted_rows: list[models.AthleteAvailabilityConstraint] = []
    if lift["lift"]:
        dates = lift["dates"] or await crud.get_last_flagged_constraint_dates(
            db, user_id
        )
        if dates:
            lifted_rows = await crud.deactivate_availability_constraints_for_dates(
                db, user_id, dates
            )
    lifted = [
        schemas.AthleteAvailabilityConstraintSchema.model_validate(
            row, from_attributes=True
        ).model_dump(by_alias=True, mode="json")
        for row in lifted_rows
    ]

    extracted = extract_availability_constraints(message, today=today)
    captured = []
    for item in extracted:
        row = await crud.upsert_availability_constraint(db, user_id, **item)
        captured.append(
            {
                "id": row.id,
                "label": constraint_label(
                    row.constraint_type,
                    row.constraint_date,
                    row.required_workout,
                    row.weekday,
                ),
                "removable": True,
            }
        )
    constraints = await _active_availability_constraints_for_prompt(
        db, user_id, timezone_name
    )
    return constraints, lifted, captured


async def _capture_self_reported_signals_from_message(
    db: AsyncSession,
    user_id: str,
    message: str,
) -> tuple[str | None, list[models.AthleteGoal]]:
    """Sync the athlete's self-reports from their message (#495, #563).

    Three independent captures, all deterministic and all best-effort:

    * a stated training location ("I mostly train near Freiburg now") becomes the
      ``user_set`` home-location attribute, which then outranks every inference
      pass and re-anchors all weather lookups;
    * a stated weather preference ("I actually love the rain") becomes evidence on
      the corresponding weather-preference belief, reinforcing the same row the
      ride data writes;
    * a stated motivation ("I don't care about races", "I want more trail time")
      becomes evidence on the athlete's motivation model — what the training is
      actually for.

    Returns the new training location's label when it moved, for the
    deterministic confirmation note — the honest record of what the backend
    actually did, independent of the model's prose (the same contract as the
    availability-constraint lift note, #437).
    """
    try:
        async with db.begin_nested():
            await weather_preference.capture_weather_preferences_from_message(
                db, user_id, message
            )
    except Exception:
        logger.warning("Weather-preference capture failed", exc_info=True)

    # What the athlete says they are training for (#563). Same contract as the
    # captures around it: deterministic, best-effort, and unable to overwrite an
    # objective the athlete set by hand.
    try:
        async with db.begin_nested():
            await motivation_inference.capture_motivation_from_message(
                db, user_id, message
            )
    except Exception:
        logger.warning("Motivation capture failed", exc_info=True)

    # A goal with a number on it ("4000 hm in one ride"), so the coach can say
    # how far away it is rather than only repeat it (ai-trainer-ops#65).
    # One savepoint per goal: a write that fails (say, the one-active-goal index
    # losing a race with a second message) costs that goal only, never the
    # captures after it on the same session.
    captured_goals: list[models.AthleteGoal] = []
    for stated in goal_progress.extract_goals(message):
        try:
            async with db.begin_nested():
                goal = await crud.upsert_active_goal(
                    db,
                    user_id,
                    metric=stated.metric,
                    scope=stated.scope,
                    target=stated.target,
                    statement=stated.statement,
                )
                captured_goals.append(goal)
        except Exception:
            logger.warning("Goal capture failed", exc_info=True)

    try:
        async with db.begin_nested():
            row = await home_location.capture_home_location_from_message(
                db, user_id, message
            )
    except Exception:
        logger.warning("Home-location capture failed", exc_info=True)
        return None, captured_goals
    if row is None:
        return None, captured_goals

    # A new base invalidates the cached forecast for the old one.
    clear_forecast_cache()
    return row.label or f"{row.latitude:.2f}, {row.longitude:.2f}", captured_goals


def stated_states(message: str, today: _date) -> list[athlete_states.StatedState]:
    """The states a message states, as the chat stores them.

    A warning sign (chest pain, fainting, …) holds every session until the
    athlete says a doctor has checked it (review of 2026-11-01,
    ai-trainer-ops#338, A1). One function, so the coach scenarios hand their
    coach what the route stores: they read ``extract_states`` alone, and
    ``chest-pain-on-climb`` ran without the clearance hold.
    """
    states = athlete_states.extract_states(message, today)
    if red_flags.red_flag(message):
        states.insert(
            0, athlete_states.StatedState(athlete_states.KIND_CLEARANCE, today, None)
        )
    return states


async def _capture_athlete_states(
    db: AsyncSession, user_id: str, message: str, timezone_name: str | None
) -> tuple[
    list[dict],
    models.AthleteState | None,
    models.AthleteState | None,
    bool,
    datetime | None,
]:
    """Store what the athlete says about being ill or tired, for the reply to show (#18).

    Before the prompt is built, so this turn's plan already sees it. Mostly a
    prior (#39 Q1): ``plan_priors`` reports, the coach decides; an illness while
    it lasts and a warning sign are guarded by code (``illness_guard``,
    ``clearance_hold``).
    Best-effort like the captures above: a failed write costs the state only.
    Returns the chips, the illness this message ended, if any: its rest
    days come back (ai-trainer-ops#232), and the warning sign a doctor's
    all-clear ended, whose held days come back (ai-trainer-ops#338), and
    whether a fever is now over with its return ahead: the reply names the
    warning signs to stop for (ai-trainer-ops#387), and when an illness the
    message takes back was recorded: what it took comes back whole
    (ai-trainer-ops#454).
    """
    today = app_today(timezone_name=timezone_name)
    captured: list[dict] = []
    ended = None
    cleared = None
    fever_return = False
    withdrawn_at = None
    try:
        async with db.begin_nested():
            # "Ich war nicht krank" takes the illness back: deleted, with no easy
            # return days, unlike "wieder gesund" (ai-trainer-ops#115).
            if athlete_states.says_not_ill(message):
                retracted = await crud.retract_illness(db, user_id, today)
                if retracted is not None:
                    state_id, withdrawn_at = retracted
                    captured.append(
                        {
                            "id": state_id,
                            "label": athlete_states.retracted_label(),
                            "removable": False,
                        }
                    )
            # "Heute früh 38,5 Fieber, jetzt fit": hours ago is not over, today
            # still rests (ai-trainer-ops#455).
            elif athlete_states.says_recovered(message) and not any(
                state.kind == athlete_states.KIND_FEVER
                and athlete_states.effective_end(state) >= today
                for state in athlete_states.extract_states(message, today)
            ):
                ended = await crud.end_illness(db, user_id, today)
                if ended is not None and ended.ends_on:
                    captured.append(
                        {
                            "id": ended.id,
                            "label": athlete_states.recovered_label(
                                _date.fromisoformat(ended.ends_on),
                                _return_days(ended),
                            ),
                            "removable": False,
                        }
                    )
            flagged = red_flags.red_flag(message)
            if not flagged and athlete_states.says_cleared(message):
                cleared = await crud.end_clearance(db, user_id, today)
                if cleared is not None:
                    captured.append(
                        {
                            "id": cleared.id,
                            "label": athlete_states.cleared_label(),
                            "removable": False,
                        }
                    )
                # The doctor's OK after glandular fever ends its hold
                # (ai-trainer-ops#387). One that cleared a warning sign ends
                # that alone, unless the message names glandular fever too:
                # the heart checked is no word on the spleen (review of #1434).
                mono = (
                    await crud.end_mono(db, user_id, today)
                    if cleared is None or athlete_states.names_mono(message)
                    else None
                )
                if mono is not None:
                    captured.append(
                        {
                            "id": mono.id,
                            "label": athlete_states.mono_cleared_label(),
                            "removable": False,
                        }
                    )
            for stated in stated_states(message, today):
                row = await crud.record_state(db, user_id, stated, today)
                # "Ich war krank, seit gestern fieberfrei" both ends the stored
                # illness and states it ended: one row, so one chip.
                if any(chip["id"] == row.id for chip in captured):
                    continue
                chip, over = _state_chip(row, today)
                fever_return = fever_return or (
                    over and row.kind == athlete_states.KIND_FEVER
                )
                captured.append(chip)
    except Exception:
        logger.warning("Athlete-state capture failed", exc_info=True)
        return [], None, None, False, None
    if ended is not None and ended.kind == athlete_states.KIND_FEVER:
        fever_return = True
    return captured, ended, cleared, fever_return, withdrawn_at


def _state_chip(row: models.AthleteState, today: _date) -> tuple[dict, bool]:
    """The chip under the reply for a stored state, and whether it is an
    illness already over, its easy days ahead."""
    starts = _date.fromisoformat(row.starts_on)
    ends = _date.fromisoformat(row.ends_on) if row.ends_on else None
    # "I had the flu last week": over, its easy days ahead (review of
    # 2026-11-01, A4).
    over = athlete_states.is_ill(row.kind) and ends is not None and ends < today
    return (
        {
            "id": row.id,
            "label": athlete_states.recovered_label(
                ends, athlete_states.return_days(row.kind, starts, ends)
            )
            if over
            else athlete_states.label(row.kind, starts, ends),
            "removable": True,
        },
        over,
    )


def reported_illness(
    reported: dict | None, message: str, today: _date
) -> athlete_states.StatedState | None:
    """The illness the reply's ``reportedState`` names, when the regex over the
    message found none (ai-trainer-ops#391, C7): either source makes the state.

    None when the model names no illness, when the message ends or takes back
    an illness, or when the regex already captured one (or glandular fever):
    the message's own words win over the model's reading of them. A date the
    model gives is kept only within ``MAX_STATED_ILLNESS_DAYS`` of today, as a
    stated one is; only the kind and the dates are stored (Art. 9 GDPR).
    """
    if not reported or not athlete_states.is_ill(str(reported.get("kind"))):
        return None
    if athlete_states.says_not_ill(message) or athlete_states.says_recovered(message):
        return None
    if not athlete_states.may_be_own_illness(message):
        return None
    if any(
        athlete_states.is_ill(state.kind) or state.kind == athlete_states.KIND_MONO
        for state in athlete_states.extract_states(message, today)
    ):
        return None
    window = timedelta(days=athlete_states.MAX_STATED_ILLNESS_DAYS)
    since, until = reported.get("since"), reported.get("until")
    starts = (
        since
        if isinstance(since, _date) and today - window <= since <= today
        else today
    )
    ends = (
        until
        if isinstance(until, _date) and starts <= until <= today + window
        else None
    )
    return athlete_states.StatedState(str(reported["kind"]), starts, ends)


def reported_pain(
    reported: dict | None, message: str, today: _date
) -> athlete_states.StatedState | None:
    """Pain in one body part the reply's ``reportedState`` names, when the
    regex over the message found none (ai-trainer-ops#342): "die Wade ist
    zu", "das Knie mault", which no pattern can list in full.

    None when the model names no pain, when the message says a pain is gone or
    is not there, names an illness, a warning sign or someone else's pain, or
    when the regex already captured it: the message's own words win over the
    model's reading of them. Stored as an injury from today, dates only, as the
    regex's is (Art. 9 GDPR): the plan prior against low-cadence, standing and
    hill efforts and the not-a-doctor line follow from it.
    """
    if not reported or reported.get("kind") != athlete_states.REPORTED_PAIN:
        return None
    if athlete_states.denies_pain(message) or red_flags.red_flag(message):
        return None
    if not athlete_states.may_be_own_illness(message):
        return None
    if any(
        state.kind == athlete_states.KIND_INJURY
        or athlete_states.is_ill(state.kind)
        or state.kind == athlete_states.KIND_MONO
        for state in athlete_states.extract_states(message, today)
    ):
        return None
    return athlete_states.StatedState(athlete_states.KIND_INJURY, today, None)


async def record_reported_state(
    db: AsyncSession,
    current_user: models.User,
    reported: dict | None,
    *,
    question: str,
    plan: list[dict],
    timezone_name: str | None,
) -> tuple[dict | None, list[dict] | None, str | None]:
    """Store the illness the reply reports and the regex missed
    (ai-trainer-ops#391), before the reply's plan write, so the illness hold
    applies to it; and hold the plan as it stands, as an illness the regex
    found is held before the coach answers (``_hold_for_warning_sign``).

    Returns its chip, the held plan (``None`` when nothing was written), and the
    not-a-doctor line's kind when it is due (the owner's rule: wherever a health
    state is set, ai-trainer-ops#387). Best-effort like every capture: a failed
    write costs the state, not the reply.
    """
    today = app_today(timezone_name=timezone_name)
    stated = reported_illness(reported, question, today) or reported_pain(
        reported, question, today
    )
    if stated is None:
        return None, None, None
    pain = stated.kind == athlete_states.KIND_INJURY
    try:
        async with db.begin_nested():
            row = await crud.record_state(db, current_user.id, stated, today)
            chip, _over = _state_chip(row, today)
    except Exception:
        logger.warning("The reported state could not be stored", exc_info=True)
        return None, None, None
    if pain:
        # A prior, not a hold: nothing in the plan is held for pain.
        note = await _not_a_doctor_due(
            db, current_user, reply_notes.NOT_A_DOCTOR_INJURY
        )
        return chip, None, note
    # A failed hold costs the hold now, not the stored state's chip and note:
    # the next write holds the days (review of #1439).
    held = None
    if plan and athlete_states.effective_end(stated) >= today:
        try:
            async with db.begin_nested():
                held = (
                    await plan_pipeline.commit_plan(
                        db,
                        current_user,
                        plan,
                        base_plan=plan,
                        source="illness_hold",
                        timezone_name=timezone_name,
                    )
                ).plan
        except Exception:
            logger.warning("The reported illness's hold failed", exc_info=True)
    note = await _not_a_doctor_due(db, current_user, reply_notes.NOT_A_DOCTOR_ILLNESS)
    return chip, held, note


def _return_days(ended: models.AthleteState) -> int:
    """The easy days after the illness that just ended."""
    return athlete_states.return_days(
        ended.kind,
        _date.fromisoformat(ended.starts_on),
        _date.fromisoformat(ended.ends_on),
    )


async def _restore_illness_days(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    ended: models.AthleteState | None,
    timezone_name: str | None,
) -> tuple[list[dict], dict[tuple[str, int], dict], _date | None]:
    """Give back the sessions the illness that just ended turned into rest
    (ai-trainer-ops#232, the owner's (a)): from the plan history, easy inside the
    easy days. Before the prompt is built, so the coach sees the plan they are in.
    Returns the plan as it now stands, the sessions that came back, and the last
    easy day. Best-effort: a failed write costs the restore, not the reply.
    """
    if ended is None or not ended.ends_on or not plan:
        return plan, {}, None
    easy_until = _date.fromisoformat(ended.ends_on) + timedelta(
        days=_return_days(ended)
    )
    plan, restored = await _give_back(
        db, user, plan, ended.created_at, easy_until, timezone_name
    )
    return plan, restored, easy_until if restored else None


async def restore_withdrawn_illness(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    recorded_at: datetime,
    timezone_name: str | None,
) -> tuple[list[dict], dict[tuple[str, int], dict]]:
    """Give back the sessions an illness took that the athlete has now taken
    back, in the chat or with the chip's Remove (ai-trainer-ops#454): as they
    were, with no easy days, since it never was. Another state in force still
    holds its days: the write runs the same guards. Best-effort as above."""
    if not plan:
        return plan, {}
    return await _give_back(db, user, plan, recorded_at, None, timezone_name)


async def _give_back(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    recorded_at: datetime,
    easy_until: _date | None,
    timezone_name: str | None,
) -> tuple[list[dict], dict[tuple[str, int], dict]]:
    """Write what an illness recorded at ``recorded_at`` took back into the
    plan. Returns the plan as it now stands and the sessions that came back."""
    today = app_today(timezone_name=timezone_name)
    try:
        async with db.begin_nested():
            restored = await illness_return.restored_sessions(
                db, user, recorded_at, plan, today=today, easy_until=easy_until
            )
            if not restored:
                return plan, {}
            commit = await plan_pipeline.commit_plan(
                db,
                user,
                [restored.get(schemas.session_key(day), day) for day in plan],
                base_plan=plan,
                source="illness_return",
                timezone_name=timezone_name,
            )
        # A session the way back from a fever keeps as it stood did not come
        # back (ai-trainer-ops#446).
        stood = {day_facts[0]: day_facts[1:3] for day_facts in _plan_content(plan)}
        came_back = {
            day_facts[0]
            for day_facts in _plan_content(commit.plan)
            if stood.get(day_facts[0]) != day_facts[1:3]
        }
        restored = {key: day for key, day in restored.items() if key in came_back}
        return commit.plan, restored
    except Exception:
        logger.warning("The illness's rest days could not be restored", exc_info=True)
        return plan, {}


async def _restore_held_days(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    cleared: models.AthleteState | None,
    timezone_name: str | None,
) -> tuple[list[dict], dict[tuple[str, int], dict]]:
    """Give back the sessions a warning sign's hold took, after the doctor's
    all-clear in this message (ai-trainer-ops#338): as they were, before the
    coach answers, so it sees the plan the athlete is in. Best-effort like the
    illness's restore: a failed write costs the restore, not the reply."""
    if cleared is None or not plan:
        return plan, {}
    today = app_today(timezone_name=timezone_name)
    try:
        async with db.begin_nested():
            restored = await clearance_hold.restored_sessions(
                db, user, cleared, plan, today=today
            )
            if not restored:
                return plan, {}
            commit = await plan_pipeline.commit_plan(
                db,
                user,
                [restored.get(schemas.session_key(day), day) for day in plan],
                base_plan=plan,
                source="clearance_return",
                timezone_name=timezone_name,
            )
        return commit.plan, restored
    except Exception:
        logger.warning("The held days could not be given back", exc_info=True)
        return plan, {}


def _says_ill_now(message: str, today: _date) -> bool:
    """The message states an illness, or glandular fever, that still holds today."""
    return any(
        (athlete_states.is_ill(state.kind) or state.kind == athlete_states.KIND_MONO)
        and athlete_states.effective_end(state) >= today
        for state in athlete_states.extract_states(message, today)
    )


async def _hold_for_warning_sign(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    question: str,
    timezone_name: str | None,
) -> list[dict]:
    """A warning sign holds the plan as it stands, before the coach answers
    (ai-trainer-ops#338, A1): the write runs ``clearance_hold`` like every
    write, so a reply that changes nothing leaves no session in the hold. An
    illness said now does the same through ``illness_guard`` (ai-trainer-ops#384):
    a fever rests the sessions, an illness without one takes the intensity out.
    Best-effort like the restore above: a failed write costs the hold now, and
    the next write holds the days."""
    if not plan:
        return plan
    if red_flags.red_flag(question):
        source = "clearance_hold"
    elif _says_ill_now(question, app_today(timezone_name=timezone_name)):
        source = "illness_hold"
    else:
        return plan
    try:
        async with db.begin_nested():
            commit = await plan_pipeline.commit_plan(
                db,
                user,
                plan,
                base_plan=plan,
                source=source,
                timezone_name=timezone_name,
            )
        return commit.plan
    except Exception:
        logger.warning("The health hold could not be written", exc_info=True)
        return plan


# The chip under the reply, and the id its Remove sends (ai-trainer-ops#184).
HEART_RATE_CAUTION_ID = "heart-rate-caution"


HEART_RATE_OFF_LABEL = (
    "Heart-rate targets are off: your plan steers by effort and power"
)


HEART_RATE_BACK_LABEL = "Heart-rate targets can come back in new sessions"


async def _capture_heart_rate_caution(
    db: AsyncSession,
    user: models.User,
    plan: list[dict],
    message: str,
    timezone_name: str | None,
) -> tuple[list[dict], list[dict], bool]:
    """A medication that blunts the heart rate, said in chat (ai-trainer-ops#184).

    Applied at once, with a chip that says so and can take it back: a bpm target
    the athlete can no longer reach is a safety point, not a matter of taste,
    and stripping it costs no model call. Before the prompt is built, so this
    turn's coach already sees the plan without them. Returns the chips, the
    plan as it now stands, and whether this stripped it: the reply then carries
    that plan (ai-trainer-ops#226).
    """
    try:
        if heart_rate_caution.says_stopped(message) and user.heart_rate_targets_off:
            user.heart_rate_targets_off = False
            user.heart_rate_line = heart_rate_zones.medication_over(
                user.heart_rate_line, app_today(timezone_name=timezone_name)
            )
            await db.flush()
            return (
                [
                    {
                        "id": HEART_RATE_CAUTION_ID,
                        "label": HEART_RATE_BACK_LABEL,
                        "removable": False,
                    }
                ],
                plan,
                False,
            )
        if not heart_rate_caution.says_blunted(message):
            return [], plan, False
        user.heart_rate_targets_off = True
        user.heart_rate_line = heart_rate_zones.medication_noted(
            user.heart_rate_line, app_today(timezone_name=timezone_name)
        )
        await db.flush()
        stripped = False
        if plan and any(heart_rate_caution.sets_heart_rate_target(d) for d in plan):
            # A failed strip must not cost the flag or the session: the gate
            # still keeps every later write free of targets (review of #998).
            try:
                async with db.begin_nested():
                    commit = await plan_pipeline.commit_plan(
                        db,
                        user,
                        plan,
                        base_plan=plan,
                        source="heart_rate_caution",
                        timezone_name=timezone_name,
                    )
                plan = commit.plan
                stripped = True
            except Exception:
                logger.warning(
                    "Heart-rate targets could not be stripped now", exc_info=True
                )
        return (
            [
                {
                    "id": HEART_RATE_CAUTION_ID,
                    "label": HEART_RATE_OFF_LABEL,
                    "removable": True,
                }
            ],
            plan,
            stripped,
        )
    except Exception:
        logger.warning("Heart-rate caution capture failed", exc_info=True)
        return [], plan, False


OWN_HEART_RATE_ID = "own-heart-rate"
OWN_HEART_RATE_LABEL = (
    "Your own heart-rate figures come first: the app sets none of its own"
)


def _capture_own_heart_rate(user: models.User, message: str) -> list[dict]:
    """A heart rate the athlete gives to train by, a doctor's limit above all
    (ai-trainer-ops#449): from here on the app writes none of its own over it.
    The chip says so once and can take it back."""
    if heart_rate_zones.own_stated(
        user.heart_rate_line
    ) or not heart_rate_zones.gives_own_heart_rate(message):
        return []
    user.heart_rate_line = heart_rate_zones.with_own_stated(user.heart_rate_line, True)
    return [{"id": OWN_HEART_RATE_ID, "label": OWN_HEART_RATE_LABEL, "removable": True}]


_RaceQuestion = tuple[str, dict[str, str]]


async def _race_proposal(
    db: AsyncSession, user: models.User, message: str, timezone_name: str | None
) -> tuple[dict | None, _RaceQuestion | None]:
    """The offer to clear the race the athlete says is off, or what to ask first.

    The button clears the profile's race and every upcoming calendar race, so it
    is offered only when all of them fall in the period the athlete named: "kein
    Rennen dieses Jahr, aber nächstes" must not delete next year's races
    (ai-trainer-ops#129). With several races ahead and one called off, only that
    one is offered, and which one is asked when the athlete did not say
    (ai-trainer-ops#432).
    """
    today = app_today_iso(timezone_name=timezone_name)
    upcoming = [e for e in await crud.get_race_events(db, user.id) if e.date >= today]
    if not (user.race_date or user.training_goal == "race" or upcoming):
        return None, None
    day = _date.fromisoformat(today)
    scope = race_intent.no_race_scope(message, day)
    if scope is None:
        return None, None
    if len(upcoming) > 1 and race_intent.one_race_off(message):
        off = _named_race(message, upcoming, race_intent.race_off_on(message, day))
        if off is None:
            return None, (reply_notes.RACE_WHICH, race_intent.RACE_WHICH_NOTE)
        return _proposal_for(off), None
    races = [_date.fromisoformat(e.date) for e in upcoming]
    # A race already run is history, not a race the offer would clear
    # (review of #934).
    if user.race_date and str(user.race_date)[:10] >= today:
        races.append(_date.fromisoformat(str(user.race_date)[:10]))
    if not all(scope.covers(race) for race in races):
        return None, None
    if len(upcoming) == 1 and str(user.race_date or "")[:10] < today:
        # Only the calendar holds it: name that race, not an empty profile.
        return _proposal_for(upcoming[0]), None
    return {
        "race_date": user.race_date,
        "race_description": user.race_description,
        # Clearing also removes upcoming calendar races; the button says so.
        "calendar_races": len(upcoming),
    }, None


def _proposal_for(event: models.RaceEvent) -> dict:
    """The offer to remove this one race from the calendar."""
    return {
        "race_date": event.date,
        "race_description": event.name,
        "event_id": event.id,
    }


def _named_race(
    message: str, events: list[models.RaceEvent], day: _date | None = None
) -> models.RaceEvent | None:
    """The one race of ``events`` on ``day`` or named in ``message``."""
    said = message.casefold()
    found = [
        event
        for event in events
        if (day is not None and event.date == day.isoformat())
        or (
            event.name
            and re.search(rf"(?<!\w){re.escape(event.name.casefold())}(?!\w)", said)
        )
    ]
    return found[0] if len(found) == 1 else None


async def _race_offer(
    db: AsyncSession, user: models.User, message: str, timezone_name: str | None
) -> tuple[dict | None, _RaceQuestion | None]:
    """A race the athlete says is coming, offered for the calendar (ai-trainer-ops#175),
    or what to ask first.

    Only offered, never saved: the date is resolved here ("in 3 weeks") and
    shown, so the athlete can correct it.
    """
    today = app_today(timezone_name=timezone_name)
    has_goal = user.training_goal == "race" or bool(
        await crud.list_active_goals(db, user.id)
    )
    day = race_intent.stated_race_date(message, today, has_goal=has_goal)
    if day is not None:
        moved = race_intent.stated_race_move(message, today, has_goal=has_goal)
        return await _offer_for(db, user, day, message, today, moved=moved), None
    past = race_intent.past_race_date(message, today, has_goal=has_goal)
    if past is None:
        return None, None
    return None, (
        reply_notes.RACE_DATE,
        {
            "German": race_intent.RACE_DATE_PAST_NOTE["German"].format(
                day=f"{past:%d.%m.%Y}"
            ),
            "English": race_intent.RACE_DATE_PAST_NOTE["English"].format(
                day=f"{past.day} {past:%B %Y}"
            ),
        },
    )


async def _offer_for(
    db: AsyncSession,
    user: models.User,
    day: _date,
    message: str,
    today: _date,
    *,
    moved: bool,
) -> dict | None:
    """The offer of a race on ``day``, or None when one is there already.

    A race on record that this may be goes with it: ``moved`` says the athlete
    called it a move, else the offer asks (``unsure``), since a second race beside
    the same one on its old day has the plan taper twice (ai-trainer-ops#432).
    """
    iso = day.isoformat()
    if user.race_date and str(user.race_date)[:10] == iso:
        return None
    events = await crud.get_race_events(db, user.id)
    if any(event.date == iso for event in events):
        return None
    offer: dict = {"date": iso}
    if moved or race_intent.may_be_the_known_race(message):
        replaces = _race_being_moved(user, events, today.isoformat(), message)
        if replaces:
            offer["replaces"] = replaces
            offer["unsure"] = not moved
    return offer


def _race_being_moved(
    user: models.User, events: list, today: str, message: str
) -> dict | None:
    """The race "the race is moved" means: the one named, else the profile's when
    it is ahead, else the one race ahead in the calendar. With several, nobody can
    tell which, so the offer adds one as before (#175, comment 5111)."""
    ahead = [event for event in events if (event.date or "") >= today]
    on_profile = str(user.race_date)[:10] if user.race_date else ""
    named = _named_race(message, ahead)
    if named is None and on_profile >= today:
        # The profile's race is a copy of the calendar's next one. Moving the copy
        # alone left the race itself on its old day (ai-trainer-ops#432).
        named = next((event for event in ahead if event.date == on_profile), None)
        if named is None:
            return {"date": on_profile, "kind": "profile"}
    if named is None and len(ahead) == 1:
        named = ahead[0]
    if named is None:
        return None
    return {"date": named.date, "kind": "calendar", "event_id": named.id}


async def offer_reported_race(
    db: AsyncSession,
    user: models.User,
    reported: dict | None,
    captured: Captured,
    *,
    question: str,
    response: str,
    timezone_name: str | None,
) -> None:
    """Offer the race the reply's ``reportedRace`` names when the words of the
    message were none the app knows ("die Sonnenrunde", "die große Runde am 12. Juni"), and
    give the offer what else the athlete said of it (ai-trainer-ops#432).

    A race with no day is asked for, once: not under a reply that asks already,
    and not with a race on record. A day already gone is history and left alone.
    """
    if not reported or captured.race_proposal or captured.race_question:
        return
    today = app_today(timezone_name=timezone_name)
    day, facts = reported["date"], reported["facts"]
    holiday, on_holiday = race_intent.holiday_day(
        race_intent.sentence_naming(facts.get("name"), question), today
    )
    if holiday:
        day = on_holiday
    if captured.race_offer is None:
        if day is None:
            if "?" not in response and not await _has_race_ahead(db, user, today):
                captured.race_question = (
                    reply_notes.RACE_DATE,
                    race_intent.RACE_DATE_MISSING_NOTE,
                )
            return
        if not race_intent.is_ahead(day, today):
            return
        # The model hears a race again in later messages; the offer still under an
        # earlier reply, or answered there, is not made twice.
        if day.isoformat() in await crud.get_offered_race_dates(db, user.id):
            return
        captured.race_offer = await _offer_for(
            db, user, day, question, today, moved=False
        )
    if captured.race_offer and facts:
        captured.race_offer = {**captured.race_offer, "facts": facts}


async def _has_race_ahead(db: AsyncSession, user: models.User, today: _date) -> bool:
    if user.race_date and str(user.race_date)[:10] >= today.isoformat():
        return True
    events = await crud.get_race_events(db, user.id)
    return any(event.date >= today.isoformat() for event in events)


async def race_notes(
    db: AsyncSession,
    user: models.User,
    captured: Captured,
    response: str,
    *,
    german: bool,
    timezone_name: str | None,
) -> list[reply_notes.ReplyNote]:
    """The question about a race, and the word under a reply that calls one
    entered while the app only offers it, or has none (ai-trainer-ops#432)."""
    language = "German" if german else "English"
    notes = []
    if captured.race_question:
        kind, texts = captured.race_question
        notes.append(reply_notes.note(kind, texts[language]))
    if race_intent.claims_race_entered(
        response, race_spoken_of=captured.race_offer is not None
    ) and (
        captured.race_offer
        or not await _has_race_ahead(db, user, app_today(timezone_name=timezone_name))
    ):
        notes.append(
            reply_notes.note(
                reply_notes.RACE_CLAIM, race_intent.RACE_CLAIM_NOTE[language]
            )
        )
    return notes


def _capture_day_preferences(
    user: models.User,
    message: str,
    profile: dict,
    profile_proposal: dict | None,
) -> tuple[dict, dict | None, list[dict]]:
    """Keep or offer the day preferences ``message`` states (ai-trainer-ops#204).

    Returns the profile the coach sees this turn, the profile proposal, and the
    preferences kept, as chips.
    """
    stated = day_preference.extract(message)
    kept = [p for p in stated if day_preference.honoured([p], user.training_days)]
    if kept:
        user.day_preferences = day_preference.merged(user.day_preferences, kept)
        profile = {
            **profile,
            "dayPreferences": [
                day_preference.label(p)
                for p in day_preference.honoured(
                    user.day_preferences, user.training_days
                )
            ],
        }
    if not (profile_proposal or {}).get("training_days"):
        for item in stated:
            swapped = day_preference.swapped_training_days(user.training_days, item)
            if swapped:
                profile_proposal = {
                    **(profile_proposal or {}),
                    "training_days": swapped,
                    "standing_day_swap": True,
                }
                break
    return (
        profile,
        profile_proposal,
        [{"prefer": p["prefer"], "over": p["over"]} for p in kept],
    )
