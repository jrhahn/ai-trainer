"""Which hard blocks make a ride an interval session (ai-trainer-ops#464).

Every stream here is made up, at an FTP of 300 W: a block starts at 255 W.
"""

import random

import pytest

from domain import ride_structure as rs
from services import analysis

FTP = 300


def _noisy(watts: list[float], seed: int = 1, spread: float = 12) -> list[float]:
    rng = random.Random(seed)
    return [max(0.0, w + rng.gauss(0, spread)) for w in watts]


def _steady(minutes: float, watts: float) -> list[float]:
    return [float(watts)] * int(minutes * 60)


def _with_rises(base: list[float], rises: list[tuple[int, int, int]]) -> list[float]:
    watts = list(base)
    for start, seconds, power in rises:
        watts[start : start + seconds] = [float(power)] * seconds
    return watts


def _reps(n: int, on: int, off: int, hard: int, easy: int = 150) -> list[float]:
    return (
        _steady(15, 180)
        + ([float(hard)] * on + [float(easy)] * off) * n
        + _steady(10, 180)
    )


def _rolling(minutes: int, base: int, rises: int, seed: int) -> list[float]:
    """Rises of 25 to 110 s at 86–110 % of FTP, each with a way down after it."""
    rng = random.Random(seed)
    watts = _steady(minutes, base)
    for _ in range(rises):
        start = rng.randrange(0, len(watts) - 200)
        seconds = rng.randint(25, 110)
        watts[start : start + seconds] = [FTP * rng.uniform(0.86, 1.1)] * seconds
        watts[start + seconds : start + seconds + seconds // 2] = [40.0] * (
            seconds // 2
        )
    return watts


def _purpose(watts: list[float]) -> str:
    return analysis.classify_ride_purpose(watts, list(range(len(watts))), FTP)


EASY_45 = _steady(45, 145)


@pytest.mark.parametrize(
    ("name", "watts", "expected"),
    [
        ("one bridge", _with_rises(EASY_45, [(700, 45, 275)]), "recovery"),
        (
            "three bridges",
            _with_rises(EASY_45, [(400, 40, 290), (1100, 60, 270), (1900, 35, 330)]),
            "recovery",
        ),
        ("rolling 2.5 h", _rolling(150, 185, 25, seed=4), "endurance"),
        (
            "one climb of four minutes",
            _steady(60, 195) + _steady(4, 324) + _steady(60, 195),
            "endurance",
        ),
        ("home trainer at 70 %", _steady(60, 210), "endurance"),
        ("home trainer at 80 %", _steady(60, 240), "tempo"),
    ],
)
def test_rises_do_not_make_a_steady_ride_intervals(name, watts, expected):
    assert _purpose(_noisy(watts)) == expected
    assert (
        analysis.detect_work_intervals(_noisy(watts), list(range(len(watts))), FTP)
        == []
    )


@pytest.mark.parametrize(
    ("name", "watts", "expected", "count"),
    [
        ("8 x 30 s all-out", _reps(8, 30, 240, 600), "interval_sprints", 8),
        ("3 x 30 s all-out", _reps(3, 30, 270, 600), "interval_sprints", 3),
        ("7 x 1 min", _reps(7, 60, 120, 360), "interval_vo2max", 7),
        ("20 x 30/30", _reps(20, 30, 30, 360), "interval_vo2max", 20),
        ("5 x 3 min", _reps(5, 180, 180, 345), "interval_vo2max", 5),
        ("4 x 4 min", _reps(4, 240, 180, 324), "interval_vo2max", 4),
        ("4 x 8 min", _reps(4, 480, 240, 300), "interval_threshold", 4),
        ("3 x 15 min", _reps(3, 900, 300, 273), "interval_sweetspot", 3),
        (
            "5 x 3 min, then sprints",
            _reps(5, 180, 180, 345) + _reps(6, 30, 120, 500),
            "mixed",
            11,
        ),
    ],
)
def test_sessions_keep_their_type(name, watts, expected, count):
    noisy = _noisy(watts)
    assert _purpose(noisy) == expected
    work = analysis.detect_work_intervals(noisy, list(range(len(noisy))), FTP)
    assert len(work) == count


def test_several_sets_are_one_session():
    one_set = ([360.0] * 40 + [150.0] * 20) * 10
    watts = _steady(15, 180) + (one_set + _steady(6, 150)) * 3
    assert _purpose(_noisy(watts)) == "interval_vo2max"


def test_hard_minutes_with_uneven_pauses_are_a_set():
    """Outdoors the next one starts where the road allows it."""
    watts = _steady(15, 180)
    for on, off in ((60, 92), (58, 104), (62, 156), (57, 108), (63, 94), (60, 150)):
        watts += [350.0] * on + [140.0] * off
    watts += _steady(20, 180)
    assert _purpose(_noisy(watts)) == "interval_vo2max"


def test_a_race_stays_hard():
    """Surges of all lengths fill it, without any rhythm."""
    rng = random.Random(7)
    watts = _steady(90, 225)
    for _ in range(45):
        start = rng.randrange(0, len(watts) - 200)
        seconds = rng.randint(20, 120)
        watts[start : start + seconds] = [FTP * rng.uniform(0.9, 1.5)] * seconds
    assert _purpose(_noisy(watts)) in {"mixed", "interval_vo2max", "interval_threshold"}


