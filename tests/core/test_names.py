from dataclasses import replace

from muretto.core.config import DriverConfig
from muretto.core.names import apply_names
from muretto.core.testing import sample_race_state


def with_teammate(name):
    state = sample_race_state()
    team = state.player.team
    cars = []
    for car in state.cars:
        if (
            not car.is_player
            and car.team != team
            and not any(c.team == team and not c.is_player for c in cars)
            and name
        ):
            car = replace(car, team=team, driver_name=name)
        cars.append(car)
    return replace(state, cars=tuple(cars))


def test_default_config_changes_nothing():
    state = sample_race_state()
    assert apply_names(state, DriverConfig()) is state


def test_the_configured_name_replaces_the_gamertag():
    state = sample_race_state()
    named = apply_names(state, DriverConfig(name="Filippo"))
    assert named.player.driver_name == "Filippo"
    assert next(c for c in named.cars if c.is_player).driver_name == "Filippo"


def test_the_teammate_called_utente_gets_the_configured_name():
    state = with_teammate("Utente")
    named = apply_names(state, DriverConfig(teammate_name="Marco"))
    mate = next(c for c in named.cars if not c.is_player and c.team == state.player.team)
    assert mate.driver_name == "Marco"


def test_a_utente_of_another_team_and_a_real_teammate_are_left_alone():
    state = sample_race_state()
    cars = tuple(
        replace(c, driver_name="Utente") if c.team != state.player.team and not c.is_player else c
        for c in state.cars
    )
    state = replace(state, cars=cars)
    named = apply_names(state, DriverConfig(teammate_name="Marco"))
    assert all(c.driver_name != "Marco" for c in named.cars)
    real = with_teammate("Hamilton")
    named = apply_names(real, DriverConfig(teammate_name="Marco"))
    assert all(c.driver_name != "Marco" for c in named.cars)
