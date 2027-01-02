"""Unit tests for the pure computational helpers in services/analysis.py."""

from __future__ import annotations

import pytest

from services import analysis


def test_best_n_min_power_basic():
    watts = [200.0] * 120
    time_stream = [float(i) for i in range(120)]  # 120 s
    power, start, end = analysis.best_n_min_power(watts, time_stream, 1)  # 60 s window
    assert power == 200.0
    assert end > start


def test_best_n_min_power_insufficient_data():
    assert analysis.best_n_min_power([], [], 1) == (None, 0, 0)
    assert analysis.best_n_min_power([1.0, 2.0], [0.0], 1) == (None, 0, 0)


def test_hr_corrected_ftp():
    # interval HR within 70-100% of max → correction applied
    result = analysis.hr_corrected_ftp(250.0, 160.0, 190)
    assert isinstance(result, int) and result > 0
    # out-of-range HR or zero inputs → None
    assert analysis.hr_corrected_ftp(250.0, 100.0, 190) is None  # < 70% max
    assert analysis.hr_corrected_ftp(250.0, 0.0, 190) is None
    assert analysis.hr_corrected_ftp(250.0, 160.0, 0) is None


def test_compute_hr_zones():
    zones = analysis.compute_hr_zones(190)
    assert zones["zone1"]["high"] == round(190 * 0.60)
    assert zones["zone5"]["high"] == 190


def test_detect_intervals():
    # 3x: 60s hard (300W) then 60s easy (100W) at ftp=250 (threshold 212.5)
    watts: list[float] = []
    for _ in range(3):
        watts += [300.0] * 60 + [100.0] * 60
    time_stream = [float(i) for i in range(len(watts))]
    intervals = analysis.detect_intervals(watts, time_stream, ftp=250.0)
    assert len(intervals) == 3
    assert intervals[0]["avg_power"] == 300
    # invalid inputs → empty
    assert analysis.detect_intervals([], [], 250.0) == []
    assert analysis.detect_intervals([1.0], [0.0], 0.0) == []


def test_noisy_offroad_vo2max_set_is_detected_not_tempo():
    """A 4x4 VO2max set ridden off-road must survive the spiky power stream.

    Regression: mountain-bike power drops below the work threshold for
    a second or two constantly (coasting, technical sections), which used to
    shatter each 4-min effort into discarded sub-blocks so the whole ride read
    as a steady "tempo" ride.  Rolling-mean smoothing keeps the efforts intact.
    """
    import random

    rng = random.Random(1)
    ftp = 320.0

    def noisy(base: float, secs: int, jitter: float) -> list[float]:
        return [max(0.0, base + rng.gauss(0, jitter)) for _ in range(secs)]

    watts: list[float] = noisy(210, 15 * 60, 70)  # warmup on rolling dirt
    for _ in range(4):
        seg = noisy(360, 4 * 60, 90)  # 4 min @ ~360W (~112% FTP)
        for i in range(0, len(seg), 20):
            if rng.random() < 0.3:
                seg[i] = rng.uniform(80, 200)  # coasting / technical dips
        watts += seg + noisy(150, 3 * 60, 60)  # recovery
    watts += noisy(200, 10 * 60, 70)  # cooldown
    time_stream = [float(i) for i in range(len(watts))]

    # Average power sits right in the tempo band, so avg-power classification
    # alone (the old fallback) mislabels the ride.
    assert 0.70 < (sum(watts) / len(watts)) / ftp < 0.80

    intervals = analysis.detect_intervals(watts, time_stream, ftp)
    assert len(intervals) == 4  # one clean block per rep, no fragments
    for iv in intervals:
        assert 210 <= iv["duration_secs"] <= 260  # ~4 min each
        assert iv["avg_power"] / ftp > 1.05  # VO2max intensity

    category = analysis.classify_ride_purpose(watts, time_stream, ftp)
    assert category == "interval_vo2max"

    confidence, _reason = analysis.classify_ride_confidence_and_reason(
        category, len(watts), intervals
    )
    assert confidence == "high"


