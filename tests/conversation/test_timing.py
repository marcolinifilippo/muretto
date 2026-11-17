from dataclasses import replace

from muretto.conversation.local import answer
from muretto.conversation.timing import with_best_lap_gaps
from muretto.core.testing import sample_race_state
from muretto.core.types import SessionType


def qualifying():
    state = sample_race_state()
    cars = []
    for car in state.cars:
        best = 90_000 + (car.position or 0) * 100
        cars.append(replace(car, best_lap_ms=best, gap_to_leader_ms=0, gap_to_ahead_ms=0))
    player = next(c for c in cars if c.is_player)
    session = replace(state.session, session_type=SessionType.QUALIFYING)
    return replace(state, session=session, cars=tuple(cars), player=player)


def test_gaps_come_from_the_best_laps():
    state = with_best_lap_gaps(qualifying())
    position = state.player.position
    assert state.player.gap_to_leader_ms == (position - 1) * 100
    assert state.player.gap_to_ahead_ms == 100
    assert state.car_at(1).gap_to_leader_ms == 0
    assert state.car_at(1).gap_to_ahead_ms is None


def test_a_race_is_left_alone():
    state = sample_race_state()
    assert with_best_lap_gaps(state) is state


def test_a_car_without_a_best_lap_has_no_gap():
    state = qualifying()
    cars = tuple(replace(c, best_lap_ms=None) if c.is_player else c for c in state.cars)
    state = with_best_lap_gaps(replace(state, cars=cars))
    assert state.car_at(state.player.position).gap_to_leader_ms is None


def test_the_local_answer_uses_the_best_lap_gaps():
    state = with_best_lap_gaps(qualifying())
    result = answer("distacco dal primo", state)
    assert result.type == "conversation.gap_leader"
    assert abs(result.data["gap_s"] - (state.player.position - 1) * 0.1) < 1e-6
    assert answer("chi ho davanti", state).data["gap_s"] == 0.1
