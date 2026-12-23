import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

import auth as _auth
from config import settings
from database import Base, async_session_maker, engine
from routers import ai, admin, auth_router, intervals, strava, tools, users
from services import authelia_store, email_verification, import_jobs
from services.activity_sync import activity_sync_job
from services.duration_refresh import duration_refresh_job
from services.ef_hr_quality_backfill import ef_hr_quality_backfill_job
from services import contradiction_detection
from services.dates import TIMEZONE_HEADER as _TIMEZONE_HEADER
from services.athlete_language import LANGUAGE_HEADER
from services import experiment_suggestion
from services import hypothesis_generation
from services import insight_generation
from services.llm import AIKeyNotConfiguredError, AIProviderError
from services import metrics as metrics_service
from services import open_question_generation
from services.pipeline_graph import graph as pipeline_graph
from services import plan_maintenance
from services import prediction_evaluation
from services.duplicate_ride_repair import duplicate_ride_repair_job
from services.load_chain_replay import load_chain_replay_job
from services.ride_type_repair import ride_type_repair_job
from services.scheduler import InProcessScheduler
from services import totp as totp_service
from services.token_accounting import (
    GlobalTokenBudgetExceededError,
    TokenBudgetExceededError,
)

logger = logging.getLogger(__name__)

ALLOWED_ORIGINS = settings.allowed_origins
FRONTEND_URL = settings.primary_frontend_url

_REQUEST_ID_HEADER = "X-Request-ID"

# Every custom header the frontend puts on a request has to be listed for the
# CORS preflight, or the browser blocks the call before it is sent.  Production
# never notices a gap because Traefik serves app and API from one origin, so the
# only place it shows up is a cross-origin setup — which is exactly how the
# README tells people to run this locally.  Imported rather than repeated so the
# name cannot drift away from the reader in services/dates.py.
_CORS_ALLOWED_HEADERS = [
    "Content-Type",
    "Authorization",
    # ai-trainer-ops#45: the web app opts into the cookie session, and sends
    # the CSRF token with every state-changing request.
    "X-Auth-Mode",
    "X-CSRF-Token",
    _REQUEST_ID_HEADER,
    _TIMEZONE_HEADER,
    # The interface language, a fallback for the reply language (ai-trainer-ops#121).
    LANGUAGE_HEADER,
]


async def _create_dev_schema() -> None:
    """Create tables directly from the models — dev/test convenience only.

    Alembic is the single source of truth for the schema in real deployments
    (``entrypoint.sh`` runs ``alembic upgrade head`` before the app boots). There,
    ``create_all`` would only create missing *tables* (never missing columns), so
    it silently masks a forgotten migration and drifts from the migrated schema.
    It is therefore skipped outside development/test, where migrations aren't run
    and creating tables from the models is the convenient bootstrap (#327).
    """
    if settings.app_env not in ("development", "test"):
        return
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _auth.validate_jwt_secret()
    _auth.warn_if_authelia_header_auth_is_off()
    _auth.warn_if_authelia_user_store_unwritable()
    totp_service.warn_if_admin_secret_unusable()
    # Fail fast if the pipeline dependency graph is not a DAG.
    pipeline_graph.validate()
    await _create_dev_schema()
    # Before the first request: no import of this process can be running yet,
    # so one still "running" was cut short by the restart (ai-trainer-ops#284).
    await import_jobs.mark_interrupted(async_session_maker)
    scheduler = InProcessScheduler()
    scheduler.register(plan_maintenance.JOB.scheduled(async_session_maker))
    scheduler.register(activity_sync_job(async_session_maker))
    scheduler.register(duration_refresh_job(async_session_maker))
    scheduler.register(ef_hr_quality_backfill_job(async_session_maker))
    scheduler.register(ride_type_repair_job(async_session_maker))
    scheduler.register(duplicate_ride_repair_job(async_session_maker))
    scheduler.register(load_chain_replay_job(async_session_maker))
    scheduler.register(insight_generation.JOB.scheduled(async_session_maker))
    scheduler.register(contradiction_detection.JOB.scheduled(async_session_maker))
    scheduler.register(hypothesis_generation.JOB.scheduled(async_session_maker))
    scheduler.register(open_question_generation.JOB.scheduled(async_session_maker))
    scheduler.register(experiment_suggestion.JOB.scheduled(async_session_maker))
    scheduler.register(prediction_evaluation.JOB.scheduled(async_session_maker))
    scheduler.register(email_verification.pruning_job(async_session_maker))
    scheduler.start()
    try:
        yield
    finally:
        await scheduler.stop()


