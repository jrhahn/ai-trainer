"""SQLAlchemy ORM models."""

import logging
import uuid
from datetime import date, datetime, timezone
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

# The *names* of the purposes only — not ``settings``, which stays a local import
# inside ``_get_fernet`` because reading a key at class-definition time would
# freeze whatever the environment held when this module was first imported, and
# every test that varies a key monkeypatches the singleton.
from config import SecretPurpose
from database import Base
from domain.fitness_ledger import LOAD_CHAIN_VERSION

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class EncryptedString(TypeDecorator):
    """Transparently encrypts a column with the key belonging to its *purpose*.

    One key covered every secret type until #12, so rotating it meant
    re-encrypting Strava tokens, intervals.icu keys, the athlete's own AI keys
    and their TOTP secret in a single operation — and the reason to rotate is
    usually a suspicion, which is the worst moment for an all-or-nothing change
    to someone else's credentials. A column now says what it holds, and
    ``Settings.encryption_keys_for`` decides which keys that means.

    ``MultiFernet`` and not ``Fernet``: it encrypts with the first key and
    decrypts with any of them, so a purpose with a dedicated key configured
    writes new rows under it while rows written under the shared key stay
    readable. That is what lets the split land one secret type at a time rather
    than behind a migration that rewrites four tables at once.

    With no key at all the value is stored as plaintext, so dev and test run
    without one. Production cannot boot without the shared key.

    *purpose* is a positional argument whose name matches the attribute it sets,
    which is not decoration: SQLAlchemy builds this type's cache key from its
    constructor arguments by that name, and the compiled statement a cache entry
    holds carries the bind processor with it. Named differently, two columns of
    different purposes would share an entry and one would be encrypted with the
    other's key. There is a test for it.
    """

    impl = Text
    cache_ok = True

    def __init__(self, purpose: str, *args, **kwargs) -> None:
        self.purpose = purpose
        super().__init__(*args, **kwargs)

    def _get_fernet(self) -> MultiFernet | None:
        # Local import avoids circular dependency at module load.
        from config import settings

        keys = settings.encryption_keys_for(self.purpose)
        if not keys:
            return None
        return MultiFernet([Fernet(key.encode()) for key in keys])

    def process_bind_param(self, value: str | None, dialect) -> str | None:
        if value is None:
            return value
        f = self._get_fernet()
        if f is None:
            return value
        return f.encrypt(value.encode()).decode()

    def process_result_value(self, value: str | None, dialect) -> str | None:
        if value is None:
            return value
        f = self._get_fernet()
        if f is None:
            return value
        try:
            return f.decrypt(value.encode()).decode()
        except InvalidToken:
            # Rows written before encryption was switched on are still plaintext
            # and must keep working.  Anything else — a rotated or wrong key —
            # lands here too, and used to pass unnoticed because the except
            # clause swallowed every exception (#612).  Say so.
            #
            # Naming the purpose matters more since #12: with four key lists, "a
            # secret would not decrypt" is not enough to know which variable to
            # go and look at.
            logger.warning(
                "Could not decrypt a stored %s secret; returning the raw value. "
                "Either it predates encryption, or the keys for this purpose "
                "changed and previously stored values are now unreadable. Keys "
                "tried: the dedicated one for %s, then SECRETS_ENCRYPTION_KEY.",
                self.purpose,
                self.purpose,
            )
            return value


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # ops#109: the case-insensitive uniqueness (a unique index on lower(email))
    # is added by migration 20261018_000002, not declared here — SQLite, which
    # the test database uses, does not emit a functional index from create_all,
    # so it would drift from production. test_migration_email_case_109 exercises
    # the index on the migrated schema instead.
    email: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    name: Mapped[str | None] = mapped_column(String(255))
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    last_login: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the address was confirmed (app #687). ``None`` only for an account that
    # registered while this server sends mail and has not followed its link yet.
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the athlete agreed to the privacy policy and to the processing of
    # their health data at sign-up (ai-trainer-ops#2, Art. 9(2)(a) and 7(1)
    # GDPR: the consent has to be shown). ``None`` for accounts from before.
    privacy_consent_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # When the coach's first chat message was written (ai-trainer-ops#153). Set
    # once, when onboarding finishes; accounts onboarded before it are
    # backfilled, so they never get one out of the blue.
    opening_message_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # UserProfile fields
    bike_type: Mapped[str | None] = mapped_column(String(50))
    training_goal: Mapped[str | None] = mapped_column(String(50))
    race_date: Mapped[str | None] = mapped_column(String(20))
    race_description: Mapped[str | None] = mapped_column(Text)
    weekly_hours: Mapped[float | None] = mapped_column()
    # Asked at onboarding (ai-trainer-ops#43): which sports to plan, and which
    # weekdays the athlete can train. NULL means not stated.
    sports: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    training_days: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # Weekdays preferred over others, said in chat (ai-trainer-ops#204): a list
    # of {"prefer": "monday", "over": "tuesday"}, newest last.
    day_preferences: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # The athlete's own time zone, as the browser last reported it
    # (ai-trainer-ops#128): the nightly job counts their day, not the app's.
    # NULL until the app was opened since; the app's zone stands in.
    timezone_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # The interface language, as the app last reported it ("German"), for what
    # is written while nobody is asking: the night's plan texts are translated
    # for it (ai-trainer-ops#271). NULL until the app was opened since.
    interface_language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    follows_training_plan: Mapped[bool] = mapped_column(Boolean, default=False)
    resting_heart_rate: Mapped[int | None] = mapped_column(Integer)
    max_heart_rate: Mapped[int | None] = mapped_column(Integer)
    # The athlete said a medication blunts their heart rate (ai-trainer-ops#184):
    # no plan sets heart-rate targets while this holds. Only the flag is kept,
    # never the drug or the sentence.
    heart_rate_targets_off: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # What the rides say about the heart rate at a given power, which the zones
    # are drawn through (``domain.heart_rate_zones``, ai-trainer-ops#449). NULL
    # until the rides were read once.
    heart_rate_line: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    current_ftp: Mapped[int | None] = mapped_column(Integer)
    # Body weight in kilograms, optional (ai-trainer-ops#188): without it a climb
    # target in W/kg is a guess. Entered in Settings, never asked at onboarding.
    weight_kg: Mapped[float | None] = mapped_column(Float)
    # The year the athlete was born, optional (ai-trainer-ops#182): recovery, a
    # maximum heart rate and the health questions depend on age. A year, not a
    # birthday: the coach needs no more.
    birth_year: Mapped[int | None] = mapped_column(Integer)
    # The athlete's running threshold pace, in seconds per kilometre — what FTP
    # is to the bike (#716). Stored as a pace rather than a speed because that
    # is the unit a runner knows their own threshold in, and as seconds rather
    # than "4:20" because a time string is not a number anything can compute
    # with. NULL means they have not stated one, and the Critical Speed fit over
    # their run history fills in when it is confident enough.
    threshold_pace_seconds_per_km: Mapped[float | None] = mapped_column(Float)
    fitness_level: Mapped[str | None] = mapped_column(String(50))
    # Gemini, the provider this deployment runs and every athlete-facing text
    # names (ai-trainer-ops#42). An "openai" default sent new accounts to a
    # provider with no server key, and in BYOK-only mode told them to add an
    # OpenAI key nobody had asked them for.
    ai_provider: Mapped[str] = mapped_column(String(20), default="gemini")
    consumed_tokens: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    # The same tokens split by how they bill. Input and output differ by ~6× and
    # cached input costs a tenth of input, so the total alone cannot be turned
    # into a cost. ``consumed_cached_tokens`` is a subset of the input count,
    # not a fourth bucket. Zero for everything consumed before #516.
    consumed_input_tokens: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False, server_default="0"
    )
    consumed_output_tokens: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False, server_default="0"
    )
    consumed_cached_tokens: Mapped[int] = mapped_column(
        BigInteger, default=0, nullable=False, server_default="0"
    )

    use_estimated_ftp: Mapped[bool] = mapped_column(Boolean, default=False)
    strava_auto_sync_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    strava_analysis_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    last_strava_activity_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    intervals_analysis_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    last_intervals_activity_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    intervals_auto_sync_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    is_onboarded: Mapped[bool] = mapped_column(Boolean, default=False)
    memory_updates_enabled: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    user_openai_api_key: Mapped[str | None] = mapped_column(
        EncryptedString(SecretPurpose.AI_KEYS), nullable=True
    )
    user_gemini_api_key: Mapped[str | None] = mapped_column(
        EncryptedString(SecretPurpose.AI_KEYS), nullable=True
    )

    # Second factor (#688). The secret is Fernet-encrypted at rest like the
    # provider keys above — it is equivalent to a password in what it grants.
    #
    # `totp_secret` is set at enrollment but `totp_enabled` only once a code
    # has been verified, so a user who cannot scan the QR is never locked out
    # by having started the flow.
    totp_secret: Mapped[str | None] = mapped_column(
        EncryptedString(SecretPurpose.TOTP), nullable=True
    )
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    totp_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # What makes an issued JWT revocable (#704). Every access token carries the
    # value this column had when it was minted; ``get_current_user`` compares
    # the two and refuses the token when they differ, so bumping this ends
    # every session for the account at once.
    #
    # A counter rather than a "sessions valid from" timestamp: `iat` has
    # one-second resolution, so a timestamp has to decide what happens to a
    # token minted inside the same second as the revocation, and both answers
    # are wrong — reject and a legitimate re-login can fail, accept and the
    # revocation has a hole. Integers have no such edge, and the value reads
    # back as "this account has been signed out everywhere N times".
    #
    # Nothing secret: a forged token still has to be signed. The counter only
    # has to *change*, not be unguessable.
    token_generation: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False, server_default="0"
    )

    # Which rules the stored CTL, ATL and TSB were computed with
    # (``fitness_ledger.LOAD_CHAIN_VERSION``). An account behind it has its chain
    # replayed once, by ``services.load_chain_replay`` (ai-trainer-ops#408). A
    # new account starts on the current rules.
    load_chain_version: Mapped[int] = mapped_column(
        Integer, default=LOAD_CHAIN_VERSION, nullable=False, server_default="0"
    )

    # Relationships
    training_plan: Mapped["TrainingPlan | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    workout_logs: Mapped[list["WorkoutLog"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    # Cascade is load-bearing, not decoration — see the note just below (#693).
    strength_sets: Mapped[list["StrengthSet"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    # Cascades matter here rather than being decoration: no foreign key on
    # users.id carries ON DELETE CASCADE at the database level, so deleting a
    # user works only because SQLAlchemy walks these relationships (#693 note
    # in admin_delete_user). A child table without one breaks account deletion.
    trusted_devices: Mapped[list["TrustedDevice"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    totp_recovery_codes: Mapped[list["TotpRecoveryCode"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    race_events: Mapped[list["RaceEvent"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="RaceEvent.date",
    )
    chat_messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="ChatMessage.timestamp, ChatMessage.created_at, ChatMessage.id",
    )
    coach_memory: Mapped["CoachMemory | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    athlete_context: Mapped["AthleteContext | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    athlete_model: Mapped["AthleteModel | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    motivation_model: Mapped["AthleteMotivationModel | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    athlete_performance_model: Mapped["AthletePerformanceModel | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    athlete_performance_snapshots: Mapped[list["AthletePerformanceSnapshot"]] = (
        relationship(
            back_populates="user",
            cascade="all, delete-orphan",
            order_by="AthletePerformanceSnapshot.recorded_at",
        )
    )
    athlete_memory_facts: Mapped[list["AthleteMemoryFact"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    athlete_hypotheses: Mapped[list["AthleteHypothesis"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    open_questions: Mapped[list["AthleteOpenQuestion"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    inquiries: Mapped[list["AthleteInquiry"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    validation_experiments: Mapped[list["AthleteExperiment"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    predictions: Mapped[list["AthletePrediction"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    availability_constraints: Mapped[list["AthleteAvailabilityConstraint"]] = (
        relationship(back_populates="user", cascade="all, delete-orphan")
    )
    plan_commitments: Mapped[list["PlanCommitment"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    goals: Mapped[list["AthleteGoal"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    states: Mapped[list["AthleteState"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    wrong_flags: Mapped[list["WrongFlag"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    home_location: Mapped["AthleteHomeLocation | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    power_meter_corrections: Mapped[list["PowerMeterCorrection"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    strava_token: Mapped["StravaToken | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    intervals_token: Mapped["IntervalsToken | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    rider_assessment: Mapped["RiderAssessment | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    athlete_metric_snapshots: Mapped[list["AthleteMetricSnapshot"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="AthleteMetricSnapshot.recorded_at",
    )
    ride_metrics: Mapped[list["RideMetric"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="RideMetric.activity_date",
    )
    import_jobs: Mapped[list["ImportJob"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        order_by="ImportJob.started_at",
    )

    # Append-only logs that are written by ``user_id`` and never navigated from
    # the user, so nothing ever needed a relationship to them — except deletion
    # (ai-trainer-ops#6). Without one the ORM does not touch their rows, and
    # since none of these foreign keys says ``ON DELETE``, PostgreSQL refuses
    # to delete any account that has ever had a plan change or an LLM call.
    # ``tests/test_account_data_rights.py`` fails the next table that forgets.
    plan_day_history: Mapped[list["PlanDayHistory"]] = relationship(
        cascade="all, delete-orphan"
    )
    plan_change_summaries: Mapped[list["PlanChangeSummary"]] = relationship(
        cascade="all, delete-orphan"
    )
    motivation_weight_events: Mapped[list["AthleteMotivationWeightEvent"]] = (
        relationship(cascade="all, delete-orphan")
    )
    uncertainty_events: Mapped[list["AthleteUncertaintyEvent"]] = relationship(
        cascade="all, delete-orphan"
    )
    llm_calls: Mapped[list["LlmCall"]] = relationship(cascade="all, delete-orphan")
    week_goals: Mapped[list["WeekGoal"]] = relationship(cascade="all, delete-orphan")
    phase_changes: Mapped[list["PhaseChange"]] = relationship(
        cascade="all, delete-orphan"
    )
    plan_text_translations: Mapped[list["PlanTextTranslation"]] = relationship(
        cascade="all, delete-orphan"
    )
    coach_review_consents: Mapped[list["CoachReviewConsent"]] = relationship(
        cascade="all, delete-orphan"
    )
    password_reset_tokens: Mapped[list["PasswordResetToken"]] = relationship(
        cascade="all, delete-orphan"
    )


class TrainingPlan(Base):
    __tablename__ = "training_plans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), unique=True, nullable=False
    )
    plan: Mapped[Any] = mapped_column(JSON, nullable=False, default=list)
    # What the plan was last generated from (ai-trainer-ops#158): training
    # days, FTP, activity count, race, settled starting assumptions. Compared
    # with the current inputs to offer a rebuild; ``None`` before the first
    # generation that recorded it.
    generated_inputs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Full rebuilds on the athlete's own day (ai-trainer-ops#175): at most
    # ``plan_inputs.DAILY_REBUILDS``. ``rebuild_day`` is that day as an ISO date;
    # a count from an earlier day is no count today.
    rebuild_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    rebuild_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="training_plan")


class PlanDayHistory(Base):
    """Append-only log of every change to a single training-plan day.

    One row per changed day per plan write, capturing the day before and after
    and which trigger caused it (see ``services/plan_pipeline.PLAN_SOURCES``).
    The live plan stays in ``TrainingPlan.plan``; this table is for analytics and
    learning athlete behaviour and is never read on the hot path. An
    ``applied=False`` row records an automated change that was *blocked* by a
    user pin or a completed day — an "attempted correction" signal. See #343.
    """

    __tablename__ = "plan_day_history"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    date: Mapped[str] = mapped_column(String(10), nullable=False)
    # Which session on ``date`` this row describes (#496). A day may hold more
    # than one session (two-a-days), so ``(date, slot)`` — not date alone — is
    # what a history row is keyed to. Rows written before two-a-days existed, and
    # every single-session day, carry slot 0.
    slot: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # All per-day rows written by a single pipeline commit share one ``batch_id``
    # so a coach run (a plan generation, a nightly tune-up, one chat edit) can be
    # reconstituted from the log — for debugging and to collapse the run into a
    # single Coach Timeline card instead of one card per changed day. Nullable so
    # rows written before this column existed keep working. See #435.
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    old_day: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    new_day: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    applied: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # One-line coach rationale for *this* day's change, backfilled after the run
    # by the narrator (services/coach_summary.py) for automated triggers. Null
    # for un-narrated triggers and for pre-#439 rows. Lives next to the diff it
    # explains so the per-day "why" has a single home — no separate store. The
    # run-level narrative lives in ``PlanChangeSummary`` keyed by ``batch_id``.
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    __table_args__ = (Index("ix_plan_day_history_user_date", "user_id", "date"),)


class PlanChangeSummary(Base):
    """One athlete-facing narrative per automated coach run (#439).

    Keyed by the ``batch_id`` shared by that run's ``PlanDayHistory`` rows, this
    holds the single plain-language summary of what the coach changed and why the
    new plan is better. It drives the one coach ``ChatMessage`` posted per run and
    lets the frontend suppress the redundant Coach-Timeline card for narrated
    runs. Only automated triggers (nightly maintenance, adapt, auto-adapt, ride
    review) are narrated; see ``services/coach_summary.NARRATED_SOURCES``.
    """

    __tablename__ = "plan_change_summary"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    batch_id: Mapped[str] = mapped_column(
        String(36), nullable=False, unique=True, index=True
    )
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )


class WorkoutLog(Base):
    __tablename__ = "workout_logs"
    # One log per session, not per day (ai-trainer-ops#174). Production kept the
    # initial schema's (user_id, date) after #496, while the tests, built from
    # this model, had no constraint at all, so a second session on a day was a
    # 500 there and nowhere else.
    __table_args__ = (
        UniqueConstraint(
            "user_id", "date", "slot", name="uq_workout_logs_user_date_slot"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    date: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # Which session on ``date`` this log belongs to (#496), so the morning gym
    # session and the evening ride each carry their own feedback instead of one
    # overwriting the other. Pre-two-a-day rows and single-session days are slot 0.
    slot: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    actual_duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    average_power: Mapped[int | None] = mapped_column(Integer)
    average_heart_rate: Mapped[int | None] = mapped_column(Integer)
    peak_power: Mapped[int | None] = mapped_column(Integer)
    # Normalized power from the athlete's head unit (ai-trainer-ops#169). Unlike
    # an average, it prices a ride against the FTP, as a recording's NP does.
    normalized_power: Mapped[int | None] = mapped_column(Integer)
    perceived_effort: Mapped[int] = mapped_column(Integer, nullable=False)
    # How far the session went, when the athlete said (ai-trainer-ops#47).
    # Nullable because "they did not say" is not 0 km: a strength session has no
    # distance at all, and a run left blank must not read as a run of zero
    # kilometres, which is the #579 confusion in another column.
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    completed_at: Mapped[str] = mapped_column(String(50), nullable=False)
    sport_type: Mapped[str] = mapped_column(
        String(50), default="cycling", nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="workout_logs")


class StrengthSet(Base):
    """One set of one exercise, as the athlete performed it (#714).

    Rows rather than a JSON blob on :class:`WorkoutLog`, because the feature this
    exists for is "e1RM trends over time, per exercise" — which is a query. A
    blob would make reading six months of squat progression a full scan and a
    parse, and would make the obvious index impossible.

    Identity is ``(user_id, date, slot, exercise, set_index)``. The session itself
    is still ``(date, slot)``, the identity #496 established for two-a-days, and
    the session-level facts — duration, session-RPE, notes — stay on
    ``WorkoutLog`` rather than being copied here. One source of truth per fact:
    a gym session's perceived effort is the thing its *load* is derived from, and
    two places to store it is two places to disagree.

    Derived quantities (tonnage, e1RM, %e1RM) are deliberately **not** columns.
    They are computed by ``domain.strength_model`` from these rows, so there is
    one implementation of each formula and no stored value that can fall out of
    step with it when the formula is corrected.
    """

    __tablename__ = "strength_sets"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "date",
            "slot",
            "exercise",
            "set_index",
            name="uq_strength_sets_identity",
        ),
        Index("ix_strength_sets_user_exercise_date", "user_id", "exercise", "date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    date: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # Which session on ``date`` these sets belong to (#496) — gym in the morning
    # and a ride in the evening are two sessions, and so are two gym sessions.
    slot: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Normalised by ``strength_model.normalize_exercise_name`` before it gets
    # here, so "Back Squat" and "back  squat" are one progression rather than
    # three. Storing the athlete's own spelling would fragment the trend this
    # table exists to produce.
    exercise: Mapped[str] = mapped_column(String(100), nullable=False)
    # Position within the exercise, 1-based. Part of the identity so re-logging a
    # session corrects its sets instead of appending a second copy of them.
    set_index: Mapped[int] = mapped_column(Integer, nullable=False)
    reps: Mapped[int] = mapped_column(Integer, nullable=False)
    weight_kg: Mapped[float] = mapped_column(Float, nullable=False)
    # Reps in reserve, and the RPE it maps onto. Both nullable and both optional
    # *per set*, because that is how autoregulated sessions are logged: nobody
    # annotates the warm-up sets, and the working set is the one that carries the
    # number. A NULL is read as missing, never as "taken to failure" — see
    # ``strength_model.effective_reps``.
    rir: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rpe: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="strength_sets")


class TrustedDevice(Base):
    """A device allowed to skip the second factor for a while (#688).

    A row rather than a self-contained signed cookie, because this has to be
    *revocable*: losing a laptop that is trusted for 30 days should be fixable
    from the settings page, and a signed cookie cannot be withdrawn without
    rotating the key that signs every other one too.

    Only the hash of the token is stored, so a database read does not hand over
    live devices.
    """

    __tablename__ = "trusted_devices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # Purely so the athlete can tell two rows apart when revoking one.
    user_agent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="trusted_devices")


class PasswordResetToken(Base):
    """A password reset link that was sent and not yet used (ai-trainer-ops#35).

    Only the SHA-256 of the token is stored, like ``TrustedDevice``: the token
    is 256 random bits, so a database read hands over no live link. A token is
    spent by setting ``used_at``, and every other token of the user goes with
    it, so an older link in the inbox cannot be used after a newer one.
    """

    __tablename__ = "password_reset_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class TotpRecoveryCode(Base):
    """One-time codes for when the authenticator is gone (#688).

    Hashed with the same password hasher rather than stored in the clear: they
    are login credentials, and a database dump should not be a set of working
    ones. Single-use, enforced by deleting the row on a successful match.
    """

    __tablename__ = "totp_recovery_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="totp_recovery_codes")


class RaceEvent(Base):
    __tablename__ = "race_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    date: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    start_time: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # What the athlete calls it. Asked for by the form since ai-trainer-ops#429;
    # a race from before has none.
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # A race over a fixed time ("6 h race") has a duration and no distance, and
    # any of the course may be unknown months ahead (ai-trainer-ops#429).
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_m: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The race's own duration when ``fixed_time``, else what the athlete expects.
    duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fixed_time: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # One of ``domain.race_facts.DISCIPLINES``.
    discipline: Mapped[str | None] = mapped_column(String(30), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="race_events")


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    # Every chat read filters on the athlete and orders by time (ops#338 C16).
    __table_args__ = (Index("ix_chat_messages_user_timestamp", "user_id", "timestamp"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    plan_update_count: Mapped[int | None] = mapped_column(Integer)
    # ISO dates of availability constraints this assistant reply reported as
    # blocking a coach-requested change. Lets a follow-up "lift that constraint"
    # resolve "that" to the constraint the last override note flagged (#437).
    flagged_constraint_dates: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # The app's own notes under an assistant reply, as ``[{"kind", "text"}]``
    # (services.reply_notes). Not in ``content``: that is the coach's words and
    # what the model reads back as its own (ai-trainer-ops#262).
    notes_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # The coach's one sentence per day its reply changed, as ``[{"date",
    # "summary"}]``, for the days the plan took (ai-trainer-ops#266). Beside the
    # reply's text, never in it.
    day_summaries_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # The offers under an assistant reply, as the response gave them (camelCase
    # ``raceOffer``, ``raceProposal``, ``profileProposal``) plus ``resolved``,
    # the athlete's answer per offer, so a reload shows the buttons still open
    # (ai-trainer-ops#338 T1).
    offers_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # The coach's reasons behind an assistant reply, as ``{"physiology_rationale",
    # "context_rationale", "objective_rationale"}`` with the ones it gave. Kept
    # for evaluation only: the athlete no longer sees them, and the chat history
    # does not return them (ai-trainer-ops#354).
    rationale_json: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # Why a coach reply was written a second time, as the list of checks its
    # first draft failed (``["span", "left_in_span"]``); ``None`` for a reply
    # that was not rewritten. ``coach_rewrites_total`` counts the same reasons
    # but by no athlete, so a single athlete's rewrites were not readable
    # (ai-trainer-ops#375).
    rewrite_reasons: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # The last day the reply says a reported situation affects the plan, its
    # ``affectedUntil`` (ai-trainer-ops#344, #375); ``None`` when it gave none.
    affected_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The first draft's ``affectedUntil`` when the reply was rewritten: the
    # ``left_in_span`` check reads the draft's, which the rewrite may change.
    draft_affected_until: Mapped[date | None] = mapped_column(Date, nullable=True)

    user: Mapped["User"] = relationship(back_populates="chat_messages")

    @property
    def notes(self) -> list[dict]:
        return self.notes_json or []

    @property
    def day_summaries(self) -> list[dict]:
        return self.day_summaries_json or []

    @property
    def offers(self) -> dict | None:
        return self.offers_json or None


class CoachMemory(Base):
    __tablename__ = "coach_memory"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    memory: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="coach_memory")


class AthleteContext(Base):
    __tablename__ = "athlete_context"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    training_tendency: Mapped[str] = mapped_column(
        String(30), default="unknown", nullable=False
    )
    rest_response: Mapped[str] = mapped_column(
        String(30), default="unknown", nullable=False
    )
    adherence_pattern: Mapped[str] = mapped_column(
        String(30), default="unknown", nullable=False
    )
    strengths: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    weaknesses: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    preferred_terrain: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    preferred_session_types: Mapped[Any] = mapped_column(
        JSON, default=list, nullable=False
    )
    coaching_risks: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="athlete_context")


class AthleteMotivationModel(Base):
    """What the athlete is optimizing for — objectives, constraints, weights (#562).

    The rest of the athlete profile answers *what the athlete is capable of*
    (:class:`AthleteModel`, :class:`AthletePerformanceModel`) and *what they
    like* (:class:`AthleteMemoryFact`). This answers what all of that is **for**.
    Two athletes with identical FTP, CTL and race calendar need different
    coaching when one rides to race and the other rides to reach the next
    technical descent, and nothing else in the schema records that difference.

    It replaces ``AthleteContext.motivation_drivers``, a flat list of free-text
    drivers with no structure, no provenance and no consumer that treated it as
    an objective. Here the objective is data the planner scores against (#564)
    and the coach explains itself with (#565).

    Every column is written through :mod:`domain.motivation_model`, which is
    the single normalization gate: ``utility_weights`` spans exactly
    ``MOTIVATION_COMPONENTS`` and sums to 1.0, entries carry their own
    confidence and source, and ``user_set`` beats ``inferred`` so an inference
    pass can never overwrite an objective the athlete stated by hand — the
    authority marker :class:`AthleteHomeLocation` uses, for the same reason
    (#342/#345/#346).
    """

    __tablename__ = "athlete_motivation_model"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    # The one statement everything else serves ("Maximize enjoyable technical
    # trail riding"). Empty until inferred or stated.
    primary_objective: Mapped[str] = mapped_column(Text, default="", nullable=False)
    primary_objective_source: Mapped[str] = mapped_column(
        String(20), default="inferred", nullable=False
    )
    primary_objective_confidence: Mapped[float] = mapped_column(
        Float, default=0.0, nullable=False
    )
    # What the athlete actually said, so the coach can be honest about where an
    # inferred objective came from and the athlete can correct it (#567).
    primary_objective_snippet: Mapped[str] = mapped_column(
        Text, default="", nullable=False
    )
    # Ordered lists of entry envelopes: text plus confidence, source, status,
    # snippet and observation timestamps. See ``motivation_model.normalize_entry``.
    secondary_objectives: Mapped[Any] = mapped_column(
        JSON, default=list, nullable=False
    )
    # Hard filters rather than soft weights: "avoid unnecessary crash risk",
    # "maintain intrinsic motivation". The planner must not trade these away for
    # utility (#564).
    constraints: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    # component -> weight over MOTIVATION_COMPONENTS, summing to 1.0. Stored as
    # data, not constants, so #566 can learn it and the athlete can inspect it.
    utility_weights: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    # Components the athlete fixed by hand; excluded from learning (#566/#567).
    pinned_weights: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    # modality -> affinity in [0, 1] over MOTIVATION modalities (road, mtb,
    # gravel, indoor, gym). What the weights cannot express: *how* the athlete
    # wants the training delivered. Independent scores, not a distribution —
    # liking the MTB does not require disliking the road. Fed by the revealed
    # preference in the behavioural pass (#563) and consumed by the utility
    # scorer (#564).
    modality_affinity: Mapped[Any] = mapped_column(JSON, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="motivation_model")


class AthleteMotivationWeightEvent(Base):
    """Append-only log of every change to the utility weight vector (#566).

    The weights decide which training option wins (#564) and are visible to the
    athlete (#567), so "why does this look different from last week?" has to have
    an answer. Without this table the only trace was a log line: not queryable,
    not per-athlete, and gone by the time anyone asked.

    One row per *effective* change, written at the same gate the weights are
    written at (``crud.upsert_athlete_motivation_model``), so a weight cannot move
    without leaving a trace — including when the athlete moves it themselves.
    ``rules`` and ``evidence`` are null for an athlete edit: nothing was inferred,
    the athlete simply said so.

    Never read on the hot path. The coach does not reason from this; it exists to
    be inspected.
    """

    __tablename__ = "athlete_motivation_weight_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    # Which writer moved them: ``inferred`` (a behavioural learning run) or
    # ``user_set`` (the athlete editing them in settings). Same vocabulary as
    # ``motivation_model.SOURCE_*``, so the two halves of the story read alike.
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    weights_before: Mapped[Any] = mapped_column(JSON, nullable=False)
    weights_after: Mapped[Any] = mapped_column(JSON, nullable=False)
    # component -> signed change actually stored. Not the same as the nudge that
    # was argued: the gate clamps it and renormalization spreads the remainder,
    # so this is what happened rather than what was asked for.
    deltas: Mapped[Any] = mapped_column(JSON, nullable=False)
    # Which rules fired, at what strength, and what each argued for. This is the
    # "which evidence moved which weight" half of the trail.
    rules: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # The behavioural counts those rules were computed from, so a surprising
    # entry can be checked against the rides it came from.
    evidence: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    # Components that were excluded from the change because the athlete pinned
    # them — the reason a rule can fire and still move nothing.
    pinned: Mapped[Any] = mapped_column(JSON, nullable=False, default=list)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False, index=True
    )


class AthleteModel(Base):
    """The long-term, structured model of an athlete's durable capabilities (#384).

    Distinct from :class:`AthleteContext` (behavioural/coaching tendencies) and
    from per-session ride data: this captures the athlete's *physiological and
    performance profile* — the qualities that change slowly over months, such as
    threshold power, VO2 max, how well they hold threshold, how quickly they
    recover, and how they tolerate heat. The coach derives and refreshes it from
    accumulated training history (see ``services.insight_generation``) and the
    athlete can review and correct it. It is injected into coaching prompts as
    stable knowledge about who the athlete is, not what they did yesterday.
    """

    __tablename__ = "athlete_model"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    # Quantitative capacity anchors (nullable until known).
    ftp_watts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vo2max: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Qualitative capability assessments, short free-text descriptors
    # (e.g. "strong", "fades after 20 min", "handles heat well").
    pacing_quality: Mapped[str] = mapped_column(Text, default="", nullable=False)
    recovery_ability: Mapped[str] = mapped_column(Text, default="", nullable=False)
    threshold_durability: Mapped[str] = mapped_column(Text, default="", nullable=False)
    heat_tolerance: Mapped[str] = mapped_column(Text, default="", nullable=False)
    preferred_training_style: Mapped[str] = mapped_column(
        Text, default="", nullable=False
    )
    strengths: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    # Short narrative overview and the coach's confidence in the current model.
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="athlete_model")


class AthleteMemoryFact(Base):
    """A durable piece of athlete knowledge the coach relies on.

    Carries a ``kind`` discriminator (#386) separating stable **facts** (values
    stated or measured about the athlete) from **observations** (patterns of
    repeated behaviour inferred from training history). Both share one lifecycle
    — confidence accrual, decay, contradiction and athlete validation — which is
    why they live in a single table rather than two. The third knowledge type,
    hypotheses that still need validation, is :class:`AthleteHypothesis`.
    """

    __tablename__ = "athlete_memory_facts"
    __table_args__ = (
        Index(
            "ix_athlete_memory_facts_user_category_key",
            "user_id",
            "category",
            "fact_key",
            unique=True,
        ),
        Index("ix_athlete_memory_facts_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    fact: Mapped[str] = mapped_column(Text, nullable=False)
    fact_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="general", nullable=False)
    # Which knowledge type this row is (#386): a stable ``fact`` stated or
    # measured about the athlete (FTP, max HR, weight) versus an ``observation``
    # of repeated behaviour the coach inferred from training history (prefers
    # MTB, fades late in intervals). Hypotheses — claims that still need
    # validation — live in their own :class:`AthleteHypothesis` table.
    kind: Mapped[str] = mapped_column(String(20), default="observation", nullable=False)
    source_snippet: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_exchange_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    last_confirmed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    confidence: Mapped[float] = mapped_column(Float, default=0.35, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    # Set when fresh training evidence contradicts this fact: a human-readable
    # reason surfaced to the athlete so they can validate or correct the fact.
    contradiction_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    observation_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    # When the fact stops being used (ai-trainer-ops#391): its time to live by
    # kind after the last new evidence, or the end of the date it is bound to.
    # ``None`` for a row no rule has dated yet. See ``domain.learning_hygiene``.
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Why an ``archived`` row left the set, when a rule rather than silence
    # archived it: ``expired``, ``superseded``, ``duplicate``, ``junk`` or
    # ``health``. Archiving instead of deleting keeps every step reversible.
    retired_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)

    user: Mapped["User"] = relationship(back_populates="athlete_memory_facts")


class AthleteUncertaintyEvent(Base):
    """Append-only log of uncertainty records leaving, or never entering (#581).

    Three of the coach's four uncertainty channels only ever grew: 74 hypotheses
    proposed and none resolved, 23 open questions still open, 20 experiments
    never run. They now have a ceiling and an expiry — and a record that leaves
    the set should leave a trace, the same reasoning as the weight-event audit
    trail (#566). Without this table the pile would drain for reasons nobody
    could reconstruct.

    Two events are logged. ``expired``: nothing came back to this record inside
    its window, and here is the ``evidence_count`` it died at — which is also the
    metric that says whether the falsifiability rules worked, since 96 % of
    hypotheses expired at 1. ``declined_at_capacity``: the channel was full and
    the coach wanted to add anyway, so a ceiling is visible rather than silently
    swallowing candidates.

    ``statement`` is denormalised on purpose: the trace has to outlive the row it
    describes. Never read on the hot path; it exists to be inspected.
    """

    __tablename__ = "athlete_uncertainty_events"
    __table_args__ = (
        Index(
            "ix_athlete_uncertainty_events_user_channel",
            "user_id",
            "channel",
            "recorded_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    # ``uncertainty_lifecycle.CHANNEL_*``.
    channel: Mapped[str] = mapped_column(String(30), nullable=False)
    # ``uncertainty_lifecycle.EVENT_*``.
    event: Mapped[str] = mapped_column(String(30), nullable=False)
    # The record this is about. NULL for a declined candidate — it never got one.
    record_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The claim/question/protocol in the coach's own words, kept so the trace
    # still means something once the row is gone.
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # How much support the record had when it left. NULL for a declined
    # candidate. This is the column that makes "did falsifiability improve?"
    # a query rather than an opinion.
    evidence_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    age_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False, index=True
    )


class AthleteHypothesis(Base):
    """A speculative, testable claim the coach forms about an athlete.

    Distinct from :class:`AthleteMemoryFact`: a memory fact is something observed
    or stated and trusted enough to inform coaching, whereas a hypothesis is a
    tentative causal/predictive idea — e.g. "upper-body strength training
    suppresses heart-rate response the following day" — that still ``needs
    validation``. It accumulates supporting evidence over time and, once the
    athlete confirms it, is promoted into a memory fact so it can inform advice.
    """

    __tablename__ = "athlete_hypotheses"
    __table_args__ = (
        Index(
            "ix_athlete_hypotheses_user_category_key",
            "user_id",
            "category",
            "statement_key",
            unique=True,
        ),
        Index("ix_athlete_hypotheses_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    statement: Mapped[str] = mapped_column(Text, nullable=False)
    statement_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="general", nullable=False)
    # Human-readable summary of the evidence that motivates the hypothesis.
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Structured supporting evidence (list of concrete observations) and the
    # competing explanations the coach must still rule out (#479). Deterministic
    # performance-model hypotheses populate these; older LLM-formed hypotheses
    # leave them empty, so both are nullable.
    evidence: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    alternative_explanations: Mapped[list[Any] | None] = mapped_column(
        JSON, nullable=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=0.35, nullable=False)
    # Which sport the claim is about (#718). NULL for an LLM-formed hypothesis and
    # for every row written before per-sport reasoning existed, both of which were
    # about cycling in practice but never said so.
    #
    # Not a discriminator — ``category`` is still the thing that separates the
    # deterministic writer's hypotheses from the LLM's, and the uniqueness index
    # is still (user, category, statement_key). This is here because the sport was
    # otherwise only recoverable by reading the statement text, and inferring a
    # fact from prose is what the rest of this epic has been removing.
    sport: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # How many supporting observations back the hypothesis (the "Evidence" count).
    evidence_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # proposed (needs validation) -> confirmed | refuted.
    status: Mapped[str] = mapped_column(String(20), default="proposed", nullable=False)
    first_proposed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    # The end of a hypothesis bound to a date (ai-trainer-ops#391); the channel
    # windows of ``domain.uncertainty_lifecycle`` end the others.
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Why an ``expired`` row left the set when a rule ended it early:
    # ``superseded``, ``duplicate``, ``junk``, ``health`` or ``dated``.
    retired_reason: Mapped[str | None] = mapped_column(String(20), nullable=True)

    user: Mapped["User"] = relationship(back_populates="athlete_hypotheses")


class AthleteOpenQuestion(Base):
    """An unanswered question the coach explicitly tracks about an athlete (#385).

    Where an :class:`AthleteHypothesis` is a tentative *answer* the coach proposes
    ("strength training suppresses HR response"), an open question is the coach
    admitting what it does **not** yet know — a first-class, athlete-visible list
    of the uncertainties it is actively trying to resolve ("Is FTP
    underestimated?"). Each question records the ``evidence`` currently pointing
    at it and what it still ``needs`` to be answered (e.g. a 30-minute threshold
    test). The coach derives questions from training history and accrues evidence
    when the same question recurs; once enough evidence exists the question
    auto-closes to ``answered`` with a short ``resolution``, so the list stays a
    live picture of open uncertainty rather than a growing pile.
    """

    __tablename__ = "athlete_open_questions"
    __table_args__ = (
        Index(
            "ix_athlete_open_questions_user_category_key",
            "user_id",
            "category",
            "question_key",
            unique=True,
        ),
        Index("ix_athlete_open_questions_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    question: Mapped[str] = mapped_column(Text, nullable=False)
    question_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="general", nullable=False)
    # The evidence currently on file that bears on the question (the "Evidence"
    # block in the athlete-facing list).
    evidence: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # What is still needed to answer it — a test, a comparison, or more
    # observations (the "Needs" block).
    needs: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # How many independent observations back the question; drives auto-close.
    evidence_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # open (still unanswered) -> answered | dismissed.
    status: Mapped[str] = mapped_column(String(20), default="open", nullable=False)
    # The short answer recorded when the question closes, if any.
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_asked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="open_questions")


class AthleteInquiry(Base):
    """A question the coach puts to the athlete because data can never answer it (#506).

    The coach's other uncertainty records all resolve themselves by *waiting*: an
    :class:`AthleteOpenQuestion` accrues evidence until the training history settles
    it, and an :class:`AthleteExperiment` asks the athlete to produce that evidence
    with a test. An inquiry is the residual — the things no future ride will ever
    reveal, because they live in the athlete's head or their week rather than in
    their power file: why a session was skipped, whether a niggle is still there,
    what they actually want from the season, whether the power meter got swapped.

    Generation is therefore gated on *inferability*: the coach first reasons about
    what the incoming data stream will tell it, and only asks about what is left
    over. ``why_asking`` records that justification in the coach's own words, and
    ``settings_hint`` names the place the athlete can state the answer themselves.

    A pending inquiry is pinned in the chat until it is dealt with. An answer that
    does not actually answer the question buys one kind rephrasing (``ask_count``
    tops out at :data:`ATHLETE_INQUIRY_MAX_ASKS`); if the second reply still misses,
    the inquiry moves to ``needs_settings`` and the coach stops asking rather than
    nagging.
    """

    __tablename__ = "athlete_inquiries"
    __table_args__ = (
        Index(
            "ix_athlete_inquiries_user_category_key",
            "user_id",
            "category",
            "question_key",
            unique=True,
        ),
        Index("ix_athlete_inquiries_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    # The question as currently put to the athlete. Rewritten in place when the
    # coach rephrases after an answer that missed.
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # Dedupe key derived from the *original* phrasing, so a rephrasing does not
    # let the same inquiry be raised twice.
    question_key: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="general", nullable=False)
    # Why the coach cannot work this out on its own — shown to the athlete so the
    # question reads as reasoning rather than interrogation.
    why_asking: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # Where in Settings the athlete can state or change this themselves; used for
    # the hand-off once the coach gives up asking.
    settings_hint: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # pending (awaiting the athlete) -> answered | needs_settings | dismissed.
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    # Answers the athlete can tap, each ``{"label", "stance"}`` with stance
    # ``confirms``, ``refutes`` or ``neutral`` towards ``hypothesis_id``
    # (ai-trainer-ops#154). ``None`` for a free-text question.
    options: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # The starting hypothesis this question tests, when it tests one (#154).
    hypothesis_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )
    # The athlete's most recent reply, kept even when it did not resolve the
    # question — a partial answer still beats nothing.
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    # How many times this has been put to the athlete (1 = first ask).
    ask_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # The coach's note when a reply missed: the rephrasing hint, or the hand-off
    # to Settings once asking stops.
    follow_up_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    asked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="inquiries")


class AthleteExperiment(Base):
    """A concrete validation experiment the coach proposes to resolve uncertainty.

    When a question about an athlete stays unsettled — most often because an
    :class:`AthleteHypothesis` still ``needs validation`` — the coach proposes a
    small, repeatable experiment the athlete can actually run rather than guessing
    (e.g. "compare both bikes using identical power pedals" or "repeat the VO2
    session with shorter recoveries"). Each experiment records the open question,
    the protocol to run, and what a result would tell the coach; completing or
    dismissing it resolves the suggestion.
    """

    __tablename__ = "validation_experiments"
    __table_args__ = (
        Index(
            "ix_validation_experiments_user_key",
            "user_id",
            "protocol_key",
            unique=True,
        ),
        Index("ix_validation_experiments_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    # Soft reference to the hypothesis this experiment aims to validate, if any.
    # Kept as a plain column (not a hard FK) so resolving or deleting a hypothesis
    # never orphans a still-useful experiment.
    hypothesis_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # The open question / uncertainty the experiment is designed to settle.
    question: Mapped[str] = mapped_column(Text, nullable=False)
    # The concrete protocol the athlete should run.
    protocol: Mapped[str] = mapped_column(Text, nullable=False)
    protocol_key: Mapped[str] = mapped_column(String(255), nullable=False)
    # What a result would tell the coach (expected signal / decision rule).
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="general", nullable=False)
    # suggested (awaiting the athlete) -> completed | dismissed.
    status: Mapped[str] = mapped_column(String(20), default="suggested", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="validation_experiments")


class AthletePrediction(Base):
    """A forward-looking, checkable claim the coach makes about an athlete.

    #383: to measure coaching quality the coach records each prediction it makes
    ("the athlete should be fully recovered tomorrow") alongside the concrete
    ``expected_outcome`` that would confirm it. Once enough time passes the
    prediction is evaluated against what actually happened (``actual_outcome``):
    a correct call nudges its ``confidence`` up, a wrong one reduces it, and the
    running hit-rate across all evaluated predictions is the coach's measured
    accuracy — the closing of the loop that keeps the coach honest.
    """

    __tablename__ = "athlete_predictions"
    __table_args__ = (
        Index(
            "ix_athlete_predictions_user_key",
            "user_id",
            "prediction_key",
            unique=True,
        ),
        Index("ix_athlete_predictions_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    # The coach's claim, e.g. "the athlete should be fully recovered tomorrow".
    prediction: Mapped[str] = mapped_column(Text, nullable=False)
    prediction_key: Mapped[str] = mapped_column(String(255), nullable=False)
    # The observable result that would confirm the prediction (how to check it).
    expected_outcome: Mapped[str] = mapped_column(Text, nullable=False)
    # What actually happened, filled in when the prediction is evaluated.
    actual_outcome: Mapped[str | None] = mapped_column(Text, nullable=True)
    # When the prediction can be checked, e.g. "tomorrow" or "next week" — free
    # text kept for the athlete and to help the evaluator judge if it is due yet.
    horizon: Mapped[str] = mapped_column(Text, default="", nullable=False)
    category: Mapped[str] = mapped_column(String(50), default="general", nullable=False)
    # The coach's confidence in the prediction; rises on a correct call and falls
    # on a wrong one when the prediction is evaluated.
    confidence: Mapped[float] = mapped_column(Float, default=0.5, nullable=False)
    # The confidence the coach stated when it made the call, and never changed
    # afterwards (ai-trainer-ops#27). ``confidence`` above cannot answer "is a
    # 0.6 right 60% of the time": evaluation moves it by the outcome itself, so
    # every hit is stored higher and every miss lower, and a reliability
    # diagram over it separates perfectly whatever the coach originally said.
    # The athlete may edit it too. NULL means the row predates this column —
    # the original value is not recoverable without assuming nobody edited it.
    stated_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    # pending (awaiting outcome) -> correct | incorrect, or unverifiable when
    # the app could not compute a checkable prediction's metric (#383).
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    # A checkable prediction (ai-trainer-ops#383): a metric the app computes,
    # with its sport for a per-sport CTL, a comparison, a target and the day it
    # is checked on. Code checks it on ``due_date`` and stores ``actual_value``;
    # no model decides. All NULL on a free-text prediction, which no hit rate
    # counts.
    metric: Mapped[str | None] = mapped_column(String(40), nullable=True)
    sport: Mapped[str | None] = mapped_column(String(30), nullable=True)
    comparison: Mapped[str | None] = mapped_column(String(20), nullable=True)
    target_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    actual_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="predictions")


class AthleteAvailabilityConstraint(Base):
    __tablename__ = "athlete_availability_constraints"
    __table_args__ = (
        Index(
            "ix_athlete_availability_constraints_user_active",
            "user_id",
            "active",
        ),
        Index(
            "ix_athlete_availability_constraints_user_date",
            "user_id",
            "constraint_date",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    constraint_type: Mapped[str] = mapped_column(
        String(30), default="no_training", nullable=False
    )
    constraint_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    weekday: Mapped[str | None] = mapped_column(String(10), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source: Mapped[str] = mapped_column(Text, default="", nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    expires_on: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # For positive ("required_workout") constraints: the session that must be
    # present on the constrained day, e.g. {"workoutType": "endurance",
    # "minDurationMinutes": 120}. For a limit on every session
    # ("max_session_minutes", no date, ai-trainer-ops#185): {"maxDurationMinutes":
    # 60}. Null for negative ("no_training") constraints.
    required_workout: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="availability_constraints")


class AthleteGoal(Base):
    """A goal with a number on it, so the coach can say how far away it is (ai-trainer-ops#65).

    Free-text objectives (:class:`AthleteMotivationModel`) say what the athlete
    is training *for*. They cannot say "your biggest day in the last 12 weeks was
    2100 m, so 4000 m is about twice that", because they hold no metric and no
    target. This does. Progress is never stored: it is computed from the rides
    each time (``services.goal_progress``), so it cannot go stale.

    One active goal per metric and scope. Stating a new target replaces the old
    one rather than piling up beside it.
    """

    __tablename__ = "athlete_goals"
    __table_args__ = (
        Index("ix_athlete_goals_user_status", "user_id", "status"),
        # One active goal per measure, enforced rather than assumed: two chat
        # messages arriving together must not leave the coach two lines.
        Index(
            "uq_athlete_goals_one_active",
            "user_id",
            "metric",
            "scope",
            unique=True,
            sqlite_where=text("status = 'active'"),
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    # ``elevation_gain_m`` or ``distance_km``: the RideMetric column it is measured on.
    metric: Mapped[str] = mapped_column(String(30), nullable=False)
    # ``ride`` (one activity) or ``week`` (a rolling seven days).
    scope: Mapped[str] = mapped_column(String(10), nullable=False)
    target: Mapped[float] = mapped_column(Float, nullable=False)
    deadline: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # The athlete's own words, so the coach can be honest about where it came from.
    statement: Mapped[str] = mapped_column(Text, default="", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="goals")


class AthleteState(Base):
    """A short-lived state the athlete said in chat: ill, tired for days, or a day with less to give (ai-trainer-ops#18).

    A prior for the planner, never a guard (#39 Q1): see ``domain.athlete_states``
    and ``services.plan_priors``. Only the kind and the dates are kept, not the
    athlete's sentence, because an illness is health data. Remove deletes the
    row; there is no soft delete.
    """

    __tablename__ = "athlete_states"
    __table_args__ = (Index("ix_athlete_states_user_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    # ``ill``, ``tired`` or ``reduced``.
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    starts_on: Mapped[str] = mapped_column(String(10), nullable=False)
    # NULL: an illness with no stated end, which expires on its own.
    ends_on: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # The last day the athlete said it: an open illness expires from here.
    said_on: Mapped[str | None] = mapped_column(String(10), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="states")


class WrongFlag(Base):
    """ "This is wrong", tapped on a coach reply or a planned day (ai-trainer-ops#94).

    A tester with little patience does not write an email. The row keeps what was
    flagged as the athlete saw it (``excerpt``), because a reply's live timestamp
    is the client's and a day is rewritten by the next plan run, so neither
    ``ref`` alone finds it again. ``git_sha`` says which deployment wrote it.

    Read on the admin page only. The weekly report counts the rows; their text
    never leaves the server.
    """

    __tablename__ = "wrong_flags"
    __table_args__ = (
        Index("ix_wrong_flags_user_id", "user_id"),
        Index("ix_wrong_flags_created_at", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    # ``reply`` or ``day``.
    target: Mapped[str] = mapped_column(String(10), nullable=False)
    # ``wrong`` (thumbs down, the original flag) or ``good`` (thumbs up): the
    # athlete rates a reply or a day either way since 2026-12-04. Only ``wrong``
    # counts as a flag in the reports and the wave gates.
    verdict: Mapped[str] = mapped_column(
        String(8), nullable=False, default="wrong", server_default="wrong"
    )
    # The reply's timestamp, or the day's date and slot ("2026-10-15#0").
    ref: Mapped[str] = mapped_column(String(64), nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    git_sha: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    # When the owner answered the flag or turned it into an issue (ai-trainer-ops#96:
    # "every 'this is wrong' entry was answered or turned into an issue" is a gate
    # for wave 2). ``handled_note`` is the owner's own word for how: "answered",
    # "ops#212".
    handled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    handled_note: Mapped[str | None] = mapped_column(String(200), nullable=True)

    user: Mapped["User"] = relationship(back_populates="wrong_flags")


class WeekGoal(Base):
    """The goal sentence of one week of the season plan (ai-trainer-ops#98).

    The week's numbers are computed on every read (``services.season_plan``).
    Only the model's sentence is kept, with the fingerprint of the week it was
    written for, so it is rewritten only when that week changes.
    ``fitted_fingerprint`` is the week the nightly run last fitted the days to.
    When it differs from the week as it is now, the targets moved under the
    days, and the next nightly run fits them once.
    """

    __tablename__ = "week_goals"
    __table_args__ = (
        UniqueConstraint("user_id", "week_start", name="uq_week_goals_user_week"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    # The Monday, ISO.
    week_start: Mapped[str] = mapped_column(String(10), nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(200), nullable=False)
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    fitted_fingerprint: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class PhaseChange(Base):
    """A new training phase the app noticed for an athlete (ai-trainer-ops#434).

    One row per change, and one a week at most: the coach announces a phase once,
    whatever a rebuild, a moved race or a second nightly run does.
    """

    __tablename__ = "phase_changes"
    __table_args__ = (
        UniqueConstraint("user_id", "week_start", name="uq_phase_changes_user_week"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    # The Monday of the week it was noticed in, ISO.
    week_start: Mapped[str] = mapped_column(String(10), nullable=False)
    # ``services.training_phase``'s name for it.
    phase: Mapped[str] = mapped_column(String(20), nullable=False)
    # The next race at the time, ISO: once it is ridden, the season may start over.
    race_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # Whether the coach said so in the chat, or the change was only noted.
    announced: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class InviteCode(Base):
    """A single-use invitation to sign up (ops#108 option (b), #96).

    Deliberately not linked to the account it opened: ``used_at`` is all that is
    kept, so deleting an account leaves no personal data here. ``note`` is the
    owner's own label ("for Anna"), shown only on the admin page.
    """

    __tablename__ = "invite_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    note: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlanTextTranslation(Base):
    """One plan text in the athlete's interface language (ai-trainer-ops#121).

    Plan days stay English: ``ride_matching`` and the plan checks read English
    words in titles and descriptions. What the athlete reads is looked up here
    by the English text, so a day rewritten in English simply has no
    translation until one is written, and a stale one can never be shown.
    ``source_hash`` is the SHA-256 of the English text.
    """

    __tablename__ = "plan_text_translations"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "language", "source_hash", name="uq_plan_text_translations_text"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    # The interface language, as its two-letter code ("de").
    language: Mapped[str] = mapped_column(String(8), nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class CoachReviewConsent(Base):
    """One consent to the weekly coach review reading the athlete's week
    (ai-trainer-ops#136, phase 2 of #143).

    A withdrawal sets ``withdrawn_at`` and never deletes the row, so a consent
    stays demonstrable after it ends (Art. 7(1) GDPR). Only a row of the current
    text's ``version`` without a withdrawal is valid
    (``services.coach_review_consent``).
    """

    __tablename__ = "coach_review_consents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlanCommitment(Base):
    """A coaching arrangement that spans more days than it changed (#667).

    A pin protects the day the coach wrote. It does not protect the day that
    day was written *for*. On 2026-09-08 the coach set Wednesday to strength and
    recorded why in the day itself — "keeping lower body load light ahead of
    Thursday's interval session" — and an automated write then turned Thursday
    into a second strength day. Nothing was violated: Wednesday was pinned,
    Thursday had never been claimed by anyone.

    Same shape as ``AthleteAvailabilityConstraint``, and deliberately so: an
    athlete-scoped rule with a window, a reason, a source and an ``active``
    flag, enforced at the pipeline gate for every writer. The difference is what
    it encodes. A constraint says what the athlete *can* do; a commitment says
    what the coach and the athlete *decided* — which no structural check can
    infer, because "Friday is rest because you race on Sunday" looks exactly
    like any other rest day.
    """

    __tablename__ = "plan_commitments"
    __table_args__ = (
        Index("ix_plan_commitments_user_active", "user_id", "active"),
        Index("ix_plan_commitments_user_end_date", "user_id", "end_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False
    )
    # Inclusive ISO dates. A single-day commitment has start == end.
    start_date: Mapped[str] = mapped_column(String(10), nullable=False)
    end_date: Mapped[str] = mapped_column(String(10), nullable=False)
    # The arrangement in the coach's own words, as the athlete would recognise
    # it. Injected verbatim into every plan-writing prompt, so it has to read as
    # a sentence rather than as a code.
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(
        String(30), default="coach_chat", nullable=False
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="plan_commitments")


class AthleteHomeLocation(Base):
    """Where the athlete usually trains — the anchor for every weather lookup (#495).

    Previously the training location was re-derived on every request from the
    single latest ride that happened to carry GPS, so one holiday ride moved the
    whole forecast. This persists it as a first-class athlete attribute, seeded by
    clustering typical ride start points (:mod:`services.home_location`) and
    overridable by the athlete through the coach ("I mostly train near X now").

    ``source`` is the authority marker that keeps the two writers apart:
    ``user_set`` beats ``inferred``, and the inference pass must never overwrite a
    ``user_set`` row — the stale-snapshot clobber class the plan pipeline already
    guards against (#342/#345/#346). ``confidence`` and ``ride_count`` record how
    much history backed an inferred cluster so the coach can be honest about it.
    """

    __tablename__ = "athlete_home_location"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    # Human-readable place name ("Freiburg"); empty for a purely inferred centroid.
    label: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    # "inferred" (clustered ride starts) | "user_set" (athlete told the coach).
    source: Mapped[str] = mapped_column(String(20), default="inferred", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # How many ride starts fell inside the cluster this location came from.
    ride_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="home_location")


class StravaToken(Base):
    __tablename__ = "strava_tokens"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    access_token: Mapped[str] = mapped_column(
        EncryptedString(SecretPurpose.STRAVA), nullable=False
    )
    refresh_token: Mapped[str] = mapped_column(
        EncryptedString(SecretPurpose.STRAVA), nullable=False
    )
    expires_at: Mapped[int] = mapped_column(BigInteger, nullable=False)
    athlete_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    athlete_name: Mapped[str] = mapped_column(String(255), default="")

    user: Mapped["User"] = relationship(back_populates="strava_token")


class IntervalsToken(Base):
    __tablename__ = "intervals_tokens"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    api_key: Mapped[str] = mapped_column(
        EncryptedString(SecretPurpose.INTERVALS), nullable=False
    )
    athlete_id: Mapped[str] = mapped_column(String(64), default="0", nullable=False)
    athlete_name: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="intervals_token")


class ImportJob(Base):
    """One history import, kept so a restart cannot pass for "nothing running"
    (ai-trainer-ops#284).

    The live progress of a running import is in the importing router's memory;
    this row is what is left of it after the process ended. Was
    ``strava_import_jobs``, which nothing wrote any more.
    """

    __tablename__ = "import_jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    # "intervals" or "strava"
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    # running | done | error | interrupted
    status: Mapped[str] = mapped_column(String(20), default="running", nullable=False)
    total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    imported: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    failed_activities: Mapped[Any] = mapped_column(JSON, default=list, nullable=False)
    error: Mapped[str] = mapped_column(Text, default="", nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    user: Mapped["User"] = relationship(back_populates="import_jobs")


class RiderAssessment(Base):
    __tablename__ = "rider_assessments"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    estimated_ftp: Mapped[int | None] = mapped_column(Integer)
    rider_type: Mapped[str] = mapped_column(String(50), nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="")
    hr_zones: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    ride_insights: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_ride_feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    login_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The last summary written, the digest of the inputs it was written from and
    # the athlete's day it was written on (ai-trainer-ops#391). Clearing
    # ``login_summary`` asks for a new one; these let the same inputs get the
    # same text back without a model call (``domain.login_summary_reuse``).
    login_summary_kept: Mapped[str | None] = mapped_column(Text, nullable=True)
    login_summary_basis: Mapped[str | None] = mapped_column(String(64), nullable=True)
    login_summary_day: Mapped[date | None] = mapped_column(Date, nullable=True)
    # The dashboard's training-status chip, written by the coach rather than by
    # the browser (#499), so the label and the coach's explanation of it can
    # never disagree. Cleared by ``services.status_pipeline`` when the plan or
    # the athlete's activity changes, then lazily regenerated on the next load.
    training_status_label: Mapped[str | None] = mapped_column(String(60), nullable=True)
    training_status_tone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    training_status_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="rider_assessment")


class AthleteMetricSnapshot(Base):
    """Time-series snapshot of key athlete performance metrics.

    A new row is inserted each time a Strava analysis produces updated
    estimates so the athlete can view their progression over time.
    """

    __tablename__ = "athlete_metric_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )
    ftp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Best 5-minute mean power at the time of the snapshot — the maximal aerobic
    # power proxy that FTP is sanity-checked against (FTP must sit below it).
    map_5min: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # ``ctl`` is one sport's chronic load (the sport of the session this snapshot
    # was taken after), ``atl`` the aggregate across all of them (#713), and
    # ``tsb`` the athlete's form in their main sport, as on ``RideMetric``.
    ctl: Mapped[float | None] = mapped_column(nullable=True)
    atl: Mapped[float | None] = mapped_column(nullable=True)
    tsb: Mapped[float | None] = mapped_column(nullable=True)
    # The full per-sport CTL ledger at the time of the snapshot, so the history
    # chart can show each sport's fitness curve rather than one line that
    # silently switches sport. NULL on pre-#713 snapshots — read as cycling.
    ctl_by_sport: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    source: Mapped[str] = mapped_column(String(50), default="strava_analysis")

    user: Mapped["User"] = relationship(back_populates="athlete_metric_snapshots")


class AthletePerformanceModel(Base):
    """Deterministic, per-attribute physiological model of the athlete (#475).

    Distinct from :class:`AthleteModel` (#384), which is an LLM-derived, qualitative
    free-text profile with a single overall confidence. This model is the data
    layer for the Athlete Performance Model epic (#474): a rule-based, quantitative
    picture inferred across many workouts, where **every** attribute carries its own
    estimate/score, confidence, evidence and missing information.

    Attributes are stored as structured JSON keyed by attribute name (``vo2max``,
    ``ftp``, ``map``, ``fractional_utilization``, ``aerobic_endurance``,
    ``fatigue_resistance``, ``anaerobic_capacity``, …) so the set can grow without
    schema churn. Each value is an ``AthletePerformanceAttribute``-shaped dict::

        {"estimate": 302, "score": null, "confidence": 0.74, "unit": "W",
         "evidence": [...], "missing_information": [...]}

    The inference engine (#476) writes ``attributes``; limiter detection (#477)
    writes ``likely_limiter`` and the ranked ``limiters`` list.
    """

    __tablename__ = "athlete_performance_models"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), primary_key=True
    )
    # Structured per-attribute inferences, keyed by attribute name.
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    # Most probable physiological limiter (set by #477; None when undetermined).
    likely_limiter: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Confidence-ranked candidate limiters (#477), each a dict with
    # ``limiter``/``confidence``/``evidence``/``counter_evidence``.
    limiters: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    # Provenance: rolling window (days) and ride count the inference derived from.
    source_window_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    derived_from_rides: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="athlete_performance_model")


class AthletePerformanceSnapshot(Base):
    """Time-series snapshot of the Athlete Performance Model (#475).

    A new row is written each time the inference engine recomputes the model so
    trends over months (e.g. "development over the last months" for Level 2) stay
    queryable. Mirrors :class:`AthleteMetricSnapshot`.
    """

    __tablename__ = "athlete_performance_snapshots"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSON, default=dict, nullable=False
    )
    likely_limiter: Mapped[str | None] = mapped_column(String(50), nullable=True)
    limiters: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)

    user: Mapped["User"] = relationship(back_populates="athlete_performance_snapshots")


class RideMetric(Base):
    """Per-ride time-series record with pre-computed training metrics.

    One row per Strava activity per user.  Serves as the structured context
    fed to every LLM call so the AI never needs to re-process raw streams.
    CTL/ATL/TSB here are derived from actual ride TSS (not plan estimates).
    """

    __tablename__ = "ride_metrics"
    __table_args__ = (
        Index(
            "ix_ride_metrics_user_activity",
            "user_id",
            "strava_activity_id",
            unique=True,
        ),
        Index(
            "ix_ride_metrics_user_source_external",
            "user_id",
            "activity_source",
            "external_activity_id",
            unique=True,
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    strava_activity_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    activity_source: Mapped[str] = mapped_column(
        String(50), default="strava", nullable=False
    )
    external_activity_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_metadata: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    activity_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    activity_start_datetime: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )
    activity_date: Mapped[str] = mapped_column(String(20), nullable=False)
    sport_type: Mapped[str] = mapped_column(
        String(50), default="cycling", nullable=False
    )
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # What the provider reported, so a goal like "4000 m in one ride" can be
    # measured against the rides that led up to it (ai-trainer-ops#65). NULL is
    # "not reported", not zero: rows synced before this column existed, and a
    # gym session, have neither.
    distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    elevation_gain_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    start_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    start_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    weather_temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    weather_apparent_temperature_c: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    weather_condition: Mapped[str | None] = mapped_column(String(50), nullable=True)
    weather_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    weather_wind_speed_kph: Mapped[float | None] = mapped_column(Float, nullable=True)
    weather_precipitation_mm: Mapped[float | None] = mapped_column(Float, nullable=True)
    weather_source: Mapped[str | None] = mapped_column(String(50), nullable=True)
    avg_power_w: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The session's average heart rate, from the provider or the stream (#133).
    avg_heart_rate_bpm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    normalized_power_w: Mapped[int | None] = mapped_column(Integer, nullable=True)
    intensity_factor: Mapped[float | None] = mapped_column(nullable=True)
    tss: Mapped[float | None] = mapped_column(nullable=True)
    # Where ``tss`` came from: "power", "provider", "pace", "heart_rate", "rpe" or "duration"
    # (``domain.training_load``). A session without a power meter used to enter
    # the fitness chain as a rest day; it now carries a derived load instead, and
    # a derived load that does not say so cannot be reasoned about later — the
    # coach must not report rising cycling form on the back of gym work (#579).
    # NULL alongside a NULL ``tss`` means no load could be established at all.
    tss_source: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ftp_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # ``ctl_after`` is the chronic load of *this session's own sport* after it,
    # ``atl_after`` the athlete's aggregate acute load across every sport, and
    # ``tsb_after`` the athlete's form: their main sport's CTL minus that ATL
    # (``LoadLedger.form``), whatever this session's sport was. So a running week
    # shows as cycling fatigue without inflating cycling fitness (#713), and a gym
    # row does not store strength CTL minus all the fatigue as form. For a
    # single-sport athlete all three mean exactly what they meant before.
    ctl_after: Mapped[float | None] = mapped_column(nullable=True)
    atl_after: Mapped[float | None] = mapped_column(nullable=True)
    tsb_after: Mapped[float | None] = mapped_column(nullable=True)
    # The whole per-sport CTL ledger after this session, ``{"cycling": 61.4,
    # "running": 8.2}``. ``ctl_after`` is one entry out of it; a reader that
    # needs another sport's rung — a cycling plan projection on a day the athlete
    # ran — has to be able to ask. NULL on rows written before #713, which
    # ``fitness_ledger.ledger_from_row`` reads back as cycling-only.
    ctl_by_sport: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    ride_purpose: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # When the provider answered 404 for this row's external_activity_id. The
    # id is then permanently dead — rows imported before the id-precision fix
    # (#427) carry float64-corrupted ids whose originals are unrecoverable — so
    # every backfill that would re-fetch the activity skips the row instead of
    # asking again on the next tick (#517). NULL means "never asked, or the
    # last answer was not a 404".
    provider_unfetchable_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # "high" / "medium" / "low" grade an inference we made. "athlete" (#580)
    # sits outside that scale: the athlete stated what the session was, so there
    # is nothing here we inferred — and it is the marker that stops a re-import
    # or a re-classification overwriting their answer.
    classification_confidence: Mapped[str | None] = mapped_column(
        String(10), nullable=True
    )
    classification_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Lifecycle of the "what was this session?" question the coach puts on the
    # activity card. NULL means still open; "answered" / "skipped" both stop it
    # being asked again, so waving it away is respected the way skipping an
    # AthleteInquiry is (#580).
    purpose_question_status: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )
    # Compact per-ride physiological signals (power-duration envelope, HR drift,
    # first/second-half power & HR) derived from the stream at analysis time and
    # persisted so the cross-workout inference engine (#476) can aggregate them
    # without re-fetching streams. NULL when no usable stream was available.
    perf_signals: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # A power-meter correction applied to this ride (ai-trainer-ops#399):
    # ``{"deviation_pct": 18.0, "raw": {...}}``, the raw block holding what the
    # meter measured (average and normalized power, the provider's load, the
    # power keys of ``perf_signals`` and the summary). The power columns above
    # then hold the corrected figures, so every reader gets true power without
    # knowing about corrections, and a changed or deleted correction derives
    # them again from the raw block. NULL means the columns are as measured.
    power_correction: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # What the athlete chose for this ride alone (ai-trainer-ops#403): by how many
    # percent the meter was off on it, or 0 for "count it as measured". It wins
    # over every period; NULL is no choice. No import writes it.
    power_deviation_choice_pct: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )
    # The bike, the power meter and the head unit as intervals.icu names them
    # (``domain.ride_equipment``, ai-trainer-ops#403). The meter's serial number
    # is personal device data: it is in the export, and goes to no prompt, no log
    # and no browser.
    equipment: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # The heart-rate stream quality the Efficiency Factor needs, measured by the
    # background backfill for a ride analysed before ai-trainer-ops#389, or the
    # backfill's marker when there was nothing to measure. Its own column, not
    # ``perf_signals``: the performance-model inference reads any non-empty
    # ``perf_signals`` as a ride with a power envelope, and a ride analysed
    # without one must stay invisible to it. A fresh analysis stores the same
    # figures on ``perf_signals``; the EF reads either. The stream's NP and average
    # power are here too, as measured: ``power_correction`` is not applied to them.
    hr_quality: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    coach_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    user_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quick subjective leg-freshness the athlete taps on the dashboard
    # ("fresh"/"normal"/"heavy"); NULL means not set and is ignored everywhere.
    feel_legs: Mapped[str | None] = mapped_column(String(10), nullable=True)
    label_override: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Whether ``label_override`` was set by the matcher, which recomputes it on
    # every pass, rather than by the coach, whose label stays. Both speak the
    # same four rating levels since ai-trainer-ops#391 U11, so the word alone
    # no longer tells them apart.
    label_override_auto: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # The athlete said no to the offer under this ride to count it as a session
    # planned on a nearby day (ai-trainer-ops#391 C6); it is not offered again.
    moved_session_dismissed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # The compliance badge shown on the activity card, scored against the
    # matched plan day by ``domain.plan_compliance``. Persisted rather than
    # derived in the browser so the coach can see the badge it is asked to
    # explain instead of guessing at it (#551). NULL when the ride is unmatched
    # or there is too little to compare. ``label_override`` still outranks
    # ``match_label`` wherever a badge is displayed.
    match_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_label: Mapped[str | None] = mapped_column(String(50), nullable=True)
    coach_reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    plan_match_status: Mapped[str] = mapped_column(
        String(20), default="unmatched", nullable=False
    )
    matched_plan_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Which session on ``matched_plan_date`` this ride was matched to (#496).
    # A date can hold several planned sessions, so the morning gym activity and
    # the evening ride each point at their own slot instead of competing for the
    # one day. NULL for unmatched rides and for pre-two-a-day rows (slot 0).
    matched_plan_slot: Mapped[int | None] = mapped_column(Integer, nullable=True)
    matched_plan_snapshot: Mapped[Any | None] = mapped_column(JSON, nullable=True)
    matched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow
    )

    user: Mapped["User"] = relationship(back_populates="ride_metrics")


class PowerMeterCorrection(Base):
    """A period in which the athlete's power meter read wrong (ai-trainer-ops#399).

    "On the mountain bike, until this date, the meter showed 18 % too much."
    ``ride_kind`` is one of ``domain.power_correction.RIDE_KINDS``, matched
    against a ride's stored sport type. Both dates are inclusive ISO dates; an
    empty ``start_date`` reaches back to the first ride. The rides it covers
    carry the measured figures in ``RideMetric.power_correction``.
    """

    __tablename__ = "power_meter_corrections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=False, index=True
    )
    ride_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    start_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    end_date: Mapped[str] = mapped_column(String(10), nullable=False)
    deviation_pct: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    user: Mapped["User"] = relationship(back_populates="power_meter_corrections")


class LlmCall(Base):
    """One provider call, kept after the container that made it is gone (#549).

    #516 already emitted a structured line per call. Container logs die with the
    container and every deploy recreates it, so the record covered "since the
    last deploy" — hours on an active day, which is not enough to answer whether
    a prompt change moved the bill (#538) or whether the spend actually came
    down (#510).

    Written from the collection scope in ``services.token_accounting``, so a
    call is recorded exactly where its tokens are already counted. The log line
    stays: it is what you read while something is going wrong, this is what you
    query afterwards.
    """

    __tablename__ = "llm_calls"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    # Nullable on purpose. A call made outside every scope belongs to nobody —
    # that is the bug #537 fixed — and dropping the row would hide exactly the
    # calls worth finding.
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    task: Mapped[str] = mapped_column(String(30), nullable=False)
    provider: Mapped[str] = mapped_column(String(30), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    source: Mapped[str] = mapped_column(String(60), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # A subset of input_tokens, not a fourth bucket — both providers report the
    # cache hit as part of the prompt count.
    cached_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    json_mode: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    error: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Hash of the system prompt. The reason this is a column and not a log
    # field: a cost jump is explained by joining spend to the prompt that
    # produced it, which needs both to still exist.
    prompt_sha: Mapped[str] = mapped_column(String(12), nullable=False)

    __table_args__ = (
        # Every question asked of this table is "over some period", usually
        # narrowed to one source or model.
        Index("ix_llm_calls_created_at", "created_at"),
        Index("ix_llm_calls_source_created_at", "source", "created_at"),
        # The token budget (#676) asks the same question narrowed to one user,
        # on the hot path of every AI request — neither index above serves it.
        Index("ix_llm_calls_user_id_created_at", "user_id", "created_at"),
    )
