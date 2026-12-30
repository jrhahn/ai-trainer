"""The plan fits the rider (ai-trainer-ops#391 C3, the owner's decision of 2026-12-20).

The coach called an easy ride ridden harder or longer a failing, for months,
for an athlete who rides long and off-road at the weekend because they enjoy
it. Now a terrain ride (MTB, gravel) gets no watt target and its score judges
no watts; a weekend day the athlete is free on and rides long on is a 2–4 h
window on every plan writer; a ride without power data has no power part; and
the coach and the writers are told, only when it applies, that riding above
the endurance range there is expected.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

import crud
import models
from domain import plan_compliance, power_targets, ride_terrain
from services import plan_context, prompts
from tests.conftest import TestSessionLocal

TODAY = date(2026, 12, 21)  # a Monday


def _activity(when: date, minutes: int, sport: str = "Ride") -> SimpleNamespace:
    return SimpleNamespace(
        activity_date=when.isoformat(), duration_seconds=minutes * 60, sport_type=sport
    )


def _saturdays(n: int, *, before: date = TODAY, minutes: int = 180, sport="Ride"):
    first = before - timedelta(days=(before.weekday() - 5) % 7 or 7)
    return [_activity(first - timedelta(weeks=i), minutes, sport) for i in range(n)]


# ---------------------------------------------------------------------------
# Which days are long-ride days
# ---------------------------------------------------------------------------


def test_two_long_saturdays_lately_make_saturday_a_long_ride_day():
    days = ride_terrain.long_ride_days(
        _saturdays(2), training_days=["tuesday", "saturday", "sunday"], today=TODAY
    )
    assert days == {"saturday"}


def test_no_stated_days_leaves_the_weekend_open():
    assert ride_terrain.long_ride_days(
        _saturdays(3), training_days=None, today=TODAY
    ) == {"saturday"}


def test_a_day_the_athlete_cannot_train_is_none():
    assert not ride_terrain.long_ride_days(
        _saturdays(4), training_days=["tuesday", "sunday"], today=TODAY
    )


def test_one_long_ride_is_no_habit():
    assert not ride_terrain.long_ride_days(
        _saturdays(1), training_days=None, today=TODAY
    )


def test_two_files_of_one_day_count_once():
    one_day = _saturdays(1)
    assert not ride_terrain.long_ride_days(
        one_day + one_day, training_days=None, today=TODAY
    )


def test_short_old_or_weekday_rides_and_runs_do_not_count():
    old = [
        _activity(TODAY - timedelta(weeks=ride_terrain.LOOKBACK_WEEKS, days=2), 200),
        _activity(
            TODAY - timedelta(weeks=ride_terrain.LOOKBACK_WEEKS + 1, days=2), 200
        ),
    ]
    short = _saturdays(3, minutes=ride_terrain.LONG_RIDE_MINUTES - 1)
    runs = _saturdays(3, sport="Run")
    weekday = [_activity(TODAY - timedelta(days=7 * i), 200) for i in (1, 2, 3)]
    for rides in (old, short, runs, weekday):
        assert not ride_terrain.long_ride_days(rides, training_days=None, today=TODAY)


def test_mtb_rides_count_and_a_ride_of_exactly_two_hours_is_long():
    rides = _saturdays(2, minutes=120, sport="MountainBikeRide")
    assert ride_terrain.long_ride_days(rides, training_days=None, today=TODAY) == {
        "saturday"
    }


def test_unreadable_rows_are_skipped():
    rides = [
        SimpleNamespace(activity_date="", duration_seconds=9000, sport_type="Ride"),
        SimpleNamespace(activity_date="2026-12-19", duration_seconds=None),
    ]
    assert not ride_terrain.long_ride_days(rides, training_days=None, today=TODAY)


def test_the_window_grows_from_the_longest_recent_ride():
    assert ride_terrain.long_ride_window(_saturdays(2), today=TODAY) == (120, 240)
    assert ride_terrain.long_ride_window(_saturdays(2, minutes=120), today=TODAY) == (
        120,
        180,
    )
    # 1.5 × 130 min is 195: to the quarter hour below.
    assert ride_terrain.long_ride_window(_saturdays(2, minutes=130), today=TODAY) == (
        120,
        195,
    )
    # A long run or an old ride does not raise it.
    rides = [
        *_saturdays(2, minutes=120),
        *_saturdays(1, minutes=400, sport="Run"),
        _activity(TODAY - timedelta(weeks=ride_terrain.LOOKBACK_WEEKS, days=3), 400),
        SimpleNamespace(activity_date="junk", duration_seconds=9000),
    ]
    assert ride_terrain.long_ride_window(rides, today=TODAY) == (120, 180)


def test_the_window_stays_inside_the_ride_length_prior():
    """The plan's own rule reports a ride above 1.5 times the longest of the
    last eight weeks: the window never makes one."""
    from services import plan_priors

    assert ride_terrain.LONG_RIDE_GROWTH == plan_priors.RIDE_LENGTH_RATIO_MAX
    assert ride_terrain.LOOKBACK_WEEKS == plan_priors.RIDE_LENGTH_WEEKS
    for minutes in (120, 125, 140, 170, 200):
        rides = _saturdays(2, minutes=minutes)
        window = ride_terrain.long_ride_window(rides, today=TODAY)
        day = ride_terrain.with_long_ride_window(_endurance(), WEEKEND, window)
        assert day["durationMaxMinutes"] == window[1]
        longest = plan_priors.longest_ride_minutes(rides, TODAY)
        assert not plan_priors._ride_length([day], TODAY, longest), minutes


# ---------------------------------------------------------------------------
# What a long-ride day does to a session
# ---------------------------------------------------------------------------

SATURDAY = "2026-12-26"
SUNDAY = "2026-12-27"
WEEKEND = frozenset({"saturday", "sunday"})


def _endurance(**fields) -> dict:
    return {
        "date": SATURDAY,
        "workoutType": "endurance",
        "title": "Endurance ride",
        "description": "Ride 90 minutes steady.",
        "durationMinutes": 90,
        **fields,
    }


def test_an_endurance_ride_on_a_long_ride_day_becomes_a_two_to_four_hour_window():
    day = ride_terrain.with_long_ride_window(_endurance(), WEEKEND)
    assert (day["durationMinMinutes"], day["durationMaxMinutes"]) == (120, 240)
    assert day["durationMinutes"] == 180
    assert day["description"] == "Ride 120–240 min steady."


@pytest.mark.parametrize(
    "day",
    [
        _endurance(date="2026-12-23"),  # a Wednesday
        _endurance(workoutType="recovery"),
        _endurance(workoutType="threshold"),
        _endurance(intervals=[{"duration": 600, "rest": 300}]),
        _endurance(sport="running"),
        _endurance(durationMinutes=300),  # planned longer still
        {"date": SATURDAY, "workoutType": "rest", "durationMinutes": 0},
    ],
)
def test_other_sessions_keep_their_length(day):
    assert ride_terrain.with_long_ride_window(day, WEEKEND) is day


def test_a_day_that_is_no_long_ride_day_keeps_its_length():
    day = _endurance(date=SUNDAY)
    assert ride_terrain.with_long_ride_window(day, frozenset({"saturday"})) is day
    assert ride_terrain.with_long_ride_window(day, frozenset()) is day


def test_a_session_already_in_the_window_is_returned_as_it_is():
    day = ride_terrain.with_long_ride_window(_endurance(), WEEKEND)
    assert ride_terrain.with_long_ride_window(day, WEEKEND) is day


def test_a_terrain_ride_without_a_class_is_widened_too():
    day = ride_terrain.with_long_ride_window(
        {
            "date": SATURDAY,
            "workoutType": "MTB",
            "title": "MTB",
            "durationMinutes": 150,
        },
        WEEKEND,
    )
    assert (day["durationMinMinutes"], day["durationMaxMinutes"]) == (120, 240)


# ---------------------------------------------------------------------------
# What a terrain ride is
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "day",
    [
        {"title": "MTB-Runde im Wald"},
        {"title": "Gravel endurance"},
        {"title": "Mountainbike tour"},
        {"title": "Gravel, im Verlauf locker"},  # "Verlauf" is no run
        {"title": "Off-road ride"},
        {"title": "Geländefahrt"},
        {"title": "Trail ride"},
        {"workoutType": "mtb"},
        {"sport": "MountainBikeRide", "title": "Long ride"},
        {"sport": "GravelRide"},
    ],
)
def test_a_planned_terrain_ride_is_found_by_its_sport_title_or_type(day):
    assert ride_terrain.is_terrain_day(day)


@pytest.mark.parametrize(
    "day",
    [
        {"title": "Endurance ride", "description": "Avoid the gravel path."},
        {"sport": "running", "title": "Trail run"},
        {"title": "Trail run"},  # no sport, but on foot
        {"title": "Geländelauf"},
        {"title": "Gravel walk"},
        {"title": "Strategic ride"},  # "trail" inside another word
        {"title": None},
        "not a day",
    ],
)
def test_other_days_are_no_terrain_rides(day):
    assert not ride_terrain.is_terrain_day(day)


def test_a_ride_recorded_off_road_is_a_terrain_ride_whatever_the_plan_said():
    ride = SimpleNamespace(sport_type="MountainBikeRide")
    assert ride_terrain.is_terrain_ride(ride, {"title": "Endurance ride"})
    assert not ride_terrain.is_terrain_ride(
        SimpleNamespace(sport_type="Ride"), {"title": "Endurance ride"}
    )


# ---------------------------------------------------------------------------
# A terrain ride gets no watts
# ---------------------------------------------------------------------------


def test_a_terrain_session_gets_no_watts_and_keeps_its_heart_rate_guide():
    day = {
        "workoutType": "GA1",
        "title": "MTB endurance",
        "description": "Easy on the trails, by feel: RPE 3 of 10.",
        "durationMinutes": 150,
        "targetPower": {"low": 165, "high": 225},
        "targetHeartRate": {"low": 120, "high": 145},
        "intervals": [{"duration": 300, "power": 250, "rest": 120}],
    }
    out = power_targets.with_class_target(day, 300, ride=True, terrain=True)
    assert "targetPower" not in out
    assert out["targetHeartRate"] == {"low": 120, "high": 145}
    assert out["intervals"] == [{"duration": 300, "rest": 120}]
    assert out["workoutType"] == "endurance"
    assert out["description"] == day["description"]
    # The same session on the road gets its class watts.
    road = power_targets.with_class_target(day, 300, ride=True)
    assert road["targetPower"] == {"low": 165, "high": 225}


@pytest.mark.parametrize(
    ("words", "struck"),
    [
        ("Ride 150 minutes steady at 165–225 W.", "Ride 150 minutes steady."),
        ("Easy (165-225 W, zone 2) on the trails.", "Easy on the trails."),
        ("Bei 150 bis 200 Watt locker rollen.", "locker rollen."),
        ("Hold 250 W on the climbs.", "Hold 250 W on the climbs."),
        ("By feel, RPE 3 of 10.", "By feel, RPE 3 of 10."),
    ],
)
def test_a_terrain_session_s_words_quote_no_watt_range(words, struck):
    day = {
        "workoutType": "endurance",
        "title": "MTB",
        "description": words,
        "keyFocusPoints": [words, 3],
        "targetPower": {"low": 165, "high": 225},
    }
    out = power_targets.without_watts(day)
    assert out["description"] == struck
    assert out["keyFocusPoints"] == [struck, 3]


def test_a_terrain_session_with_nothing_to_drop_is_returned_as_it_is():
    day = {"workoutType": "endurance", "title": "Gravel", "durationMinutes": 120}
    assert power_targets.without_watts(day) is day
    assert power_targets.without_watts("x") == "x"


# ---------------------------------------------------------------------------
# Every plan writer
# ---------------------------------------------------------------------------


def _coming_weekday(weekday: int) -> str:
    today = date.today()
    return (today + timedelta(days=(weekday - today.weekday()) % 7 or 7)).isoformat()


async def _rider(db, *, history: bool = True, training_days=None) -> models.User:
    user = await db.scalar(select(models.User))
    user.current_ftp = 300
    user.training_days = training_days
    if history:
        for i in range(3):
            when = date.today() - timedelta(
                days=(date.today().weekday() - 5) % 7 or 7, weeks=i
            )
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=9000 + i,
                    activity_date=when.isoformat(),
                    sport_type="MountainBikeRide",
                    duration_seconds=200 * 60,
                )
            )
        await db.flush()
    return user


def _week(**saturday) -> list[dict]:
    return [
        _endurance(
            date=_coming_weekday(5),
            durationMinutes=150,
            description="Ride 150 minutes steady.",
            **saturday,
        ),
        _endurance(date=_coming_weekday(2)),
        {
            "date": _coming_weekday(3),
            "workoutType": "endurance",
            "title": "Gravel endurance",
            "description": "Easy on gravel, by feel.",
            "durationMinutes": 90,
            "targetPower": {"low": 135, "high": 180},
        },
    ]


@pytest.fixture(autouse=True)
def load_weeks(monkeypatch):
    """Every week ahead is a load week, whatever the date the suite runs on: the
    rides ``_rider`` stores would make one of them a recovery week. The tests on
    light weeks return their own."""
    weeks: list = []

    async def season_weeks(*_args, **_kwargs):
        return weeks

    monkeypatch.setattr(plan_context, "season_weeks_for_user", season_weeks)
    return weeks


def _by_date(plan):
    return {day["date"]: day for day in plan}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source",
    [
        "generate",  # the first plan
        "history_rebuild",  # a rebuild
        "nightly_maintenance",  # the nightly adaptation and the fill
        "adapt",
        "coach_chat",  # a plan the chat writes
    ],
)
async def test_every_plan_writer_sets_the_window_and_no_watts_on_terrain(
    client, auth_headers, source
):
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _rider(db)
        result = await plan_pipeline.commit_plan(
            db, user, _week(), base_plan=[], source=source
        )
        await db.commit()
        stored = _by_date((await crud.get_training_plan(db, user.id)).plan)

    for plan in (_by_date(result.plan), stored):
        saturday = plan[_coming_weekday(5)]
        assert (saturday["durationMinMinutes"], saturday["durationMaxMinutes"]) == (
            120,
            240,
        )
        assert saturday["targetPower"] == {"low": 165, "high": 225}
        # A weekday keeps its length and its watts.
        wednesday = plan[_coming_weekday(2)]
        assert wednesday["durationMinutes"] == 90
        assert "durationMaxMinutes" not in wednesday
        assert wednesday["targetPower"] == {"low": 165, "high": 225}
        # The gravel ride has no watts.
        assert "targetPower" not in plan[_coming_weekday(3)]


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["coach_chat", "ride_review", "auto_adapt"])
async def test_a_per_day_update_gets_the_window_and_no_watts_on_terrain(
    client, auth_headers, source
):
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _rider(db)
        saturday = _coming_weekday(5)
        base = [
            {
                "date": saturday,
                "workoutType": "rest",
                "title": "Rest",
                "durationMinutes": 0,
            }
        ]
        await crud.upsert_training_plan(db, user.id, base)
        await db.flush()
        result = await plan_pipeline.commit_plan_updates(
            db,
            user,
            [
                {
                    "date": saturday,
                    "workoutType": "endurance",
                    "title": "MTB-Runde",
                    "description": "Ride 150 minutes on the trails, by feel.",
                    "durationMinutes": 150,
                    "targetPower": {"low": 175, "high": 215},
                }
            ],
            base_plan=base,
            source=source,
        )
        await db.commit()

    day = result.plan[0]
    assert "targetPower" not in day
    assert (day["durationMinMinutes"], day["durationMaxMinutes"]) == (120, 240)
    assert day["description"] == "Ride 120–240 min on the trails, by feel."


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["user_edit", "heart_rate_caution"])
async def test_the_athlete_s_own_edit_and_the_holds_keep_the_length(
    client, auth_headers, source
):
    """The athlete's length is theirs; a writer that only holds or restores
    sessions does not lengthen them on the way. Terrain loses its watts all
    the same."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _rider(db)
        result = await plan_pipeline.commit_plan(
            db, user, _week(), base_plan=[], source=source
        )
        await db.commit()

    plan = _by_date(result.plan)
    assert plan[_coming_weekday(5)]["durationMinutes"] == 150
    assert "durationMaxMinutes" not in plan[_coming_weekday(5)]
    assert "targetPower" not in plan[_coming_weekday(3)]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "widened"), [("coach_chat", False), ("nightly_maintenance", True)]
)
async def test_a_short_chat_session_keeps_its_length(
    client, auth_headers, source, widened
):
    """The coach wrote the length the athlete asked for; an automatic writer's
    short Saturday is the plan's habit, which the window replaces."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _rider(db)
        short = _endurance(date=_coming_weekday(5), durationMinutes=60)
        result = await plan_pipeline.commit_plan(
            db, user, [short], base_plan=[], source=source
        )
        await db.rollback()

    day = result.plan[0]
    assert ("durationMaxMinutes" in day) is widened
    assert day["durationMinutes"] == (180 if widened else 60)


@pytest.mark.asyncio
async def test_a_session_the_write_shortened_stays_short(client, auth_headers):
    """A ride cut for time stays cut, whoever cut it."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _rider(db)
        stored = _endurance(date=_coming_weekday(5), durationMinutes=200)
        await crud.upsert_training_plan(db, user.id, [stored])
        await db.flush()
        result = await plan_pipeline.commit_plan(
            db,
            user,
            [{**stored, "durationMinutes": 75, "description": "Short today."}],
            base_plan=[stored],
            source="ride_review",
        )
        await db.rollback()

    day = result.plan[0]
    assert day["durationMinutes"] == 75
    assert "durationMaxMinutes" not in day


