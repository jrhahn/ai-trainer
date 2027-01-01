"""The long ride and the long run have a length that grows (ai-trainer-ops#433)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import models
from domain.passwords import hash_password
from services import (
    long_sessions,
    plan_context,
    plan_pipeline,
    plan_priors,
    season_plan,
)
from services.dates import app_today
from services.long_sessions import Athlete, LongSession
from tests.conftest import TestSessionLocal

# A Monday in the base season, far from any change of phase.
MONDAY = date(2027, 1, 4)


def _weeks_ago(count: int) -> date:
    return MONDAY - timedelta(weeks=count)


def _row(day: date, minutes: float, sport: str = "Ride") -> SimpleNamespace:
    return SimpleNamespace(
        activity_date=day.isoformat(), duration_seconds=minutes * 60, sport_type=sport
    )


def _history(longest: list[float], sport: str = "Ride", weekly: float = 420) -> list:
    """One long session per week on Saturday, oldest week first, and the rest of
    the week's minutes in shorter ones."""
    rows = []
    for ago, minutes in zip(range(len(longest), 0, -1), longest):
        monday = _weeks_ago(ago)
        rows.append(_row(monday + timedelta(days=5), minutes, sport))
        for day in range(4):
            rows.append(
                _row(monday + timedelta(days=day), (weekly - minutes) / 4, sport)
            )
    return rows


# Three load weeks and the recovery week that ended yesterday: this week is load 1.
BLOCK = [120, 135, 150, 80]


def _rows(longest=BLOCK, sport="Ride", weekly=420):
    rows = _history(
        [*([120, 120, 120, 70] if len(longest) == 4 else []), *longest], sport, weekly
    )
    # A recovery week is light in all, not only in its long ride.
    light = {_weeks_ago(1), _weeks_ago(5)}
    for row in rows:
        day = date.fromisoformat(row.activity_date)
        if day - timedelta(days=day.weekday()) in light and day.weekday() != 5:
            row.duration_seconds /= 3
    return rows


def _season(rows, *, races=(), hours=8, today=MONDAY, **athlete):
    return season_plan.season_weeks(
        today, list(races), rows, weekly_hours=hours, athlete=Athlete(**athlete)
    )


def _only(week, sport="cycling") -> LongSession | None:
    return next((t for t in week.long_sessions if t.sport == sport), None)


def test_a_block_starts_a_step_above_the_last_ones_start_and_grows():
    weeks = _season(_rows())
    assert [w.load_week for w in weeks[:4]] == [1, 2, 3, None]
    lengths = [_only(w).minutes for w in weeks[:8]]
    assert lengths[:3] == [135, 150, 165]
    assert lengths[4:7] == [150, 165, 180]
    assert _only(weeks[0]).low == 120 and _only(weeks[0]).high == 150


def test_after_weeks_all_the_same_it_starts_at_the_usual_length():
    weeks = _season(_rows([120, 120, 120, 70]))
    assert [_only(w).minutes for w in weeks[:3]] == [120, 135, 150]


def test_a_small_week_leaves_room_for_its_hard_sessions():
    rows = _rows()
    week = replace(_season(rows)[0], hours=(3.5, 4.5), hard_sessions=(2, 2))

    def length(week) -> LongSession:
        athlete = Athlete(stated_hours=8)
        return long_sessions.targets([week], rows, "cycling", athlete)[week.start]

    # Four hours less two hard ones; without them the ride could take 135.
    assert (length(week).minutes, length(week).held_by) == (120, "hours")
    assert length(replace(week, hard_sessions=(0, 0))).minutes == 135
    # Half the week where the hard sessions would leave less.
    assert length(replace(week, hours=(2.5, 3.5))).minutes == 90


def test_the_apps_window_takes_no_upper_limit_for_a_length():
    weeks = _season(_rows())
    windows = season_plan.ride_windows(weeks)
    assert windows[weeks[0].start] == (120, 150)
    assert weeks[3].start not in windows


def test_a_recovery_week_has_an_upper_limit_and_nothing_to_reach():
    rest = _only(_season(_rows())[3])
    assert rest.at_most and rest.low == 0
    # 0.6 of 165, on the quarter hour.
    assert rest.high == 105