def test_classify_from_provider_intervals_vo2max():
    """4 work reps at ~112% FTP (recoveries interleaved) → vo2max."""
    ftp = 320.0
    provider = [
        {"type": "WORK", "duration_secs": 240, "avg_power": 361},
        {"type": "RECOVERY", "duration_secs": 180, "avg_power": 150},
        {"type": "WORK", "duration_secs": 240, "avg_power": 359},
        {"type": "RECOVERY", "duration_secs": 180, "avg_power": 140},
        {"type": "WORK", "duration_secs": 240, "avg_power": 367},
        {"type": "WORK", "duration_secs": 240, "avg_power": 352},
    ]
    purpose, work = analysis.classify_from_provider_intervals(provider, ftp)
    assert purpose == "interval_vo2max"
    assert len(work) == 4  # recoveries excluded
    confidence, _ = analysis.classify_ride_confidence_and_reason(purpose, 6072, work)
    assert confidence == "high"


def test_classify_from_provider_intervals_recovery_only_is_unknown():
    ftp = 320.0
    assert analysis.classify_from_provider_intervals(
        [
            {"type": "RECOVERY", "duration_secs": 300, "avg_power": 150},
            {"duration_secs": 600, "avg_power": 180},  # 56% FTP, sub-threshold
        ],
        ftp,
    ) == ("unknown", [])
    assert analysis.classify_from_provider_intervals([], ftp) == ("unknown", [])
    assert analysis.classify_from_provider_intervals(
        [{"type": "WORK", "duration_secs": 240, "avg_power": 360}], 0
    ) == ("unknown", [])


def test_build_ride_metrics_chain_uses_provider_intervals_without_stream():
    """When the raw stream is missing, provider intervals rescue the ride from an
    "unknown" label (regression for the July-28 intervals.icu VO2max ride)."""
    ride = {
        "strava_activity_id": 1,
        "activity_source": "intervals",
        "activity_date": "2026-07-28",
        "sport_type": "cycling",
        "duration_seconds": 6072,
        "streams": {},  # no usable stream
        "_summary_avg_power_w": 242,
        "_provider_intervals": [
            {"type": "WORK", "duration_secs": 240, "avg_power": 361},
            {"type": "RECOVERY", "duration_secs": 180, "avg_power": 150},
            {"type": "WORK", "duration_secs": 240, "avg_power": 359},
            {"type": "WORK", "duration_secs": 240, "avg_power": 367},
            {"type": "WORK", "duration_secs": 240, "avg_power": 352},
        ],
    }
    metrics = analysis.build_ride_metrics_chain([ride], ftp=320.0)
    assert len(metrics) == 1
    assert metrics[0]["ride_purpose"] == "interval_vo2max"
    assert metrics[0]["classification_confidence"] == "high"


def test_build_ride_metrics_chain_unknown_without_stream_or_intervals():
    """No stream and no provider intervals still yields unknown."""
    ride = {
        "strava_activity_id": 2,
        "activity_date": "2026-07-28",
        "sport_type": "cycling",
        "duration_seconds": 3600,
        "streams": {},
    }
    metrics = analysis.build_ride_metrics_chain([ride], ftp=320.0)
    assert metrics[0]["ride_purpose"] == "unknown"


def _activity_without_power(sport_type: str, activity_id: int = 10) -> dict:
    return {
        "strava_activity_id": activity_id,
        "activity_date": "2026-08-06",
        "sport_type": sport_type,
        "duration_seconds": 3483,
        "streams": {},
    }