@pytest.mark.asyncio
async def test_a_window_day_rewritten_as_one_length_keeps_that_length(
    client, auth_headers
):
    """A writer that turns a stored 120–240 window into one length inside it
    shortened the session's upper end: it keeps the length it wrote."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _rider(db)
        stored = ride_terrain.with_long_ride_window(
            _endurance(date=_coming_weekday(5)), WEEKEND
        )
        await crud.upsert_training_plan(db, user.id, [stored])
        await db.flush()
        one_length = {
            k: v
            for k, v in stored.items()
            if k not in ("durationMinMinutes", "durationMaxMinutes")
        }
        result = await plan_pipeline.commit_plan(
            db,
            user,
            [{**one_length, "durationMinutes": 180}],
            base_plan=[stored],
            source="nightly_maintenance",
        )
        await db.rollback()

    day = result.plan[0]
    assert day["durationMinutes"] == 180
    assert "durationMaxMinutes" not in day


@pytest.mark.asyncio
async def test_without_the_history_or_the_day_there_is_no_window(client, auth_headers):
    from services import plan_pipeline

    # The chat writes the Saturday the athlete asked for: the rest-day rule of
    # the automatic writers would make a day they cannot train a rest day.
    for kwargs in ({"history": False}, {"training_days": ["wednesday", "sunday"]}):
        async with TestSessionLocal() as db:
            user = await _rider(db, **kwargs)
            result = await plan_pipeline.commit_plan(
                db, user, _week(), base_plan=[], source="coach_chat"
            )
            await db.rollback()
        saturday = _by_date(result.plan)[_coming_weekday(5)]
        assert saturday["durationMinutes"] == 150, kwargs
        assert "durationMaxMinutes" not in saturday


@pytest.mark.asyncio
async def test_a_session_the_write_leaves_alone_keeps_its_length(client, auth_headers):
    """Changed on the way it would be narrated as this write's change; the
    stored days take the window as the writers rewrite them."""
    from services import plan_pipeline

    async with TestSessionLocal() as db:
        user = await _rider(db)
        week = _week()
        await crud.upsert_training_plan(db, user.id, week)
        await db.flush()
        result = await plan_pipeline.commit_plan(
            db, user, week, base_plan=week, source="nightly_maintenance"
        )
        await db.commit()

    plan = _by_date(result.plan)
    assert plan[_coming_weekday(5)]["durationMinutes"] == 150
    assert plan[_coming_weekday(3)]["targetPower"] == {"low": 135, "high": 180}


@pytest.mark.asyncio
async def test_the_fill_step_sets_the_window(monkeypatch):
    """The new days the nightly fill asks for (ai-trainer-ops#391 C4)."""
    from services import ai_service, plan_maintenance
    from tests.test_plan_maintenance import _create_user_with_plan, _get_plan

    now = datetime(2026, 12, 20, 1, 5, tzinfo=timezone.utc)
    first = date(2026, 12, 20)
    plan = [
        _endurance(date=(first + timedelta(days=i)).isoformat())
        if i % 2 == 0
        else {
            "date": (first + timedelta(days=i)).isoformat(),
            "workoutType": "rest",
            "durationMinutes": 0,
        }
        for i in range(13)
    ]

    async def fill(plan, profile, fill_dates, **kwargs):
        return [_endurance(date=iso) for iso in fill_dates]

    async def adapt(plan, feedback, profile, **kwargs):
        return []

    async def no_weather(*args, **kwargs):
        return ""

    monkeypatch.setattr(ai_service, "fill_training_plan", fill)
    monkeypatch.setattr(ai_service, "adapt_training_plan", adapt)
    monkeypatch.setattr(
        plan_maintenance, "training_weather_context_for_user", no_weather
    )
    user_id = await _create_user_with_plan(email="fill-window@example.com", plan=plan)
    async with TestSessionLocal() as db:
        for i, when in enumerate(("2026-12-12", "2026-12-05")):
            db.add(
                models.RideMetric(
                    user_id=user_id,
                    strava_activity_id=7000 + i,
                    activity_date=when,
                    sport_type="Ride",
                    duration_seconds=180 * 60,
                )
            )
        await db.commit()

    async with TestSessionLocal() as db:
        user = await crud.get_user_by_id(db, user_id)
        await plan_maintenance.fill_plan_window(
            db, user, plan, now=now, timezone_name="Europe/Berlin"
        )
        await db.commit()
    stored = _by_date(await _get_plan(user_id))

    saturday = stored["2027-01-02"]
    assert (saturday["durationMinMinutes"], saturday["durationMaxMinutes"]) == (
        120,
        240,
    ), saturday


# ---------------------------------------------------------------------------
# The score
# ---------------------------------------------------------------------------


def _ridden(
    *,
    minutes=150,
    np_w=260,
    avg_w=250,
    hr=None,
    sport="Ride",
    intensity_factor=0.87,
    tss=None,
):
    return SimpleNamespace(
        duration_seconds=minutes * 60,
        normalized_power_w=np_w,
        avg_power_w=avg_w,
        intensity_factor=intensity_factor,
        tss=tss,
        avg_heart_rate_bpm=hr,
        distance_km=None,
        sport_type=sport,
    )


ROAD = {
    "workoutType": "endurance",
    "title": "Endurance ride",
    "durationMinMinutes": 120,
    "durationMaxMinutes": 240,
    "durationMinutes": 180,
    "targetPower": {"low": 165, "high": 225},
}
MTB = {**ROAD, "title": "MTB endurance"}


def test_a_terrain_ride_is_not_scored_on_watts():
    # 260 W NP is 16 % over the road cap: the road ride loses points for it.
    assert plan_compliance.compute_match_score(_ridden(), ROAD) < 90
    assert plan_compliance.compute_match_score(_ridden(), MTB) == 100
    kinds = [c.kind for c in plan_compliance.score_components(_ridden(), MTB)]
    assert kinds == ["duration"]


def test_a_ride_recorded_off_road_is_not_scored_on_watts_against_a_road_plan():
    ride = _ridden(sport="MountainBikeRide")
    assert plan_compliance.compute_match_score(ride, ROAD) == 100
    assert "power" not in [c.kind for c in plan_compliance.score_components(ride, ROAD)]


def test_a_terrain_ride_is_scored_on_its_heart_rate_guide():
    day = {**MTB, "targetHeartRate": {"low": 120, "high": 145}}
    inside = plan_compliance.score_components(_ridden(hr=140), day)
    assert [c.kind for c in inside] == ["duration", "heart rate"]
    assert plan_compliance.compute_match_score(_ridden(hr=140), day) == 100
    far_over = plan_compliance.compute_match_score(_ridden(hr=175), day)
    assert far_over < 100
    # Without a heart rate the duration is the score.
    assert plan_compliance.compute_match_score(_ridden(hr=None), day) == 100


@pytest.mark.parametrize(
    "target",
    [None, "120-145", {"low": "x", "high": 145}, {"low": 0, "high": 145}],
)
def test_an_unusable_heart_rate_guide_scores_the_duration_alone(target):
    day = {**MTB, "targetHeartRate": target}
    kinds = [c.kind for c in plan_compliance.score_components(_ridden(hr=140), day)]
    assert kinds == ["duration"]


def test_the_heart_rate_guide_is_read_in_either_spelling_and_order():
    day = {**MTB, "target_heart_rate": {"low": 145, "high": 120}}
    (_, heart_rate) = plan_compliance.score_components(_ridden(hr=140), day)
    assert (heart_rate.low, heart_rate.high, heart_rate.score) == (120, 145, 100)


def test_terrain_intervals_judge_no_watts_either():
    day = {
        "workoutType": "intervals",
        "title": "Gravel intervals",
        "durationMinutes": 60,
        "intervals": [{"duration": 300, "power": 300, "rest": 120}],
    }
    components = plan_compliance.score_components(_ridden(minutes=60, np_w=150), day)
    assert [c.kind for c in components] == ["duration"]


def test_a_terrain_recovery_ride_is_not_judged_on_its_intensity_factor():
    day = {"workoutType": "recovery", "title": "MTB spin", "durationMinutes": 60}
    road_day = {**day, "title": "Recovery spin"}
    ride = _ridden(minutes=60, intensity_factor=0.85, tss=40)
    assert plan_compliance.compute_match_score(ride, road_day) == 25
    assert plan_compliance.compute_match_score(ride, day) == 55  # by its load
    assert [c.kind for c in plan_compliance.score_components(ride, day)] == ["load"]


@pytest.mark.parametrize(
    "power",
    [
        {"np_w": None, "avg_w": None},
        {"np_w": 0, "avg_w": 0},
        {"np_w": None, "avg_w": 0},
    ],
)
def test_a_ride_without_power_data_has_no_power_part(power):
    ride = _ridden(minutes=180, **power)
    assert plan_compliance.compute_match_score(ride, ROAD) == 100
    assert [c.kind for c in plan_compliance.score_components(ride, ROAD)] == [
        "duration"
    ]
    intervals = {
        "workoutType": "intervals",
        "title": "VO2 intervals",
        "durationMinutes": 60,
        "intervals": [{"duration": 180, "power": 330, "rest": 180}],
    }
    ride = _ridden(minutes=60, **power)
    assert plan_compliance.compute_match_score(ride, intervals) == 100
    assert [c.kind for c in plan_compliance.score_components(ride, intervals)] == [
        "duration"
    ]


def test_an_average_power_stands_in_for_a_zero_np():
    ride = _ridden(minutes=180, np_w=0, avg_w=200)
    (power,) = [
        c for c in plan_compliance.score_components(ride, ROAD) if c.kind == "power"
    ]
    assert (power.actual, power.metric) == (200.0, "average")


def test_the_badge_says_no_watts_are_judged_on_terrain():
    assert plan_compliance.grading_basis(MTB) == (
        "duration vs plan; no watts judged on terrain"
    )
    assert plan_compliance.grading_basis(
        {**MTB, "targetHeartRate": {"low": 120, "high": 145}}
    ) == ("duration and heart rate vs plan; no watts judged on terrain")
    assert plan_compliance.grading_basis(ROAD, _ridden(sport="GravelRide")) == (
        "duration vs plan; no watts judged on terrain"
    )
    assert plan_compliance.grading_basis(ROAD) == "duration and power vs plan"


# ---------------------------------------------------------------------------
# What the coach and the writers are told
# ---------------------------------------------------------------------------


def test_the_line_is_there_only_for_terrain_or_a_long_weekend_ride():
    line = prompts.TERRAIN_AND_LONG_RIDES_LINE
    assert line in prompts.terrain_and_long_rides_section([{"title": "MTB"}])
    assert line in prompts.terrain_and_long_rides_section(
        [{"date": SATURDAY, "durationMinutes": 150, "workoutType": "endurance"}]
    )
    for days in (
        [],
        None,
        [{"date": "2026-12-23", "durationMinutes": 180}],  # a long Wednesday
        [{"date": SATURDAY, "durationMinutes": 90}],  # a short Saturday
        [{"date": SATURDAY, "sport": "running", "durationMinutes": 150}],
        ["junk"],
    ):
        assert prompts.terrain_and_long_rides_section(days) == "", days


def test_the_line_sits_in_the_chat_s_dynamic_part_only_when_relevant():
    line = prompts.TERRAIN_AND_LONG_RIDES_LINE
    upcoming = [{"date": SATURDAY, "title": "Gravel ride", "durationMinutes": 120}]
    sections = prompts.ask_trainer_system_sections(
        {"currentFTP": 285}, "2026-12-21", [], upcoming, "", "", "", ""
    )
    assert line in sections["terrain-and-long-rides"]
    assert line not in sections["static"]
    plain = prompts.ask_trainer_system_sections(
        {"currentFTP": 285},
        "2026-12-21",
        [],
        [{"date": "2026-12-22", "title": "Endurance", "durationMinutes": 90}],
        "",
        "",
        "",
        "",
    )
    assert plain["terrain-and-long-rides"] == ""
    assert line not in "".join(plain.values())


def test_the_plan_writers_see_the_line_only_when_relevant():
    line = prompts.TERRAIN_AND_LONG_RIDES_LINE
    profile = {"currentFTP": 300}
    assert line in prompts.adapt_plan_user(
        profile, "2026-12-21", [], [{"date": SATURDAY, "title": "MTB"}]
    )
    assert line not in prompts.adapt_plan_user(
        profile, "2026-12-21", [], [{"date": "2026-12-22", "durationMinutes": 60}]
    )
