from dataclasses import replace

import pytest

from muretto.core.catalog import Catalog
from muretto.core.testing import sample_race_state
from muretto.core.types import (
    ForecastSample,
    SessionType,
    Stint,
    VisualCompound,
    Weather,
)
from muretto.engineer import talk
from muretto.engineer.losses import CornerLoss
from muretto.strategy.options import PlanOption

CATALOG = Catalog.load()
WORST = (CornerLoss("5", 0.31, 4), CornerLoss("11", 0.2, 4), CornerLoss("14", 0.1, 4))


def with_session(state, **changes):
    return replace(state, session=replace(state.session, **changes))


def with_player(state, **changes):
    player = replace(state.player, **changes)
    cars = tuple(player if c.index == player.index else c for c in state.cars)
    return replace(state, player=player, cars=cars)


def race_start():
    state = with_session(
        sample_race_state(),
        session_type=SessionType.RACE,
        weather_now=Weather.CLEAR,
        track_temp_c=31.4,
        pit_window_ideal_lap=10,
        pit_window_latest_lap=14,
        forecast=(),
    )
    return with_player(state, grid_position=6, compound_visual=VisualCompound.MEDIUM, current_lap=1)


@pytest.mark.parametrize("lang", ["it", "en"])
def test_a_race_briefing_has_the_corners_the_start_the_tyres_the_window_and_the_weather(lang):
    said = talk.briefing(race_start(), WORST, CATALOG, lang)
    assert said.dropped == ()
    for expected in ("5", "11", "14", "6", "10", "14", "31"):
        assert expected in said.text
    assert [piece.key for piece in said.pieces] == [
        "briefing.corners_3",
        "briefing.grid",
        "briefing.tyres",
        "briefing.window",
        "briefing.weather",
    ]
    assert said.facts["worst_corners"][0] == {
        "corner": "5",
        "average_loss_s": 0.31,
        "laps_measured": 4,
    }
    assert said.facts["game_pit_window"] == {"ideal_lap": 10, "latest_lap": 14}


def test_the_briefing_is_short_enough_for_twenty_seconds():
    said = talk.briefing(race_start(), WORST, CATALOG, "it")
    assert len(said.text.split()) <= talk.BRIEFING_MAX_WORDS


def test_too_long_a_briefing_drops_the_last_pieces_not_the_first():
    plan = PlanOption((14, 30), (VisualCompound.HARD, VisualCompound.SOFT), 0.0)
    state = with_session(
        race_start(),
        forecast=(ForecastSample(minutes_ahead=10, weather=Weather.LIGHT_RAIN),),
    )
    said = talk.briefing(state, WORST, CATALOG, "it", plan=plan, max_words=30)
    assert len(said.text.split()) <= 30
    assert said.dropped  # something was left out
    assert said.pieces[0].key == "briefing.corners_3"  # the most useful thing stays
    assert "briefing.rain" in said.dropped  # and the last things go first


def test_without_history_there_are_no_corners_and_nothing_is_made_up():
    said = talk.briefing(race_start(), (), CATALOG, "it")
    assert "curva" not in said.text and said.facts["worst_corners"] == []
    assert said.pieces[0].key == "briefing.grid"


def test_a_qualifying_briefing_says_the_time_left_and_nothing_about_a_start():
    state = with_session(
        race_start(),
        session_type=SessionType.QUALIFYING,
        time_left_s=900.0,
        pit_window_ideal_lap=None,
    )
    said = talk.briefing(state, WORST[:1], CATALOG, "it")
    keys = [piece.key for piece in said.pieces]
    assert keys[:2] == ["briefing.corners_1", "briefing.time_left"]
    assert "briefing.grid" not in keys and "briefing.tyres" not in keys
    assert "15 minuti" in said.text


def test_rain_in_the_forecast_is_said():
    state = with_session(
        race_start(), forecast=(ForecastSample(minutes_ahead=12, weather=Weather.LIGHT_RAIN),)
    )
    said = talk.briefing(state, (), CATALOG, "it")
    assert "12 minuti" in said.text and said.facts["first_rain_in_minutes"] == 12