def test_one_far_longer_day_does_not_set_the_usual_length():
    usual = _only(_season(_rows([120, 330, 120, 80]))[0]).minutes
    # Counted as two steps over the second longest: 150 usual, so 135 to start.
    assert usual == 135


def test_runs_grow_by_smaller_steps_than_rides():
    weeks = _season(
        _rows([70, 80, 90, 50], sport="Run", weekly=300), sports=("running",)
    )
    assert [_only(w, "running").minutes for w in weeks[:3]] == [80, 90, 100]
    short = _season(
        _rows([35, 40, 45, 25], sport="Run", weekly=150), sports=("running",)
    )
    assert [_only(w, "running").minutes for w in short[:3]] == [40, 45, 50]
    assert _only(weeks[0]) is None


def test_the_stated_hours_hold_it_and_say_so():
    weeks = _season(_rows([95, 100, 105, 60], weekly=220), hours=4)
    # 45 % of four hours is 108 minutes: 105 on the grid.
    assert max(_only(w).minutes for w in weeks if _only(w)) == 105
    held = [w for w in weeks if _only(w) and _only(w).held_by == "hours"]
    assert held
    line = season_plan.long_session_line(_only(held[0]))
    assert "more hours" in line


def test_the_level_holds_it():
    rows = _rows([210, 215, 225, 130], weekly=720)
    weeks = _season(rows, hours=14)
    top = max(_only(w).high for w in weeks if _only(w) and not _only(w).at_most)
    assert top == long_sessions.LEVEL_CAP_MINUTES["cycling"]["intermediate"] == 240
    assert any(_only(w).held_by == "level" for w in weeks if _only(w))
    advanced = _season(rows, hours=14, level="advanced")
    assert max(_only(w).high for w in advanced if _only(w)) > 240


def test_an_athlete_who_goes_longer_than_the_cap_keeps_their_length():
    weeks = _season(_rows([300, 300, 300, 170], weekly=900), hours=16)
    assert _only(weeks[2]).minutes == 300


def test_what_the_athlete_said_comes_first():
    limited = _season(_rows(), limits={MONDAY: 75}, injured_days={MONDAY})
    assert _only(limited[0]) == LongSession("cycling", 75, 75, 75, False, "athlete")
    assert _only(limited[1]).held_by is None
    asked = _season(_rows(), asked={MONDAY: 240})
    assert _only(asked[0]).low == 240
    both = _season(_rows(), asked={MONDAY: 240}, limits={MONDAY: 60})
    assert _only(both[0]).low == 240


def test_an_injury_stops_the_growth_and_an_illness_takes_the_target_away():
    injured = {MONDAY + timedelta(days=n) for n in range(21)}
    weeks = _season(_rows(), injured_days=injured)
    assert _only(weeks[2]).held_by == "injury"
    assert _only(weeks[2]).minutes == 150
    ill = _season(_rows(), easy_days={MONDAY + timedelta(days=1)})
    assert _only(ill[0]) is None
    assert _only(ill[1]) is not None


def test_the_way_back_follows_the_length_before_the_break():
    rows = _history([120, 130, 140, 150, 140, 150, 150, 150, 0, 0, 0, 0, 0, 0])
    rows = [row for row in rows if row.duration_seconds and _before_break(row)]
    weeks = _season(rows)
    back = [w for w in weeks if w.return_share is not None and w.easing_in]
    assert back
    for week in back:
        assert _only(week).at_most
        assert _only(week).high <= week.return_share * 150 + 15


def _before_break(row) -> bool:
    return date.fromisoformat(row.activity_date) < _weeks_ago(6)


def test_outside_the_base_phase_it_holds_the_length_reached():
    weeks = _season(_rows(), races=[MONDAY + timedelta(days=60)])
    build = [w for w in weeks if w.phase == "build" and w.load_week == 3]
    assert build and all(_only(w).minutes <= 150 for w in build)
    assert any(_only(w).held_by == "phase" for w in build)


def test_a_taper_has_none_and_a_peak_week_has_its_own():
    """Peak was left out while it cut the volume (ai-trainer-ops#452)."""
    weeks = _season(_rows(), races=[MONDAY + timedelta(days=26)])
    peak = [w for w in weeks if w.phase == "peak"]
    taper = [w for w in weeks if w.phase == "taper"]
    assert peak and taper
    assert all(not w.long_sessions for w in taper)
    targets = season_plan.long_session_targets(weeks)
    assert {w.start for w in peak} <= set(targets)


