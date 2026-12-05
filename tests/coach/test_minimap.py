from dataclasses import replace

import pytest

from muretto.coach import minimap, outlines
from muretto.coach.compare import compare
from muretto.coach.corners import corner_map
from muretto.coach.library import LapLibrary
from muretto.coach.trackmap import stable_map
from muretto.core.testing import sample_lap_trace, sample_race_state
from muretto.core.types import SessionType


@pytest.fixture
def library(tmp_path):
    library = LapLibrary(tmp_path)
    lap = sample_lap_trace()
    library.save(lap)
    stable_map(library, lap, [lap])
    return library


def test_the_layout_has_the_outline_and_the_corner_where_it_is(library):
    found = minimap.layout(library, "Sample circuit", 0)
    assert found is not None
    assert found["track"] == "Sample circuit" and found["length_m"] == 1000.0
    assert found["source"] == "lap"  # no ready-made outline for this track
    assert len(found["outline"]) == outlines.POINTS
    [corner] = found["corners"]
    # The corner is where the outline is at the distance of its apex: the same place a car
    # at that lap distance is drawn.
    place = outlines.from_trace(sample_lap_trace(), 1000.0).at(corner["apex_m"] / 1000.0)
    assert (corner["x"], corner["z"]) == (round(place[0], 1), round(place[1], 1))
    assert corner["direction"] == "right" and corner["gear_at_apex"] == 3
    assert "corner" not in corner  # the label is its own key


def test_without_a_map_there_is_no_layout(tmp_path):
    assert minimap.layout(LapLibrary(tmp_path), "Sample circuit", 0) is None
    assert minimap.layout(None, "Sample circuit", 0) is None
    assert minimap.layout(LapLibrary(tmp_path), None, None) is None


def test_the_layout_follows_the_map_when_it_changes(library, tmp_path):
    first = minimap.layout(library, "Sample circuit", 0)
    assert minimap.layout(library, "Sample circuit", 0) is first  # read once, kept
    path = tmp_path / "sample-circuit" / "corners.json"
    path.unlink()
    assert minimap.layout(library, "Sample circuit", 0) is None


def test_a_source_lap_that_is_gone_gives_no_outline(library, tmp_path):
    for lap_file in (tmp_path / "sample-circuit").glob("*.mulap"):
        lap_file.unlink()
    assert minimap.layout(library, "Sample circuit", 0) is None


def test_the_cost_of_each_corner_comes_from_the_last_lap_compared(library):
    reference = sample_lap_trace(min_speed_kph=120.0)
    slow = sample_lap_trace(brake_at_m=350.0, min_speed_kph=90.0)
    comparison = compare(slow, reference, corner_map([reference]))
    words = {key: f"words of {key}" for key in ("brakes_early", "slow_apex", "overshoots")}
    found = minimap.losses(comparison, words)
    assert found["lap"] == slow.context.lap
    [(label, loss)] = found["corners"].items()
    assert label == "1" and loss["lost_s"] > 0
    assert loss["advice"] == words.get(loss["cause"])


def test_no_comparison_means_no_losses():
    assert minimap.losses(None, {}) == {"lap": None, "corners": {}}


def with_places(state, places):
    cars = tuple(
        replace(car, world_x_m=places[i][0], world_z_m=places[i][1]) if i in places else car
        for i, car in enumerate(state.cars)
    )
    player = next(c for c in cars if c.is_player)
    return replace(state, cars=cars, player=player)


def test_the_cars_next_to_the_driver_have_a_name_and_the_others_are_dots():
    state = sample_race_state(player_position=6)
    placed = with_places(state, {i: (float(i), -float(i)) for i in range(len(state.cars))})
    found = {c["pos"]: c for c in minimap.cars(placed)}
    assert len(found) == len(state.cars)
    assert found[6]["role"] == "me" and found[6]["name"] == state.player.driver_name
    assert found[5]["role"] == "ahead" and found[5]["name"] == state.car_ahead.driver_name
    assert found[7]["role"] == "behind" and found[7]["name"] == state.car_behind.driver_name
    others = [c for p, c in found.items() if p not in (5, 6, 7)]
    assert others and all(c["role"] == "other" and c["name"] is None for c in others)


def test_in_a_time_trial_the_other_car_is_the_ghost():
    state = sample_race_state()
    session = replace(state.session, session_type=SessionType.TIME_TRIAL)
    placed = with_places(replace(state, session=session), {0: (1.0, 2.0), 1: (3.0, 4.0)})
    roles = sorted(c["role"] for c in minimap.cars(placed))
    assert roles.count("me") <= 1 and roles.count("ghost") >= 1 and "other" not in roles


def test_a_car_without_a_place_is_left_out():
    state = sample_race_state()
    assert minimap.cars(state) == []  # the sample has no Motion data
    placed = with_places(state, {0: (1.5, 2.5)})
    [only] = minimap.cars(placed)
    assert (only["x"], only["z"]) == (1.5, 2.5)
