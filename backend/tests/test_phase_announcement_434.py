"""The coach says once that a new training phase has begun (ai-trainer-ops#434)."""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

import crud
import models
from domain.passwords import hash_password
from services import (
    phase_announcement,
    plan_context,
    plan_maintenance,
    season_plan,
    training_phase,
)
from tests.conftest import TestSessionLocal

# Without a race the winter's base turns into build in March: 1 March 2027 is a
# Monday, and the first of a load week here.
BUILD_MONDAY = date(2027, 3, 1)
HARD = {1: "threshold", 3: "vo2max"}


async def _rider(db, *, language="German", created=date(2026, 6, 1), **fields):
    user = models.User(
        email=fields.pop("email", "phase@example.com"),
        name="Rider",
        hashed_password=hash_password("Str0ng!Pass"),
        weekly_hours=8,
        is_onboarded=True,
        interface_language=language,
        created_at=datetime.combine(created, datetime.min.time(), timezone.utc),
        **fields,
    )
    db.add(user)
    await db.flush()
    return user


async def _train(
    db, user, monday=BUILD_MONDAY, weeks=12, longest=None, light=(1, 5, 9)
):
    """Rides on four days a week before ``monday``; ``light`` are the weeks ago
    that were recovery weeks, so ``monday`` starts a load week."""
    for ago in range(weeks, 0, -1):
        start = monday - timedelta(weeks=ago)
        easy = ago in light
        minutes = (
            {1: 40, 2: 40, 4: 40, 5: 70} if easy else {1: 80, 2: 80, 4: 80, 5: 150}
        )
        if longest and ago in longest:
            minutes[5] = longest[ago]
        for day, length in minutes.items():
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=70_000 + 10 * ago + day,
                    activity_date=(start + timedelta(days=day)).isoformat(),
                    sport_type="Ride",
                    duration_seconds=length * 60,
                )
            )
    await db.flush()


async def _ridden_week(db, user, monday):
    """One more load week behind the athlete."""
    for day in (1, 2, 4, 5):
        when = monday + timedelta(days=day)
        db.add(
            models.RideMetric(
                user_id=user.id,
                strava_activity_id=80_000 + when.toordinal(),
                activity_date=when.isoformat(),
                sport_type="Ride",
                duration_seconds=95 * 60,
            )
        )
    await db.flush()


async def _plan(
    db, user, monday=BUILD_MONDAY, hard=HARD, days=7, saturday=165, easy=60
):
    plan = []
    for offset in range(days):
        kind = hard.get(offset, "rest" if offset in (0, 4) else "endurance")
        minutes = 0 if kind == "rest" else saturday if offset == 5 else easy
        plan.append(
            {
                "date": (monday + timedelta(days=offset)).isoformat(),
                "workoutType": kind,
                "title": "Session",
                "durationMinutes": minutes,
            }
        )
    row = await crud.get_training_plan(db, user.id)
    if row is None:
        db.add(models.TrainingPlan(user_id=user.id, plan=plan))
    else:
        row.plan = plan
    await db.flush()


async def _seen(db, user, phase=training_phase.BASE, week=date(2026, 12, 28), **fields):
    values = {"race_date": None, "announced": False, **fields}
    assert await crud.add_phase_change(
        db, user.id, week_start=week.isoformat(), phase=phase, **values
    )


async def _messages(db, user) -> list[str]:
    rows = await db.scalars(
        select(models.ChatMessage).where(models.ChatMessage.user_id == user.id)
    )
    return [row.content for row in rows if row.role == "assistant"]


async def _ready(db, **fields):
    """A rider whose build begins this Monday, in the plan too."""
    user = await _rider(db, **fields)
    await _train(db, user)
    await _plan(db, user)
    await _seen(db, user)
    return user


