import dataclasses

from muretto.conversation.decisions import compare
from muretto.conversation.evals import scenario


def test_the_plan_and_the_alternative_with_seconds_and_wear():
    result = compare(scenario("sample"), {"compound": "hard"})
    assert result["plan"]["stops"] == [{"end_of_lap": 12, "compound": "soft"}]
    alternative = result["alternative"]
    assert alternative["feasible"] and alternative["seconds_lost_vs_plan"] > 0
    assert alternative["finish_wear_pct"] < result["plan"]["finish_wear_pct"]
    assert alternative["stops"][0]["compound"] == "hard"


def test_a_stop_now_says_where_the_driver_rejoins_and_who_is_ahead_and_behind():
    result = compare(scenario("sample"), {"stop_end_of_lap": 12})
    assert result["if_stop_now"]["rejoin_position"] > 6
    assert result["car_ahead"]["name"] == "Russell" and result["car_ahead"]["gap_s"] == 1.8
    assert result["car_behind"]["name"] == "Antonelli"
    assert result["pit_loss_s"] > 0


def test_going_to_the_flag_without_a_stop_after_the_stop_has_a_wear_figure():
    result = compare(scenario("after_stop"), {"stops": 0})
    assert result["alternative"]["feasible"] and result["alternative"]["stops"] == []
    assert 0 < result["alternative"]["finish_wear_pct"] < result["wear_limit_pct"]


def test_an_alternative_the_rules_cannot_make_says_why():
    result = compare(scenario("sample"), {"stops": 0})
    alternative = result["alternative"]
    assert alternative["feasible"] is False
    assert "two different" in alternative["why"]  # one compound used so far


def test_without_a_plan_it_says_why_and_still_gives_the_gaps():
    result = compare(scenario("no_plan"), {"compound": "hard"})
    assert "plan" not in result and "no plan" in result["note"]
    assert result["car_ahead"] is not None


def test_a_wrong_compound_is_ignored_not_guessed():
    state = scenario("sample")
    assert "alternative" not in compare(state, {"compound": "purple"})
    assert "alternative" not in compare(dataclasses.replace(state), {})


def test_the_game_strategy_sits_next_to_the_plan_of_the_rules():
    from muretto.conversation.decisions import game_strategy

    result = game_strategy(scenario("game_window"))
    assert result["game_pit_window"] == {"ideal_lap": 10, "latest_lap": 14, "rejoin_position": 10}
    compounds = {entry["compound"]: entry for entry in result["recommended_sets"]}
    assert set(compounds) == {"hard", "medium"}  # the soft set is not recommended
    assert compounds["hard"]["sets"] == 2 and compounds["hard"]["usable_laps"] == 27
    assert result["muretto_plan"]["end_of_lap"] == 12  # the plan of the rules stops at lap 12
    assert result["comparison"] == {
        "muretto_stop_minus_game_ideal_laps": 2,
        "muretto_stop_inside_game_window": True,
    }


def test_no_game_window_is_said_not_guessed():
    from muretto.conversation.decisions import game_strategy

    result = game_strategy(scenario("sample"))
    assert result["game_pit_window"] is None and "no pit window" in result["note"]
    assert result["recommended_sets"] is None and "comparison" not in result


def test_the_game_window_is_in_the_comparison_of_options():
    result = compare(scenario("game_window"), {"compound": "hard"})
    assert result["game_pit_window"] == {"ideal_lap": 10, "latest_lap": 14}
