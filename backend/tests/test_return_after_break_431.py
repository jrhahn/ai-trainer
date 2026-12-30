"""The way back after a break (ai-trainer-ops#431).

After three to seven weeks off the first week was planned at the full stated
hours, and a later load week at half of the one before it.
"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

import crud
import models
from domain.passwords import hash_password
from services import plan_context, plan_pipeline, plan_priors
from services import season_plan as sp
from services import training_phase as tp
from tests.conftest import TestSessionLocal

MONDAY = date(2026, 12, 7)
STATED = [8.0, 12.0, None]


def _weeks(hours: list[float], monday: date = MONDAY, sport: str = "Ride") -> list:
    """Three sessions a week, the last week ending the Sunday before ``monday``."""
    return [
        SimpleNamespace(
            activity_date=(
                monday - timedelta(weeks=back) + timedelta(days=day)
            ).isoformat(),
            duration_seconds=round(week * 3600 / 3),
            sport_type=sport,
        )
        for back, week in zip(range(len(hours), 0, -1), hours)
        for day in (1, 3, 5)
        if week
    ]


def _first_week(off: int, stated: float | None, before: float = 7.0) -> sp.SeasonWeek:
    rows = _weeks([before] * 10 + [0.0] * off)
    return sp.season_weeks(MONDAY, [], rows, weekly_hours=stated)[0]


def _ride_on(
    off: int, weeks: int, stated: float | None = 8.0, start: date = MONDAY
) -> list[sp.SeasonWeek]:
    """Each week's target with the middle of the one before it ridden."""
    hours = [7.0] * 10 + [0.0] * off
    found = []
    for number in range(weeks):
        monday = start + timedelta(weeks=number)
        week = sp.season_weeks(monday, [], _weeks(hours, monday), weekly_hours=stated)[
            0
        ]
        found.append(week)
        hours.append(sum(week.hours) / 2)
    return found


@pytest.mark.parametrize("stated", STATED)
def test_a_longer_break_never_starts_with_a_bigger_week(stated):
    tops = [_first_week(off, stated).hours[1] for off in range(1, 13)]

    assert tops == sorted(tops, reverse=True)
    # One week off costs little; from five on it is half of the 7 h before.
    assert tops[0] == 6.5
    assert tops[4:] == [3.5] * 8


def test_the_start_follows_what_was_ridden_not_only_what_is_stated():
    assert _first_week(6, 8.0, before=10.0).hours == (4.0, 5.0)
    assert _first_week(6, 8.0, before=4.0).hours == (1.5, 2.0)
    # Never above the stated hours, whatever was ridden before.
    assert _first_week(1, 6.0, before=10.0).hours[1] == 6.0


@pytest.mark.parametrize("off", [1, 2, 3, 4, 6, 9])
@pytest.mark.parametrize("stated", STATED)
def test_the_way_back_rises_without_a_collapse(off, stated):
    weeks = _ride_on(off, 12, stated)
    load = [w for w in weeks if not w.recovery]
    back = [w for w in weeks if w.return_share is not None]

    for before, week in zip(load, load[1:]):
        assert week.hours[1] >= 0.75 * before.hours[1]
    assert [w.hours[1] for w in back] == sorted(w.hours[1] for w in back)
    # At the earlier volume within about eight weeks, and on no way back then.
    assert max(w.hours[1] for w in weeks[:9]) >= 7.0
    assert len(back) <= 8
    assert weeks[len(back)].return_share is None


def test_a_recovery_week_comes_when_the_way_back_is_done_and_only_one():
    weeks = _ride_on(6, 14)
    back = sum(w.return_share is not None for w in weeks)

    assert not any(w.recovery for w in weeks[:back])
    assert weeks[back].recovery
    assert not weeks[back + 1].recovery


def test_the_weeks_ahead_show_the_same_way_back():
    ahead = sp.season_weeks(
        MONDAY, [], _weeks([7.0] * 10 + [0.0] * 6), weekly_hours=8.0
    )
    shares = [w.return_share for w in ahead if w.return_share is not None]

    assert shares[0] == 0.5
    assert shares == sorted(shares)
    assert len(shares) == 8


def test_after_a_long_break_no_phase_asks_for_two_hard_sessions():
    march = date(2027, 3, 8)
    rows = _weeks([7.0] * 10 + [0.0] * 6, march)
    weeks = sp.season_weeks(march, [], rows, weekly_hours=8.0)

    assert weeks[0].phase == tp.BUILD
    assert weeks[0].hard_sessions == (0, 1)
    assert weeks[0].key_session == sp.RETURN_KEY_SESSION
    # The phase's own sessions come back with the volume, below the earlier one.
    later = next(w for w in weeks if not w.easing_in)
    assert later.return_share == pytest.approx(0.805, abs=0.01)
    assert later.hard_sessions == sp.HARD_SESSIONS[tp.BUILD]
    # A short break changes the hours, not the sessions.
    short = sp.season_weeks(
        march, [], _weeks([7.0] * 10 + [0.0], march), weekly_hours=8.0
    )[0]
    assert short.hard_sessions == sp.HARD_SESSIONS[tp.BUILD]