@pytest.mark.asyncio
async def test_the_build_is_announced_once_with_the_athletes_numbers():
    async with TestSessionLocal() as db:
        user = await _ready(db)
        assert await phase_announcement.announce(db, user, BUILD_MONDAY)
        (text,) = await _messages(db, user)
        # Nine weeks since the last change: 390 minutes, 190 in a light one.
        weeks = 9
        total = sum(190 if ago in (1, 5, 9) else 390 for ago in range(1, weeks + 1))
        assert f"In den letzten 9 Wochen hast du {round(total / 60)} Stunden" in text
        assert "2 h 30 min" in text
        assert "der Aufbau" in text
        assert "2 harte Einheiten (Dienstag und Donnerstag)" in text
        assert "bis zu 2 h 45 min am Samstag" in text
        # Neither the next nights nor the next Monday say it again.
        for days in (0, 1, 2, 7):
            assert not await phase_announcement.announce(
                db, user, BUILD_MONDAY + timedelta(days=days)
            )
        assert len(await _messages(db, user)) == 1


@pytest.mark.asyncio
async def test_english_for_an_athlete_who_reads_english():
    async with TestSessionLocal() as db:
        user = await _ready(db, language="English")
        assert await phase_announcement.announce(db, user, BUILD_MONDAY)
        (text,) = await _messages(db, user)
    assert "2 hard sessions (Tuesday and Thursday)" in text
    assert "In the last 9 weeks you trained" in text
    assert "Woche" not in text


@pytest.mark.asyncio
async def test_the_first_look_at_an_account_only_notes_the_phase():
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await _train(db, user)
        await _plan(db, user)
        thursday = BUILD_MONDAY + timedelta(days=3)
        assert not await phase_announcement.announce(db, user, thursday)
        (noted,) = await crud.get_phase_changes(db, user.id)
        assert (noted.phase, noted.announced) == (training_phase.BUILD, False)
        assert await _messages(db, user) == []


@pytest.mark.asyncio
async def test_a_new_account_hears_nothing_in_its_first_days():
    async with TestSessionLocal() as db:
        user = await _ready(db, created=BUILD_MONDAY - timedelta(days=13))
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)
        assert (await crud.get_phase_changes(db, user.id))[-1].phase == "build"
        assert await _messages(db, user) == []


@pytest.mark.asyncio
async def test_late_in_the_week_nothing_is_said_and_monday_catches_up():
    async with TestSessionLocal() as db:
        user = await _ready(db)
        for days in (3, 6):
            assert not await phase_announcement.announce(
                db, user, BUILD_MONDAY + timedelta(days=days)
            )
        assert await phase_announcement.announce(
            db, user, BUILD_MONDAY + timedelta(days=2)
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "hard", [{}, {1: "threshold"}, {1: "tempo", 2: "tempo", 3: "tempo"}]
)
async def test_a_plan_that_does_not_show_the_phase_holds_the_message(hard):
    async with TestSessionLocal() as db:
        user = await _ready(db)
        await _plan(db, user, hard=hard)
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)
        # Tuesday's plan has them: now it is true.
        await _plan(db, user)
        assert await phase_announcement.announce(
            db, user, BUILD_MONDAY + timedelta(days=1)
        )


@pytest.mark.asyncio
async def test_a_week_the_plan_holds_only_in_part_holds_the_message():
    async with TestSessionLocal() as db:
        user = await _ready(db)
        await _plan(db, user, days=6)
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)


@pytest.mark.asyncio
async def test_a_recovery_week_first_and_the_message_comes_the_week_after():
    async with TestSessionLocal() as db:
        user = await _rider(db)
        # Three load weeks just behind: the build starts with a recovery week.
        await _train(db, user, light=(4, 8, 12))
        await _seen(db, user)
        await _plan(db, user, hard={1: "threshold"})
        week = (await plan_context.season_weeks_for_user(db, user.id, BUILD_MONDAY))[0]
        assert week.recovery
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)
        assert (await crud.get_phase_changes(db, user.id))[-1].phase == "base"


