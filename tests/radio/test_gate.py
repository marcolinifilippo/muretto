from __future__ import annotations

from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import PitStatus, Priority, RaceState
from muretto.radio.config import RadioConfig
from muretto.radio.gate import TalkGate


class Clock:
    def __init__(self, now: float = SAMPLE_TIMESTAMP) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


BASE = sample_race_state()  # full throttle, almost straight, no brake


def driving(**player) -> RaceState:
    return replace(BASE, player=replace(BASE.player, **player))


CORNER = driving(throttle=0.3, steer=0.6, brake=0.0)
BRAKING = driving(throttle=0.0, steer=0.0, brake=0.9)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def gate(clock: Clock) -> TalkGate:
    return TalkGate(RadioConfig(), clock=clock)


def feed(gate: TalkGate, clock: Clock, state: RaceState, seconds: float, hz: float = 5) -> None:
    for _ in range(round(seconds * hz)):
        gate.on_state(state)
        clock.now += 1 / hz


def test_straight_must_last_before_speaking(gate: TalkGate, clock: Clock) -> None:
    feed(gate, clock, CORNER, 1)
    assert not gate.can_speak(Priority.NORMAL)
    gate.on_state(BASE)
    assert not gate.can_speak(Priority.NORMAL)  # just entered the straight
    feed(gate, clock, BASE, 0.6)
    assert gate.can_speak(Priority.NORMAL)


@pytest.mark.parametrize("state", [CORNER, BRAKING], ids=["corner", "braking"])
def test_busy_driving_blocks_non_critical(gate: TalkGate, clock: Clock, state) -> None:
    feed(gate, clock, BASE, 1)
    feed(gate, clock, state, 0.2)
    assert not gate.can_speak(Priority.HIGH)
    assert gate.can_speak(Priority.CRITICAL)


def test_critical_never_waits_for_a_straight(gate: TalkGate, clock: Clock) -> None:
    feed(gate, clock, CORNER, 1)
    assert gate.can_speak(Priority.CRITICAL)


def test_talk_button_blocks_everything(gate: TalkGate, clock: Clock) -> None:
    feed(gate, clock, BASE, 1)
    gate.on_ptt_pressed()
    assert not gate.can_speak(Priority.CRITICAL)
    gate.on_ptt_released()
    assert gate.can_speak(Priority.CRITICAL)


def test_lost_release_expires(gate: TalkGate, clock: Clock) -> None:
    gate.on_ptt_pressed()
    clock.now += 29
    assert gate.driver_talking
    clock.now += 1
    assert not gate.driver_talking
    assert gate.can_speak(Priority.CRITICAL)


@pytest.mark.parametrize(
    "state",
    [
        driving(throttle=None, steer=None, brake=None),
        driving(pit_status=PitStatus.PITTING, throttle=0.2, steer=0.5),
        driving(speed_kph=0.0, throttle=0.0, steer=0.0),
    ],
    ids=["unknown inputs", "pit lane", "standing still"],
)
def test_calm_situations(gate: TalkGate, clock: Clock, state: RaceState) -> None:
    feed(gate, clock, state, 1)
    assert gate.can_speak(Priority.LOW)


def test_no_state_or_stale_state_counts_as_quiet(gate: TalkGate, clock: Clock) -> None:
    assert gate.can_speak(Priority.LOW)  # nothing received yet
    feed(gate, clock, CORNER, 1)
    assert not gate.can_speak(Priority.LOW)
    clock.now += 2  # game paused: no more updates
    assert gate.can_speak(Priority.LOW)


def test_thresholds_come_from_config(clock: Clock) -> None:
    gate = TalkGate(RadioConfig(quiet_steer_max=0.7, quiet_throttle_min=0.2), clock=clock)
    feed(gate, clock, CORNER, 1)
    assert gate.can_speak(Priority.NORMAL)


def test_config_ranges_are_checked() -> None:
    with pytest.raises(ValueError):
        RadioConfig(quiet_throttle_min=1.5)
    with pytest.raises(ValueError):
        RadioConfig(ptt_max_s=-1)
    with pytest.raises(ValueError):
        RadioConfig(repeat_action=13)
    with pytest.raises(ValueError):
        RadioConfig(repeat_action=3, mute_action=3)
    RadioConfig(repeat_action=0, mute_action=0)  # both off is fine
