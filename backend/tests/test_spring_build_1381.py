"""Without a race, winter base leads into a spring build, not straight into the
maintenance rotation (#1381)."""

from datetime import date

import pytest

from services import season_plan
from services import training_phase as tp


@pytest.mark.parametrize(
    ("today", "phase", "focus"),
    [
        (date(2027, 2, 15), tp.BASE, None),
        (date(2027, 3, 10), tp.BUILD, "threshold and sweet spot"),
        (date(2027, 4, 20), tp.BUILD, "threshold and sweet spot"),
        (
            date(2027, 5, 12),
            tp.BUILD,
            "VO2max and short, hard efforts, with threshold held",
        ),
    ],
)
def test_the_season_without_a_race(today, phase, focus):
    result = tp.training_phase(today, [], [])
    assert result.phase == phase
    assert result.focus == focus


def test_summer_is_still_the_maintenance_rotation():
    assert tp.training_phase(date(2027, 6, 14), [], []).phase == tp.MAINTENANCE


def test_southern_spring_is_build():
    assert (
        tp.training_phase(date(2027, 9, 15), [], [], latitude=-33.9).phase == tp.BUILD
    )


def test_a_race_still_decides_over_the_season():
    race = date(2027, 3, 20)
    assert tp.training_phase(date(2027, 3, 1), [race], []).phase == tp.PEAK


def test_the_spring_build_section_names_its_focus_without_a_rotation():
    section = tp.training_phase_section(tp.training_phase(date(2027, 3, 10), [], []))
    assert "- Phase: build, because no race ahead" in section
    assert "- Focus this month: threshold and sweet spot." in section
    assert "rotates" not in section


def test_the_season_plan_runs_from_winter_base_into_spring_build():
    weeks = season_plan.season_weeks(date(2027, 2, 1), [], [], weekly_hours=8)
    phases = [week.phase for week in weeks]
    assert phases[0] == tp.BASE and tp.BUILD in phases
    build = [week for week in weeks if week.phase == tp.BUILD]
    assert build[0].focus == "threshold and sweet spot"
    assert all(week.hard_sessions == (2, 2) or week.recovery for week in build)


def test_a_race_beyond_the_window_keeps_the_spring_focus():
    far_race = date(2028, 3, 1)  # 294 days: beyond RACE_HORIZON_DAYS
    phase = tp.training_phase(date(2027, 5, 12), [far_race], [])
    assert (phase.phase, phase.next_race) == (tp.BUILD, far_race)
    weeks = season_plan.season_weeks(date(2027, 5, 10), [far_race], [], weekly_hours=8)
    assert weeks[0].focus == "VO2max and short, hard efforts, with threshold held"


def test_the_season_plan_adds_vo2max_in_may():
    weeks = season_plan.season_weeks(date(2027, 3, 1), [], [], weekly_hours=8)
    may = [week for week in weeks if week.start.month == 5 and week.phase == tp.BUILD]
    assert may and all(
        week.focus == "VO2max and short, hard efforts, with threshold held"
        for week in may
    )