@pytest.mark.asyncio
async def test_an_open_illness_holds_the_message():
    async with TestSessionLocal() as db:
        user = await _ready(db)
        state = models.AthleteState(
            user_id=user.id,
            kind="ill",
            starts_on=(BUILD_MONDAY - timedelta(days=1)).isoformat(),
        )
        db.add(state)
        await db.flush()
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)
        assert (await crud.get_phase_changes(db, user.id))[-1].phase == "base"


@pytest.mark.asyncio
async def test_on_the_way_back_the_change_is_noted_and_not_announced():
    async with TestSessionLocal() as db:
        user = await _rider(db)
        # Six weeks off just before the change.
        await _train(db, user, monday=BUILD_MONDAY - timedelta(weeks=6), light=(4, 8))
        await _plan(db, user)
        await _seen(db, user)
        week = (await plan_context.season_weeks_for_user(db, user.id, BUILD_MONDAY))[0]
        assert week.return_share is not None
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)
        last = (await crud.get_phase_changes(db, user.id))[-1]
        assert (last.phase, last.announced) == ("build", False)


@pytest.mark.asyncio
async def test_one_thin_week_before_the_change_does_not_swallow_the_message():
    """A recovery week of two hours counts as a week off, and the one after it as
    the way back. The build is in the plan all the same (run of 2026-12-30)."""
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await _train(db, user, monday=BUILD_MONDAY - timedelta(weeks=1), light=(4, 8))
        await _seen(db, user)
        await _plan(db, user)
        week = (await plan_context.season_weeks_for_user(db, user.id, BUILD_MONDAY))[0]
        assert week.return_share is not None and not week.easing_in
        assert await phase_announcement.announce(db, user, BUILD_MONDAY)


@pytest.mark.asyncio
async def test_a_race_moved_there_and_back_is_not_announced_twice():
    async with TestSessionLocal() as db:
        user = await _ready(db)
        assert await phase_announcement.announce(db, user, BUILD_MONDAY)
        # A race in the summer puts the season back into base ...
        later = BUILD_MONDAY + timedelta(weeks=1)
        user.race_date = (later + timedelta(days=110)).isoformat()
        user.training_goal = "race"
        await _ridden_week(db, user, BUILD_MONDAY)
        await _plan(db, user, monday=later, hard={})
        assert not await phase_announcement.announce(db, user, later)
        assert (await crud.get_phase_changes(db, user.id))[-1].phase == "base"
        # ... and without it the build is back.
        user.race_date = None
        again = later + timedelta(weeks=1)
        await _ridden_week(db, user, later)
        await _plan(db, user, monday=again)
        assert not await phase_announcement.announce(db, user, again)
        assert (await crud.get_phase_changes(db, user.id))[-1].phase == "build"
        assert len(await _messages(db, user)) == 1


@pytest.mark.asyncio
async def test_a_phase_only_noted_a_short_while_ago_is_still_announced():
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await _train(db, user)
        await _plan(db, user)
        await _seen(db, user, "build", week=BUILD_MONDAY - timedelta(weeks=3))
        await _seen(db, user, "base", week=BUILD_MONDAY - timedelta(weeks=1))
        assert await phase_announcement.announce(db, user, BUILD_MONDAY)


@pytest.mark.asyncio
async def test_the_same_phase_goes_on_without_a_word_or_a_note():
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await _train(db, user)
        await _plan(db, user)
        await _seen(db, user, "build", week=BUILD_MONDAY - timedelta(weeks=6))
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)
        assert len(await crud.get_phase_changes(db, user.id)) == 1


@pytest.mark.asyncio
async def test_a_second_run_that_lost_the_claim_writes_nothing(monkeypatch):
    async with TestSessionLocal() as db:
        user = await _ready(db)
        before = await crud.get_phase_changes(db, user.id)
        assert await phase_announcement.announce(db, user, BUILD_MONDAY)

        async def stale(*_args):
            return before

        monkeypatch.setattr(crud, "get_phase_changes", stale)
        assert not await phase_announcement.announce(db, user, BUILD_MONDAY)
        assert len(await _messages(db, user)) == 1


