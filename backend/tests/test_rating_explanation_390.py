"""The parts behind a compliance badge, with verdicts from code (ai-trainer-ops#390).

Asked why a ride read "Solid (85%)", the coach called 111 min against an
80-100 min window "right around" it, named the power figure without saying
which one, and gave a 2 % power overshoot a paragraph of correction. The badge
now carries its parts — duration and power, each with the app's own verdict —
to the coach and to the card, so neither has to judge the numbers.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from domain import plan_compliance
from domain.plan_compliance import DEVIATION_TOLERANCE, deviation_verdict
from schemas.rides import RideMetricSchema
from services.prompts import BADGE_GROUNDING_RULE


def _ride(**kwargs) -> SimpleNamespace:
    fields = {
        "duration_seconds": None,
        "normalized_power_w": None,
        "avg_power_w": None,
        "intensity_factor": None,
        "tss": None,
        "avg_heart_rate_bpm": None,
        "distance_km": None,
    }
    fields.update(kwargs)
    return SimpleNamespace(**fields)


# The case the issue reports, rebuilt: an 80-100 min aerobic ride at
# 135-180 W, ridden for 111 min at 184 W.
BASE_RIDE_PLAN = {
    "workoutType": "endurance",
    "title": "Sunday Aerobic Base Ride",
    "durationMinutes": 90,
    "durationMinMinutes": 80,
    "durationMaxMinutes": 100,
    "targetPower": {"low": 135, "high": 180},
}
OWNER_RIDE = _ride(duration_seconds=6687, normalized_power_w=184, avg_power_w=184)


def _by_kind(components):
    return {component.kind: component for component in components}


def test_the_reported_ride_is_over_on_duration_and_within_tolerance_on_power():
    components = _by_kind(plan_compliance.score_components(OWNER_RIDE, BASE_RIDE_PLAN))

    duration = components["duration"]
    assert (duration.low, duration.high) == (80, 100)
    assert round(duration.actual) == 111
    assert duration.verdict == "over"

    power = components["power"]
    assert (power.actual, power.low, power.high) == (184, 135, 180)
    assert power.verdict == "slightly over"
    assert power.metric == "NP"


def test_the_parts_add_up_to_the_score_the_card_shows():
    components = plan_compliance.score_components(OWNER_RIDE, BASE_RIDE_PLAN)
    score = plan_compliance.compute_match_score(OWNER_RIDE, BASE_RIDE_PLAN)

    # Power 2 % over its cap sits inside the tolerance and costs nothing; the
    # 11 % overrun costs 8 points on the gentle curve.
    assert [c.score for c in components] == [92, 100]
    assert [c.weight for c in components] == [0.5, 0.5]
    assert round(sum(c.score * c.weight for c in components)) == score == 96
    assert plan_compliance.match_score_label(score) == "As planned"


@pytest.mark.parametrize(
    ("actual", "low", "high", "verdict"),
    [
        (150, 135, 180, "within"),
        (135, 135, 180, "within"),
        (180, 135, 180, "within"),
        (184, 135, 180, "slightly over"),
        (189, 135, 180, "slightly over"),  # exactly 5 %
        (190, 135, 180, "over"),
        (130, 135, 180, "slightly under"),
        (128, 135, 180, "under"),
        (111.45, 80, 100, "over"),
        (104, 80, 100, "slightly over"),
        (0.62, None, 0.60, "slightly over"),
        (0.50, None, 0.60, "within"),
    ],
)
def test_deviation_verdict(actual, low, high, verdict):
    assert deviation_verdict(actual, low, high) == verdict


def test_the_tolerance_is_five_percent():
    assert DEVIATION_TOLERANCE == 0.05


def test_the_power_figure_is_named_average_when_there_is_no_np():
    ride = _ride(duration_seconds=90 * 60, avg_power_w=160)
    components = _by_kind(plan_compliance.score_components(ride, BASE_RIDE_PLAN))
    power = components["power"]

    # 90 min sits inside 80-100 min: on plan, not "over" its lower bound.
    assert components["duration"].verdict == "within"
    assert power.metric == "average"
    assert power.verdict == "within"
    assert "average power 160 W" in plan_compliance.describe_component(power)


def test_the_coach_reads_the_verdicts_not_the_bare_numbers():
    described = plan_compliance.describe_badge(
        96, "As planned", BASE_RIDE_PLAN, OWNER_RIDE
    )

    assert "duration 111 min vs 80–100 min planned" in described
    assert "over by 11 min, 92/100" in described
    assert "NP 184 W vs 135–180 W planned: slightly over" in described
    assert "within the 5% tolerance, not a fault), 100/100" in described


def test_without_a_ride_the_badge_reads_as_before():
    described = plan_compliance.describe_badge(85, "Close to plan", BASE_RIDE_PLAN)
    assert described == '"Close to plan" (score 85/100 on duration and power vs plan)'


def test_the_coach_is_told_to_keep_small_deviations_small():
    assert "within tolerance is not a fault" in BADGE_GROUNDING_RULE
    assert "at most one concrete tip" in BADGE_GROUNDING_RULE
    assert "Lead with what went well" in BADGE_GROUNDING_RULE
    assert "NP or average power" in BADGE_GROUNDING_RULE


INTERVAL_PLAN = {
    "workoutType": "intervals",
    "title": "VO2max intervals",
    "durationMinutes": 60,
    "targetPower": {"low": 300, "high": 330},
}


def test_an_interval_session_weights_power_three_to_one():
    ride = _ride(duration_seconds=75 * 60, normalized_power_w=290)
    components = plan_compliance.score_components(ride, INTERVAL_PLAN)

    assert [c.kind for c in components] == ["duration", "power"]
    assert [c.weight for c in components] == [0.25, 0.75]
    score = plan_compliance.compute_match_score(ride, INTERVAL_PLAN)
    assert round(sum(c.score * c.weight for c in components)) == score


def test_intervals_without_a_target_are_scored_on_load():
    plan = {"workoutType": "intervals", "title": "Intervals", "durationMinutes": 60}
    ride = _ride(duration_seconds=60 * 60, normalized_power_w=250, tss=80)
    components = _by_kind(plan_compliance.score_components(ride, plan))

    load = components["interval load"]
    assert (load.score, load.verdict, load.actual) == (88, None, 80)
    assert "load (no interval target to compare) 80 TSS, 88/100" == (
        plan_compliance.describe_component(load)
    )


HR_PLAN = {
    "workoutType": "intervals",
    "title": "Threshold intervals",
    "durationMinutes": 60,
    "intervals": [{"heartRate": 160}, {"heartRate": 170}],
}


def test_heart_rate_intervals_report_heart_rate():
    ride = _ride(duration_seconds=60 * 60, avg_heart_rate_bpm=150)
    hr = _by_kind(plan_compliance.score_components(ride, HR_PLAN))["heart rate"]

    assert (hr.actual, hr.low, hr.high, hr.unit) == (150, 160, 170, "bpm")
    assert hr.verdict == "under"
    assert hr.score == plan_compliance.score_structured_interval_effort(ride, HR_PLAN)


PACE_PLAN = {
    "workoutType": "intervals",
    "title": "Run intervals",
    "durationMinutes": 40,
    "intervals": [{"pace": "4:30/km"}, {"pace": "5:00/km"}],
}


def test_pace_intervals_report_pace_faster_as_over():
    # 10 km in 40 min is 4:00/km, faster than the fastest planned 4:30.
    ride = _ride(duration_seconds=40 * 60, distance_km=10)
    pace = _by_kind(plan_compliance.score_components(ride, PACE_PLAN))["pace"]

    assert (pace.actual, pace.low, pace.high, pace.unit) == (240, 270, 300, "s/km")
    assert pace.verdict == "over"
    described = plan_compliance.describe_component(pace)
    assert described.startswith(
        "average pace 4:00/km vs 4:30/km–5:00/km planned: faster"
    )


RECOVERY_PLAN = {
    "workoutType": "recovery",
    "title": "Recovery spin",
    "durationMinutes": 40,
}


def test_a_recovery_ride_is_explained_by_its_intensity():
    ride = _ride(duration_seconds=40 * 60, intensity_factor=0.62, tss=20)
    components = plan_compliance.score_components(ride, RECOVERY_PLAN)

    assert len(components) == 1
    intensity = components[0]
    assert (intensity.kind, intensity.high, intensity.score) == ("intensity", 0.60, 85)
    assert intensity.verdict == "slightly over"
    assert plan_compliance.describe_component(intensity).startswith(
        "intensity IF 0.62 vs up to 0.60 planned: slightly over"
    )


def test_a_recovery_ride_that_ran_far_over_names_the_cap():
    ride = _ride(duration_seconds=70 * 60, intensity_factor=0.5, tss=25)
    components = plan_compliance.score_components(ride, RECOVERY_PLAN)

    assert [c.kind for c in components] == ["intensity", "duration"]
    cap = components[1]
    assert (cap.weight, cap.score) == (0, plan_compliance.RECOVERY_OVERRUN_CAP)
    assert plan_compliance.compute_match_score(ride, RECOVERY_PLAN) == cap.score
    assert plan_compliance.describe_component(cap).endswith("capped the score at 85")


def test_a_recovery_ride_without_intensity_falls_back_to_load():
    ride = _ride(duration_seconds=40 * 60, tss=40)
    (load,) = plan_compliance.score_components(ride, RECOVERY_PLAN)
    assert (load.kind, load.score, load.verdict) == ("load", 55, "over")
    assert plan_compliance.describe_component(load) == (
        "load 40 TSS vs up to 30 TSS planned: over, 55/100"
    )


def test_a_recovery_ride_with_nothing_to_judge_has_no_parts():
    assert (
        plan_compliance.score_components(_ride(duration_seconds=2400), RECOVERY_PLAN)
        == []
    )


def test_a_rest_day_is_explained_by_its_load():
    plan = {"workoutType": "rest", "title": "Rest"}
    (load,) = plan_compliance.score_components(_ride(tss=20), plan)
    assert (load.kind, load.score, load.verdict) == ("load", 80, "within")


def test_a_rest_day_without_load_falls_back_to_duration():
    plan = {"workoutType": "rest", "title": "Rest", "durationMinutes": 30}
    (duration,) = plan_compliance.score_components(_ride(duration_seconds=1800), plan)
    assert (duration.kind, duration.score, duration.verdict) == (
        "duration",
        100,
        "within",
    )
    assert plan_compliance.score_components(_ride(), plan) == []


def test_a_strength_session_is_explained_by_completion():
    plan = {"workoutType": "strength", "title": "Gym", "durationMinutes": 60}
    (duration,) = plan_compliance.score_components(
        _ride(duration_seconds=45 * 60), plan
    )
    assert (duration.score, duration.verdict) == (75, "under")
    assert plan_compliance.describe_component(duration) == (
        "duration 45 min vs 60 min planned: under by 15 min, 75/100"
    )
    assert plan_compliance.score_components(_ride(), plan) == []


def test_no_plan_no_parts():
    assert plan_compliance.score_components(OWNER_RIDE, None) == []


def test_the_api_carries_the_parts_with_the_score():
    ride = RideMetricSchema(
        strava_activity_id=1,
        activity_date="2026-12-20",
        sport_type="Ride",
        duration_seconds=6687,
        normalized_power_w=184,
        avg_power_w=184,
        match_score=96,
        match_label="As planned",
        matched_plan_snapshot=BASE_RIDE_PLAN,
    )

    dumped = ride.model_dump(by_alias=True)
    parts = dumped["matchComponents"]
    assert [p["kind"] for p in parts] == ["duration", "power"]
    assert parts[0]["verdict"] == "over"
    assert parts[1] == {
        "kind": "power",
        "actual": 184.0,
        "low": 135,
        "high": 180,
        "unit": "W",
        "score": 100,
        "weight": 0.5,
        "verdict": "slightly over",
        "metric": "NP",
    }


def test_the_api_carries_no_parts_without_a_backend_score():
    unscored = RideMetricSchema(
        strava_activity_id=1,
        activity_date="2026-12-20",
        sport_type="Ride",
        matched_plan_snapshot=BASE_RIDE_PLAN,
    )
    assert unscored.model_dump(by_alias=True)["matchComponents"] is None
    no_parts = RideMetricSchema(
        strava_activity_id=1,
        activity_date="2026-12-20",
        sport_type="Ride",
        match_score=90,
        matched_plan_snapshot={"workoutType": "rest"},
    )
    assert no_parts.model_dump(by_alias=True)["matchComponents"] is None
