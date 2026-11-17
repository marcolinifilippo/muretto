"""Gaps in qualifying and practice, worked out from the best laps.

The game sends no gaps outside a race (the fields are ``None``, or 0 for everybody).
The order of a qualifying is the order of the best laps, so the gap to the leader and
to the car in front are the differences of the best laps. Only the conversation uses
this: the numbers are for answering a question, not for the strategy rules.
"""

from __future__ import annotations

from dataclasses import replace

from muretto.core.types import CarState, RaceState, SessionType


def _best(car: CarState | None) -> int | None:
    return None if car is None else car.best_lap_ms


def with_best_lap_gaps(state: RaceState) -> RaceState:
    """The same state, with the gaps of every car filled from the best laps outside a race."""
    if state.session.session_type is SessionType.RACE:
        return state
    leader = _best(state.car_at(1))
    cars = []
    for car in state.cars:
        mine = _best(car)
        ahead = _best(state.car_at(car.position - 1)) if car.position and car.position > 1 else None
        if car.position == 1:
            to_leader = 0
        else:
            to_leader = None if mine is None or leader is None else mine - leader
        to_ahead = None if mine is None or ahead is None or car.position == 1 else mine - ahead
        cars.append(replace(car, gap_to_leader_ms=to_leader, gap_to_ahead_ms=to_ahead))
    player = next((c for c in cars if c.index == state.player.index), state.player)
    return replace(state, cars=tuple(cars), player=player)