async def _race_season(db, monday: date, days_to_race: int, seen: str, **plan):
    user = await _rider(
        db,
        race_date=(monday + timedelta(days=days_to_race)).isoformat(),
        training_goal="race",
    )
    await _train(db, user, monday=monday)
    await _plan(db, user, monday=monday, **plan)
    await _seen(db, user, seen, week=monday - timedelta(weeks=5))
    return user


@pytest.mark.asyncio
async def test_peak_and_taper_name_the_race():
    async with TestSessionLocal() as db:
        user = await _race_season(db, BUILD_MONDAY, 20, training_phase.BUILD)
        assert await phase_announcement.announce(db, user, BUILD_MONDAY)
        (text,) = await _messages(db, user)
        assert "Rennen am 21. März" in text


@pytest.mark.asyncio
async def test_a_taper_is_announced_only_when_the_week_is_lighter():
    async with TestSessionLocal() as db:
        monday = BUILD_MONDAY
        user = await _race_season(
            db, monday, 6, training_phase.PEAK, hard={1: "vo2max"}, saturday=60, easy=60
        )
        # Last week was a recovery week of 190 minutes; five hours are not less.
        assert not await phase_announcement.announce(db, user, monday)
        await _plan(db, user, hard={1: "vo2max"}, saturday=30, easy=30)
        assert await phase_announcement.announce(db, user, monday)
        (text,) = await _messages(db, user)
        assert "insgesamt 2,5 Stunden nach 3,2" in text
        assert "nicht nur locker" in text


@pytest.mark.asyncio
async def test_after_the_race_the_season_may_start_over():
    async with TestSessionLocal() as db:
        monday = BUILD_MONDAY
        user = await _rider(db)
        db.add(
            models.RaceEvent(
                user_id=user.id,
                date=(monday - timedelta(days=1)).isoformat(),
                distance_km=100,
                elevation_m=1000,
            )
        )
        await _train(db, user, monday=monday)
        await _plan(db, user, monday=monday, hard={}, saturday=60, easy=30)
        await _seen(
            db,
            user,
            training_phase.TAPER,
            week=monday - timedelta(weeks=1),
            race_date=(monday - timedelta(days=1)).isoformat(),
        )
        assert await phase_announcement.announce(db, user, monday)
        assert "ohne harte Einheiten" in (await _messages(db, user))[0]


def test_only_a_ridden_race_lets_the_phase_go_back():
    def last(race):
        return models.PhaseChange(phase="taper", race_date=race)

    today = date(2027, 6, 7)
    assert phase_announcement._goes_back(last(None), "build", today)
    assert phase_announcement._goes_back(last("2027-06-13"), "build", today)
    assert not phase_announcement._goes_back(last("2027-06-06"), "build", today)
    assert not phase_announcement._goes_back(last(None), "transition", today)


def _look_back(minutes: list[int], sport="Ride"):
    monday = BUILD_MONDAY
    rows = [
        models.RideMetric(
            activity_date=(
                monday - timedelta(weeks=len(minutes) - n, days=-5)
            ).isoformat(),
            duration_seconds=length * 60,
            sport_type=sport,
        )
        for n, length in enumerate(minutes)
    ]
    return phase_announcement.trained(rows, monday, len(minutes))


def test_the_look_back_names_growth_only_where_there_was_some():
    assert _look_back([120, 140, 160, 180]).from_minutes == 120
    assert _look_back([170, 140, 160, 180]).from_minutes is None
    assert _look_back([0, 140, 160, 180]).from_minutes is None
    assert phase_announcement.trained([], BUILD_MONDAY, 4) is None