app = FastAPI(title="AI Trainer backend", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=_CORS_ALLOWED_HEADERS,
    expose_headers=[_REQUEST_ID_HEADER],
)


@app.middleware("http")
async def request_size_limit_middleware(request: Request, call_next) -> Response:
    """Reject an oversized request from its declared length, before reading it.

    A backstop for every route at once (#682). It is deliberately the weaker of
    the two body limits: ``Content-Length`` is absent on a chunked request, so
    this cannot be the guarantee. The routes that actually read a large body —
    the .fit uploads — cap themselves *while* reading, and that is what holds.

    Declared before ``request_id_middleware`` so it runs inside it: a rejected
    request still gets a correlation ID and is still counted, which is how an
    operator sees that it happened at all.
    """
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            length = int(declared)
        except ValueError:
            length = 0
        if length > settings.max_request_body_bytes:
            logger.warning(
                "Rejected %s %s: declared body of %d bytes exceeds the %d-byte limit",
                request.method,
                request.url.path,
                length,
                settings.max_request_body_bytes,
            )
            return JSONResponse(
                status_code=413,
                content={"detail": "Request body too large"},
            )
    return await call_next(request)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next) -> Response:
    """Attach a correlation ID to every request/response cycle.

    Reads the incoming ``X-Request-ID`` header when present (so the frontend
    can correlate its own log entries with backend logs), otherwise generates a
    new UUID.  The ID is stored on ``request.state`` so route handlers and
    exception handlers can reference it, and is echoed back in the response
    header so the client can confirm correlation.
    """
    request_id = request.headers.get(_REQUEST_ID_HEADER) or str(uuid.uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        response: Response = await call_next(request)
    except Exception:
        # An unhandled error still consumed a request; counting it only on the
        # success path would make the error rate look like zero.
        _observe_request(request, 500, time.perf_counter() - started)
        raise
    _observe_request(request, response.status_code, time.perf_counter() - started)
    response.headers[_REQUEST_ID_HEADER] = request_id
    # The API's answers carry training and health data: no browser or proxy
    # cache keeps them, so an export or a chat is not left on a shared computer
    # after sign-out (review of 2026-11-01, ai-trainer-ops#338). A route that
    # sets its own policy keeps it.
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


class _BodyStreamLimitMiddleware:
    """Cap the request body as it streams, covering requests with no length.

    ``request_size_limit_middleware`` rejects on the declared ``Content-Length``,
    but a ``Transfer-Encoding: chunked`` or HTTP/2 request carries none, so
    Starlette and pydantic would buffer the whole body before any handler runs —
    a 150 MB chunked POST to an authenticated route was read in full and only
    then answered 401 (ops#123). This counts bytes off the ASGI receive channel
    and answers 413 the moment the running total passes the limit, before the
    body reaches the app. The .fit uploads still cap themselves per file; this is
    the backstop for everything else, the unauthenticated ``/auth`` routes
    included. Added last so it wraps ``receive`` outermost.

    It sends the 413 from the wrapper itself and hands the app an
    ``http.disconnect``, rather than raising: FastAPI wraps a body-read exception
    as a 400, so an exception raised here would be turned into the wrong status
    and never reach this layer. ``guarded_send`` then drops whatever the app
    tries to send after we have answered. The limit is read per request so it
    tracks ``settings.max_request_body_bytes`` live.

    ponytail: if the app has already begun its response when the cap trips (a
    route that streams a reply while still reading its request — none here do),
    we cannot replace it, so we only stop reading. Memory stays bounded either
    way; only the status would be the app's own.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        max_bytes = settings.max_request_body_bytes
        total = 0
        we_answered = False
        app_started = False

        async def limited_receive():
            nonlocal total, we_answered
            message = await receive()
            if message["type"] == "http.request":
                total += len(message.get("body", b""))
                if total > max_bytes and not we_answered and not app_started:
                    we_answered = True
                    logger.warning(
                        "Rejected %s %s: streamed body exceeded the %d-byte limit",
                        scope.get("method"),
                        scope.get("path"),
                        max_bytes,
                    )
                    response = JSONResponse(
                        status_code=413, content={"detail": "Request body too large"}
                    )
                    await response(scope, receive, send)
                if total > max_bytes:
                    # Tell the app the client is gone so it stops reading.
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            nonlocal app_started
            if we_answered:
                return
            if message["type"] == "http.response.start":
                app_started = True
            await send(message)

        await self.app(scope, limited_receive, guarded_send)


app.add_middleware(_BodyStreamLimitMiddleware)


def _observe_request(request: Request, status: int, duration: float) -> None:
    """Record one request against its *route template*, never its raw path.

    ``/api/v1/users/{user_id}`` is one series; the raw paths would be one per
    user, and an unmatched path one per thing a scanner probes (#549).
    """
    route = getattr(request.scope.get("route"), "path", None)
    metrics_service.record_http_request(
        method=request.method,
        route=route or metrics_service.UNMATCHED_ROUTE,
        status=status,
        duration_seconds=duration,
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Log every HTTP error with correlation metadata, then return the standard response."""
    request_id = getattr(request.state, "request_id", None)
    log_fn = logger.error if exc.status_code >= 500 else logger.warning
    log_fn(
        "HTTP %s on %s %s (request_id=%s): %s",
        exc.status_code,
        request.method,
        request.url.path,
        request_id,
        exc.detail,
    )
    # Preserve any extra headers the raising code attached (e.g. WWW-Authenticate).
    headers = dict(exc.headers or {})
    if request_id:
        headers[_REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=headers or None,
    )


@app.exception_handler(AIKeyNotConfiguredError)
async def ai_key_not_configured_handler(
    request: Request, exc: AIKeyNotConfiguredError
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None)
    logger.warning(
        "AI key not configured on %s %s (request_id=%s): %s",
        request.method,
        request.url.path,
        request_id,
        str(exc),
    )
    headers: dict[str, str] = {}
    if request_id:
        headers[_REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=402,
        content={"detail": str(exc)},
        headers=headers or None,
    )


@app.exception_handler(AIProviderError)
async def ai_provider_error_handler(
    request: Request, exc: AIProviderError
) -> JSONResponse:
    """A failed model call as 502 with words, not a bare 500 (ai-trainer-ops#95).

    Never 401 for a refused key: the client reads any 401 as its own session
    ending and signs the athlete out.
    """
    request_id = getattr(request.state, "request_id", None)
    logger.error(
        # The type only: a provider's message can quote part of the key.
        "AI provider failed on %s %s (request_id=%s): %s",
        request.method,
        request.url.path,
        request_id,
        type(exc.__cause__).__name__,
    )
    headers = {_REQUEST_ID_HEADER: request_id} if request_id else None
    return JSONResponse(status_code=502, content={"detail": str(exc)}, headers=headers)


@app.exception_handler(TokenBudgetExceededError)
async def token_budget_exceeded_handler(
    request: Request, exc: TokenBudgetExceededError
) -> JSONResponse:
    """Report an exhausted AI token budget as 402, distinct from a 429 (#676).

    402 rather than 429 on purpose: the client must not treat this as "retry
    shortly". The budget frees up only as old usage ages out of the rolling
    window, which is hours to days away, not seconds.
    """
    request_id = getattr(request.state, "request_id", None)
    # "tokens" here are LLM usage counts, not credentials (ai-trainer-ops#32).
    logger.warning(  # nosemgrep: python.lang.security.audit.logging.logger-credential-leak.python-logger-credential-disclosure
        "AI %s token budget exceeded on %s %s (request_id=%s): %d of %d tokens in %d days",
        "global daily" if isinstance(exc, GlobalTokenBudgetExceededError) else "user",
        request.method,
        request.url.path,
        request_id,
        exc.spent,
        exc.budget,
        exc.window_days,
    )
    headers: dict[str, str] = {}
    if request_id:
        headers[_REQUEST_ID_HEADER] = request_id
    return JSONResponse(
        status_code=402,
        content={"detail": str(exc)},
        headers=headers or None,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Log request validation failures without echoing request bodies into logs."""
    request_id = getattr(request.state, "request_id", None)
    summary = [
        {
            "loc": error.get("loc"),
            "type": error.get("type"),
            "msg": error.get("msg"),
        }
        for error in exc.errors()
    ]
    logger.warning(
        "Request validation failed on %s %s (request_id=%s): %s",
        request.method,
        request.url.path,
        request_id,
        summary,
    )
    headers = {_REQUEST_ID_HEADER: request_id} if request_id else None
    return JSONResponse(
        status_code=422,
        content=jsonable_encoder({"detail": exc.errors()}),
        headers=headers,
    )


api_v1 = APIRouter(prefix="/api/v1")
api_v1.include_router(auth_router.router)
api_v1.include_router(users.router)
api_v1.include_router(ai.router)
api_v1.include_router(strava.router)
api_v1.include_router(intervals.router)
api_v1.include_router(admin.router)
api_v1.include_router(tools.router)
app.include_router(api_v1)


@app.get("/healthz", tags=["ops"])
async def healthz() -> dict:
    """Liveness only.

    ``async`` because it does nothing blocking: a sync ``def`` here makes
    Starlette hand every health check to a threadpool worker, which is a hop
    this endpoint has no use for — and it is the busiest route on the
    deployment, since Docker polls it every 10 seconds.

    ``/healthz`` has its own public Traefik router, so everything it returns is
    world-readable. It used to echo ``allowed_origins``, which published the
    deployment's hostnames — including any that are not otherwise advertised —
    to anyone who asked (#682). Nothing consumed it.
    """
    return {
        "status": "ok",
        "api_version": "v1",
    }


@app.get("/api/v1/ready", tags=["ops"])
async def ready() -> JSONResponse:
    """Readiness, for the external uptime check (ai-trainer-ops#124).

    ``/healthz`` is liveness only. Twice every login returned 500 while it
    stayed green (#684, #696): the user store login reads had become unreadable
    to this process. This answers 503 when the database or that store cannot be
    read.

    World-readable like ``/healthz``, so it names the failing checks and nothing
    else: no path, no error, no count.
    """
    failing = []
    try:
        async with async_session_maker() as session:
            await session.execute(text("SELECT 1"))
    except Exception:
        failing.append("database")
    if not await asyncio.to_thread(authelia_store.store_is_readable):
        failing.append("user_store")
    if failing:
        logger.warning("Readiness check failing: %s", ", ".join(failing))
        return JSONResponse(
            status_code=503, content={"status": "unavailable", "failing": failing}
        )
    return JSONResponse({"status": "ok"})


@app.get("/metrics", tags=["ops"], include_in_schema=False)
async def metrics() -> Response:
    """Prometheus exposition, reachable only from inside the Docker network.

    Deliberately mounted at the root and *not* under ``/api``: Traefik routes
    only ``PathPrefix(/api)`` and ``/healthz`` to this service, so this path has
    no public route and needs no auth of its own. Anything that changes those
    router rules has to think about this endpoint — it names the athlete's
    routes and what they cost.
    """
    async with async_session_maker() as session:
        body, content_type = await metrics_service.render(session, engine=engine)
    return Response(content=body, media_type=content_type)
