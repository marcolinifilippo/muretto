from dataclasses import replace

import pytest

from muretto.conversation.local import answer, render_answer
from muretto.core.catalog import Catalog
from muretto.core.testing import sample_race_state
from muretto.core.types import SafetyCarStatus


@pytest.fixture(scope="module")
def catalog():
    return Catalog.load()


def with_player(**fields):
    state = sample_race_state()
    return replace(state, player=replace(state.player, **fields))


def kind(question, state):
    found = answer(question, state)
    return found.type if found is not None else None


def test_laps_done_and_to_go(catalog):
    found = answer("quanti giri mancano?", sample_race_state())
    assert found.data == {"lap": 12, "total": 27, "done": 11, "left": 16}
    assert render_answer(catalog, found, "it")


def test_laps_unknown_is_said_missing():
    assert kind("quanti giri?", with_player(current_lap=None)) == "conversation.no_data"


def test_sectors_missing_without_history():
    state = replace(sample_race_state(), lap_history=())
    assert kind("qual è il mio settore più veloce", state) == "conversation.no_data"


def test_sector_of_a_named_driver_needs_a_finished_sector():
    state = sample_race_state()
    name = state.car_ahead.driver_name.split()[-1]
    assert kind(f"quanto ha fatto {name} nel primo settore", state) == "conversation.sector_rival"
    mine = with_player(sector_times_ms=())
    assert kind(f"quanto ha fatto {name} nel primo settore", mine) == "conversation.no_data"


def test_fastest_lap_without_times():
    state = sample_race_state()
    cars = tuple(replace(c, best_lap_ms=None) for c in state.cars)
    assert kind("chi ha il giro più veloce", replace(state, cars=cars)) == "conversation.no_data"


def test_wing_intact_and_damaged():
    zero = dict(
        front_left_wing_damage_pct=0.0,
        front_right_wing_damage_pct=0.0,
        rear_wing_damage_pct=0.0,
        floor_damage_pct=0.0,
        engine_damage_pct=0.0,
        gearbox_damage_pct=0.0,
    )
    assert kind("com'è l'ala?", with_player(**zero)) == "conversation.damage_wings_ok"
    assert kind("ho danni?", with_player(**zero)) == "conversation.damage_none"
    hurt = {**zero, "front_left_wing_damage_pct": 57.0, "engine_damage_pct": 2.0}
    assert kind("ho danni?", with_player(**hurt)) == "conversation.damage_report"
    unknown = {**zero, "floor_damage_pct": None}
    assert kind("ho danni?", with_player(**unknown)) == "conversation.no_data"


def test_changing_tyres_is_not_a_damage_question():
    assert kind("conviene cambiare l'ala?", sample_race_state()) is None
    assert kind("quando cambio le gomme", sample_race_state()) != "conversation.damage_report"


def test_tyre_life_prefers_the_game_figure():
    from muretto.core.types import TyreSet

    sets = (TyreSet(fitted=True, life_left_laps=9),)
    found = answer("quanti giri durano le gomme?", with_player(tyre_sets=sets))
    assert found.type == "conversation.tyre_life_game" and found.data["laps"] == 9


def test_tyre_life_over_the_limit_and_unknown():
    state = sample_race_state()
    worn = replace(state.player.wear_pct, front_left=80.0)
    assert (
        kind("quanto durano le gomme", with_player(wear_pct=worn)) == "conversation.tyre_life_over"
    )
    assert kind("quanto durano le gomme", with_player(wear_pct=None)) == "conversation.no_data"


def test_stop_question_under_the_safety_car(catalog):
    state = sample_race_state()
    state = replace(state, session=replace(state.session, safety_car=SafetyCarStatus.FULL))
    found = answer("ci fermiamo ora che c'è la safety?", state)
    assert found.type.startswith("conversation.sc_stop_") and found.then
    text = render_answer(catalog, found, "it")
    assert "P" in text and "stima" in text.lower()


def test_no_stop_advice_on_green():
    found = answer("ci fermiamo ora che c'è la safety?", sample_race_state())
    assert found is None or not found.type.startswith("conversation.sc_stop")


def test_no_plan_says_why_without_naming_the_brief(catalog):
    state = sample_race_state()
    state = replace(state, session=replace(state.session, weather_now=state.session.weather_now))
    player = replace(state.player, wear_pct=None)
    found = answer("qual è la strategia?", replace(state, player=player))
    assert found.type == "conversation.no_plan"
    text = render_answer(catalog, found, "it")
    assert "riassunto" not in text and "riga" not in text and "Strategy" not in text


def test_engine_and_gearbox_are_called_wear_not_damage(catalog):
    state = with_player(
        front_left_wing_damage_pct=97.0,
        front_right_wing_damage_pct=0.0,
        rear_wing_damage_pct=0.0,
        floor_damage_pct=0.0,
        engine_damage_pct=61.0,
        gearbox_damage_pct=38.0,
    )
    text = render_answer(catalog, answer("ho danni?", state), "it")
    assert "Usura del motore 61" in text and "cambio 38" in text
    assert "motore 61, cambio 38" not in text
