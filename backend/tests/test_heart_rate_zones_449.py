"""Heart-rate zones from the athlete's own rides (ai-trainer-ops#449)."""

from __future__ import annotations

import importlib.util
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from hypothesis import given, strategies as st
from sqlalchemy import select

import crud
import models
import schemas
from domain import efficiency_factor as ef
from domain import heart_rate_zones as hz
from services import (
    ai_service,
    heart_rate_caution,
    plan_maintenance,
    plan_pipeline,
    prompts,
)
from services import heart_rate_zones as service
from services.dates import app_today
from tests.conftest import TestSessionLocal

TODAY = date(2027, 1, 1)
# The athlete of the issue: about 150 W at 145 bpm, a maximum of 184.
MAX_HR, FTP = 184, 240
ASK = "/api/v1/ai/ask-trainer"


def _row(days_ago: int, watts: float = 150, bpm: float = 145, **fields):
    signals = {
        ef.HR_COVERAGE_KEY: 1.0,
        ef.HR_SPIKE_SHARE_KEY: 0.0,
        ef.HR_VALID_AVG_KEY: bpm,
        **fields.pop("signals", {}),
    }
    ftp = fields.pop("ftp", FTP)
    return SimpleNamespace(
        **{
            "activity_date": (TODAY - timedelta(days=days_ago)).isoformat(),
            "sport_type": "Ride",
            "duration_seconds": 5400,
            "normalized_power_w": round(watts),
            "avg_power_w": round(watts / 1.04),
            "intensity_factor": round(watts / ftp, 3),
            "perf_signals": signals,
            **fields,
        }
    )


EASY = [(3, 148, 144), (9, 152, 146), (15, 150, 141), (22, 155, 149), (30, 145, 143)]
RIDES = [_row(*ride) for ride in [*EASY, (41, 150, 145), (50, 153, 145)]]


def _line(rows=RIDES, previous=None, today=TODAY, ftp=FTP):
    return hz.measured_line(rows, today, ftp=ftp, previous=previous)


def _zones(rows=RIDES, **kwargs):
    return hz.zones(_line(rows), **{"max_hr": MAX_HR, "ftp": FTP, **kwargs})


# -- From rides to zones ------------------------------------------------------


def test_the_issues_athlete_can_ride_the_endurance_session_as_written():
    rough = hz.zones(None, max_hr=MAX_HR, ftp=FTP)
    assert rough.targets["endurance"] == (110, 129)
    assert (rough.rough, rough.reason) == (True, hz.FEW_RIDES)

    own = _zones()
    low, high = own.targets["endurance"]
    assert (own.source, own.reason, own.rides) == (hz.RIDES, None, 7)
    # Every easy ride of theirs is inside, and so are its watts.
    assert all(low <= bpm <= high for _d, _w, bpm in EASY)
    assert (low, high) == (141, 152)
    assert own.as_dict()["zone2"] == {"low": low, "high": high}
    assert own.as_dict()["zone5"]["high"] == MAX_HR


@given(
    watts=st.integers(100, 300),
    bpm=st.integers(70, 200),
    ftp=st.integers(120, 400),
    max_hr=st.one_of(st.none(), st.integers(120, 230)),
    resting=st.one_of(st.none(), st.integers(30, 90)),
)
def test_zones_are_ordered_and_without_gaps_whatever_the_figures(
    watts, bpm, ftp, max_hr, resting
):
    own = hz.zones(
        {"watts": watts, "bpm": bpm, "rides": 8},
        max_hr=max_hr,
        ftp=ftp,
        resting_hr=resting,
    )
    if own is None:
        assert max_hr is None
        return
    zones = list(own.as_dict().values())
    assert len(zones) == (5 if max_hr else 2)
    for below, above in zip(zones, zones[1:]):
        assert below["high"] == above["low"]
    assert all(zone["high"] - zone["low"] >= 4 for zone in zones)
    assert all(low < high for low, high in own.targets.values())
    if own.source == hz.RIDES and max_hr:
        assert own.edges[-1] < max_hr
        assert own.targets["vo2max"][1] < max_hr


def test_a_new_ftp_or_maximum_moves_the_zones_at_once():
    line = _line()
    before = hz.zones(line, max_hr=MAX_HR, ftp=FTP)
    assert hz.zones(line, max_hr=MAX_HR, ftp=260).targets["endurance"] == (144, 154)
    assert hz.zones(line, max_hr=190, ftp=FTP).edges[-1] > before.edges[-1]