def test_a_new_account_and_a_health_goal_have_none():
    assert not any(w.long_sessions for w in _season([])[:1])
    healthy = season_plan.season_weeks(MONDAY, [], _rows(), weekly_hours=6, health=True)
    assert not any(w.long_sessions for w in healthy)


def test_without_stated_hours_the_weeks_ahead_are_the_measure():
    weeks = _season(_rows(), hours=None)
    best = max(w.hours[1] for w in weeks)
    top = max(_only(w).minutes for w in weeks if _only(w))
    assert 150 <= top <= max(150, 0.45 * best * 60)


def test_a_week_is_limited_only_as_far_as_its_freest_training_day():
    limits = {5: 60, 6: 120}

    def limit_on(day: date):
        return limits.get(day.weekday())

    found, asked = long_sessions.stated_lengths(
        MONDAY, ["Saturday", "Sunday"], limit_on, lambda day: 0, 2
    )
    assert found == {MONDAY: 120, MONDAY + timedelta(weeks=1): 120}
    assert asked == {}
    # Wednesday has no limit, so the long ride has a place.
    free, _ = long_sessions.stated_lengths(
        MONDAY, ["Wednesday", "Sunday"], limit_on, lambda day: 0, 1
    )
    assert free == {}
    # On Sunday only Sunday is left.
    late, _ = long_sessions.stated_lengths(
        MONDAY + timedelta(days=6), None, limit_on, lambda day: 0, 1
    )
    assert late == {MONDAY: 120}


# --- The check on a plan -----------------------------------------------------


def _plan(saturday: int, sunday: int = 60, **fields) -> list[dict]:
    minutes = [0, 60, 0, 60, 0, saturday, sunday]
    return [
        {
            "date": (MONDAY + timedelta(days=n)).isoformat(),
            "workoutType": "endurance" if m else "rest",
            "durationMinutes": m,
            **(fields if n == 5 else {}),
        }
        for n, m in enumerate(minutes)
    ]


TARGET = {MONDAY: (LongSession("cycling", 135, 150, 165),)}


def _departures(plan, targets=TARGET, today=MONDAY):
    return plan_priors.long_session_departures(plan, today, targets)


@pytest.mark.parametrize("minutes", [125, 150, 175])
def test_a_ride_near_its_length_is_no_departure(minutes):
    assert _departures(_plan(minutes)) == []


def test_too_short_and_too_long_are_reported():
    (short,) = _departures(_plan(120))
    assert "2 h 15 min to 2 h 45 min" in short.statement
    assert len(short.dates) == 4
    (long,) = _departures(_plan(180))
    assert long.dates == (MONDAY + timedelta(days=5),)
    assert "2 h 45 min" in long.statement


def test_what_cannot_be_changed_is_not_reported():
    assert _departures(_plan(240, source="user")) == []
    assert _departures(_plan(240, completed=True)) == []
    assert _departures(_plan(240, workoutType="race"))[0].dates != (
        MONDAY + timedelta(days=5),
    )
    assert _departures(_plan(240), today=MONDAY + timedelta(days=6)) == []


def test_a_week_the_plan_holds_only_in_part_is_not_too_short():
    assert _departures(_plan(120)[:6]) == []


def test_a_limit_is_no_length_to_reach():
    rest = {MONDAY: (LongSession("cycling", 0, 90, 90, True),)}
    assert _departures(_plan(60), rest) == []
    assert _departures(_plan(120), rest)


def test_every_plan_writer_is_held_to_it_and_no_day_carries_a_warning():
    assert plan_priors.PRIOR_LONG_SESSION in plan_priors.UNATTENDED_PRIORS
    assert plan_priors.PRIOR_LONG_SESSION not in plan_priors.NOTED_PRIORS
    assert plan_priors.PRIOR_LONG_SESSION not in plan_priors.REPLY_PRIORS
    found = plan_priors.find_prior_departures(_plan(120), MONDAY, long_sessions=TARGET)
    assert plan_priors.PRIOR_LONG_SESSION in {d.prior for d in found}


