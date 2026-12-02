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