def test_without_a_maximum_only_the_two_measured_zones_are_given():
    own = _zones(max_hr=None)
    assert list(own.as_dict()) == ["zone1", "zone2"]
    assert set(own.targets) == {"recovery", "endurance"}
    assert hz.zones(None, max_hr=None, ftp=FTP) is None
    assert "no upper zones" in hz.basis(own)


# -- Which rides count --------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"duration_seconds": 40 * 60},
        {"avg_power_w": 110},  # surges and coasting
        {"normalized_power_w": None, "avg_power_w": None},
        {"sport_type": "MountainBikeRide"},
        {"sport_type": "Run"},
        {"signals": {ef.HR_COVERAGE_KEY: 0.8}},
        {"signals": {ef.HR_SPIKE_SHARE_KEY: 0.05}},
        {"weather_temperature_c": 31.0},
        {"weather_apparent_temperature_c": 29.0},
        {
            "signals": {
                "first_half_hr": 135,
                "second_half_hr": 155,
                "first_half_power": 150,
                "second_half_power": 150,
            }
        },
    ],
)
def test_a_ride_that_says_little_about_heart_rate_does_not_count(fields):
    rows = [*RIDES[:5], _row(41, **fields)]
    assert _line(rows) == {"rides": 5, "reason": hz.FEW_RIDES}
    assert _line([*RIDES[:5], _row(41)])["rides"] == 6


def test_a_heart_rate_that_rose_with_the_power_did_not_drift():
    halves = {
        "first_half_hr": 138,
        "second_half_hr": 152,
        "first_half_power": 140,
        "second_half_power": 160,
    }
    assert _line([*RIDES[:5], _row(41, signals=halves)])["rides"] == 6


def test_six_rides_in_one_week_or_old_ones_are_not_enough():
    assert _line([_row(d) for d in range(6)])["reason"] == hz.FEW_RIDES
    assert _line([_row(90 + d * 5) for d in range(8)])["rides"] == 0
    # Dated after today.
    assert _line([_row(-3), *RIDES[:5]])["rides"] == 5


def test_without_an_ftp_there_is_no_line():
    assert _line(ftp=None)["reason"] == hz.FEW_RIDES
    assert hz.zones(_line(), max_hr=MAX_HR, ftp=None).rough


def test_a_corrected_power_meter_counts_at_true_power():
    """The meter read 10 % high; the row and its figures are at true power."""
    raw = {
        ef.STREAM_NP_KEY: 165.0,
        ef.STREAM_AVG_KEY: 158.0,
        ef.HR_COVERAGE_KEY: 1.0,
        ef.HR_SPIKE_SHARE_KEY: 0.0,
        ef.HR_VALID_AVG_KEY: 145.0,
    }
    rows = [
        _row(
            d * 7,
            perf_signals=None,
            hr_quality=raw,
            power_correction={"deviation_pct": 10.0},
        )
        for d in range(6)
    ]
    assert _line(rows)["watts"] == 150


# -- Contradictions fall back -------------------------------------------------


def test_rides_that_contradict_each_other_give_rough_zones():
    rows = [_row(d * 6, 150, 125 if d % 2 else 158) for d in range(8)]
    own = _zones(rows)
    assert (own.source, own.reason) == (hz.MAX_HR, hz.SCATTER)
    assert own.edges == (110, 129, 147, 166)


def test_a_recorded_heart_rate_above_the_stated_maximum_asks_to_check_it():
    high = [_row(5, signals={"max_hr": 196}), _row(12, signals={"max_hr": 193})]
    own = _zones([*RIDES, *high])
    assert (own.source, own.reason) == (hz.MAX_HR, hz.ABOVE_MAX)
    assert "check it" in hz.basis(own)
    # One ride alone may be the strap; the right maximum gives the zones back.
    assert _zones([*RIDES, high[0]]).source == hz.RIDES
    assert _zones([*RIDES, *high], max_hr=196).source == hz.RIDES


@pytest.mark.parametrize(
    "figures",
    [
        {"ftp": 130},  # the easy rides would be above threshold
        {"ftp": 400},
        {"max_hr": 155},  # no heart rate left above an easy ride
        {"max_hr": 225},
        {"resting_hr": 130},
    ],
)
def test_figures_that_cannot_all_be_right_give_rough_zones(figures):
    own = _zones(**figures)
    assert (own.source, own.reason) == (hz.MAX_HR, hz.IMPLAUSIBLE)


def test_an_impossible_heart_rate_without_a_maximum_gives_none():
    rows = [_row(d * 6, 150, 185) for d in range(8)]
    assert _zones(rows, max_hr=None) is None


# -- Steady from ride to ride -------------------------------------------------