def test_the_week_check_holds_the_ride_to_its_length_not_to_the_old_floor():
    week = replace(_season(_rows())[0], hours=(3.0, 9.0), hard_sessions=(0, 0))
    # A quarter of ten hours was the old floor: longer than the week's own length.
    big = replace(week, hours=(10.0, 12.0))
    old = season_plan.find_week_departures(_plan(130), [big], MONDAY)
    assert not any("no ride of" in d.statement for d in old)
    short = season_plan.find_week_departures(_plan(100), [week], MONDAY)
    assert any("1 h 40 min" in d.statement for d in short)
    fits = season_plan.find_week_departures(_plan(130), [week], MONDAY)
    assert not any("ride" in d.statement for d in fits)


def test_an_illness_week_is_not_asked_for_a_long_ride():
    weeks = _season(_rows(), easy_days={MONDAY + timedelta(days=1)})[:2]
    assert not weeks[0].long_sessions and weeks[1].long_sessions
    found = season_plan.find_week_departures(_plan(60), weeks, MONDAY)
    assert not any("no ride of" in d.statement for d in found)


# --- What the writer reads ---------------------------------------------------


def test_the_writer_reads_each_weeks_length():
    weeks = _season(_rows())
    section = season_plan.season_section(weeks, {}, [], MONDAY)
    assert "Long ride: 2 h to 2 h 30 min." in section
    assert "long ride 2 h 45 min" in section
    assert "what the athlete says about length" in section
    recovery = season_plan.long_session_line(_only(weeks[3]))
    assert recovery == "Long ride: none needed, at most 1 h 45 min."


def test_a_length_reads_as_hours_and_minutes():
    assert [plan_priors.length(m) for m in (45, 60, 95)] == [
        "45 min",
        "1 h",
        "1 h 35 min",
    ]


@pytest.mark.asyncio
async def test_the_athletes_words_and_states_reach_the_target():
    """From the stored rides, limits and states to the writer's inputs."""
    today = app_today()
    monday = today - timedelta(days=today.weekday())
    async with TestSessionLocal() as db:
        user = models.User(
            email="long-session@example.com",
            name="Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            weekly_hours=8,
            training_days=["saturday"],
        )
        db.add(user)
        await db.flush()
        for back, minutes in enumerate((80, 150, 135, 120, 80, 150, 135, 120)):
            for day, length in ((5, minutes), (2, minutes)):
                db.add(
                    models.RideMetric(
                        user_id=user.id,
                        strava_activity_id=91_000 + 10 * back + day,
                        activity_date=(
                            monday - timedelta(days=7 * (back + 1) - day)
                        ).isoformat(),
                        sport_type="Ride",
                        duration_seconds=length * 60,
                    )
                )
        limited = monday + timedelta(days=12)
        db.add(
            models.AthleteAvailabilityConstraint(
                user_id=user.id,
                constraint_type="max_session_minutes",
                constraint_date=limited.isoformat(),
                required_workout={"maxDurationMinutes": 70},
                reason="cold",
            )
        )
        await db.flush()
        rows = await plan_context.athlete_activity_history(db, user.id)
        weeks = await plan_context.season_weeks_for_user(db, user.id, today, rows)
        inputs = await plan_context.prior_inputs(db, user.id, today, rows)

    by_start = {week.start: week for week in weeks}
    held = _only(by_start[monday + timedelta(weeks=1)])
    assert held is not None and held.high <= 70
    assert _only(by_start[monday + timedelta(weeks=2)]).high > 70
    assert inputs["long_sessions"] == season_plan.long_session_targets(weeks)


