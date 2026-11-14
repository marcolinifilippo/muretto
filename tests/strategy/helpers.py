"""Small builders shared by the strategy tests."""

from __future__ import annotations

from dataclasses import replace

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import RaceState, SessionType


def race_state(
    t: float = 0.0,
    lap: int | None = 12,
    *,
    session_uid: int | None = None,
    session_type: SessionType | None = None,
    base: RaceState | None = None,
) -> RaceState:
    """The sample race ``t`` seconds after its timestamp, with the player on ``lap``."""
    state = base or sample_race_state()
    session = state.session
    if session_uid is not None:
        session = replace(session, session_uid=session_uid)
    if session_type is not None:
        session = replace(session, session_type=session_type)
    player = replace(state.player, current_lap=lap)
    cars = tuple(player if car.is_player else car for car in state.cars)
    return replace(state, timestamp=SAMPLE_TIMESTAMP + t, session=session, player=player, cars=cars)