def test_one_odd_ride_does_not_move_the_zones():
    line = _line()
    assert _line([_row(0, 150, 160), *RIDES], previous=line) == {**line, "rides": 8}


@pytest.mark.parametrize(("bpm", "then"), [(147, 145), (143, 145), (148, 148)])
def test_zones_move_only_from_three_beats_on(bpm, then):
    rows = [_row(d * 6, 150, bpm) for d in range(8)]
    assert _line(rows, previous=_line())["bpm"] == then


def test_the_zones_follow_when_the_heart_rate_really_moved():
    line = _line()
    fitter = [_row(d, 150, 139) for d in range(0, 40, 4)]
    moved = _line([*fitter, *RIDES], previous=line)
    assert moved["bpm"] == 139


def test_zones_from_rides_stay_until_the_rides_are_gone():
    line = _line()
    later = TODAY + timedelta(days=60)
    held = _line(previous=line, today=later)
    assert (held["watts"], held["bpm"], held["rides"]) == (
        line["watts"],
        line["bpm"],
        4,
    )
    # The same rides would not be enough to begin with.
    assert _line(today=later)["reason"] == hz.FEW_RIDES
    gone = _line(previous=line, today=TODAY + timedelta(days=75))
    assert gone["reason"] == hz.FEW_RIDES


# -- Medication (ai-trainer-ops#184) ------------------------------------------


def test_rides_from_before_the_medication_ended_do_not_count():
    line = hz.medication_noted(_line(), TODAY - timedelta(days=20))
    assert line["offSince"] == "2026-12-12"
    # Said twice: the first day stands.
    assert hz.medication_noted(line, TODAY)["offSince"] == "2026-12-12"
    over = hz.medication_over(hz.with_own_stated(line, True), TODAY)
    assert over == {
        "ridesFrom": "2027-01-01",
        "reason": hz.FEW_RIDES,
        "ownStated": True,
        "ownRead": True,
    }
    assert _line(previous=over)["rides"] == 0


def test_a_misreading_taken_back_the_same_day_keeps_the_zones():
    line = hz.medication_noted(_line(), TODAY)
    assert hz.medication_over(line, TODAY, taken_back=True) == _line()
    later = hz.medication_over(line, TODAY + timedelta(days=1), taken_back=True)
    assert later["ridesFrom"] == "2027-01-02"
    # Flagged before this was kept: nobody knows since when.
    assert "ridesFrom" in hz.medication_over(None, TODAY, taken_back=True)


def test_no_zones_while_a_medication_blunts_the_heart_rate():
    user = SimpleNamespace(
        heart_rate_line=_line(),
        max_heart_rate=MAX_HR,
        current_ftp=FTP,
        resting_heart_rate=55,
        heart_rate_targets_off=True,
    )
    assert hz.for_user(user) is None
    assert hz.for_prompt(user) is None
    assert schemas.HeartRateZonesSchema.from_user(user) is None
    shown = heart_rate_caution.prompt_profile({"heartRateZones": {"zones": "x"}}, True)
    assert "heartRateZones" not in shown


# -- A heart rate the athlete gives themselves --------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "Mein Kardiologe sagt, ich soll nicht über 130 Puls gehen.",
        "My doctor told me to keep my heart rate below 140.",
        "Der Arzt hat mir maximal 125 Schläge erlaubt",
        "Meine Schwelle liegt laut Laktattest bei 168 bpm.",
        "My zone 2 is 125-140 bpm.",
        "Mein GA1 geht bis Puls 138. Was steht morgen an?",
        "Ich will den Puls unter 145 halten.",
        "I want to stay below a heart rate of 145 on easy rides.",
        "Ich darf laut Kardiologin nur bis 130 Puls belasten.",
        "Mein Hausarzt meint max. Puls 135, mehr nicht",
        "Kardio hat gesagt Puls nicht höher als 140",
        "Mein Arzt will kurze Fahrten, z. B. Puls unter 130.",
        "Mein Arzt will es locker, d. h. nur bis 130 Puls.",
        "Mein Arzt sagt u. a. max 130 Puls, inkl. Pausen.",
        "Die Ärztin sagt, ich soll ggf. Pausen machen bzw. unter 125 Puls bleiben.",
        "Ärztin: Puls bitte unter 120 halten",
        "Nach der OP soll ich den Puls nicht über 115 bringen.",
        "Ich darf nur bis Puls 130 trainieren.",
        "Ich darf nur bis 130 Puls, bitte pass den Plan an.",
        "Mein Arzt hat mir ein Pulslimit von 140 gegeben",
        "Pulsobergrenze vom Arzt: 135",
        "Seit meiner Herzmuskelentzündung darf ich nicht über 125 bpm.",
        "In der Reha haben sie mir 105 bis 120 als Trainingspuls gegeben.",
        "Trainingspuls laut Belastungs-EKG 118-128",
        "Mein Puls darf 130 nicht übersteigen, sagt der Arzt.",
        "Mein Arzt sagt, 150 Puls sind zu hoch für mich.",
        "Mein Arzt hat gesagt maximal 130 Puls, passt der Plan dazu?",
        "My cardiologist says max 130 bpm",
        "I'm not allowed to go over 135 bpm",
        "I'm not supposed to exceed a heart rate of 140, can you change my plan?",
        "doctor's orders: HR under 125",
        "The doc capped me at 140 bpm",
        "My physio wants me under 130 bpm for now",
        "After my heart surgery I have to stay under 120 bpm.",
        "My LTHR is 168.",
        "Meine anaerobe Schwelle ist bei Puls 172",
        "Laktattest: LT1 142, LT2 165 Schläge",
        "Meine Pulszonen: GA1 120-140, GA2 140-155",
    ],
)
def test_a_heart_rate_to_train_by_is_recognised(message):
    assert hz.gives_own_heart_rate(message)