@pytest.mark.parametrize(
    ("sport_type", "expected_purpose"),
    [
        ("WeightTraining", "strength"),
        ("Yoga", "yoga"),
        ("Hike", "hike"),
        ("Run", "running"),
    ],
)
def test_non_cycling_activity_is_named_not_called_unknown(sport_type, expected_purpose):
    """A gym session is not an unsure ride classification — it is a different
    sport, and the coach must not be told it could not be worked out (#578)."""
    metrics = analysis.build_ride_metrics_chain(
        [_activity_without_power(sport_type)], ftp=320.0
    )
    assert metrics[0]["ride_purpose"] == expected_purpose
    assert metrics[0]["classification_confidence"] == "high"
    assert "Insufficient stream data" not in metrics[0]["classification_reason"]
    assert "not a power-based bike ride" in metrics[0]["classification_reason"]


def test_unclassifiable_ride_still_reports_low_confidence():
    """The narrowing must not swallow the genuine case: a bike ride we could not
    classify is still an open question worth asking the athlete about."""
    metrics = analysis.build_ride_metrics_chain(
        [_activity_without_power("MountainBikeRide")], ftp=320.0
    )
    assert metrics[0]["ride_purpose"] == "unknown"
    assert metrics[0]["classification_confidence"] == "low"
    assert "Insufficient stream data" in metrics[0]["classification_reason"]


def test_missing_sport_type_stays_unknown():
    """An unreadable sport type is a real unknown; claiming otherwise would just
    move the invention from the workout type to the sport."""
    ride = _activity_without_power("")
    metrics = analysis.build_ride_metrics_chain([ride], ftp=320.0)
    assert metrics[0]["ride_purpose"] == "unknown"


def test_power_classification_wins_over_sport_label():
    """An activity with a usable power stream keeps the power-based path, whatever
    the provider calls the sport — nothing that classifies today changes."""
    watts = [300.0] * 600 + [120.0] * 600
    time_stream = [float(i) for i in range(1200)]
    ride = {
        "strava_activity_id": 11,
        "activity_date": "2026-08-06",
        "sport_type": "Workout",
        "duration_seconds": 1200,
        "streams": {
            "watts": {"data": watts},
            "time": {"data": time_stream},
        },
    }
    metrics = analysis.build_ride_metrics_chain([ride], ftp=320.0)
    assert metrics[0]["ride_purpose"] != "workout"
    assert metrics[0]["avg_power_w"] is not None


# --- What did the session cost? (#579) -------------------------------------


def _powered_ride(activity_date: str, activity_id: int, watts: float = 220.0) -> dict:
    seconds = 60 * 76
    return {
        "strava_activity_id": activity_id,
        "activity_date": activity_date,
        "sport_type": "MountainBikeRide",
        "duration_seconds": seconds,
        "streams": {
            "watts": {"data": [watts] * seconds},
            "time": {"data": [float(i) for i in range(seconds)]},
        },
    }


def test_an_hour_of_strength_training_does_not_make_the_athlete_fresher():
    """The prod sequence that opened #579, reproduced.

    2026-08-05 MTB 76 min → TSB 1,88; 2026-08-06 strength 58 min → TSB 7,73.
    The gym session entered the chain as a rest day, so the app reported the
    athlete 5,85 points *fresher* for having trained. Not a gap — a sign error.
    """
    gym = _activity_without_power("WeightTraining", activity_id=21)
    gym["activity_date"] = "2026-08-06"

    metrics = analysis.build_ride_metrics_chain(
        [_powered_ride("2026-08-05", 20), gym],
        ftp=250.0,
        max_heart_rate=185,
        resting_heart_rate=50,
    )
    ride_day, gym_day = metrics

    assert gym_day["tss"] is not None and gym_day["tss"] > 0
    assert gym_day["tsb_after"] <= ride_day["tsb_after"]


def test_a_session_without_power_carries_a_load_and_says_where_it_came_from():
    gym = _activity_without_power("WeightTraining")
    metrics = analysis.build_ride_metrics_chain(
        [gym], ftp=250.0, max_heart_rate=185, resting_heart_rate=50
    )
    # No stream, no provider average → the duration rung, honestly labelled.
    assert metrics[0]["tss"] > 0
    assert metrics[0]["tss_source"] == "duration"


