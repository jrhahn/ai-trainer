"""The plan fits the rider: terrain rides and long weekend rides (ai-trainer-ops#391 C3).

The coach spent months calling an easy ride ridden harder or longer a failing,
for an athlete who rides long and off-road at the weekend because that is the
riding they enjoy. The owner's decision of 2026-12-20: the plan adapts to how
the athlete rides.

- On terrain (MTB, gravel, cyclocross) power swings with the ground, so a
  terrain ride gets no watt target and its score judges no watts: it is guided
  by feel and heart rate (``domain.power_targets.with_class_target``,
  ``domain.plan_compliance``).
- A weekend day on which the athlete is available and has ridden long often
  enough lately is a long-ride day: an endurance ride there is a window of
  :data:`LONG_RIDE_WINDOW` minutes, not one length.

Pure: no I/O, no model, and nothing from the backend but this package.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from domain.activity_identity import training_sport
from domain.duration_range import describe_window, duration_range

# ---------------------------------------------------------------------------
# Terrain
# ---------------------------------------------------------------------------

# Provider sport types of a ride off the road, compared with everything but
# letters and digits dropped: Strava's "MountainBikeRide", "EMountainBikeRide"
# and "GravelRide", intervals.icu's "MountainBikeRide" and "GravelRide", a FIT
# file's "mountain" and "gravel_cycling" sub-sports.
OFFROAD_SPORT_TYPES = frozenset(
    {
        "mountainbikeride",
        "emountainbikeride",
        "mountainbike",
        "mountain",
        "mtb",
        "emtb",
        "gravelride",
        "gravel",
        "gravelcycling",
        "cyclocross",
    }
)

# What a plan day's title or type calls a ride off the road, in English and
# German. The title, not the description: "avoid the gravel path" in the words
# of a road ride is no terrain ride.
_OFFROAD_WORDS = re.compile(
    r"(?<![a-zäöüß])(?:e-?)?(?:mtb|mountain[\s-]?bik\w*|gravel\w*|off[\s-]?road\w*|"
    r"cyclo[\s-]?cross|trails?|singletrails?|gelände\w*)(?![a-zäöüß])",
    re.IGNORECASE,
)
# A title that names a run, a hike or a walk is none, whatever ground it is on:
# "Trail run" on a day that names no sport (review of PR #1451).
_ON_FOOT_WORDS = re.compile(
    r"(?<![a-zäöüß])(?:runs?|running|runner|jog\w*|hike|hikes|hiking|walks?|walking)"
    r"(?![a-zäöüß])"
    # German: the word, or a run's compound ("Geländelauf", "Waldläufe");
    # not "Verlauf" or "Anlauf", and not "Runde", a loop on any bike.
    r"|(?<![a-zäöüß])(?:gelände|wald|berg|trail|cross|dauer|lang|tempo)?"
    r"(?:lauf|laufen|läufe|wanderung|wandern)(?![a-zäöüß])",
    re.IGNORECASE,
)


def is_offroad_sport(sport_type: object) -> bool:
    """Whether a provider's sport type names a ride off the road."""
    if not isinstance(sport_type, str):
        return False
    return re.sub(r"[^a-z0-9]", "", sport_type.lower()) in OFFROAD_SPORT_TYPES


def _is_ride_sport(sport: object) -> bool:
    """Whether a plan day's or an activity's sport is a bike ride, or names none."""
    if not isinstance(sport, str) or is_offroad_sport(sport):
        return True
    return training_sport(sport) in (None, "cycling")


def is_terrain_day(day: object) -> bool:
    """Whether a planned ride is one off the road: its sport names it ("MTB",
    "GravelRide"), or its title or type does ("MTB-Runde", "Gravel endurance").
    A run or a gym day is never one."""
    if not isinstance(day, Mapping):
        return False
    sport = day.get("sport") or day.get("sportType") or day.get("sport_type")
    if is_offroad_sport(sport):
        return True
    if not _is_ride_sport(sport):
        return False
    words = [
        value
        for key in ("title", "workoutType", "workout_type")
        if isinstance(value := day.get(key), str)
    ]
    if any(_ON_FOOT_WORDS.search(value) for value in words):
        return False
    return any(_OFFROAD_WORDS.search(value) for value in words)