@pytest.mark.parametrize(
    "message",
    [
        "",
        "Warum soll ich unter 129 bpm bleiben?",
        "Der Plan sagt unter 129 bpm, das schaffe ich nicht.",
        "Your session says keep HR under 129 bpm, I can't ride that slowly.",
        "Mein Maximalpuls liegt bei 186.",
        "My heart rate was 146 on the climb today.",
        "Mein Puls geht kaum noch über 140.",
        "Ich will 150 W in Zone 2 fahren.",
        "Mein Arzt sagt, ich bin gesund.",
        "My zone 2 is 150-180 W, my heart rate felt fine.",
        "Mein Puls war heute 150, ist das zu hoch?",
        "Mein Arzt hat meinen Ruhepuls gemessen, 48.",
        "Der Arzt hat 130 zu 85 gemessen.",
        "My doctor measured my blood pressure at 135 over 85.",
        "On the climb I hit 178 bpm.",
        "Ich bin 120 km gefahren, Puls im Schnitt 138.",
        "Was ist meine Zone 2 in bpm, 120-140?",
        "Bei 150 Watt habe ich Puls 145.",
        "Soll ich unter 140 bpm bleiben?",
        "Should I stay under 140 bpm tomorrow?",
        "Soll ich zum Arzt, wenn der Puls über 180 geht?",
        "Laut Plan soll ich nur bis 129 Puls fahren, das passt nicht.",
        "Ich bin die ganze Fahrt unter 140 Puls geblieben.",
        "My max HR is 186 according to the lab test.",
        "Laut Arzt ist mein Maximalpuls 180.",
    ],
)
def test_other_words_about_heart_rate_are_not_one(message):
    assert not hz.gives_own_heart_rate(message)


# A chat message is the athlete's, and may be long. The words come close to what the
# patterns look for and miss it, or repeat it.
_LONG = [
    "puls 150 " + "schwelle" * 4000 + "x" + "schwelle " * 2000 + "app",
    "puls 150 app " + "limi" * 8000,
    "puls 150 app " + "grenz" * 8000,
    "app 150 " + "pulsx" * 8000,
    "puls 150 app " + "mediz" * 8000,
    "puls 150 app " + "ich darf " * 4000,
    "puls 150 " + "kann " * 6000 + "ist",
    "puls 150 app " + "max " * 8000,
    "puls 150 app bis " + " " * 20000,
    "puls 150 app" + "." * 20000,
    "puls 150 app" + " 150" * 8000,
    "puls 150 app " + "zonenx" * 6000,
    "nicht über " * 3000 + "puls 150 app",
]


@pytest.mark.parametrize("message", _LONG, ids=range(len(_LONG)))
def test_a_long_message_is_read_in_linear_time(message):
    def seconds(text: str) -> float:
        runs = []
        for _ in range(3):
            start = time.process_time()
            hz.gives_own_heart_rate(text)
            runs.append(time.process_time() - start)
        return min(runs)

    # One pattern for "kann ... nicht" took three seconds here.
    assert seconds(message) < 0.5


@pytest.mark.parametrize("size", [5000, 40000])
def test_a_repeated_part_of_a_word_is_read_in_linear_time(size):
    for pattern in (hz._ZONE, hz._LIMIT, hz._BOUND, hz._BEATS, hz._DOCTOR):
        for part in ("schwelle", "schwell", "zonen", "limi", "grenze", "puls", "arzt"):
            start = time.process_time()
            pattern.search(part * size + "é")
            assert time.process_time() - start < 0.5