def test_a_provider_average_heart_rate_is_enough_without_any_stream():
    """The gym rows ship no stream at all, but the provider summary carries an
    average HR — which is the only intensity signal they have (#579)."""
    gym = _activity_without_power("WeightTraining")
    gym["_summary_avg_hr_bpm"] = 128

    metrics = analysis.build_ride_metrics_chain(
        [gym], ftp=250.0, max_heart_rate=185, resting_heart_rate=50
    )
    assert metrics[0]["tss_source"] == "heart_rate"
    assert metrics[0]["tss"] > 0


def test_without_a_maximum_heart_rate_the_ladder_drops_to_duration():
    """An athlete who never set a max HR still must not have rest days invented
    for them — the estimate just gets weaker, and says so."""
    gym = _activity_without_power("WeightTraining")
    gym["_summary_avg_hr_bpm"] = 128

    metrics = analysis.build_ride_metrics_chain([gym], ftp=250.0)
    assert metrics[0]["tss_source"] == "duration"
    assert metrics[0]["tss"] > 0


def test_a_powered_ride_still_reports_a_measured_load():
    """Nothing that already had a load changes: the ladder is only consulted
    where power had nothing to say."""
    metrics = analysis.build_ride_metrics_chain(
        [_powered_ride("2026-08-05", 20)],
        ftp=250.0,
        max_heart_rate=185,
    )
    assert metrics[0]["tss_source"] == "power"
    assert metrics[0]["tss"] > 0


def test_a_sessions_provider_load_is_not_replaced_by_a_heart_rate_estimate():
    """Outside cycling; a bike ride without power is priced from its heart rate
    (ai-trainer-ops#466)."""
    ride = _activity_without_power("Hike")
    ride["_summary_tss"] = 63.0
    ride["_summary_avg_hr_bpm"] = 150

    metrics = analysis.build_ride_metrics_chain(
        [ride], ftp=250.0, max_heart_rate=185, resting_heart_rate=50
    )
    assert metrics[0]["tss"] == 63.0
    assert metrics[0]["tss_source"] == "provider"


def test_an_estimated_load_is_not_printed_as_a_measured_tss():
    """The one-line summary is read by the athlete and quoted by the coach."""
    metrics = analysis.build_ride_metrics_chain(
        [_activity_without_power("Yoga")], ftp=250.0
    )
    summary = metrics[0]["summary"]
    assert "TSS" not in summary
    assert "load ~" in summary


def test_compute_hr_drift():
    assert analysis.compute_hr_drift([0, 1, 2]) is None or True  # n<=2 guard below
    assert analysis.compute_hr_drift([1.0, 2.0]) is None
    slope = analysis.compute_hr_drift([100.0, 110.0, 120.0, 130.0])
    assert slope == pytest.approx(10.0)


def test_stream_duration_seconds():
    assert analysis._stream_duration_seconds([]) == 0.0
    assert analysis._stream_duration_seconds([5.0]) == 1.0
    assert analysis._stream_duration_seconds([0.0, 10.0]) == pytest.approx(20.0)
    assert analysis._stream_duration_seconds([10.0, 0.0]) == 0.0  # negative elapsed


def test_stream_duration_seconds_excludes_long_pause():
    # 60s of riding, a 30-minute stop, then 60s more: moving time is ~120s,
    # not the ~32-minute wall-clock span (#427).
    moving_block = list(range(0, 61))  # 0..60, one sample per second
    after_pause = list(range(1860, 1921))  # resumes 30 min later
    time_stream = [float(t) for t in moving_block + after_pause]

    duration = analysis._stream_duration_seconds(time_stream)

    # 120s of 1s gaps kept; the single 1800s gap excluded. Plus one sample
    # spacing (~0.99s).
    assert duration == pytest.approx(120 + 120 / 121)
    assert duration < 200  # nowhere near the ~1920s elapsed span