def test_an_easy_week_back_is_not_told_it_misses_a_long_ride():
    weeks = sp.season_weeks(
        MONDAY, [], _weeks([7.0] * 10 + [0.0] * 6), weekly_hours=8.0
    )
    plan = [
        {
            "date": (MONDAY + timedelta(days=day)).isoformat(),
            "workoutType": "endurance",
            "durationMinutes": 30,
        }
        for day in range(7)
    ]

    assert sp.find_week_departures(plan, weeks[:1], MONDAY) == []


# --- What is no break --------------------------------------------------------


def test_another_sport_kept_up_is_no_break():
    rows = _weeks([7.0] * 10, MONDAY - timedelta(weeks=6)) + _weeks(
        [4.0] * 6, sport="Run"
    )

    assert tp.comeback(rows, MONDAY) is None


@pytest.mark.parametrize(
    "hours",
    [
        [],
        # An import without a gap, however short.
        [7.0] * 2,
        [7.0] * 12,
        # The usual rhythm: a recovery week is no week off.
        [7.0, 7.0, 7.0, 3.5] * 3,
        # One week on record says no usual volume, nor does an hour a week.
        [7.0, 0.0, 0.0],
        [1.0] * 8 + [0.0] * 4,
    ],
)
def test_no_break_leaves_the_targets_as_they_were(hours):
    rows = _weeks(hours)

    assert tp.comeback(rows, MONDAY) is None
    week = sp.season_weeks(MONDAY, [], rows, weekly_hours=8.0)[0]
    assert week.return_share is None
    assert "return" not in sp.fingerprint(week)


def test_a_new_account_keeps_its_moderate_first_week():
    week = sp.season_weeks(MONDAY, [], [], weekly_hours=8.0)[0]

    assert week.cold_start
    # Long off is not new: there is a volume to come back to.
    back = _first_week(10, 8.0)
    assert not back.cold_start
    assert back.key_session == sp.RETURN_KEY_SESSION


def test_this_weeks_rides_do_not_move_this_weeks_level():
    rows = _weeks([7.0] * 10 + [0.0] * 3)
    ridden = rows + _weeks([4.0], MONDAY + timedelta(weeks=1))

    for day in range(7):
        assert tp.comeback(ridden, MONDAY + timedelta(days=day)) == tp.comeback(
            rows, MONDAY
        )


def test_a_week_hardly_ridden_holds_the_way_back_and_a_second_break_sets_it_back():
    start = [7.0] * 10 + [0.0] * 3
    base = tp.comeback(_weeks(start), MONDAY)

    assert base == tp.Comeback(3, 7.0, pytest.approx(0.7))
    assert tp.comeback(_weeks([*start, 2.6]), MONDAY).share == pytest.approx(0.7)
    assert tp.comeback(_weeks([*start, 4.5]), MONDAY).share == pytest.approx(0.77)
    again = tp.comeback(_weeks([*start, 4.5, 0.0]), MONDAY)
    assert again.share == pytest.approx(0.67)
    assert again.weeks_off == 4


def test_eight_low_weeks_in_a_row_are_the_new_usual_volume():
    start = [10.0] * 8

    assert tp.comeback(_weeks([*start, *[3.0] * 7]), MONDAY).before_hours == 10.0
    assert tp.comeback(_weeks([*start, *[3.0] * 8]), MONDAY) is None
    # An hour a week is none, and neither are empty weeks.
    assert tp.comeback(_weeks([*start, *[1.0] * 12]), MONDAY).share == 0.5
    assert tp.comeback(_weeks([*start, *[0.0] * 12]), MONDAY).share == 0.5


def test_a_taper_after_a_break_keeps_its_own_wording():
    race = (MONDAY + timedelta(days=9)).isoformat()
    rows = _weeks([7.0] * 10 + [0.0] * 3)
    week = sp.season_weeks(MONDAY, [race], rows, weekly_hours=8.0)[0]
    section = tp.training_phase_section(tp.training_phase(MONDAY, [race], rows))

    assert week.phase == tp.TAPER
    assert week.return_share is None
    assert week.key_session == sp.KEY_SESSIONS[tp.TAPER]
    # But its hours come from the level the athlete is at.
    assert week.hours[1] <= 0.6 * 4.9 + 0.5
    assert "way back" not in section


# --- The ramp check reads the same level --------------------------------------


def _fortnight(minutes: int) -> list[dict]:
    return [
        {
            "date": (MONDAY + timedelta(days=day)).isoformat(),
            "workoutType": "endurance",
            "durationMinutes": minutes,
        }
        for day in range(14)
    ]


def _ramp(minutes: int, return_hours: float | None) -> list:
    return [
        d
        for d in plan_priors.find_prior_departures(
            _fortnight(minutes),
            MONDAY,
            recent_weekly_hours=(7.0,) * 4 + (0.0,) * 4,
            return_hours=return_hours,
        )
        if d.prior == plan_priors.PRIOR_RAMP
    ]