def test_a_runner_reads_about_runs():
    before = _look_back([60, 70, 80, 90], "Run")
    german = phase_announcement._look_back(before, True)
    assert "Dein längster Lauf dauerte 1 h 30 min" in german
    assert "Your longest run" in phase_announcement._look_back(before, False)


@pytest.mark.parametrize("german", [True, False])
def test_every_phase_but_the_health_season_has_its_sentence(german):
    week = season_plan.season_weeks(BUILD_MONDAY, ["2027-03-21"], [], weekly_hours=8)[0]

    said = {
        phase: phase_announcement._what_comes(
            dataclasses.replace(week, phase=phase), True, True, german
        )
        for phase in ("base", "build", "peak", "taper", "transition", "maintenance")
    }
    assert len(set(said.values())) == 6
    still = phase_announcement._what_comes(
        dataclasses.replace(week, phase="base"), False, False, german
    )
    assert len(still) < len(said["base"])


# --- The phases change on Mondays ---------------------------------------------


def test_a_race_in_the_middle_of_a_week_changes_the_phase_on_a_monday():
    race = date(2027, 6, 16)  # a Wednesday
    changes = []
    before = None
    for offset in range(140):
        day = date(2027, 2, 1) + timedelta(days=offset)
        phase = training_phase.training_phase(day, [race], []).phase
        if before is not None and phase != before:
            changes.append((phase, day))
        before = phase
    assert [phase for phase, _ in changes] == ["build", "peak", "taper", "transition"]
    build, peak, taper, rest = (day for _, day in changes)
    assert build.weekday() == peak.weekday() == 0
    assert taper == race - timedelta(days=training_phase.TAPER_DAYS)
    assert rest == race + timedelta(days=1)


def _changes_inside_a_week(value) -> list[date]:
    """The days on which ``value`` differs from its week's Monday, over a year."""
    monday = date(2026, 8, 31)
    return [
        day
        for week in range(53)
        for offset in range(1, 7)
        if value(day := monday + timedelta(weeks=week, days=offset))
        != value(monday + timedelta(weeks=week))
    ]


def test_without_a_race_no_month_and_no_break_changes_a_written_week():
    last_ride = date(2026, 10, 6)
    rows = [
        models.RideMetric(
            activity_date=(last_ride - timedelta(days=n)).isoformat(),
            duration_seconds=3600,
            sport_type="Ride",
        )
        for n in range(60)
    ]
    seen = set()

    def value(day: date):
        ridden = [r for r in rows if r.activity_date < day.isoformat()]
        phase = training_phase.training_phase(day, [], ridden)
        seen.add(phase.phase)
        return phase.phase, phase.focus

    assert _changes_inside_a_week(value) == []
    assert seen == {"maintenance", "transition", "base", "build"}


def test_the_focus_of_a_build_changes_on_a_monday_too():
    race = date(2027, 6, 16)

    def value(day: date):
        week = season_plan.season_weeks(day, [race], [], weekly_hours=8)[0]
        return week.focus if week.phase == "build" else None

    inside = _changes_inside_a_week(value)
    assert inside == []


# --- The nightly run ------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_night_says_it_after_its_plan_and_a_failure_costs_nothing(
    monkeypatch,
):
    calls = []

    async def maintained(db, user, *, now, timezone_name):
        calls.append("plan")
        return True

    async def announced(db, user, today):
        calls.append(today)
        raise RuntimeError("no")

    monkeypatch.setattr(plan_maintenance, "maintain_user_training_plan", maintained)
    monkeypatch.setattr(phase_announcement, "announce", announced)
    now = datetime(2027, 3, 1, 3, tzinfo=timezone.utc)
    async with TestSessionLocal() as db:
        user = await _rider(db)
        await _plan(db, user)
        await db.commit()
    result = await plan_maintenance.run_daily_plan_maintenance(
        TestSessionLocal, now=now, timezone_name="Europe/Berlin"
    )
    assert calls == ["plan", BUILD_MONDAY]
    assert (result.counts["updated"], result.failed) == (1, 0)
