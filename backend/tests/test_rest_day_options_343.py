"""A rest day's options, put next to the athlete's goal (ai-trainer-ops#343 (a)).

Asked on a rest day what to do, the coach weighed the legs only and never named
the goal, though the goal was in the prompt. The chat now carries a computed
line on a rest day: the options and the goal they are weighed against.
"""

from services.prompts import ask_trainer_system_sections, rest_day_options_section

TODAY = "2026-12-02"
REST = {"date": TODAY, "workoutType": "rest", "title": "Rest day", "durationMinutes": 0}
RACE = {
    "trainingGoal": "race",
    "raceDate": "2027-02-10",
    "raceDescription": "Alpencross, 6 Etappen",
}


def test_a_rest_day_lists_the_options_against_the_race_ahead():
    section = rest_day_options_section(TODAY, [REST], RACE)
    assert "Today is a rest day in the plan." in section
    assert "Alpencross, 6 Etappen" in section and "2027-02-10" in section
    for option in (
        "full rest",
        "core and upper-body strength",
        "mobility",
        "easy spin",
    ):
        assert option in section
    assert "not against leg fatigue alone" in section


def test_the_stated_objective_comes_before_the_race():
    motivation = {"primary_objective": "Die Alpen ohne Schieben fahren"}
    section = rest_day_options_section(TODAY, [REST], RACE, motivation)
    assert "Die Alpen ohne Schieben fahren" in section
    assert "Alpencross" not in section


def test_a_race_that_is_over_gives_way_to_the_profile_goal():
    raced = {**RACE, "raceDate": "2026-09-01", "trainingGoal": "general_fitness"}
    section = rest_day_options_section(TODAY, [REST], raced)
    assert "Alpencross" not in section
    assert "general_fitness" in section


def test_without_a_goal_the_options_are_weighed_against_the_week():
    section = rest_day_options_section(TODAY, [REST], {})
    assert "against the week ahead" in section


def test_a_day_with_a_session_or_already_ridden_has_no_options():
    ride = {**REST, "workoutType": "endurance", "durationMinutes": 90}
    assert rest_day_options_section(TODAY, [ride], RACE) == ""
    ridden = {**REST, "actualDurationMinutes": 30}
    assert rest_day_options_section(TODAY, [ridden], RACE) == ""
    tomorrow = {**REST, "date": "2026-12-03"}
    assert rest_day_options_section(TODAY, [tomorrow], RACE) == ""


def test_a_day_without_a_type_but_no_minutes_is_a_rest_day():
    assert rest_day_options_section(TODAY, [{"date": TODAY}], RACE) != ""


def test_a_session_type_without_minutes_is_no_rest_day():
    unfilled = {"date": TODAY, "workoutType": "endurance", "durationMinutes": 0}
    assert rest_day_options_section(TODAY, [unfilled], RACE) == ""
    assert rest_day_options_section(TODAY, [{**REST, "workoutType": "Ruhetag"}], RACE)


def test_a_past_race_and_no_goal_leave_the_week():
    raced = {"raceDate": "2026-09-01", "raceDescription": "Alpencross"}
    assert "against the week ahead" in rest_day_options_section(TODAY, [REST], raced)


def test_a_race_with_only_a_date_is_named_the_race():
    section = rest_day_options_section(TODAY, [REST], {"raceDate": "2027-02-10"})
    assert "their goal (the race on 2027-02-10)" in section


def test_the_athletes_words_are_marked_as_data():
    section = rest_day_options_section(TODAY, [REST], RACE)
    assert "«Alpencross, 6 Etappen»" in section


def test_the_chat_prompt_carries_it_next_to_the_plan():
    sections = ask_trainer_system_sections(
        RACE, TODAY, [], [REST], "", "", "", "", motivation_model=None
    )
    names = list(sections)
    assert sections["rest-day-options"].startswith("\n\nToday is a rest day")
    assert names.index("rest-day-options") == names.index("plan-commitments") + 1
