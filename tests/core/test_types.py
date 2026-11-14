import dataclasses

import pytest

from muretto.core.types import (
    CarState,
    MessageSource,
    Priority,
    RaceState,
    RadioMessage,
    SessionInfo,
    Stint,
    Wheels,
)


def make_state(player_position: int | None, positions: list[int | None]) -> RaceState:
    cars = tuple(CarState(index=i, position=p) for i, p in enumerate(positions))
    player = CarState(index=99, is_player=True, position=player_position)
    return RaceState(timestamp=0.0, session=SessionInfo(), player=player, cars=(*cars, player))


def test_types_are_immutable():
    car = CarState(index=0)
    with pytest.raises(dataclasses.FrozenInstanceError):
        car.position = 1  # type: ignore[misc]


def test_missing_values_default_to_none():
    car = CarState(index=3)
    assert car.fuel_kg is None
    assert car.wear_pct is None
    assert car.stints == ()


def test_car_ahead_and_behind():
    state = make_state(2, [1, 3])
    assert state.car_ahead is not None and state.car_ahead.index == 0
    assert state.car_behind is not None and state.car_behind.index == 1


def test_leader_has_nobody_ahead():
    state = make_state(1, [2])
    assert state.car_ahead is None
    assert state.car_behind is not None


def test_last_car_has_nobody_behind():
    state = make_state(2, [1])
    assert state.car_behind is None


def test_unknown_player_position_gives_no_neighbours():
    state = make_state(None, [1, 2])
    assert state.car_ahead is None
    assert state.car_behind is None


def test_priority_sorts_most_urgent_first():
    assert sorted([Priority.LOW, Priority.CRITICAL, Priority.NORMAL])[0] is Priority.CRITICAL


def test_only_critical_messages_can_interrupt():
    kwargs = dict(text="Box", lang="it", valid_for_s=5.0, source=MessageSource.RULE)
    RadioMessage(priority=Priority.CRITICAL, interrupts=True, **kwargs)
    with pytest.raises(ValueError):
        RadioMessage(priority=Priority.HIGH, interrupts=True, **kwargs)


def test_stint_laps():
    assert Stint(start_lap=1, end_lap=12).laps == 12
    assert Stint(start_lap=13).laps is None


def test_wheels_extremes():
    wheels = Wheels(front_left=10, front_right=40, rear_left=20, rear_right=30)
    assert wheels.max == 40
    assert wheels.min == 10
