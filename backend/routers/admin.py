"""Admin panel routes.

Requires the ``ADMIN_PASSWORD`` env var to be set.  Exposes:

  POST /admin/login   – authenticate with the admin password, receive a JWT
  GET  /admin/users   – per-user stats (protected, admin JWT required)
  GET/POST/DELETE /admin/invite-codes – invitations for a closed round (ops#108)
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import auth
import crud
import models
import schemas
from config import settings
from database import get_db
from routers.dependencies import (
    enforce_admin_login_rate_limit,
    enforce_admin_totp_rate_limit,
)
from services import authelia_store
from services import invite_codes
from services import totp as totp_service
from services.embeddings import embedding_provider_is_configured
from services.rag import reset_corpus_cache

router = APIRouter(prefix="/admin", tags=["admin"])

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class AdminLoginRequest(BaseModel):
    password: str
    code: str | None = None
    """TOTP code, required when ADMIN_TOTP_SECRET is configured (#688)."""


class InviteCodeOut(schemas.CamelModel):
    id: str
    code: str
    note: str | None
    created_at: datetime
    used_at: datetime | None


class InviteCodesResponse(schemas.CamelModel):
    codes: list[InviteCodeOut]
    # Whether this server asks for a code at all; the page says so when not.
    invite_only: bool


class InviteCodesRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=20)
    note: str | None = Field(default=None, max_length=invite_codes.MAX_NOTE_CHARS)


class AdminUserStat(schemas.CamelModel):
    id: str
    email: str
    name: str | None
    created_at: datetime
    last_login: datetime | None
    ai_provider: str
    is_onboarded: bool
    strava_connected: bool
    strava_analysis_complete: bool
    consumed_tokens: int
    ride_count: int
    last_activity_date: str | None
    chat_message_count: int


class AdminUsersResponse(schemas.CamelModel):
    users: list[AdminUserStat]
    total_users: int
    total_tokens: int


class AdminPlanDayHistoryEntry(schemas.CamelModel):
    id: str
    date: str
    source: str
    applied: bool
    recorded_at: datetime
    old_day: Any | None
    new_day: Any | None


class AdminPlanDayHistoryResponse(schemas.CamelModel):
    user_id: str
    entries: list[AdminPlanDayHistoryEntry]
    total: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _admin_enabled() -> None:
    if not settings.admin_password:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Admin panel is not enabled (ADMIN_PASSWORD not set)",
        )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/login", response_model=schemas.TokenResponse)
async def admin_login(body: AdminLoginRequest) -> schemas.TokenResponse:
    """Validate the admin password and return a short-lived admin JWT."""
    _admin_enabled()
    # After the enabled check, so a deployment with no admin panel does not
    # burn its allowance on requests that could never have succeeded (#682).
    enforce_admin_login_rate_limit()
    # Compared as bytes: compare_digest raises TypeError on a str containing
    # non-ASCII, which would turn a passphrase with an umlaut into a 500 on
    # every attempt — including the operator's own.
    if not secrets.compare_digest(
        body.password.encode("utf-8"), settings.admin_password.encode("utf-8")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid password"
        )

    # A second factor for the account that can read every athlete's email
    # address, their token spend, and delete any of them (#688). Optional, so
    # an existing deployment keeps working, but strongly worth configuring —
    # this is one shared password on a publicly routed endpoint.
    #
    # Checked after the password so an attacker cannot use the presence of a
    # code prompt to learn that the password was right.
    if totp_service.admin_totp_configured():
        enforce_admin_totp_rate_limit()
        if not body.code or not totp_service.verify_admin_code(body.code):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid password or code",
            )

    token = auth.create_admin_token()
    return schemas.TokenResponse(access_token=token, token_type="bearer")  # noqa: S106 - the scheme


@router.get("/totp-required")
async def admin_totp_required() -> dict:
    """Whether the login form should ask for a code.

    Deliberately public and deliberately uninformative: it reveals only that a
    second factor is configured, which an attacker learns anyway on their first
    attempt, and knowing it lets the form show the right fields instead of
    failing a correct password for a missing one.
    """
    return {"required": totp_service.admin_totp_configured()}