def test_the_plan_of_the_rules_is_said_with_its_laps_and_tyres():
    plan = PlanOption((14,), (VisualCompound.HARD,), 0.0)
    said = talk.briefing(race_start(), (), CATALOG, "it", plan=plan)
    assert "una sosta al giro 14 per le dure" in said.text
    assert said.facts["plan"] == {"stop_laps": [14], "compounds": ["hard"]}


def finished_race():
    state = with_session(sample_race_state(player_position=4), session_type=SessionType.RACE)
    stints = (
        Stint(compound_visual=VisualCompound.MEDIUM, start_lap=1, end_lap=13),
        Stint(compound_visual=VisualCompound.HARD, start_lap=14, end_lap=27),
    )
    return with_player(
        state, grid_position=6, best_lap_ms=82_900, stints=stints, pit_stops=1, current_lap=27
    )


def test_a_race_debrief_has_the_result_the_best_lap_the_corners_the_tyres_and_the_stops():
    state = finished_race()
    best = min(c.best_lap_ms for c in state.cars if c.best_lap_ms)
    said = talk.debrief(state, WORST, CATALOG, "it")
    keys = [piece.key for piece in said.pieces]
    assert keys[0] == "debrief.race_from_grid"
    assert "debrief.corners_3" in keys and "debrief.tyres_2" in keys and "debrief.stops_1" in keys
    assert "posizione 4" in said.text and "dalla 6" in said.text
    assert "13 giri con le medie" in said.text and "14 con le dure" in said.text
    assert said.facts["pit_stops"] == 1 and said.facts["position"] == 4
    if best < 82_900:
        assert said.facts["gap_to_fastest_s"] == round((82_900 - best) / 1000, 3)
    assert len(said.text.split()) <= talk.DEBRIEF_MAX_WORDS


def test_the_fastest_lap_of_the_session_is_said_so():
    state = finished_race()
    state = with_player(state, best_lap_ms=1)
    said = talk.debrief(state, (), CATALOG, "it")
    assert "il più veloce di tutti" in said.text


def test_a_qualifying_debrief_has_no_tyres_and_no_stops():
    state = with_session(finished_race(), session_type=SessionType.QUALIFYING)
    said = talk.debrief(state, (), CATALOG, "en")
    assert not any(
        k.startswith(("debrief.tyres", "debrief.stops")) for k in (p.key for p in said.pieces)
    )
    assert "finished the session in position 4" in said.text


def test_missing_data_leaves_the_piece_out():
    state = with_player(finished_race(), position=None, best_lap_ms=None, stints=(), pit_stops=None)
    state = replace(state, cars=tuple(replace(c, best_lap_ms=None) for c in state.cars))
    assert talk.debrief(state, (), CATALOG, "it").text == ""


def test_the_shipped_catalog_has_every_piece_in_both_languages():
    assert CATALOG.check_languages() == []
    for lang in ("it", "en"):
        for key in ("briefing.session", "debrief.session", "briefing.grid", "debrief.stops_n"):
            assert key in CATALOG.types(lang)


def test_the_stint_still_running_at_the_flag_counts_to_the_last_lap():
    state = finished_race()
    running = (
        Stint(compound_visual=VisualCompound.MEDIUM, start_lap=1, end_lap=13),
        Stint(compound_visual=VisualCompound.HARD, start_lap=14, end_lap=None),
    )
    state = with_player(state, stints=running, current_lap=27)
    said = talk.debrief(state, (), CATALOG, "it")
    assert "13 giri con le medie, poi 14 con le dure" in said.text
    assert said.facts["stints"][-1] == {"compound": "hard", "laps": 14}


def test_two_stops_are_said_once():
    said = talk.debrief(with_player(finished_race(), pit_stops=2), (), CATALOG, "it")
    assert said.text.endswith(" 2 soste.")
    assert "soste soste" not in said.text
