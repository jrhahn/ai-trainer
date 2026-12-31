"""Prometheus exposition for cost and app health (#549).

Two kinds of metric live here, and they get their numbers from different
places on purpose.

*LLM cost* is read from the ``llm_calls`` table at scrape time. In-process
counters would restart at zero on every deploy, which is the exact failure
this whole issue is about — the log-based record only ever covered "since the
last deploy". Reading the table instead means the series survive a restart and
cannot disagree with the records they are derived from. The sums are
cumulative over the whole table, so they are monotonic and legitimately
counters.

*App health* — HTTP, scheduler, database pool — is in-process, because there
is nothing durable to read it from and a reset on restart is exactly what
Prometheus expects of a process counter.

Cardinality is the thing that kills a Prometheus instance, so every label here
is bounded: HTTP uses the matched *route template*, never the raw path, and
``prompt_sha`` is deliberately absent — it is effectively unbounded, and the
question it answers is a SQL query against ``llm_calls``, not a time series.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from prometheus_client.core import CounterMetricFamily
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import models

logger = logging.getLogger(__name__)

# A registry of our own rather than the global default: the default one raises
# on duplicate registration, which makes it hostile to a test suite that
# imports modules more than once.
REGISTRY = CollectorRegistry()

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "HTTP requests handled, by route template and outcome.",
    ["method", "route", "status"],
    registry=REGISTRY,
)

HTTP_DURATION = Histogram(
    "http_request_duration_seconds",
    "Wall time spent handling a request, by route template.",
    ["method", "route"],
    # Tuned for this app: an LLM-backed endpoint takes seconds, so the default
    # buckets (which stop at 10 s) would put every coach answer in +Inf.
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 20, 40, 80),
    registry=REGISTRY,
)

# Not "job": Prometheus writes its own ``job`` label from the scrape config and,
# with the default honor_labels=false, an exposed one is renamed out of the way
# to ``exported_job``. Grouping by ``job`` then yields one line per *scrape
# target* — i.e. one — instead of one per scheduler job. Seen in production
# before anyone tried to read the panel.
SCHEDULER_JOB_LABEL = "scheduler_job"

COACH_REPLIES = Counter(
    "coach_replies_total",
    "Coach replies, by whether the reply honoured the JSON contract.",
    ["contract"],
    registry=REGISTRY,
)

OUTPUT_AUDITS = Counter(
    "coach_output_audits_total",
    "Pieces of coach output put through the deterministic output audit.",
    ["surface"],
    registry=REGISTRY,
)

OUTPUT_AUDIT_FINDINGS = Counter(
    "coach_output_audit_findings_total",
    "Findings from the deterministic audit of coach output, by surface and check.",
    ["surface", "check"],
    registry=REGISTRY,
)

COACH_REWRITES = Counter(
    "coach_rewrites_total",
    "Coach replies written a second time because a deterministic check found "
    "something, by what it found.",
    ["surface", "reason"],
    registry=REGISTRY,
)

COACH_PROSE_CHECKS = Counter(
    "coach_prose_checks_total",
    "The chat coach's first draft, checked twice for the same mistake: by a "
    "regex over its prose and by the fields beside it (ai-trainer-ops#266).",
    ["check", "prose", "fields"],
    registry=REGISTRY,
)

SCHEDULER_RUNS = Counter(
    "scheduler_job_runs_total",
    "Scheduler job executions, by job and outcome.",
    [SCHEDULER_JOB_LABEL, "status"],
    registry=REGISTRY,
)

SCHEDULER_DURATION = Histogram(
    "scheduler_job_duration_seconds",
    "Wall time of a scheduler job run.",
    [SCHEDULER_JOB_LABEL],
    buckets=(0.5, 1, 5, 15, 30, 60, 120, 300, 600, 1800),
    registry=REGISTRY,
)

DB_POOL = Gauge(
    "db_connection_pool",
    "SQLAlchemy connection pool state.",
    ["state"],
    registry=REGISTRY,
)

# Route label for a request that matched no route. Without this, every 404 from
# a scanner would mint a new series named after whatever it probed.
UNMATCHED_ROUTE = "unmatched"


def record_http_request(
    *, method: str, route: str, status: int, duration_seconds: float
) -> None:
    HTTP_REQUESTS.labels(method=method, route=route, status=str(status)).inc()
    HTTP_DURATION.labels(method=method, route=route).observe(duration_seconds)


def record_coach_reply(*, contract: str) -> None:
    """Count one coach reply by whether it honoured the JSON contract (#558).

    In-process, unlike the cost metrics: there is nothing durable to read this
    from, and a counter reset on deploy is what Prometheus already handles —
    ``increase()`` over a week is correct across restarts. That is fine here
    precisely because the question is a *rate* over time ("how often does the
    coach fall out of the contract"), not a running total anyone reads directly.

    The point is that a prose reply is no longer an error but is still a
    degraded turn: it carries no ``planUpdates``, so the coach silently cannot
    change the plan on that turn. Without a number, "should the coach run on
    Flash rather than Flash-Lite" stays a matter of opinion (#511, #558).
    """
    COACH_REPLIES.labels(contract=contract).inc()


def record_output_audit(*, surface: str, counts: dict[str, int]) -> None:
    """Count one audited piece of coach output and whatever it was found to contain.

    The audit (``services/output_audit``) checks that the language layer invented
    no number the deterministic model never produced, and that it said nothing
    that reads as medicine (ai-trainer-ops#28). It reports rather than gates, so
    this counter is the whole of its output in production.

    Both series are needed to read either. ``coach_output_audit_findings_total``
    alone cannot distinguish "the coach started inventing numbers" from "the
    coach is being asked more questions" — the denominator is
    ``coach_output_audits_total`` for the same surface, which is incremented for
    every audited reply including the clean ones.

    Deliberately no label for *which* number or *which* term was found. That is
    the athlete's health data (#499) and it is also unbounded, which is the one
    thing a Prometheus label must never be.
    """
    OUTPUT_AUDITS.labels(surface=surface).inc()
    for check, count in counts.items():
        if count > 0:
            OUTPUT_AUDIT_FINDINGS.labels(surface=surface, check=check).inc(count)


def record_prose_check(*, check: str, prose: bool | None, fields: str) -> None:
    """Count one first draft by what the regex and the fields each found
    (ai-trainer-ops#266).

    The owner's answer on #266 was to add the fields and keep the rewrites, then
    remove each regex once the counts show the fields carry its cases. So both
    verdicts are counted for every draft: ``prose`` is the regex's, ``fields``
    the structured one's: ``found``, ``clean``, ``absent`` when the reply left
    the field out, and for the plan claim ``understated``, a change carried and
    claimed as none. A regex whose ``found`` rows the fields also find, and that
    finds nothing the fields miss, can go.

    A check whose regex is gone passes ``prose=None`` and is counted as
    ``prose="none"``: the fields are then the check itself, and their counts go
    on (the FTP claim, the plan claim and the named day since
    ai-trainer-ops#266).
    """
    COACH_PROSE_CHECKS.labels(
        check=check,
        prose="none" if prose is None else ("found" if prose else "clean"),
        fields=fields,
    ).inc()


def record_coach_rewrite(*, surface: str, reason: str) -> None:
    """Count one reply that was written a second time (ai-trainer-ops#87).

    ``reason`` names what the first attempt was found to contain, joined by
    ``+`` (``numbers+priors``): ``numbers``, ``priors``, for the plan writers
    ``structure`` (a session that does not say what to do), and for the chat coach
    ``standing`` (a race prior it left broken) and ``claim`` (a change it said
    it made but did not carry, ai-trainer-ops#103 Q33). Each rewrite is one
    more model call, so this is also the price of holding the coach to the
    checks.
    """
    COACH_REWRITES.labels(surface=surface, reason=reason).inc()


def record_scheduler_run(*, job: str, status: str, duration_ms: int) -> None:
    SCHEDULER_RUNS.labels(**{SCHEDULER_JOB_LABEL: job, "status": status}).inc()
    # A skipped run did not do the work, so timing it would drag the histogram
    # towards zero and hide how long the job actually takes.
    if status != "skipped":
        SCHEDULER_DURATION.labels(**{SCHEDULER_JOB_LABEL: job}).observe(
            duration_ms / 1000.0
        )


def _refresh_pool_gauges(engine: Any) -> None:
    """Read the pool counters, if the driver exposes them.

    Best-effort by design: this is a nice-to-have gauge, and a metrics scrape
    must never be the thing that takes the API down.
    """
    pool = getattr(engine, "pool", None)
    if pool is None:
        return
    for state, method in (
        ("size", "size"),
        ("checked_out", "checkedout"),
        ("checked_in", "checkedin"),
        ("overflow", "overflow"),
    ):
        try:
            DB_POOL.labels(state=state).set(float(getattr(pool, method)()))
        except Exception:  # noqa: BLE001, S112 — a gauge is not worth an exception
            continue


async def _llm_families(db: AsyncSession) -> Iterable[Any]:
    """Build the LLM cost series from the durable call records.

    Cumulative over the whole table, so the values only ever grow and Prometheus
    can treat them as counters across restarts and deploys.
    """
    rows = (
        await db.execute(
            select(
                models.LlmCall.source,
                models.LlmCall.task,
                models.LlmCall.provider,
                models.LlmCall.model,
                models.LlmCall.ok,
                func.count().label("calls"),
                func.coalesce(func.sum(models.LlmCall.input_tokens), 0),
                func.coalesce(func.sum(models.LlmCall.output_tokens), 0),
                func.coalesce(func.sum(models.LlmCall.cached_tokens), 0),
                func.coalesce(func.sum(models.LlmCall.latency_ms), 0),
            ).group_by(
                models.LlmCall.source,
                models.LlmCall.task,
                models.LlmCall.provider,
                models.LlmCall.model,
                models.LlmCall.ok,
            )
        )
    ).all()

    calls = CounterMetricFamily(
        "llm_calls",
        "Provider calls made, by what asked for them.",
        labels=["source", "task", "provider", "model", "ok"],
    )
    tokens = CounterMetricFamily(
        "llm_tokens",
        "Provider-reported tokens. 'cached' is a subset of 'input', not a "
        "fourth bucket.",
        labels=["source", "task", "provider", "model", "kind"],
    )
    latency = CounterMetricFamily(
        "llm_latency_seconds",
        "Summed provider latency; divide by llm_calls_total for a mean.",
        labels=["source", "task", "provider", "model"],
    )

    # Tokens and latency are summed across ok/failed: a failed call reports no
    # tokens anyway, and keeping the label would double the series for nothing.
    token_totals: dict[tuple[str, ...], list[int]] = {}
    for source, task, provider, model, ok, n, inp, out, cached, latency_ms in rows:
        calls.add_metric(
            [source, task, provider, model, "true" if ok else "false"], float(n)
        )
        key = (source, task, provider, model)
        acc = token_totals.setdefault(key, [0, 0, 0, 0])
        acc[0] += int(inp)
        acc[1] += int(out)
        acc[2] += int(cached)
        acc[3] += int(latency_ms)

    for (source, task, provider, model), acc in token_totals.items():
        for index, kind in enumerate(("input", "output", "cached")):
            tokens.add_metric([source, task, provider, model, kind], float(acc[index]))
        latency.add_metric([source, task, provider, model], acc[3] / 1000.0)

    return [calls, tokens, latency]


class _Snapshot:
    """Serves already-computed families, because ``collect`` cannot be async."""

    def __init__(self, families: Iterable[Any]) -> None:
        self._families = list(families)

    def collect(self):  # noqa: ANN201 — prometheus_client's collector protocol
        return iter(self._families)


async def render(db: AsyncSession, engine: Any | None = None) -> tuple[bytes, str]:
    """Render the exposition body and its content type."""
    if engine is not None:
        _refresh_pool_gauges(engine)

    body = generate_latest(REGISTRY)
    try:
        snapshot = CollectorRegistry()
        snapshot.register(_Snapshot(await _llm_families(db)))
        body += generate_latest(snapshot)
    except Exception:  # noqa: BLE001 — app health must still be scrapeable
        logger.warning("Could not read LLM call records for metrics", exc_info=True)
    return body, CONTENT_TYPE_LATEST
