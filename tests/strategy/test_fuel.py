from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import Priority, RaceState, ResultStatus
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import fuel
from muretto.strategy.rules.fuel import FuelState, next_state

LAP_S = 90.0


def lap_start(lap: int, margin: float | None, total: int = 27, **player_fields) -> RaceState:
    state = sample_race_state(total_laps=total)
    player = replace(state.player, current_lap=lap, fuel_remaining_laps=margin, **player_fields)
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + lap * LAP_S,
        player=player,
        cars=tuple(player if car.is_player else car for car in state.cars),
    )


def run(margins: list[float | None], first: int = 1, total: int = 27) -> list[tuple]:
    """Lap starts from ``first`` with these margins: (lap, type, data) said."""
    engine = StrategyEngine(fuel.RULES, fuel.SPECS)
    found = []
    for n, margin in enumerate(margins):
        for event in engine.on_state(lap_start(first + n, margin, total)):
            found.append((event.lap, event.type, dict(event.data), event.priority))
    return found


def test_the_first_reading_after_the_start_is_said():
    assert run([2.1, 2.4]) == [(2, "fuel.plenty", {"margin_laps": 2.4}, Priority.LOW)]
    assert run([0.0, 0.3]) == [(2, "fuel.on_target", {}, Priority.LOW)]
    assert run([0.0, -0.4]) == [(2, "fuel.save", {"short_laps": 0.4}, Priority.HIGH)]


def test_the_grid_reading_is_not_said():
    assert run([2.1]) == []


def test_only_changes_are_said_but_being_short_is_repeated():
    margins = [None, 0.5, 0.4, 0.3, -0.3, -0.4, -0.5, -0.6, -0.5]
    said = [(lap, kind) for lap, kind, _, _ in run(margins)]
    # Short from lap 5; repeated after five minutes (laps of 90 s: lap 9).
    assert said == [(2, "fuel.on_target"), (5, "fuel.save"), (9, "fuel.save")]


def test_hysteresis_keeps_a_hovering_margin_quiet():
    # Around the "short" boundary: short at -0.3, still short at -0.1, on target at 0.0.
    said = [(lap, kind) for lap, kind, _, _ in run([None, 0.2, -0.3, -0.1, 0.0, -0.1, 0.1])]
    # (lap 4, still short, is within the five minutes of the warning on lap 3)
    assert said == [(2, "fuel.on_target"), (3, "fuel.save"), (5, "fuel.on_target")]
    # Around "plenty": plenty at 1.0, still plenty at 0.6, on target at 0.5.
    said = [(lap, kind) for lap, kind, _, _ in run([None, 1.0, 0.7, 0.6, 0.9, 0.5])]
    assert said == [(2, "fuel.plenty"), (6, "fuel.on_target")]


def test_short_near_the_end_is_critical():
    events = run([None, -0.3, -0.3, -0.3], first=20, total=25)
    # Lap 22 is within the five minutes; on lap 23, three to go, it is critical
    # and said at once (its own dedupe key).
    assert [(lap, priority) for lap, _, _, priority in events] == [
        (21, Priority.HIGH),
        (23, Priority.CRITICAL),
    ]


def test_a_tiny_shortfall_still_reads_as_a_tenth():
    assert run([None, -0.5, -0.04])[0][2] == {"short_laps": 0.5}
    events = run([None, -0.5])
    assert events[0][2] == {"short_laps": 0.5}
    # Still short at -0.04 (not yet back to zero): said as 0.1, after the cooldown.
    engine = StrategyEngine(fuel.RULES, fuel.SPECS)
    engine.on_state(lap_start(1, None))
    engine.on_state(lap_start(2, -0.5))
    (event,) = engine.on_state(replace(lap_start(3, -0.04), timestamp=SAMPLE_TIMESTAMP + 1000))
    assert dict(event.data) == {"short_laps": 0.1}


def test_missing_margin_or_retired_says_nothing():
    assert run([None, None, None]) == []
    engine = StrategyEngine(fuel.RULES, fuel.SPECS)
    engine.on_state(lap_start(1, 0.0))
    assert engine.on_state(lap_start(2, -1.0, result_status=ResultStatus.RETIRED)) == []


def test_joining_late_says_the_current_state_once():
    # The first state is from the middle of lap 10: the first reading is lap 11.
    assert run([1.5, 1.4, 1.3], first=10) == [
        (11, "fuel.plenty", {"margin_laps": 1.4}, Priority.LOW)
    ]


@pytest.mark.parametrize(
    ("before", "margin", "after"),
    [
        (None, -0.21, FuelState.SHORT),
        (None, -0.2, FuelState.ON_TARGET),
        (None, 1.0, FuelState.PLENTY),
        (FuelState.SHORT, -0.01, FuelState.SHORT),
        (FuelState.SHORT, 0.0, FuelState.ON_TARGET),
        (FuelState.SHORT, 1.2, FuelState.PLENTY),
        (FuelState.PLENTY, 0.6, FuelState.PLENTY),
        (FuelState.PLENTY, 0.59, FuelState.ON_TARGET),
        (FuelState.PLENTY, -0.5, FuelState.SHORT),
    ],
)
def test_next_state(before, margin, after):
    assert next_state(before, margin) is after
