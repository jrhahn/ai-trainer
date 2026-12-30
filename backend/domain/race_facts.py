"""What is known about a race, in words (ai-trainer-ops#429).

A race used to be a distance and a climb. "Six hours up and down one hill" has
neither a distance nor a finish line, and a 90-minute XC race is not a road
marathon on the same day. So a race may have a name, a discipline, a duration
that is either the race's own (``fixed_time``) or what the athlete expects, and
any part of its course may be missing. A missing part is left out, never "0 km".

Facts only. What follows from them for the build and peak weeks is the season's
to say (ai-trainer-ops#428).
"""

from __future__ import annotations

from typing import Mapping

# Stored value -> how the coach reads it. The frontend holds the same keys
# (``utils/raceEvent.ts``), checked by ``tests/test_race_facts_429.py``.
CYCLING_DISCIPLINES: Mapping[str, str] = {
    "road": "road race",
    "criterium": "criterium",
    "time_trial": "time trial",
    "hill_climb": "hill climb",
    "gravel": "gravel race",
    "cyclocross": "cyclocross race",
    "mtb": "mountain bike race",
    "mtb_xc": "MTB cross-country (XC) race",
    "mtb_marathon": "MTB marathon",
}
RUNNING_DISCIPLINES: Mapping[str, str] = {
    "run_road": "road running race",
    "run_trail": "trail running race",
    "run_mountain": "uphill running race",
    "run_cross": "cross-country running race",
    "run_track": "track running race",
}
DISCIPLINES: Mapping[str, str] = {**CYCLING_DISCIPLINES, **RUNNING_DISCIPLINES}


def duration_text(minutes: int) -> str:
    hours, rest = divmod(int(minutes), 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h {rest} min" if rest else f"{hours} h"


def kind_facts(
    *, discipline: str | None, duration_minutes: int | None, fixed_time: bool
) -> list[str]:
    """The discipline and the duration, each only when known."""
    facts = []
    if discipline in DISCIPLINES:
        facts.append(DISCIPLINES[discipline])
    if duration_minutes:
        length = duration_text(duration_minutes)
        facts.append(
            f"over a fixed time of {length}"
            if fixed_time
            else f"expected to take about {length}"
        )
    return facts


def course_facts(distance_km: float | None, elevation_m: int | None) -> list[str]:
    facts = []
    if distance_km:
        facts.append(f"{distance_km:g} km")
    # A flat race says "0 m" beside its distance; alone it says nothing.
    if elevation_m or (elevation_m is not None and distance_km):
        facts.append(f"{elevation_m} m climbing")
    return facts