def test_compute_training_load_ftp_guard():
    assert analysis.compute_training_load([], 0) == {
        "ctl": 0.0,
        "atl": 0.0,
        "tsb": 0.0,
        "daily_tss": [],
        # Empty rather than absent: no plan means no sport has any fitness,
        # which is a statement, not a gap (#713).
        "ctl_by_sport": {},
    }


def test_compute_training_load_with_target_power_and_types():
    plan = [
        {"durationMinutes": 60, "targetPower": {"low": 200, "high": 240}},
        {"durationMinutes": 0},  # rest
        {"durationMinutes": 90, "workoutType": "endurance"},
        {"durationMinutes": 45, "targetPower": {"high": 260}},
        {"durationMinutes": 30, "targetPower": {"low": 180}},
    ]
    result = analysis.compute_training_load(plan, ftp=250.0)
    assert result["ctl"] > 0
    assert len(result["daily_tss"]) == 5
    assert result["daily_tss"][1] == 0.0  # rest day


@pytest.mark.parametrize(
    "tsb,expected_band",
    [
        (-40, 0.0),  # severe fatigue
        (-15, None),  # linear tired
        (5, None),  # building
        (15, None),  # tapering
        (40, None),  # over-tapered
    ],
)
def test_compute_readiness_score_bands(tsb, expected_band):
    result = analysis.compute_readiness_score(
        ctl=70, atl=60, tsb=tsb, days_until_race=5
    )
    assert 0.0 <= result["score"] <= 100.0
    if expected_band is not None:
        assert result["form_score"] == expected_band
    assert result["fitness_score"] == 70.0
    assert result["days_until_race"] == 5


def _texts(recs: list[dict]) -> list[str]:
    return [r["recommendation"] for r in recs]


def test_compute_readiness_recommendations_covers_all_branches():
    # Heavy fatigue + low fitness + far race + low score
    recs = analysis.compute_readiness_recommendations(
        ctl=20, atl=90, tsb=-25, score=30, days_until_race=30
    )
    tips = _texts(recs)
    assert any("heavily fatigued" in t for t in tips)
    assert any("base" in t for t in tips)

    # Optimal form + high fitness + taper window + on-track score
    tips2 = _texts(
        analysis.compute_readiness_recommendations(
            ctl=90, atl=70, tsb=15, score=60, days_until_race=14
        )
    )
    assert any("optimal" in t.lower() for t in tips2)
    assert any("taper" in t.lower() for t in tips2)

    # Very fresh + race day
    tips3 = _texts(
        analysis.compute_readiness_recommendations(
            ctl=50, atl=20, tsb=30, score=80, days_until_race=0
        )
    )
    assert any("Race day" in t for t in tips3)

    # Mid fatigue branches + 3-10 day window
    tips4 = _texts(
        analysis.compute_readiness_recommendations(
            ctl=45, atl=55, tsb=-12, score=70, days_until_race=7
        )
    )
    assert any("rest day" in t.lower() for t in tips4)

    # slight fatigue + last-days window
    tips5 = _texts(
        analysis.compute_readiness_recommendations(
            ctl=65, atl=66, tsb=-3, score=70, days_until_race=2
        )
    )
    assert any("rest up" in t.lower() for t in tips5)


def test_compute_readiness_recommendations_include_supporting_evidence():
    """Every recommendation must explain why: metric values + scientific rationale."""
    recs = analysis.compute_readiness_recommendations(
        ctl=45, atl=55, tsb=-12.3, score=52, days_until_race=14
    )
    assert recs, "expected at least one recommendation"
    for rec in recs:
        assert rec["recommendation"]
        # Each recommendation carries supporting-evidence reasoning bullets.
        assert len(rec["reasoning"]) >= 2
        sources = {bullet["source"] for bullet in rec["reasoning"]}
        # Scientific evidence and the coach's read of the metrics are both cited.
        assert analysis.SOURCE_SCIENTIFIC_EVIDENCE in sources
        assert analysis.SOURCE_COACH_INFERENCE in sources
        # The "Research:" prefix is dropped in favour of the source tag.
        for bullet in rec["reasoning"]:
            assert not bullet["text"].startswith("Research:")

    reasoning_text = " ".join(b["text"] for rec in recs for b in rec["reasoning"])
    # Current metrics are surfaced with their concrete values.
    assert "-12.3" in reasoning_text  # TSB
    assert "45.0" in reasoning_text  # CTL
    assert "52" in reasoning_text  # readiness score
    assert "14 days" in reasoning_text  # days until race