def is_terrain_ride(ride: object, day: object) -> bool:
    """Whether a ride is scored as a terrain ride: the provider recorded it off
    the road, or the session it rode was one."""
    return is_offroad_sport(getattr(ride, "sport_type", None)) or is_terrain_day(day)


# ---------------------------------------------------------------------------
# Long-ride days
# ---------------------------------------------------------------------------

WEEKEND = ("saturday", "sunday")
_WEEKDAY_NAMES = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)
# A ride this long is a long ride.
LONG_RIDE_MINUTES = 120
# How far back the rides are read, and how many distinct dates on one weekday
# make it a habit: two long Saturdays in eight weeks.
LOOKBACK_WEEKS = 8
MIN_LONG_RIDES = 2
# The window an endurance ride on a long-ride day is set to: two to four hours.
LONG_RIDE_WINDOW = (120, 240)
# Its upper end is at most this share of the longest ride of the lookback, the
# same share above which the ride-length prior reports a planned ride
# (``services.plan_priors.RIDE_LENGTH_RATIO_MAX``): a rider whose long rides
# last two hours gets 2–3 h, not a window the plan's own rule flags.
LONG_RIDE_GROWTH = 1.5
_WINDOW_STEP = 15
# The classes a long-ride day may widen: a steady endurance ride, or a terrain
# ride with no class of its own. Recovery, rest, strength and structured
# sessions keep what the writer gave them.
_WIDENED_TYPES = frozenset({"endurance"})


def weekday_name(iso: object) -> str | None:
    try:
        return _WEEKDAY_NAMES[date.fromisoformat(str(iso)[:10]).weekday()]
    except (TypeError, ValueError):
        return None


def long_ride_days(
    rides: Iterable[Any],
    *,
    training_days: object,
    today: date,
) -> frozenset[str]:
    """The weekend days that are long-ride days for this athlete.

    A weekend day is one when the athlete is available on it (``training_days``
    names it, or states no days at all) and they rode at least
    :data:`LONG_RIDE_MINUTES` on it on :data:`MIN_LONG_RIDES` different dates
    within the last :data:`LOOKBACK_WEEKS` weeks. A day they did not say they
    can train, or a habit their rides do not show, is none: no history, no
    window.

    ``rides`` are activity rows with ``activity_date``, ``duration_seconds``
    and ``sport_type`` (``models.RideMetric``); only bike rides count.
    """
    available = (
        {str(d).strip().lower() for d in training_days}
        if isinstance(training_days, (list, tuple, set, frozenset)) and training_days
        else set(WEEKEND)
    )
    since = today - timedelta(weeks=LOOKBACK_WEEKS)
    dates: dict[str, set[str]] = {}
    for ride in rides:
        when = str(getattr(ride, "activity_date", "") or "")[:10]
        try:
            ridden = date.fromisoformat(when)
        except ValueError:
            continue
        if not since <= ridden < today:
            continue
        seconds = getattr(ride, "duration_seconds", None)
        if not isinstance(seconds, (int, float)) or seconds < LONG_RIDE_MINUTES * 60:
            continue
        if not _is_ride_sport(getattr(ride, "sport_type", None)):
            continue
        name = _WEEKDAY_NAMES[ridden.weekday()]
        dates.setdefault(name, set()).add(when)
    return frozenset(
        name
        for name in WEEKEND
        if name in available and len(dates.get(name, ())) >= MIN_LONG_RIDES
    )