@pytest.mark.parametrize(
    "words",
    [
        " " * 20000,
        "(" * 20000,
        "(%" + "max" * 8000,
        "(" + "% max " * 5000,
        "100 " * 5000,
    ],
    ids=range(5),
)
def test_long_words_in_a_plan_are_read_in_linear_time(words):
    start = time.process_time()
    hz.with_class_heart_rate({**DAY, "description": words}, _zones())
    assert time.process_time() - start < 0.5


def test_only_a_bracket_with_a_share_of_the_maximum_goes():
    text = "110–129 bpm  (60-70% of max HR), easy (80% by feel) (max 2 h) (65 % HFmax)."
    day = hz.with_class_heart_rate({**DAY, "description": text}, _zones())
    assert day["description"] == "141–152 bpm, easy (80% by feel) (max 2 h)."


# -- A plan day ---------------------------------------------------------------

DAY = {
    "date": "2027-01-03",
    "workoutType": "endurance",
    "title": "Grundlage",
    "description": "90 min at 130–180 W, strictly within 110–129 bpm (60–70% of max HR).",
    "keyFocusPoints": [
        "Keep your heart rate under 129 bpm",
        "Puls höchstens 129 Schläge",
    ],
    "targetPower": {"low": 130, "high": 180},
    "targetHeartRate": {"low": 110, "high": 129},
}


def test_the_target_and_the_words_get_the_athletes_zone():
    day = hz.with_class_heart_rate(DAY, _zones())
    assert day["targetHeartRate"] == {"low": 141, "high": 152}
    assert day["description"] == "90 min at 130–180 W, strictly within 141–152 bpm."
    assert day["keyFocusPoints"] == [
        "Keep your heart rate under 152 bpm",
        "Puls höchstens 152 Schläge",
    ]
    assert hz.with_class_heart_rate(day, _zones()) is day


def test_a_rough_target_keeps_the_share_it_is():
    day = hz.with_class_heart_rate(
        {**DAY, "targetHeartRate": {"low": 110, "high": 147}}, hz.fixed_zones(MAX_HR)
    )
    assert day == DAY


@pytest.mark.parametrize(
    "description",
    [
        "Warm up below 120 bpm, then ride easy.",
        "Die letzten 10 Minuten mit 150 bis 160 bpm.",
        "First 110–120 bpm, then 125–135 bpm.",
        "Cadence 85–95 rpm at 130–180 W.",
    ],
)
def test_words_about_a_part_of_the_ride_or_something_else_stay(description):
    day = {"workoutType": "endurance", "description": description}
    assert hz.with_class_heart_rate(day, _zones()) is day


def test_sessions_the_zones_do_not_set_are_left_alone():
    own = _zones()
    intervals = {**DAY, "workoutType": "threshold", "intervals": [{"duration": 480}]}
    assert hz.with_class_heart_rate(intervals, own) is intervals
    assert hz.with_class_heart_rate({**DAY, "workoutType": "race"}, own)[
        "targetHeartRate"
    ] == {"low": 110, "high": 129}
    assert hz.with_class_heart_rate(DAY, None) is DAY
    no_max = {**DAY, "workoutType": "tempo"}
    assert hz.with_class_heart_rate(no_max, _zones(max_hr=None)) is no_max
    # None is added to a ride steered by watts alone.
    watts = {"workoutType": "endurance", "description": "Ride 90 min at 130–180 W."}
    assert hz.with_class_heart_rate(watts, own) is watts


# -- What the coach is told ---------------------------------------------------


def _user_row(**fields) -> models.User:
    return models.User(
        **{
            "email": "a@example.com",
            "name": "A",
            "max_heart_rate": MAX_HR,
            "current_ftp": FTP,
            "heart_rate_line": _line(),
            "follows_training_plan": False,
            **fields,
        }
    )


def _profile(**fields) -> dict:
    return schemas.UserProfileSchema.from_user(_user_row(**fields)).model_dump(
        by_alias=True
    )


def test_every_prompt_profile_carries_the_one_set_of_zones():
    shown = _profile()["heartRateZones"]
    assert "zone 2 141–152" in shown["zones"]
    assert "endurance 141–152 bpm" in shown["sessionTargets"]
    assert shown["rough"] is False
    rules = prompts.profile_plan_rules(_profile())
    assert "never work out your own" in rules and "from a doctor" in rules
    assert "are rough" not in rules