def test_the_ramp_check_speaks_after_a_break_and_agrees_with_the_target():
    # 7 h in the first week back, where 3.5 h is the level.
    found = _ramp(60, 3.5)

    assert len(found) == 1
    assert "against about 3.5 h, where the way back" in found[0].statement
    assert "+100 %" in found[0].statement
    # Also where the way back starts below the baseline of the usual check.
    assert len(_ramp(30, 1.5)) == 1
    # The target itself is no ramp, and without a break nothing changed.
    assert _ramp(30, 3.5) == []
    assert _ramp(60, None) == []


# --- What the coach is told ---------------------------------------------------


def test_the_prompt_says_why_the_start_is_moderate():
    rows = _weeks([7.0] * 10 + [0.0] * 6)
    section = tp.training_phase_section(tp.training_phase(MONDAY, [], rows))
    summary = sp.week_summary(_first_week(6, 8.0))

    assert "on the way back after 6 weeks" in section
    assert "about 7 h a week; this week is worth about 50 % of it" in section
    assert "The lighter start is on purpose" in section
    # Not the other advice, back "over one to two weeks", beside it.
    assert "Restart gently" not in section
    assert "at about 50 % of the volume before it" in summary
    assert "comes back with the volume" in summary


def test_once_back_the_prompt_says_nothing_of_the_break():
    rows = _weeks([7.0] * 10 + [0.0] + [6.0])
    assert tp.comeback(rows, MONDAY).share == 1.0

    section = tp.training_phase_section(tp.training_phase(MONDAY, [], rows))
    assert "way back" not in section


def test_a_return_rewrites_the_goal_written_for_a_usual_week():
    usual = sp.season_weeks(MONDAY, [], _weeks([7.0] * 12), weekly_hours=8.0)[1]
    back = sp.season_weeks(
        MONDAY, [], _weeks([7.0] * 10 + [0.0] * 3), weekly_hours=8.0
    )[1]

    assert (usual.phase, usual.focus) == (back.phase, back.focus)
    assert sp.fingerprint(usual) != sp.fingerprint(back)


@pytest.mark.asyncio
async def test_the_stored_rides_reach_both_and_the_long_ride_stays_as_written():
    async with TestSessionLocal() as db:
        user = models.User(
            email="back431@example.com",
            name="Back",
            hashed_password=hash_password("secret"),
            weekly_hours=8.0,
        )
        db.add(user)
        await db.flush()
        for number, row in enumerate(_weeks([9.0] * 6 + [0.0] * 3)):
            db.add(
                models.RideMetric(
                    user_id=user.id,
                    strava_activity_id=number + 1,
                    activity_date=row.activity_date,
                    duration_seconds=row.duration_seconds,
                    sport_type="Ride",
                    tss=50.0,
                    ctl_after=40.0,
                    atl_after=40.0,
                    tsb_after=0.0,
                )
            )
        await db.flush()
        rows = await plan_context.athlete_activity_history(db, user.id)
        inputs = await plan_context.prior_inputs(db, user.id, MONDAY, rows)
        weeks = await plan_context.season_weeks_for_user(db, user.id, MONDAY, rows)
        saturday = {
            "date": (MONDAY + timedelta(days=5)).isoformat(),
            "sport": "cycling",
            "workoutType": "endurance",
            "durationMinutes": 75,
        }
        written = await plan_pipeline._with_long_ride_windows(
            db,
            user,
            [saturday],
            asked={plan_pipeline._key(saturday)},
            base_by_key={},
            today=MONDAY.isoformat(),
        )
        assert await crud.get_ride_metrics_history(db, user.id, limit=5)

    assert inputs["return_hours"] == pytest.approx(0.7 * 9.0)
    assert weeks[0].return_share == pytest.approx(0.7)
    # Three-hour Saturdays before the break would widen it to 120-240 minutes.
    assert written == [saturday]


def test_the_recovery_check_starts_with_the_recovery_week_after_the_way_back():
    """A week on the way back is no recovery week, so it is not held to one's
    hours (ai-trainer-ops#419); the first recovery week after it is."""
    weeks = sp.season_weeks(
        MONDAY, [], _weeks([7.0] * 10 + [0.0] * 6), weekly_hours=8.0
    )
    back = [week.start for week in weeks if week.return_share is not None]
    targets = sp.recovery_targets(weeks)

    assert back[0] == MONDAY
    assert targets
    assert not set(back) & set(targets)

    def held(monday: date) -> list[str]:
        """What the check finds with ten hours planned in ``monday``'s."""
        plan = [
            {
                "date": (monday + timedelta(days=day)).isoformat(),
                "workoutType": "endurance",
                "title": "Ride",
                "durationMinutes": 200,
            }
            for day in (1, 3, 5)
        ]
        return [
            found.prior
            for found in plan_priors.find_prior_departures(
                plan, MONDAY, recovery_weeks=targets, last_week_minutes=0
            )
            if found.prior == plan_priors.PRIOR_RECOVERY_WEEK
        ]

    first = min(targets)
    assert first > max(back)
    assert held(first) == [plan_priors.PRIOR_RECOVERY_WEEK]
    assert held(back[0]) == []