def test_a_coasting_endurance_ride_is_not_recovery():
    """Descents pull the average under 60 % of FTP; normalized power does not."""
    watts = ([230.0] * 300 + [20.0] * 120) * 18
    assert sum(watts) / len(watts) < 0.6 * FTP
    assert _purpose(watts) == "endurance"


def test_the_providers_normalized_power_names_a_steady_ride():
    """A thinned-out stream reads lower than the ride was (#466)."""
    watts = _steady(60, 170)
    time = list(range(len(watts)))
    assert analysis.classify_ride_purpose(watts, time, FTP) == "recovery"
    assert analysis.classify_ride_purpose(watts, time, FTP, 200) == "endurance"


def _block(start: int, seconds: int, watts: int) -> dict:
    return {"start_secs": start, "duration_secs": seconds, "avg_power": watts}


@pytest.mark.parametrize(
    ("watts", "seconds", "kind"),
    [
        (400, 45, rs.SPRINT),
        (345, 180, rs.VO2MAX),
        (300, 480, rs.THRESHOLD),
        (273, 900, rs.SWEETSPOT),
        (270, 45, None),
        (270, 240, None),
        (270, 360, rs.THRESHOLD),
        (240, 1200, None),
    ],
)
def test_effort_kind(watts, seconds, kind):
    assert rs.effort_kind(watts, seconds, FTP) == kind
    assert rs.effort_kind(watts, seconds, 0) is None


def test_four_alike_are_not_yet_a_set_and_five_are():
    blocks = [_block(i * 180, 60, 350) for i in range(5)]
    assert rs.repeated_efforts(blocks, FTP) == blocks
    assert rs.repeated_efforts(blocks[:4], FTP) == []


def test_unlike_efforts_are_no_set():
    for blocks in (
        [_block(i * 180, 60, 350) for i in range(4)] + [_block(720, 100, 350)],
        [_block(i * 180, 60, 320) for i in range(4)] + [_block(720, 60, 380)],
        [_block(s, 60, 350) for s in (0, 180, 360, 540, 1500)],
    ):
        assert rs.repeated_efforts(blocks, FTP) == []


def test_efforts_that_fill_a_fifth_of_the_ride_are_the_ride():
    blocks = [_block(0, 100, 350), _block(400, 60, 300), _block(900, 80, 330)]
    assert rs.work_blocks(blocks, moving_secs=1200, ftp=FTP) == blocks
    assert rs.work_blocks(blocks, moving_secs=1210, ftp=FTP) == []
    assert rs.work_blocks(blocks, moving_secs=1200, ftp=0) == []


def _lap(seconds: int, watts: int, kind: str | None = None) -> dict:
    lap = {"duration_secs": seconds, "avg_power": watts}
    return {**lap, "type": kind} if kind else lap


def _bike_ride(**given) -> analysis.RideType:
    return analysis.classify_bike_ride(
        **{
            "watts": [],
            "time_stream": [],
            "ftp": FTP,
            "duration_secs": 45 * 60,
            **given,
        }
    )


@pytest.mark.parametrize(
    ("np_w", "minutes", "expected"),
    [
        (156, 45, ("recovery", "medium")),
        (200, 150, ("endurance", "medium")),
        (240, 60, ("tempo", "medium")),
        (156, 20, ("short_easy_spin", "low")),
        (240, 20, ("short_hard_effort", "low")),
        (156, 5, ("unknown", "low")),
        (None, 45, ("unknown", "low")),
    ],
)
def test_without_a_stream_normalized_power_decides(np_w, minutes, expected):
    ride = _bike_ride(normalized_power_w=np_w, duration_secs=minutes * 60)
    assert (ride.purpose, ride.confidence) == expected
    assert not ride.from_stream


def test_one_hard_lap_is_a_rise_and_a_set_of_laps_is_a_session():
    easy = [_lap(1300, 150), _lap(45, 290), _lap(1300, 150)]
    assert _bike_ride(provider_intervals=easy, normalized_power_w=156).purpose == (
        "recovery"
    )
    session = [_lap(900, 180)] + [_lap(60, 350, "WORK"), _lap(120, 330, "RECOVERY")] * 7
    ride = _bike_ride(provider_intervals=session, normalized_power_w=156)
    assert ride.purpose == "interval_vo2max"
    assert len(ride.intervals) == 7


def test_a_stream_that_does_not_line_up_falls_back_to_the_summary():
    ride = _bike_ride(watts=[150.0] * 10, time_stream=[0, 1], normalized_power_w=156)
    assert ride.purpose == "recovery"


def test_the_review_is_not_told_of_rises():
    """What the coach reads as an interval block must have been one."""
    watts = _with_rises(EASY_45, [(700, 45, 275)])
    streams = {"watts": {"data": watts}, "time": {"data": list(range(len(watts)))}}
    review = analysis.build_ride_analysis(streams, FTP)
    assert review["ride_category"] == "recovery"
    assert review["intervals_detected"] == []
