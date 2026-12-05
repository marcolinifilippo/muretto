from dataclasses import replace

import pytest

from muretto.conversation import tools
from muretto.conversation.tools import Tool, ToolRegistry, default_registry
from muretto.core.testing import sample_race_state
from muretto.core.types import CarLap


def laps(*rows):
    return tuple(
        CarLap(lap=i, lap_time_ms=sum(r), sector_times_ms=tuple(r), valid=True)
        for i, r in enumerate(rows, start=1)
    )


@pytest.fixture
def state():
    base = sample_race_state()
    cars = []
    for car in base.cars:
        if car.is_player:
            car = replace(
                car,
                laps=laps((30000, 40000, 20000), (29500, 41000, 20500)),
                best_sectors_ms=(29500, 40000, 20000),
            )
        elif car.driver_name and car.driver_name.casefold().startswith("russell"):
            car = replace(
                car,
                laps=laps((29000, 39000, 21000), (29200, 39500, 20800)),
                best_sectors_ms=(29000, 39000, 20800),
            )
        cars.append(car)
    player = next(c for c in cars if c.is_player)
    return replace(base, cars=tuple(cars), player=player)


@pytest.fixture
def registry():
    return default_registry()


def test_every_tool_has_a_valid_openai_spec(registry):
    specs = registry.specs()
    assert len(specs) == len(set(registry.names())) >= 8
    for spec in specs:
        fn = spec["function"]
        assert spec["type"] == "function" and fn["name"] and fn["description"]
        assert fn["parameters"]["type"] == "object"


def test_the_schemas_stay_small(registry):
    import json

    # About 1250 tokens, sent every question. It was 4700 before the race engineer's one tool
    # (area 12), which answers the briefing, the cut and the pit rejoin.
    # Then 5500 for `corner_info` (area 13), the one tool that tells how a corner is made.
    assert len(json.dumps(registry.specs())) < 5500


def test_sector_of_another_driver_with_the_difference_to_mine(registry, state):
    out = registry.call("sectors", {"who": "Russell", "sector": 2}, state)
    assert out["requested_sector"] == 2 and out["shown_sectors"] == [2]
    (car,) = out["cars"]
    (row,) = car["sectors"]
    assert row["sector"] == 2 and row["last"] == 39.5 and row["best"] == 39.0
    assert row["my_last"] == 41.0 and row["last_minus_mine_s"] == -1.5
    assert row["best_minus_mine_s"] == -1.0


def test_a_misheard_surname_is_matched(registry, state):
    out = registry.call("sectors", {"who": "Rusel", "sector": 1}, state)
    assert out["cars"][0]["sectors"][0]["last"] == 29.2


def test_no_history_says_so_and_does_not_give_another_sector(registry, state):
    other = next(c for c in state.cars if not c.is_player and not c.laps)
    out = registry.call("sectors", {"who": other.driver_name, "sector": 3}, state)
    assert out["shown_sectors"] == [3]
    assert "no sector times" in out["note"]
    assert all(row["sector"] == 3 for c in out["cars"] for row in c["sectors"])


def test_a_wrong_sector_is_refused(registry, state):
    assert "note" in registry.call("sectors", {"who": "me", "sector": 4}, state)


def test_unknown_driver_lists_the_names(registry, state):
    out = registry.call("driver", {"who": "Nessuno"}, state)
    assert "nobody" in out["note"] and out["drivers"]


def test_fastest_in_a_sector_and_my_rank(registry, state):
    out = registry.call("fastest", {"what": "1"}, state)
    assert out["top"][0]["time"] == 29.0 and out["my_rank"] == 2
    lap = registry.call("fastest", {"what": "lap"}, state)
    best = min(c.best_lap_ms for c in state.cars if c.best_lap_ms)
    assert lap["top"][0]["time"] == tools.lap_str(best)


def test_pace_averages_the_valid_laps(registry, state):
    out = registry.call("pace", {"who": "me", "laps": 2}, state)
    (car,) = out["cars"]
    assert [lap["lap"] for lap in car["laps"]] == [1, 2] and car["average_valid"] == "1:30.500"


def test_driver_me_has_the_neighbours(registry, state):
    out = registry.call("driver", {"who": "me"}, state)
    (car,) = out["cars"]
    assert car["position"] == state.player.position and "car_ahead" in car


def test_the_other_tools_read_the_state(registry, state):
    for name in ("race", "damage", "pit_plan", "weather", "energy"):
        out = registry.call(name, {}, state)
        assert isinstance(out, dict) and "error" not in out, name
    assert "component_wear_pct" in registry.call("damage", {}, state)


def test_a_failing_tool_is_a_result_not_an_exception(state):
    def boom(_state, _args):
        raise RuntimeError("x")

    registry = ToolRegistry([Tool("boom", "d", {"type": "object", "properties": {}}, boom)])
    assert "error" in registry.call("boom", {}, state)
    assert "error" in registry.call("missing", {}, state)
    assert registry.call("boom", {}, None) == {"note": "no race data yet"}


def test_other_areas_can_register_their_tools(state):
    before = list(tools._EXTRA)
    try:
        tools.register(
            Tool("coach_corner", "d", {"type": "object", "properties": {}}, lambda s, a: {"ok": 1})
        )
        registry = default_registry()
        assert "coach_corner" in registry.names()
        assert registry.call("coach_corner", {}, state) == {"ok": 1}
        with pytest.raises(ValueError):
            registry.register(registry._tools["coach_corner"])
    finally:
        tools._EXTRA[:] = before


def test_pace_falls_back_to_last_and_best_lap_without_history():
    state = sample_race_state()
    result = default_registry().call("pace", {"who": "Russell"}, state)
    (car,) = result["cars"]
    assert car["laps"] == [] and car["last_lap"] is not None


def test_tyres_at_the_flag_without_a_plan_is_an_estimate_with_its_laps(registry, state):
    result = registry.call("pit_plan", {}, state)["tyres_at_flag_without_a_stop"]
    assert result["is_an_estimate"] is True
    first, last = result["based_on_laps"]
    assert first < last <= 11
    assert result["laps_to_go"] == state.session.total_laps - last
    wear_now = next(r for r in state.lap_history if r.lap == last).wear_pct
    assert result["wear_pct_at_flag"]["front_left"] > wear_now.front_left
    assert "estimate" in result["assumes"]
    assert registry.call("damage", {}, state)["tyres_at_flag_without_a_stop"] == result
    me = registry.call("driver", {"who": "me"}, state)["cars"][0]
    assert me["tyres"]["at_flag_without_a_stop"] == result


def test_no_estimate_with_less_than_two_laps_or_a_stop_resets_it(registry, state):
    import dataclasses

    from muretto.core.types import Wheels

    one = dataclasses.replace(state, lap_history=state.lap_history[:1])
    assert (
        "no estimate" in registry.call("pit_plan", {}, one)["tyres_at_flag_without_a_stop"]["note"]
    )
    # a stop at lap 8: the wear falls, only the laps of the new set count
    history = tuple(
        dataclasses.replace(r, wear_pct=Wheels(*(1.0 * (r.lap - 8),) * 4)) if r.lap > 8 else r
        for r in state.lap_history
    )
    stopped = dataclasses.replace(state, lap_history=history)
    result = registry.call("pit_plan", {}, stopped)["tyres_at_flag_without_a_stop"]
    assert result["based_on_laps"][0] >= 9