@router.get(
    "/users",
    response_model=AdminUsersResponse,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_users(
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AdminUsersResponse:
    """Return aggregated stats for every registered user."""
    _admin_enabled()

    # Subquery: ride count + last activity date per user
    ride_sq = (
        select(
            models.RideMetric.user_id,
            func.count().label("ride_count"),
            func.max(models.RideMetric.activity_date).label("last_activity_date"),
        )
        .group_by(models.RideMetric.user_id)
        .subquery()
    )

    # Subquery: chat message count per user
    chat_sq = (
        select(
            models.ChatMessage.user_id,
            func.count().label("chat_count"),
        )
        .group_by(models.ChatMessage.user_id)
        .subquery()
    )

    # Subquery: strava token presence
    strava_sq = select(models.StravaToken.user_id).subquery()

    stmt = (
        select(
            models.User,
            func.coalesce(ride_sq.c.ride_count, 0).label("ride_count"),
            ride_sq.c.last_activity_date,
            func.coalesce(chat_sq.c.chat_count, 0).label("chat_count"),
            (strava_sq.c.user_id.isnot(None)).label("strava_connected"),
        )
        .outerjoin(ride_sq, ride_sq.c.user_id == models.User.id)
        .outerjoin(chat_sq, chat_sq.c.user_id == models.User.id)
        .outerjoin(strava_sq, strava_sq.c.user_id == models.User.id)
        .order_by(models.User.created_at.desc())
    )

    rows = (await db.execute(stmt)).all()

    user_stats: list[AdminUserStat] = []
    for row in rows:
        user: models.User = row[0]
        ride_count: int = row[1]
        last_activity_date: str | None = row[2]
        chat_count: int = row[3]
        strava_connected: bool = bool(row[4])

        user_stats.append(
            AdminUserStat(
                id=user.id,
                email=user.email,
                name=user.name,
                created_at=user.created_at,
                last_login=user.last_login,
                ai_provider=user.ai_provider,
                is_onboarded=user.is_onboarded,
                strava_connected=strava_connected,
                strava_analysis_complete=user.strava_analysis_complete,
                consumed_tokens=user.consumed_tokens,
                ride_count=ride_count,
                last_activity_date=last_activity_date,
                chat_message_count=chat_count,
            )
        )

    return AdminUsersResponse(
        users=user_stats,
        total_users=len(user_stats),
        total_tokens=sum(u.consumed_tokens for u in user_stats),
    )


@router.get(
    "/users/{user_id}/plan-history",
    response_model=AdminPlanDayHistoryResponse,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_plan_day_history(
    user_id: str,
    date: str | None = None,
    limit: int = 200,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> AdminPlanDayHistoryResponse:
    """Return a user's per-day plan change log, newest first (for debugging).

    Optionally filter to a single ``date`` (ISO ``YYYY-MM-DD``). Each entry shows
    the day before/after and which trigger caused it; ``applied=false`` entries
    are automated changes that a user pin or a completed day blocked. See #343.
    """
    _admin_enabled()
    user = await db.get(models.User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    rows = await crud.list_plan_day_history(db, user_id, date=date, limit=max(1, limit))
    return AdminPlanDayHistoryResponse(
        user_id=user_id,
        entries=[
            AdminPlanDayHistoryEntry(
                id=row.id,
                date=row.date,
                source=row.source,
                applied=row.applied,
                recorded_at=row.recorded_at,
                old_day=row.old_day,
                new_day=row.new_day,
            )
            for row in rows
        ],
        total=len(rows),
    )


@router.delete(
    "/users/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_delete_user(
    user_id: str, db: AsyncSession = Depends(get_db, scope="function")
) -> None:
    """Permanently delete a user, their data, and the credential that opens it.

    The credential half was missing here as it was on ``DELETE /users/me``: with
    header auth on, the password lives in ``users_database.yml``, and dropping
    only the row left a login that recreates the account (ai-trainer-ops#35). An
    admin who removes an abusive account has to have actually removed it.
    """
    _admin_enabled()
    user = await db.get(models.User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    try:
        await asyncio.to_thread(authelia_store.delete_user, user.email)
    except RuntimeError as exc:
        # Better a failed request than an account reported gone whose password
        # still works.
        logger.error("Refusing to delete %s: %s", user_id, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The account could not be deleted. Please try again later.",
        ) from exc

    await db.delete(user)


@router.post(
    "/users/{user_id}/revoke-sessions",
    response_model=schemas.SessionRevokeResponse,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_revoke_user_sessions(
    user_id: str, db: AsyncSession = Depends(get_db, scope="function")
) -> schemas.SessionRevokeResponse:
    """End every session for one athlete, without touching their account (#704).

    The operator's half of revocation. The athlete's own button needs their
    password, which is no use in the two cases that actually bring an operator
    here: a token reported leaked by someone who cannot log in, and a password
    changed directly in Authelia's user store — which, because the store is a
    file on the host and the app's JWTs know nothing about it, otherwise leaves
    every issued token working for its full seven days.

    Deliberately not paired with "and now reset their password": that cannot be
    done from here anyway, and an endpoint that both locks someone out and
    changes their credentials is a worse thing to leave behind one shared
    password than one that only ends sessions.
    """
    _admin_enabled()
    user = await db.get(models.User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    generation = await crud.revoke_user_tokens(db, user_id)
    await db.commit()
    return schemas.SessionRevokeResponse(token_generation=generation)


@router.get(
    "/wrong-flags",
    response_model=schemas.WrongFlagsResponse,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_wrong_flags(
    limit: int = 200, db: AsyncSession = Depends(get_db, scope="function")
) -> schemas.WrongFlagsResponse:
    """The "this is wrong" flags, newest first (ai-trainer-ops#94)."""
    _admin_enabled()
    rows = await crud.list_wrong_flags(db, limit=min(max(1, limit), 500))
    return schemas.WrongFlagsResponse(
        flags=[
            schemas.WrongFlagOut(
                id=flag.id,
                created_at=flag.created_at,
                email=email,
                target=flag.target,
                verdict=flag.verdict,
                ref=flag.ref,
                excerpt=flag.excerpt,
                note=flag.note,
                git_sha=flag.git_sha,
                handled_at=flag.handled_at,
                handled_note=flag.handled_note,
            )
            for flag, email in rows
        ]
    )


@router.put(
    "/wrong-flags/{flag_id}/handled",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_set_wrong_flag_handled(
    flag_id: str,
    body: schemas.WrongFlagHandledRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
) -> None:
    """Mark a flag answered or turned into an issue, or open it again (ai-trainer-ops#96)."""
    _admin_enabled()
    flag = await crud.set_wrong_flag_handled(
        db, flag_id, handled=body.handled, note=body.note
    )
    if flag is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Flag not found"
        )
    await db.commit()


def _invite_codes_response(rows) -> InviteCodesResponse:
    return InviteCodesResponse(
        codes=[InviteCodeOut.model_validate(row, from_attributes=True) for row in rows],
        invite_only=settings.signup_invite_only,
    )


@router.get(
    "/invite-codes",
    response_model=InviteCodesResponse,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_list_invite_codes(
    db: AsyncSession = Depends(get_db, scope="function"),
) -> InviteCodesResponse:
    """Every invitation, newest first, used or not (ops#108, #96)."""
    _admin_enabled()
    return _invite_codes_response(await invite_codes.list_all(db))


@router.post(
    "/invite-codes",
    response_model=InviteCodesResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_create_invite_codes(
    body: InviteCodesRequest, db: AsyncSession = Depends(get_db, scope="function")
) -> InviteCodesResponse:
    """Make ``count`` single-use invitations, with an optional label for the owner."""
    _admin_enabled()
    await invite_codes.create(db, body.count, body.note)
    await db.commit()
    return _invite_codes_response(await invite_codes.list_all(db))


@router.delete(
    "/invite-codes/{code_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(auth.require_admin)],
)
async def admin_revoke_invite_code(
    code_id: str, db: AsyncSession = Depends(get_db, scope="function")
) -> None:
    """Withdraw an unused invitation. A used one stays as the record of a sign-up."""
    _admin_enabled()
    if not await invite_codes.revoke(db, code_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No unused invitation with this id",
        )
    await db.commit()


# One refresh at a time: each one re-embeds the whole corpus on the owner's key
# and rewrites the shared corpus tables (review of 2026-11-01, ai-trainer-ops#338).
_KNOWLEDGE_REFRESH = asyncio.Lock()


async def _run_knowledge_refresh() -> None:
    """Background task: run the cycling science knowledge base ingestion.

    The route took the lock before it queued this, so two requests in quick
    succession cannot both pass its check; the task gives it back.
    """
    try:
        await _ingest_knowledge()
    finally:
        _KNOWLEDGE_REFRESH.release()


async def _ingest_knowledge() -> None:
    try:
        # Import is deferred to avoid loading heavy ingestion dependencies
        # (httpx, tiktoken, etc.) at server startup for all requests.
        from scripts.ingest_cycling_science import main as ingest_main  # noqa: PLC0415

        await ingest_main()
        # The corpus-presence answer is cached per process; without this the
        # worker that just filled the corpus keeps skipping classification and
        # retrieval until it restarts.
        reset_corpus_cache()
        logger.info("Knowledge base refresh completed successfully")
    except Exception:
        logger.exception("Knowledge base refresh failed")


@router.post(
    "/refresh-knowledge",
    response_model=schemas.RefreshKnowledgeResponse,
    # The operator's, not an athlete's: a refresh re-embeds the whole corpus on
    # the owner's key, outside any athlete's budget, and any signed-in tester
    # could start it as often as the rate limit allowed (ai-trainer-ops#338).
    dependencies=[Depends(auth.require_admin)],
)
async def refresh_knowledge(
    background_tasks: BackgroundTasks,
) -> schemas.RefreshKnowledgeResponse:
    """Queue a background refresh of the cycling science knowledge base.

    Runs the ingestion script (seed corpus + Semantic Scholar API) as a
    background task and returns immediately.  Requires an embedding provider
    key; returns HTTP 503 if none is configured. While one runs, another is
    not queued.
    """
    if _KNOWLEDGE_REFRESH.locked():
        return schemas.RefreshKnowledgeResponse(
            status="running",
            message="A knowledge base refresh is already running",
        )
    # Used to demand OPENAI_API_KEY specifically, which made this endpoint
    # permanently unavailable on the Gemini-only production config (#515).
    if not embedding_provider_is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "No embedding provider is configured (set GEMINI_API_KEY or "
                "OPENAI_API_KEY); cannot refresh knowledge base"
            ),
        )
    # Taken here, not in the task: the task starts only after the response, and
    # a second request in between would pass the check above (review of #1238).
    await _KNOWLEDGE_REFRESH.acquire()
    background_tasks.add_task(_run_knowledge_refresh)
    return schemas.RefreshKnowledgeResponse(
        status="started",
        message="Knowledge base refresh has been queued and will run in the background",
    )
