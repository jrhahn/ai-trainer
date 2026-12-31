"""Has the coach learned something the plan does not know yet? (ai-trainer-ops#158)

A full plan is generated at onboarding and at the first sync, and never again
on its own. What the athlete tells the coach afterwards, the history they
import, the assumptions they answer: none of it reshaped the plan unless the
chat itself proposed a change. So the plan remembers what it was generated
from, and this module says whether that has moved enough to rebuild.

Since ai-trainer-ops#206 the app rebuilds by itself, on the owner's word ("der
coach sollte das einfach selbst machen"), instead of offering a button. A change
the athlete made (``ATHLETE_REASONS``) rebuilds right away; new rides and
answered questions wait for the nightly run, which batches them into one
rebuild. Never silently: the plan keeps why it was last rebuilt, and the
dashboard says so in one sentence.

No model call: a handful of reads, cheap enough for every dashboard load.

The record is written by a full generation only. A change the coach chat or
the nightly job makes to some days does not refresh it: the comparison is with
what the whole plan was last built from.

A plan from before the record has nothing to compare with, and was never
rebuilt: a race its athlete added stayed out of it, although the app had said
the plan is rebuilt toward it (ai-trainer-ops#430). Filling the record from
today's inputs would hide exactly that race, so such a plan is rebuilt once
(``UNRECORDED``), which writes the record.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

import crud
import models
from services.starting_hypotheses import CATEGORY_PREFIX

# Below this the backend's own models do not read the athlete yet; crossing it
# is the moment the history starts to speak (``COLD_START_ACTIVITIES``).
COLD_START_ACTIVITIES = 8
# A history import or a few weeks of riding: enough new activities to matter.
HISTORY_STEP = 10
# An FTP move smaller than this is noise between two estimates.
FTP_CHANGE = 0.05

# Full rebuilds a day, on the athlete's own day (ai-trainer-ops#175). A rebuild
# costs about a third of one chat message, so this is not about money: it keeps
# the plan steady and stops a loop of rebuilds. A day the chat changes is part of
# a chat message, which ``enforce_ai_rate_limit`` limits, and does not count.
DAILY_REBUILDS = 6

# Nobody wrote down what the plan was built from (ai-trainer-ops#430).
UNRECORDED = "unrecorded"

# The reasons, in the order the notice names them.
REASONS = (
    "training_days",
    "sports",
    "level",
    "goal",
    "ftp",
    "history",
    "race",
    "assumptions",
    "hours",
    UNRECORDED,
)
# Changes the athlete made by hand, in Settings or by accepting a chat offer:
# they expect the plan to follow at once (ai-trainer-ops#206). The others (new
# rides, an answered question) wait for the nightly run.
ATHLETE_REASONS = frozenset(
    {"training_days", "sports", "level", "goal", "ftp", "race", "hours"}
)
# What rebuilds on the athlete's visit. A plan without a record is among them:
# the change that brought them here cannot be told from one made long ago.
VISIT_REASONS = ATHLETE_REASONS | {UNRECORDED}

# Beside the inputs in the same column, and no inputs themselves.
_NOT_INPUTS = frozenset({"rebuiltFor", "rebuiltAt", "tried"})


async def count_rides(db: AsyncSession, user_id: str) -> int:
    count = await db.scalar(
        select(func.count())
        .select_from(models.RideMetric)
        .where(models.RideMetric.user_id == user_id)
    )
    return int(count or 0)


def _race_input(event: models.RaceEvent) -> list:
    """What of a race the plan is built from. Its name is not.

    The duration, whether the race is over that time, and the discipline stand
    behind the course only when there is one to say: every record from before
    ai-trainer-ops#429 has three values, and a longer row for the same race
    would have rebuilt every plan with a race.
    """
    course = [event.date, event.distance_km, event.elevation_m]
    kind = [event.duration_minutes, bool(event.fixed_time), event.discipline]
    return course + kind if any(kind) else course


def _race_record(event: models.RaceEvent) -> dict:
    """A calendar race as the plan's record keeps it, to say later which race came,
    went or moved (``services.race_rebuild``, ai-trainer-ops#442). Never a reason to
    rebuild: ``raceEvents`` is compared for that, and leaves the name out."""
    return {"id": event.id, "name": event.name, "input": _race_input(event)}


def _race_order(race: list) -> list[tuple[bool, object]]:
    # A missing distance does not compare with a number.
    return [(value is not None, value if value is not None else 0) for value in race]


async def current_inputs(db: AsyncSession, user: models.User) -> dict:
    """What a plan generated now would be built from, as plain JSON."""
    activities = await count_rides(db, user.id)
    settled = await db.scalars(
        select(models.AthleteHypothesis.id)
        .where(
            models.AthleteHypothesis.user_id == user.id,
            models.AthleteHypothesis.category.startswith(CATEGORY_PREFIX),
            models.AthleteHypothesis.status.in_(("confirmed", "refuted")),
        )
        .order_by(models.AthleteHypothesis.id)
    )
    # A race added in the calendar, or one whose date or course changed, is the
    # same news as a new race on the profile (ai-trainer-ops#175).
    events = await crud.get_race_events(db, user.id)
    return {
        "trainingDays": sorted(user.training_days or []),
        "ftp": user.current_ftp,
        "activities": activities,
        "race": user.race_date
        if user.training_goal == "race" or user.race_date
        else None,
        "assumptions": list(settled),
        "hours": user.weekly_hours,
        "raceEvents": sorted((_race_input(e) for e in events), key=_race_order),
        "races": [_race_record(e) for e in events],
        # Both can be changed in Settings and in the chat (ai-trainer-ops#202).
        "sports": sorted(user.sports or []),
        "level": user.fitness_level,
        # Health or general fitness, changeable in Settings (ai-trainer-ops#182).
        "goal": user.training_goal,
    }


def reasons(before: dict | None, now: dict) -> list[str]:
    """Why ``now`` differs enough from ``before`` to rebuild, in ``REASONS`` order.

    Without a record there is nothing to compare: ``UNRECORDED`` alone.
    """
    before = before or {}
    if not set(before) - _NOT_INPUTS:
        return [UNRECORDED]
    found: set[str] = set()
    if sorted(before.get("trainingDays") or []) != now["trainingDays"]:
        found.add("training_days")
    old_ftp, new_ftp = before.get("ftp"), now["ftp"]
    if bool(old_ftp) != bool(new_ftp) or (
        old_ftp and new_ftp and abs(new_ftp - old_ftp) / old_ftp > FTP_CHANGE
    ):
        found.add("ftp")
    old_count, new_count = int(before.get("activities") or 0), now["activities"]
    if (
        old_count < COLD_START_ACTIVITIES <= new_count
    ) or new_count - old_count >= HISTORY_STEP:
        found.add("history")
    # A record from before calendar races were compared has none: compared with
    # no races, so a race added since is still news.
    if (
        before.get("race") != now["race"]
        or (before.get("raceEvents") or []) != now["raceEvents"]
    ):
        found.add("race")
    if set(now["assumptions"]) - set(before.get("assumptions") or []):
        found.add("assumptions")
    if before.get("hours") != now["hours"]:
        found.add("hours")
    # Recorded since ai-trainer-ops#202. A record from before has neither, and
    # is not offered a rebuild for a change it cannot see.
    if "sports" in before and sorted(before["sports"] or []) != now["sports"]:
        found.add("sports")
    if "level" in before and before["level"] != now["level"]:
        found.add("level")
    # Recorded since ai-trainer-ops#182; a race goal coming or going is "race".
    if (
        "goal" in before
        and before["goal"] != now["goal"]
        and "race" not in (before["goal"], now["goal"])
    ):
        found.add("goal")
    return [reason for reason in REASONS if reason in found]


async def record(
    db: AsyncSession, user: models.User, *, inputs: dict | None = None
) -> None:
    """Remember what the plan was just generated from. ``inputs`` is what
    :func:`current_inputs` said when it read them; without it, what holds now."""
    row = await crud.get_training_plan(db, user.id)
    if row is None:
        return
    row.generated_inputs = inputs or await current_inputs(db, user)
    await db.flush()


async def read_every_ride(db: AsyncSession, row: models.TrainingPlan) -> bool:
    """Whether every ride on record now was there when the plan was generated."""
    read = (row.generated_inputs or {}).get("activities")
    return read is not None and read >= await count_rides(db, row.user_id)


async def changes_since_generation(
    db: AsyncSession, user: models.User, *, today: str | None = None
) -> list[str]:
    """Why the plan is out of date. With *today*, the athlete's ISO date, a plan
    without a record that was tried on that day already waits for the nightly
    run, unless the athlete changed something since: the app asks on every load,
    and a model that fails would be called on each of them (ai-trainer-ops#430).
    """
    row = await crud.get_training_plan(db, user.id)
    if row is None:
        return []
    now = await current_inputs(db, user)
    found = reasons(row.generated_inputs, now)
    if found != [UNRECORDED]:
        return found
    if not row.plan:
        return []
    tried = (row.generated_inputs or {}).get("tried") or {}
    if today and tried.get("on") == today:
        if not ATHLETE_REASONS.intersection(reasons(tried.get("inputs"), now)):
            return []
    return found


async def note_attempt(db: AsyncSession, user: models.User, today: str) -> None:
    """Before a rebuild of a plan without a record: that it is tried on *today*,
    and with which inputs. The generation replaces it with the record."""
    row = await crud.get_training_plan(db, user.id)
    if row is not None:
        row.generated_inputs = {
            **(row.generated_inputs or {}),
            "tried": {"on": today, "inputs": await current_inputs(db, user)},
        }
        await db.flush()


def mark_rebuilt(row: models.TrainingPlan, reasons: list[str], at: str) -> None:
    """Keep why the plan was just rebuilt by itself, for the dashboard's one
    sentence (ai-trainer-ops#206). Kept beside the inputs it was built from, so
    the next generation replaces both."""
    row.generated_inputs = {
        **(row.generated_inputs or {}),
        "rebuiltFor": list(reasons),
        "rebuiltAt": at,
    }


def last_rebuild(row: models.TrainingPlan | None) -> dict | None:
    """``{"at", "reasons"}`` of the last rebuild the app made by itself."""
    inputs = (row.generated_inputs if row is not None else None) or {}
    if not inputs.get("rebuiltFor") or not inputs.get("rebuiltAt"):
        return None
    return {"at": inputs["rebuiltAt"], "reasons": list(inputs["rebuiltFor"])}


def rebuilds_left(row: models.TrainingPlan | None, today: str) -> int:
    """Full rebuilds still allowed on ``today``, the athlete's ISO date."""
    if row is None or row.rebuild_day != today:
        return DAILY_REBUILDS
    return max(0, DAILY_REBUILDS - (row.rebuild_count or 0))


def count_rebuild(row: models.TrainingPlan, today: str) -> None:
    """Count one full rebuild on ``today``."""
    if row.rebuild_day != today:
        row.rebuild_day, row.rebuild_count = today, 0
    row.rebuild_count = (row.rebuild_count or 0) + 1
