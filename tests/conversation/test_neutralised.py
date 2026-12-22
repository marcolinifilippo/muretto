"""A stop behind a safety car, and rain that comes after the flag."""

from __future__ import annotations

import dataclasses

import pytest

from muretto.conversation.decisions import compare
from muretto.conversation.evals import scenario
from muretto.conversation.strategy_view import strategy_lines
from muretto.conversation.tools import DEFAULT_TOOLS
from muretto.core.catalog import Catalog
from muretto.core.types import (
    ForecastSample,
    SafetyCarStatus,
    Stint,
    VisualCompound,
    Weather,
)
from muretto.engineer import talk
from muretto.strategy.pitloss import pit_loss_s


def with_session(state, **changes):
    return dataclasses.replace(state, session=dataclasses.replace(state.session, **changes))


@pytest.mark.parametrize(
    ("status", "flag"),
    [(SafetyCarStatus.FULL, "safety car"), (SafetyCarStatus.VIRTUAL, "virtual safety car")],
)
def test_a_stop_now_behind_a_safety_car_costs_less_and_has_a_verdict(status, flag):
    green = scenario("sample")
    state = with_session(green, safety_car=status)
    under_green, now = compare(green, {}), compare(state, {})
    assert "neutralisation_now" not in under_green
    assert now["pit_loss_s"] < under_green["pit_loss_s"]
    neutral = now["neutralisation_now"]
    assert neutral["flag"] == flag
    assert neutral["pit_loss_under_green_s"] == round(under_green["pit_loss_s"])
    assert "estimate" in neutral["pit_loss_is"]
    assert neutral["verdict"].startswith(("box now", "stay out"))
    assert any("Neutralised" in line for line in strategy_lines(state))


def weather_tool(state):
    tool = next(t for t in DEFAULT_TOOLS if t.name == "weather")
    return tool.run(state, {})


def rain_in(minutes):
    return (ForecastSample(minutes_ahead=minutes, weather=Weather.LIGHT_RAIN),)


def test_rain_after_the_finish_is_said_to_be_after_it():
    state = scenario("sample")
    late = weather_tool(with_session(state, forecast=rain_in(120)))
    soon = weather_tool(with_session(state, forecast=rain_in(5)))
    assert late["rain_arrives_after_the_finish"] is True
    assert soon["rain_arrives_after_the_finish"] is False
    text = talk.briefing(
        with_session(state, forecast=rain_in(120)), (), Catalog.load(), "it", max_words=200
    ).text
    assert "dopo la fine" in text


def test_the_neutralised_estimate_stays_between_nothing_and_a_green_stop():
    for track in (5, 27, 30, None):
        green = pit_loss_s(track)
        for status in (SafetyCarStatus.FULL, SafetyCarStatus.VIRTUAL):
            assert 0.6 * green < pit_loss_s(track, status) < green


def test_the_first_laps_are_not_called_a_stop_just_made():
    state = scenario("sample")
    player = dataclasses.replace(
        state.player,
        current_lap=2,
        stints=(Stint(compound_visual=VisualCompound.MEDIUM, start_lap=1),),
    )
    cars = tuple(player if c.index == player.index else c for c in state.cars)
    state = with_session(
        dataclasses.replace(state, player=player, cars=cars), safety_car=SafetyCarStatus.FULL
    )
    verdict = compare(state, {})["neutralisation_now"]["verdict"]
    assert "just started" in verdict


def test_behind_a_safety_car_no_green_seconds_are_given_for_the_alternative():
    green = scenario("sample")
    state = with_session(green, safety_car=SafetyCarStatus.VIRTUAL)
    assert "seconds_lost_vs_plan" in compare(green, {"compound": "hard"})["alternative"]
    assert "seconds_lost_vs_plan" not in compare(state, {"compound": "hard"})["alternative"]


def test_my_own_damage_is_in_what_is_known_of_me():
    tool = next(t for t in DEFAULT_TOOLS if t.name == "driver")
    mine = tool.run(scenario("sample"), {"who": "me"})["cars"][0]
    assert "damage_pct" in mine
