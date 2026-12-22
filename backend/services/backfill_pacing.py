"""How a background job that asks intervals.icu for old rides keeps its distance.

Shared by the jobs that fetch what the stored rides lack
(:mod:`services.ef_hr_quality_backfill`, :mod:`services.ride_type_repair`): a
pause between any two requests of a run, and a pause of the whole job after a
429, doubled for each 429 in a row.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Awaitable, Callable

# After a 429 the job pauses this long, doubled for each 429 in a row.
RATE_LIMIT_BACKOFF_S = 60 * 60
RATE_LIMIT_BACKOFF_MAX_S = 24 * 60 * 60

Pace = Callable[[], Awaitable[None]]


class Backoff:
    """When a job may next ask intervals.icu, after a 429.

    In the process, like the scheduler itself: one backend replica.
    """

    def __init__(self) -> None:
        self.until: datetime | None = None
        self.streak = 0

    def active(self, now: datetime) -> bool:
        return self.until is not None and now < self.until

    def hit(self, now: datetime) -> None:
        seconds = min(RATE_LIMIT_BACKOFF_S * 2**self.streak, RATE_LIMIT_BACKOFF_MAX_S)
        self.streak += 1
        self.until = now + timedelta(seconds=seconds)

    def clear(self) -> None:
        self.until = None
        self.streak = 0


def pacer(pause_s: float, sleep: Callable[[float], Awaitable[None]]) -> Pace:
    """Sleep ``pause_s`` before every request but the first of a run."""
    first = True

    async def pace() -> None:
        nonlocal first
        if not first:
            await sleep(pause_s)
        first = False

    return pace