def long_ride_window(rides: Iterable[Any], *, today: date) -> tuple[int, int]:
    """The long-ride window for this athlete: :data:`LONG_RIDE_WINDOW`, its
    upper end held to :data:`LONG_RIDE_GROWTH` times the longest bike ride of
    the last :data:`LOOKBACK_WEEKS` weeks, to the quarter hour below."""
    lo, hi = LONG_RIDE_WINDOW
    since = today - timedelta(weeks=LOOKBACK_WEEKS)
    longest = 0.0
    for ride in rides:
        try:
            ridden = date.fromisoformat(str(getattr(ride, "activity_date", ""))[:10])
        except ValueError:
            continue
        seconds = getattr(ride, "duration_seconds", None)
        if (
            since <= ridden < today
            and isinstance(seconds, (int, float))
            and _is_ride_sport(getattr(ride, "sport_type", None))
        ):
            longest = max(longest, seconds / 60)
    cap = int(LONG_RIDE_GROWTH * longest) // _WINDOW_STEP * _WINDOW_STEP
    return lo, max(lo, min(hi, cap))


def _is_widened(day: Mapping) -> bool:
    kind = str(day.get("workoutType") or day.get("workout_type") or "").strip().lower()
    if kind in _WIDENED_TYPES:
        return True
    # A terrain ride the writer gave no class of its own ("MTB") is ridden as
    # long and as easy as the ground allows.
    return is_terrain_day(day) and kind not in (
        "rest",
        "recovery",
        "strength",
        "intervals",
        "race",
        "tempo",
        "sweet_spot",
        "threshold",
        "vo2max",
    )


def with_long_ride_window(
    day: dict,
    days: frozenset[str],
    window: tuple[int, int] = LONG_RIDE_WINDOW,
) -> dict:
    """``day`` as a long ride when it falls on one of ``days``.

    Only an endurance ride, or a terrain ride with no harder class, with no
    intervals; a session already planned longer than the window keeps its
    length. Its duration becomes ``window``, :data:`LONG_RIDE_WINDOW` or
    what :func:`long_ride_window` holds it to (the
    scalar its midpoint), and a length its description states becomes the
    window too (``describe_window``).
    """
    if (
        not isinstance(day, dict)
        or not days
        or weekday_name(day.get("date")) not in days
    ):
        return day
    if not _is_ride_sport(day.get("sport")):
        return day
    if day.get("intervals") or not _is_widened(day):
        return day
    lo, hi = window
    _old_lo, old_hi = duration_range(day)
    if old_hi is not None and old_hi > hi:
        return day
    if (
        day.get("durationMinMinutes") == lo
        and day.get("durationMaxMinutes") == hi
        and day.get("durationMinutes") == round((lo + hi) / 2)
    ):
        return day
    changed = {
        k: v
        for k, v in day.items()
        if k not in ("duration_minutes", "duration_min_minutes", "duration_max_minutes")
    }
    changed["durationMinMinutes"] = lo
    changed["durationMaxMinutes"] = hi
    changed["durationMinutes"] = round((lo + hi) / 2)
    description = day.get("description")
    if isinstance(description, str):
        changed["description"] = describe_window(description, lo, hi)
    return changed


def _upper_minutes(day: Mapping) -> int:
    kind = str(day.get("workoutType") or day.get("workout_type") or "").strip().lower()
    return 0 if kind in ("rest", "off") else duration_range(dict(day))[1] or 0


def _monday(day: Mapping) -> date | None:
    try:
        when = date.fromisoformat(str(day.get("date"))[:10])
    except ValueError:
        return None
    return when - timedelta(days=when.weekday())