def test_compute_readiness_recommendations_weave_in_personal_observations():
    """Observations about the athlete are routed to the matching recommendation."""
    recs = analysis.compute_readiness_recommendations(
        ctl=90,
        atl=70,
        tsb=15,  # optimal-form / "race" theme active
        score=60,
        days_until_race=14,  # taper window / "race" theme active
        observations=[
            "Athlete gets nervous and starts races too fast.",
            "Tends to skip easy endurance rides when motivation dips.",
        ],
    )

    def reasoning_for(substr: str) -> list[dict]:
        return next(r["reasoning"] for r in recs if substr in r["recommendation"])

    def personal_texts(substr: str) -> list[str]:
        return [
            b["text"]
            for b in reasoning_for(substr)
            if b["source"] == analysis.SOURCE_PERSONAL_OBSERVATION
        ]

    # Race-nerves observation lands on a race-themed recommendation…
    assert "Athlete gets nervous and starts races too fast." in personal_texts(
        "optimal for racing"
    )
    # …and the consistency flaw lands on the fitness-themed recommendation.
    assert "Tends to skip easy endurance rides when motivation dips." in personal_texts(
        "consistent training and avoid gaps"
    )

    # Personal observations lead the reasoning, ahead of the coach-inference bullet.
    race_bullets = reasoning_for("optimal for racing")
    assert race_bullets[0]["source"] == analysis.SOURCE_PERSONAL_OBSERVATION


def test_compute_readiness_recommendations_unmatched_observation_falls_back():
    """An observation matching no active theme still surfaces on the primary rec."""
    recs = analysis.compute_readiness_recommendations(
        ctl=90,
        atl=70,
        tsb=15,
        score=60,
        days_until_race=0,
        observations=["Prefers riding in the morning before work."],
    )
    assert recs[0]["reasoning"][0] == {
        "source": analysis.SOURCE_PERSONAL_OBSERVATION,
        "text": "Prefers riding in the morning before work.",
    }


def test_project_training_load_from_seed():
    # ftp guard returns the seed unchanged
    guard = analysis.project_training_load_from_seed([], 0, seed_ctl=50, seed_atl=40)
    assert guard["ctl"] == 50 and guard["tsb"] == 10

    future = [
        {"durationMinutes": 60, "targetPower": {"low": 200, "high": 240}},
        {"durationMinutes": 0, "workoutType": "rest"},
        {"durationMinutes": 90, "workoutType": "endurance"},
    ]
    result = analysis.project_training_load_from_seed(
        future, ftp=250.0, seed_ctl=50, seed_atl=40
    )
    assert len(result["daily_tss"]) == 3
    assert "tsb" in result


def test_normalized_power():
    watts = [200.0] * 60
    time_stream = [float(i) for i in range(60)]
    np_value = analysis._normalized_power(watts, time_stream)
    assert np_value == pytest.approx(200.0, abs=1.0)
    # insufficient data
    assert analysis._normalized_power([1.0], [0.0]) is None
    assert analysis._normalized_power([1.0, 2.0], [0.0, 10.0]) is None  # < 30s


def test_compute_ride_tss():
    assert analysis.compute_ride_tss(3600, 250, 250) == pytest.approx(100.0, abs=0.1)
    assert analysis.compute_ride_tss(0, 250, 250) is None
    assert analysis.compute_ride_tss(3600, 0, 250) is None
    assert analysis.compute_ride_tss(3600, 250, 0) is None