def test_the_coach_is_told_when_the_zones_are_rough_and_why():
    profile = _profile(heart_rate_line=None)
    assert "ROUGH" in profile["heartRateZones"]["basis"]
    assert "Say so in plain words" in prompts.profile_plan_rules(profile)


def test_a_runner_gets_no_bike_zones():
    assert _profile(sports=["running"])["heartRateZones"] is None
    assert _profile(sports=["running", "cycling"])["heartRateZones"]
    assert "heartRateZones" not in prompts.profile_plan_rules(
        _profile(sports=["running"])
    )


def test_the_zones_of_an_old_assessment_reach_no_prompt():
    old = {"riderType": "climber", "hrZones": {"zone2": {"low": 1, "high": 2}}}
    assert prompts.prompt_assessment(old) == {"riderType": "climber"}
    text = prompts.generate_plan_user(
        _profile(), "2027-01-01", f"{prompts.prompt_assessment(old)}"
    )
    assert "zone 2 141–152" in text and "hrZones" not in text


@pytest.mark.asyncio
async def test_the_analysis_judges_rides_by_the_same_zones(monkeypatch):
    asked = []

    async def chat(_provider, _system, user_msg, **_kwargs):
        asked.append(user_msg)
        return json.dumps({"riderType": "climber", "notes": "ok"})

    monkeypatch.setattr(ai_service, "_chat", chat)
    ride = {"id": 1, "name": "x", "sport_type": "Ride", "moving_time": 3600}
    run = {**ride, "sport_type": "Run"}
    own = _zones()

    result = await ai_service.analyse_strava_activities(
        [ride], max_heart_rate=MAX_HR, hr_zones=own
    )
    await ai_service.analyse_strava_activities([ride], max_heart_rate=MAX_HR)
    await ai_service.analyse_strava_activities([run], max_heart_rate=MAX_HR)
    await ai_service.analyse_fit_activity("cycling", 60, 150, 145, hr_zones=own)

    assert result["hrZones"] == own.as_dict()
    assert "zone 2 141–152" in asked[0] and "say they are rough" not in asked[0]
    assert "zone 2 110–129" in asked[1] and "say they are rough" in asked[1]
    assert "HR training zones" not in asked[2]
    assert "zone 2 141–152" in asked[3]


# -- Stored, and carried to the plan ------------------------------------------


async def _seed(db, *, rides=RIDES, **fields) -> models.User:
    user = await db.scalar(select(models.User))
    values = {"max_heart_rate": MAX_HR, "current_ftp": FTP, "is_onboarded": True}
    for key, value in {**values, **fields}.items():
        setattr(user, key, value)
    shift = app_today() - TODAY
    for i, ride in enumerate(rides):
        on = date.fromisoformat(ride.activity_date) + shift
        db.add(
            models.RideMetric(
                user_id=user.id,
                strava_activity_id=i + 1,
                **{**vars(ride), "activity_date": on.isoformat()},
            )
        )
    await db.flush()
    return user


def _ahead(offset: int, **fields) -> dict:
    on = (app_today() + timedelta(days=offset)).isoformat()
    return {**DAY, "sport": "cycling", "durationMinutes": 90, "date": on, **fields}


@pytest.mark.asyncio
async def test_the_coming_sessions_follow_the_zones(client, auth_headers):
    async with TestSessionLocal() as db:
        user = await _seed(db)
        plan = [
            _ahead(0),
            _ahead(2, source="generate"),
            _ahead(3, source="user"),
            _ahead(4, completed=True),
            _ahead(5, sport="running", targetPower=None),
        ]
        await crud.upsert_training_plan(db, user.id, plan)
        changed = await service.refresh(db, user)
        again = await service.refresh(db, user)
        await db.commit()
        sources = (await db.scalars(select(models.PlanDayHistory.source))).all()

    assert user.heart_rate_line["bpm"] == 145
    bpm = [day.get("targetHeartRate") for day in changed]
    theirs, old = {"low": 141, "high": 152}, {"low": 110, "high": 129}
    assert bpm == [old, theirs, old, old, old]
    assert again is None
    assert set(sources) == {"heart_rate_zones"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("generate", 141),
        ("nightly_maintenance", 141),
        ("coach_chat", 110),
        ("user_edit", 110),
    ],
)
async def test_the_plans_writers_get_the_zones_and_the_athletes_words_stand(
    client, auth_headers, source, expected
):
    async with TestSessionLocal() as db:
        user = await _seed(db, heart_rate_line=_line())
        result = await plan_pipeline.commit_plan(
            db, user, [_ahead(2)], base_plan=[], source=source
        )
    assert result.plan[0]["targetHeartRate"]["low"] == expected