def with_long_ride_windows(
    plan: list[dict],
    *,
    widen: Collection[tuple],
    days: frozenset[str],
    window: tuple[int, int],
    targets: Mapping[date, tuple[int, int]] | None = None,
    week_limits: Mapping[date, int] | None = None,
    light_weeks: Collection[date],
    weekly_minutes: int | None,
    done_minutes: Mapping[date, int],
    today: date,
) -> list[dict]:
    """``plan`` with the sessions in ``widen``, keyed ``(date, slot)``, set to
    the long-ride window (:func:`with_long_ride_window`) where their week has
    room for it.

    ``light_weeks`` are the Mondays of the weeks that are meant to be light: a
    recovery week, a taper, a transition. A ride there keeps the writer's
    length; one of two hours had become two to four in a recovery week.

    ``weekly_minutes`` are the hours the athlete stated, a limit. The window's
    upper end stops where the week, with every session at the top of its own
    window and what is already done, reaches them; a ride with no room for a
    window longer than its own length keeps it. The days are taken in date
    order, so Saturday uses the room before Sunday does. Without stated hours
    the window is the athlete's habit alone, as before.

    ``targets`` are the windows of the weeks that have a length for their long
    ride, by their Monday (ai-trainer-ops#433). There only one ride is set to it,
    the longest of the week's; a second long day keeps the writer's length, and
    so does every ride beside a day that is long enough already.
    ``week_limits`` are the minutes such a week is meant to hold at most: they
    limit the room as the stated hours do.
    """
    minutes: dict[date, int] = {}
    for when, done in done_minutes.items():
        if when <= today:
            minutes[when] = done
    planned: dict[date, int] = {}
    for day in plan:
        if not isinstance(day, dict) or day.get("completed"):
            continue
        try:
            when = date.fromisoformat(str(day.get("date"))[:10])
        except ValueError:
            continue
        if when >= today:
            planned[when] = planned.get(when, 0) + _upper_minutes(day)
    for when, length in planned.items():
        # This morning's ride may be today's session: the larger, not both.
        minutes[when] = max(minutes.get(when, 0), length)
    held: dict[date, int] = {}
    for when, length in minutes.items():
        monday = when - timedelta(days=when.weekday())
        held[monday] = held.get(monday, 0) + length

    def has_its_long_day(monday: date, but: date) -> bool:
        """Another day of the week is as long as its long ride is meant to be."""
        return any(
            length >= targets[monday][0]
            for when, length in minutes.items()
            if when != but and when - timedelta(days=when.weekday()) == monday
        )

    order = sorted(
        (
            index
            for index, day in enumerate(plan)
            if isinstance(day, dict)
            and (day.get("date"), day.get("slot") or 0) in widen
            and _monday(day) is not None
        ),
        key=lambda index: str(plan[index].get("date")),
    )
    result = list(plan)
    targets = targets or {}
    longest: dict[date, int] = {}
    for index in order:
        monday = _monday(plan[index])
        best = longest.get(monday)
        if best is None or _upper_minutes(plan[index]) > _upper_minutes(plan[best]):
            longest[monday] = index
    for index in order:
        day = plan[index]
        monday = _monday(day)
        if monday in light_weeks:
            continue
        length = _upper_minutes(day)
        lo, hi = targets.get(monday, window)
        if monday in targets and (
            longest[monday] != index
            or lo >= hi
            or has_its_long_day(monday, date.fromisoformat(str(day["date"])[:10]))
        ):
            continue
        limits = [weekly_minutes] if weekly_minutes is not None else []
        if monday in targets and monday in (week_limits or {}):
            limits.append((week_limits or {})[monday])
        if limits:
            room = min(limits) - (held.get(monday, 0) - length)
            hi = min(hi, room // _WINDOW_STEP * _WINDOW_STEP)
            if hi <= max(lo, length):
                continue
        widened = with_long_ride_window(day, days, (lo, hi))
        result[index] = widened
        held[monday] = held.get(monday, 0) - length + _upper_minutes(widened)
    return result


def rides_long_or_offroad(days: Iterable[Any]) -> bool:
    """Whether any of ``days`` is a terrain ride or a long weekend ride: the
    days the coach's framing line is for."""
    for day in days or ():
        if not isinstance(day, Mapping):
            continue
        if not _is_ride_sport(day.get("sport")):
            continue
        if is_terrain_day(day):
            return True
        if weekday_name(day.get("date")) in WEEKEND:
            _lo, hi = duration_range(day)
            if hi is not None and hi >= LONG_RIDE_MINUTES:
                return True
    return False
