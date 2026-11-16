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


def test_lap_trace_channels_must_match_the_grid():
    from muretto.core.testing import sample_lap_trace

    trace = sample_lap_trace()
    with pytest.raises(ValueError, match="speed_kph has 2 values"):
        dataclasses.replace(trace, speed_kph=(1.0, 2.0))
    with pytest.raises(ValueError, match="step_m"):
        dataclasses.replace(trace, step_m=0.0)


def test_lap_trace_without_player_channels_is_fine():
    from muretto.core.testing import sample_lap_trace

    trace = dataclasses.replace(
        sample_lap_trace(), wheel_slip_ratio=None, wheel_slip_angle_deg=None, ers_mode=None
    )
    assert trace.wheel_slip_ratio is None
    assert trace.complete


def test_lap_trace_with_a_hole_is_not_complete():
    from muretto.core.testing import sample_lap_trace

    trace = sample_lap_trace()
    holed = (*trace.time_s[:10], None, *trace.time_s[11:])
    assert trace.complete
    assert not dataclasses.replace(trace, time_s=holed).complete


def test_lap_context_defaults_to_unknown():
    from muretto.core.types import LapContext

    context = LapContext(car_index=4, lap=1)
    assert context.valid is None and context.setup is None and context.assists is None