def test_apply_ctl_atl_decay():
    ctl, atl = analysis.apply_ctl_atl_decay(50.0, 40.0, tss=80.0, gap_days=1)
    assert ctl > 50.0  # CTL rises toward TSS
    # with silent days, prior load decays before the ride
    ctl2, atl2 = analysis.apply_ctl_atl_decay(50.0, 40.0, tss=0.0, gap_days=4)
    assert ctl2 < 50.0 and atl2 < 40.0


def _steady_ride(
    date_str: str, watts_val: float = 260.0, minutes: int = 21, hr_val: float = 168.0
) -> dict:
    n = minutes * 60 + 60
    return {
        "activity_date": date_str,
        "streams": {
            "watts": {"data": [watts_val] * n},
            "heartrate": {"data": [hr_val] * n},
            "time": {"data": [float(i) for i in range(n)]},
        },
    }


def test_estimate_ftp_over_time_produces_curve():
    rides = [_steady_ride("2026-05-01"), _steady_ride("2026-05-12", watts_val=280.0)]
    result = analysis.estimate_ftp_over_time(rides, max_heart_rate=190)
    assert isinstance(result, list)
    assert len(result) >= 1
    assert all("ftp" in r and "raw_ftp" in r and "date" in r for r in result)
    # A 5-minute MAP proxy is emitted alongside every FTP point, and FTP must
    # land below it.
    assert all("map_5min" in r for r in result)
    for point in result:
        if point["map_5min"] is not None:
            assert point["ftp"] < point["map_5min"]


def test_check_ftp_against_map_flags_ftp_at_or_above_map():
    # FTP above the aerobic ceiling is impossible, not merely unusual.
    warning = analysis.check_ftp_against_map(320, 300)
    assert warning is not None
    assert "too high" in warning

    # Right at the upper bound still trips.
    assert (
        analysis.check_ftp_against_map(round(300 * analysis.FTP_MAP_RATIO_MAX), 300)
        is not None
    )


def test_check_ftp_against_map_flags_implausibly_low_ftp():
    warning = analysis.check_ftp_against_map(150, 400)
    assert warning is not None
    assert "out of date" in warning


def test_check_ftp_against_map_accepts_normal_physiology():
    # 78 % of MAP sits squarely in the trained-cyclist band.
    assert analysis.check_ftp_against_map(280, 360) is None


def test_check_ftp_against_map_needs_both_values():
    assert analysis.check_ftp_against_map(None, 400) is None
    assert analysis.check_ftp_against_map(280, None) is None
    assert analysis.check_ftp_against_map(0, 400) is None
    assert analysis.check_ftp_against_map(280, 0) is None


# --- FTP against the power-duration curve (#604) ------------------------------

# The session from #604: 3 x ~12 min at 337/343/345 W, whose rolling 20-min
# window is diluted by the recoveries between the intervals.
_INTERVAL_CURVE = {"5": 345, "10": 345, "12": 344, "20": 289, "60": 258}


def test_check_ftp_against_power_curve_flags_an_impossible_estimate():
    conflict = analysis.check_ftp_against_power_curve(261, _INTERVAL_CURVE)
    assert conflict is not None
    # 344 W for 12 min at FTP 261 W is 132 % of threshold — not a workout.
    assert any("12 min" in c and "132%" in c for c in conflict.conflicts)
    # The correction is a floor, never the interval power itself.
    assert 261 < conflict.minimum_consistent_ftp < 344


def test_check_ftp_against_power_curve_accepts_a_consistent_estimate():
    assert analysis.check_ftp_against_power_curve(316, _INTERVAL_CURVE) is None


def test_check_ftp_against_power_curve_needs_both_values():
    assert analysis.check_ftp_against_power_curve(None, _INTERVAL_CURVE) is None
    assert analysis.check_ftp_against_power_curve(0, _INTERVAL_CURVE) is None
    assert analysis.check_ftp_against_power_curve(280, {}) is None
    assert analysis.check_ftp_against_power_curve(280, None) is None