@pytest.mark.asyncio
async def test_the_athlete_is_read_whole_for_the_target():
    """Level, sports, the asked length, an illness and an injury."""
    today = app_today()
    monday = today - timedelta(days=today.weekday())
    next_saturday = monday + timedelta(days=12)
    async with TestSessionLocal() as db:
        user = models.User(
            email="long-session-whole@example.com",
            name="Rider",
            hashed_password=hash_password("Str0ng!Pass"),
            fitness_level="advanced",
            sports=["running"],
        )
        db.add(user)
        await db.flush()
        for kind, ends in (("ill", 1), ("injury", 3)):
            db.add(
                models.AthleteState(
                    user_id=user.id,
                    kind=kind,
                    starts_on=(today - timedelta(days=2)).isoformat(),
                    ends_on=(today + timedelta(days=ends)).isoformat(),
                )
            )
        db.add(
            models.AthleteAvailabilityConstraint(
                user_id=user.id,
                constraint_type="required_workout",
                constraint_date=next_saturday.isoformat(),
                required_workout={
                    "workoutType": "endurance",
                    "minDurationMinutes": 200,
                },
            )
        )
        await db.flush()
        athlete = await plan_context._long_session_athlete(db, user, today)

    assert (athlete.level, athlete.sports) == ("advanced", ("running",))
    assert athlete.asked == {monday + timedelta(weeks=1): 200}
    assert today in athlete.easy_days
    assert set(athlete.injured_days) == {today + timedelta(days=n) for n in range(4)}


# --- With the races of ai-trainer-ops#429: over a fixed time, without a distance


async def _racer(db, race_date: date, **race) -> models.User:
    """Eight weeks of a two-and-a-half-hour Saturday ride and three hours
    besides, and one race."""
    monday = app_today() - timedelta(days=app_today().weekday())
    user = models.User(
        email=f"racer-{len(race)}@example.com",
        name="Racer",
        hashed_password=hash_password("Str0ng!Pass"),
        weekly_hours=10,
        current_ftp=250,
        sports=["cycling"],
    )
    db.add(user)
    await db.flush()
    for back in range(1, 9):
        for day, length in ((1, 90), (3, 90), (5, 150)):
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=92_000 + 10 * back + day,
                    activity_date=(
                        monday - timedelta(weeks=back) + timedelta(days=day)
                    ).isoformat(),
                    sport_type="Ride",
                    duration_seconds=length * 60,
                )
            )
    db.add(models.RaceEvent(user_id=user.id, date=race_date.isoformat(), **race))
    await db.flush()
    return user


SIX_HOURS = {"name": "6 h race", "duration_minutes": 360, "fixed_time": True}


@pytest.mark.asyncio
async def test_a_race_over_a_fixed_time_shapes_the_season_like_any_other():
    today = app_today()
    sunday = today - timedelta(days=today.weekday()) + timedelta(weeks=9, days=6)
    seasons = []
    for race in (SIX_HOURS, {"distance_km": 120.0, "elevation_m": 1500}):
        async with TestSessionLocal() as db:
            user = await _racer(db, sunday, **race)
            seasons.append(await plan_context.season_weeks_for_user(db, user.id, today))
    # Only the long ride knows the difference: six hours to build towards, or
    # a length nobody stated (ai-trainer-ops#452).
    bare = [[replace(week, long_sessions=()) for week in season] for season in seasons]
    assert bare[0] == bare[1]
    race_week = seasons[0][9]
    assert race_week.phase == "taper" and race_week.next_race == sunday
    assert race_week.long_sessions == ()
    assert any(week.long_sessions for week in seasons[0][:9])


@pytest.mark.asyncio
async def test_the_race_week_keeps_its_race_and_gets_no_long_ride():
    """Six hours on Sunday are over every target of the week, and are the race."""
    today = app_today()
    monday = today - timedelta(days=today.weekday()) + timedelta(weeks=1)
    lengths = {1: ("endurance", 60), 5: ("endurance", 45), 6: ("race", 360)}
    plan = [
        {
            "date": (monday + timedelta(days=day)).isoformat(),
            "sport": "cycling",
            "workoutType": lengths.get(day, ("rest", 0))[0],
            "title": f"Day {day}",
            "description": "As planned.",
            "durationMinutes": lengths.get(day, ("rest", 0))[1],
        }
        for day in range(7)
    ]
    async with TestSessionLocal() as db:
        user = await _racer(db, monday + timedelta(days=6), **SIX_HOURS)
        result = await plan_pipeline.commit_plan(
            db, user, plan, base_plan=[], source="generate"
        )
    stored = {d["date"]: d for d in result.plan}
    for day, (kind, minutes) in lengths.items():
        kept = stored[(monday + timedelta(days=day)).isoformat()]
        assert (kept["workoutType"], kept["durationMinutes"]) == (kind, minutes)
        assert kept.get("durationMaxMinutes") is None
