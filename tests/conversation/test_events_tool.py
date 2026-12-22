"""The ``events`` tool and the damage of the other cars in ``driver``."""

import dataclasses

import pytest

from muretto.conversation.events import recent
from muretto.conversation.tools import default_registry
from muretto.core.testing import sample_race_state
from muretto.core.types import GameEvent, GameEventType


@pytest.fixture(autouse=True)
def clean():
    recent.clear()
    yield
    recent.clear()


def call(name, args=None, state=None):
    return default_registry().call(name, args or {}, state or sample_race_state())


def index_of(state, surname):
    return next(c.index for c in state.cars if c.driver_name == surname)


def add(kind, car, lap=5, **data):
    recent.add(GameEvent(type=kind, timestamp=0.0, car_index=car, data=data), lap)


def test_with_whom_did_verstappen_have_the_contact():
    state = sample_race_state()
    ver, nor, lec = (index_of(state, n) for n in ("Verstappen", "Norris", "Leclerc"))
    add(GameEventType.COLLISION, ver, lap=3, other_car_index=nor)
    add(GameEventType.COLLISION, lec, lap=4, other_car_index=index_of(state, "Alonso"))
    result = call("events", {"who": "Verstappen", "kind": "contact"}, state)
    [event] = result["events"]
    assert event["driver"] == "Verstappen" and event["with"] == "Norris" and event["lap"] == 3
    # asked from the other side, the contact is found too
    assert call("events", {"who": "Norris"}, state)["events"][0]["with"] == "Verstappen"


def test_penalties_warnings_and_the_rest_are_filtered():
    state = sample_race_state()
    ver = index_of(state, "Verstappen")
    add(GameEventType.PENALTY_ISSUED, ver, penalty="time_penalty", time_s=5)
    add(GameEventType.PENALTY_ISSUED, ver, penalty="warning")
    add(GameEventType.RETIREMENT, index_of(state, "Ocon"), reason_code=1)
    add(GameEventType.OVERTAKE, ver, overtaken_car_index=index_of(state, "Norris"))
    kinds = lambda **a: [e["kind"] for e in call("events", a, state)["events"]]  # noqa: E731
    assert kinds(kind="warning") == ["warning"]
    assert sorted(kinds(kind="penalty")) == ["penalty", "warning"]
    assert kinds(kind="retirement") == ["retirement"]
    assert kinds() == ["overtake", "retirement", "warning", "penalty"]  # newest first
    assert call("events", {"kind": "overtake"}, state)["events"][0]["overtook"] == "Norris"
    assert len(call("events", {"limit": 2}, state)["events"]) == 2


def test_noise_events_are_not_kept_and_nothing_found_says_so():
    state = sample_race_state()
    add(GameEventType.DRS_ENABLED, None)
    add(GameEventType.UDP_ACTION, None, action=1, pressed=True)
    assert len(recent) == 0
    result = call("events", {"who": "Verstappen"}, state)
    assert result["events"] == [] and "nothing of that kind" in result["note"]


def test_an_unknown_driver_is_not_guessed():
    assert "nobody called" in call("events", {"who": "Zzzzz"})["note"]


def test_the_damage_of_the_other_cars_is_in_driver():
    state = sample_race_state()
    ahead = state.car_ahead
    hurt = dataclasses.replace(ahead, front_left_wing_damage_pct=35.0, floor_damage_pct=8.0)
    state = dataclasses.replace(
        state, cars=tuple(hurt if c.index == ahead.index else c for c in state.cars)
    )
    result = call("driver", {"who": ahead.driver_name}, state)
    damage = result["cars"][0]["damage_pct"]
    assert damage["front_left_wing"] == 35.0 and damage["floor"] == 8.0
    # the player's own car, asking for who is ahead: the same figures
    mine = call("driver", {"who": "me"}, state)["cars"][0]
    assert mine["car_ahead"]["damage"]["front_left_wing"] == 35.0
    assert "damage_pct" in mine  # asked about "me", the model must see it here too


def test_restricted_telemetry_gives_private_data():
    state = sample_race_state()
    other = next(c for c in state.cars if not c.is_player)
    blank = dataclasses.replace(
        other,
        front_left_wing_damage_pct=None,
        front_right_wing_damage_pct=None,
        rear_wing_damage_pct=None,
        floor_damage_pct=None,
        engine_damage_pct=None,
        gearbox_damage_pct=None,
    )
    state = dataclasses.replace(
        state, cars=tuple(blank if c.index == other.index else c for c in state.cars)
    )
    result = call("driver", {"who": other.driver_name}, state)
    assert "private" in result["cars"][0]["damage_pct"]