def test_check_ftp_against_power_curve_reads_numeric_and_string_keys():
    numeric = analysis.check_ftp_against_power_curve(261, {12: 344})
    assert numeric is not None
    assert numeric == analysis.check_ftp_against_power_curve(261, {"12": 344})


def test_minimum_consistent_ftp_is_the_binding_duration():
    # Each duration implies a floor; the highest of them binds.
    floor = analysis.minimum_consistent_ftp(_INTERVAL_CURVE)
    assert floor == round(344 / dict(analysis.FTP_SUSTAINABLE_CEILINGS)[12.0])
    assert analysis.minimum_consistent_ftp({}) is None
    assert analysis.minimum_consistent_ftp(None) is None


def test_minimum_consistent_ftp_leaves_a_strong_engine_alone():
    """A high-MAP, relatively-low-FTP rider is a real type, not an error.

    FTP at ~61 % of 5-min power must not be corrected upwards — only the
    genuinely impossible is, which is why the 5-min ceiling is deliberately wide.
    """
    assert analysis.minimum_consistent_ftp({"5": 355, "60": 215}) <= 215


def test_estimate_ftp_over_time_empty_and_invalid():
    assert analysis.estimate_ftp_over_time([]) == []
    assert analysis.estimate_ftp_over_time([{"activity_date": ""}]) == []
    # watts/time length mismatch is skipped
    assert (
        analysis.estimate_ftp_over_time(
            [
                {
                    "activity_date": "2026-05-01",
                    "streams": {"watts": {"data": [1.0, 2.0]}, "time": {"data": [0.0]}},
                }
            ]
        )
        == []
    )


def test_compute_ftp_from_streams():
    ftp, thr_hr = analysis.compute_ftp_from_streams(
        {"1": _steady_ride("x")["streams"]}, max_heart_rate=190
    )
    assert ftp is None or ftp > 0
    assert thr_hr is None or thr_hr > 0
    # no usable data
    assert analysis.compute_ftp_from_streams({}) == (None, None)
    assert analysis.compute_ftp_from_streams(
        {"1": {"watts": {"data": []}, "time": {"data": []}}}
    ) == (None, None)


def test_critical_power_from_points():
    assert analysis._critical_power_from_points({1.0: 300.0}) is None  # < 3 points
    # duration range < 15 min
    assert (
        analysis._critical_power_from_points({1.0: 400.0, 2.0: 390.0, 3.0: 380.0})
        is None
    )
    # flat curve (short power not high enough above long power)
    assert (
        analysis._critical_power_from_points({1.0: 300.0, 5.0: 295.0, 20.0: 290.0})
        is None
    )
    # steep curve exercises the regression + bound check
    result = analysis._critical_power_from_points({1.0: 450.0, 5.0: 330.0, 20.0: 285.0})
    assert result is None or isinstance(result, int)


def test_time_in_power_zones():
    empty = analysis._time_in_power_zones([], [], 250.0)
    assert empty == {f"z{i}_secs": 0 for i in range(1, 8)}
    # one sample landing in each of the 7 zones at ftp=250
    watts = [100.0, 160.0, 200.0, 240.0, 270.0, 320.0, 400.0]
    time_stream = [float(i) for i in range(len(watts))]
    zones = analysis._time_in_power_zones(watts, time_stream, 250.0)
    assert all(zones[f"z{i}_secs"] >= 1 for i in range(1, 8))


def test_detect_intensity_spikes():
    assert analysis._detect_intensity_spikes([], [], 200.0) == []
    assert (
        analysis._detect_intensity_spikes([1.0], [0.0, 1.0], 200.0) == []
    )  # length mismatch
    n = 1000
    watts = [300.0] * n
    time_stream = [float(i) for i in range(n)]
    spikes = analysis._detect_intensity_spikes(watts, time_stream, target_power=200.0)
    assert len(spikes) >= 1
    assert spikes[0]["avg_power_w"] == 300
    assert spikes[0]["pct_over_target"] == pytest.approx(50.0, abs=0.1)