@pytest.mark.asyncio
async def test_a_doctors_limit_from_before_is_never_written_over(client, auth_headers):
    async with TestSessionLocal() as db:
        user = await _seed(db)
        await crud.create_chat_message(
            db,
            user.id,
            role="user",
            content="Mein Arzt sagt, der Puls soll nicht über 129 gehen.",
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        await crud.upsert_training_plan(db, user.id, [_ahead(2, source="generate")])
        assert await service.refresh(db, user) is None
        result = await plan_pipeline.commit_plan(
            db, user, [_ahead(3)], base_plan=[], source="generate"
        )
        shown = schemas.HeartRateZonesSchema.from_user(user)
        profile = schemas.UserProfileSchema.from_user(user).model_dump(by_alias=True)
    assert result.plan[-1]["targetHeartRate"] == {"low": 110, "high": 129}
    assert shown.own_stated and shown.source == "rides"
    assert "come first" in profile["heartRateZones"]["basis"]


@pytest.mark.asyncio
@pytest.mark.parametrize("medication_after", [False, True])
async def test_figures_taken_back_stay_away_though_the_old_message_is_there(
    client, auth_headers, medication_after
):
    """Read from an old message, they have no chip; Settings takes them back, and
    the message must not bring them back at the next refresh."""
    async with TestSessionLocal() as db:
        user = await _seed(db)
        await crud.create_chat_message(
            db,
            user.id,
            role="user",
            content="Mein Arzt sagt, der Puls soll nicht über 129 gehen.",
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        await service.refresh(db, user)
        assert hz.own_stated(user.heart_rate_line)
        await db.commit()

    url = "/api/v1/users/me/states/own-heart-rate"
    assert (await client.delete(url, headers=auth_headers)).status_code == 200
    me = (await client.get("/api/v1/users/me", headers=auth_headers)).json()
    assert me["heartRateZones"]["ownStated"] is False

    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        if medication_after:
            noted = hz.medication_noted(
                user.heart_rate_line, app_today() - timedelta(days=9)
            )
            user.heart_rate_line = hz.medication_over(noted, app_today())
        await crud.upsert_training_plan(db, user.id, [_ahead(2, source="generate")])
        plan = await service.refresh(db, user)
        assert not hz.own_stated(user.heart_rate_line)
        assert hz.own_read(user.heart_rate_line)
        assert hz.sets_targets(user)
        # The old rides do not count after a medication: rough zones, as stored.
        if not medication_after:
            assert plan[0]["targetHeartRate"] == {"low": 141, "high": 152}


@pytest.mark.asyncio
async def test_a_heart_rate_given_in_the_chat_shows_a_chip_once(
    client, auth_headers, mock_ai_service
):
    async def chips(question):
        answer = await client.post(
            ASK, headers=auth_headers, json={"question": question}
        )
        return [
            c["label"]
            for c in answer.json()["capturedStates"] or []
            if c["id"] == "own-heart-rate"
        ]

    own = "My doctor told me to keep my heart rate below 140."
    assert await chips(own) == [
        "Your own heart-rate figures come first: the app sets none of its own"
    ]
    assert await chips(own) == []
    removed = await client.delete(
        "/api/v1/users/me/states/own-heart-rate", headers=auth_headers
    )
    assert removed.status_code == 200
    async with TestSessionLocal() as db:
        user = await db.scalar(select(models.User))
        assert hz.sets_targets(user) and hz.own_read(user.heart_rate_line)


@pytest.mark.asyncio
async def test_the_medication_ends_and_old_rides_stop_counting(
    client, auth_headers, mock_ai_service
):
    async def line():
        async with TestSessionLocal() as db:
            return await db.scalar(select(models.User.heart_rate_line))

    url = "/api/v1/users/me/states/heart-rate-caution"
    async with TestSessionLocal() as db:
        await _seed(db, heart_rate_line=_line())
        await db.commit()
    await client.post(
        ASK, headers=auth_headers, json={"question": "Ich nehme Betablocker."}
    )
    assert "offSince" in await line()
    await client.delete(url, headers=auth_headers)
    assert (await line()) == _line()

    await client.post(
        ASK, headers=auth_headers, json={"question": "Ich nehme Betablocker."}
    )
    await client.post(
        ASK,
        headers=auth_headers,
        json={"question": "Ich nehme keine Betablocker mehr."},
    )
    over = await line()
    assert over["ridesFrom"] == app_today().isoformat() and "watts" not in over
    # The button under the old reply, pressed after that, changes nothing.
    await client.delete(url, headers=auth_headers)
    assert await line() == over


@pytest.mark.asyncio
async def test_nothing_is_read_while_heart_rate_is_off(client, auth_headers):
    async with TestSessionLocal() as db:
        user = await _seed(db, heart_rate_targets_off=True)
        assert await service.refresh(db, user) is None
        assert user.heart_rate_line is None


@pytest.mark.asyncio
async def test_a_failed_read_costs_nothing_else(client, auth_headers, monkeypatch):
    async def broken(*_args, **_kwargs):
        raise RuntimeError("no")

    async with TestSessionLocal() as db:
        user = await _seed(db, heart_rate_line=_line())
        monkeypatch.setattr(crud, "get_ride_metrics_history", broken)
        assert await service.refresh(db, user) is None
        assert user.heart_rate_line == _line()


@pytest.mark.asyncio
async def test_a_new_plan_is_written_to_the_zones_of_the_rides(
    client, auth_headers, mock_ai_service
):
    async with TestSessionLocal() as db:
        await _seed(db)
        await db.commit()
    mock_ai_service["generate_training_plan"].return_value = [_ahead(1), _ahead(2)]

    answer = await client.post(
        "/api/v1/ai/generate-plan", headers=auth_headers, json={}
    )
    me = (await client.get("/api/v1/users/me", headers=auth_headers)).json()

    assert answer.status_code == 200
    profile = mock_ai_service["generate_training_plan"].await_args.args[0]
    assert profile["heartRateZones"]["rough"] is False
    async with TestSessionLocal() as db:
        plan = (await db.scalar(select(models.TrainingPlan))).plan
    zone = me["heartRateZones"]["zones"][1]
    rides = [d["targetHeartRate"] for d in plan if d.get("targetHeartRate")]
    assert rides and all(target == zone for target in rides)
    assert me["heartRateZones"]["source"] == "rides"
    assert me["heartRateZones"]["ridesNeeded"] == hz.MIN_RIDES


@pytest.mark.asyncio
async def test_the_nightly_run_brings_the_sessions_to_the_zones(
    client, auth_headers, mock_ai_service, monkeypatch
):
    async def no(*_args, **_kwargs):
        return False

    monkeypatch.setattr(plan_maintenance, "rebuild_if_inputs_changed", no)
    async with TestSessionLocal() as db:
        user = await _seed(db)
        days = [_ahead(offset) for offset in range(1, 15)]
        await crud.upsert_training_plan(db, user.id, days)
        await db.commit()
        assert await plan_maintenance.maintain_user_training_plan(
            db, user, timezone_name="UTC"
        )
        await db.commit()
    async with TestSessionLocal() as db:
        plan = (await db.scalar(select(models.TrainingPlan))).plan
    bpm = [day["targetHeartRate"]["low"] for day in plan if day.get("targetHeartRate")]
    assert bpm and set(bpm) == {141}


@pytest.mark.asyncio
async def test_the_analysis_route_reads_the_rides_first(
    client, auth_headers, mock_ai_service
):
    async with TestSessionLocal() as db:
        await _seed(db)
        await db.commit()
    ride = {
        "id": 99,
        "name": "Ride",
        "type": "Ride",
        "distance": 40000,
        "movingTime": 5400,
        "elapsedTime": 5400,
        "totalElevationGain": 200,
        "startDate": "2026-12-30T08:00:00Z",
    }
    answer = await client.post(
        "/api/v1/ai/analyse-activities",
        headers=auth_headers,
        json={"activities": [ride], "maxHeartRate": MAX_HR, "currentFtp": FTP},
    )
    assert answer.status_code == 200
    kwargs = mock_ai_service["analyse_strava_activities"].await_args.kwargs
    assert kwargs["hr_zones"].source == hz.RIDES


# -- The migration ------------------------------------------------------------


def test_the_migration_adds_the_column_once_and_takes_it_back():
    path = (
        Path(__file__).parent.parent
        / "alembic/versions/20270101_000001_heart_rate_line.py"
    )
    spec = importlib.util.spec_from_file_location("heart_rate_line", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY)"))

        def run(step) -> set[str]:
            with Operations.context(MigrationContext.configure(connection)):
                getattr(migration, step)()
            return {c["name"] for c in sa.inspect(connection).get_columns("users")}

        assert "heart_rate_line" in run("upgrade")
        assert "heart_rate_line" in run("upgrade")
        assert "heart_rate_line" not in run("downgrade")
        assert "heart_rate_line" not in run("downgrade")
