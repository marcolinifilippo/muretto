import dataclasses

from muretto.conversation.brief import build_brief
from muretto.conversation.module import build_messages
from muretto.conversation.strategy_view import strategy_lines
from muretto.core.testing import sample_race_state
from muretto.core.types import Weather


def test_plan_lines_from_the_rules():
    lines = strategy_lines(sample_race_state())
    assert lines[0].startswith("Pit plan (computed by the rules")
    assert "box end of lap" in lines[0]
    assert any("pit stop costs" in line for line in lines)


def test_no_plan_in_the_rain():
    state = sample_race_state()
    session = dataclasses.replace(state.session, weather_now=Weather.HEAVY_RAIN)
    (line,) = strategy_lines(dataclasses.replace(state, session=session))
    assert "no plan" in line or "none yet" in line
    assert "raining" in line and "Strategy" not in line


def test_no_plan_without_wear():
    state = sample_race_state()
    player = dataclasses.replace(state.player, wear_pct=None)
    (line,) = strategy_lines(dataclasses.replace(state, player=player))
    assert "none yet" in line and "wear is not known" in line


def test_brief_and_prompt_carry_the_plan():
    state = sample_race_state()
    assert "Pit plan (computed" in build_brief(state, strategy=strategy_lines(state))
    system = build_messages("it", state, [], [], "posso mettere le hard?")[0]["content"]
    assert "Pit plan (computed" in system and "riga" not in system.split("Race data:")[0]


def test_compound_comparison_line():
    lines = strategy_lines(sample_race_state())
    compare = [line for line in lines if line.startswith("Compound at the next stop")]
    assert compare and "(the plan)" in compare[0]
    assert "+" in compare[0] and "s" in compare[0]
