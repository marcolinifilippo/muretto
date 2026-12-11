from dataclasses import replace

from muretto.core.types import VisualCompound, Weather
from muretto.strategy.options import strategy_options
from muretto.strategy.rules import pits
from tests.strategy.test_pits import race

SOFT, MEDIUM, HARD = VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD


def test_matches_plan_for():
    state = race(6)
    options = strategy_options(state)
    best, by_stops = pits.plan_for(state)
    assert options is not None
    assert options.fastest.delta_s == 0.0
    assert options.fastest.stops == len(best.stops)
    assert options.fastest.compounds == tuple(s.compound for s in best.stops)
    assert set(options.by_stops) == set(by_stops)


def test_stop_laps_are_race_laps():
    state = race(6)
    options = strategy_options(state)
    best, _ = pits.plan_for(state)
    assert options.fastest.stop_laps == tuple(6 + s.after_laps - 1 for s in best.stops)
    assert all(lap >= 6 for lap in options.fastest.stop_laps)


def test_next_compound_options():
    options = strategy_options(race(6))
    assert options.by_next_compound
    for compound, option in options.by_next_compound.items():
        assert option.compounds[0] == compound
        assert option.delta_s >= 0.0
    assert min(o.delta_s for o in options.by_next_compound.values()) == 0.0 or (
        options.fastest.stops == 0
    )


def test_deltas_never_negative():
    options = strategy_options(race(6))
    assert all(o.delta_s >= 0.0 for o in options.by_stops.values())


def test_stop_counts_without_a_plan_are_missing():
    # wear of 6 points a lap: no set lasts long enough for none or one stop
    options = strategy_options(race(4, rate=6.0, total=30))
    assert options is not None
    assert set(options.by_stops) == {2}


def test_hard_costs_time_at_mid_race():
    options = strategy_options(race(6))
    assert options.fastest.compounds[0] == SOFT
    assert options.by_next_compound[HARD].delta_s > 1.0


def test_none_in_rain():
    state = race(6)
    state = replace(state, session=replace(state.session, weather_now=Weather.HEAVY_RAIN))
    assert strategy_options(state) is None


def test_none_without_wear():
    state = race(6)
    assert strategy_options(replace(state, player=replace(state.player, wear_pct=None))) is None


def test_none_near_the_end():
    assert strategy_options(race(27)) is None


def test_short_race_fastest_plan_is_no_stop():
    for total, lap in [(3, 2), (5, 4), (10, 6)]:
        pits.keeper.reset()
        options = strategy_options(race(lap, rate=2.0, total=total))
        assert options is not None and options.fastest.stops == 0
