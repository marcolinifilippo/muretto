"""The names of the cars as the driver wants to hear them.

The game calls the player by the gamertag, and a teammate that is not an AI driver
"Utente" (or leaves the name out). ``[driver] name`` and ``[driver] teammate_name`` in
the configuration say what to call them. The telemetry state is left as the game sent
it: a module that speaks or answers applies this to the state it receives.
"""

from __future__ import annotations

from dataclasses import replace

from muretto.core.config import DriverConfig
from muretto.core.types import CarState, RaceState

DEFAULT_NAME = "Driver"  # the default of ``[driver] name``: not a name to put in the state
HIDDEN_NAMES = frozenset({"utente", "user", "player", "giocatore"})


def _hidden(name: str | None) -> bool:
    return name is None or not name.strip() or name.strip().casefold() in HIDDEN_NAMES


def apply_names(state: RaceState, driver: DriverConfig) -> RaceState:
    """The state with the player's configured name and the teammate's, where they apply."""
    name = driver.name.strip()
    teammate = driver.teammate_name.strip()
    rename_player = bool(name) and name != DEFAULT_NAME
    if not rename_player and not teammate:
        return state
    team = state.player.team
    cars: list[CarState] = []
    for car in state.cars:
        if car.is_player and rename_player:
            car = replace(car, driver_name=name)
        elif teammate and team is not None and car.team == team and _hidden(car.driver_name):
            car = replace(car, driver_name=teammate)
        cars.append(car)
    player = next((c for c in cars if c.index == state.player.index), state.player)
    return replace(state, cars=tuple(cars), player=player)
