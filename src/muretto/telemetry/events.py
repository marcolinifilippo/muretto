"""Turns the game's event packets into ``GameEvent``.

The keys of ``GameEvent.data`` for each type are listed in docs/CONTRACTS.md,
section 2. Codes the game gives as bare numbers (penalty type, retirement
reason...) are passed on as ``*_code`` integers: no table is guessed here.

The game sends a button packet only when the buttons change, so a UDP Action is
"pressed" from the packet that sets its bit to the packet that clears it.
"""

from __future__ import annotations

from typing import Any

from muretto.core.types import GameEvent, GameEventType
from muretto.telemetry import gamedata
from muretto.telemetry.packets import (
    NO_CAR,
    Buttons,
    Collision,
    DrsDisabled,
    FastestLap,
    Overtake,
    PacketEvent,
    Penalty,
    Retirement,
    SafetyCar,
    udp_actions,
)

_SIMPLE = {
    "SSTA": GameEventType.SESSION_STARTED,
    "SEND": GameEventType.SESSION_ENDED,
    "LGOT": GameEventType.LIGHTS_OUT,
    "CHQF": GameEventType.CHEQUERED_FLAG,
    "RDFL": GameEventType.RED_FLAG,
    "DRSE": GameEventType.DRS_ENABLED,
}

SAFETY_CAR_PHASES = {0: "deployed", 1: "returning", 2: "returned", 3: "resume_race"}

_NO_VALUE = 255  # the game's "does not apply" in the penalty fields


def _car(index: int) -> int | None:
    return None if index == NO_CAR else index


def _optional(value: int) -> int | None:
    return None if value == _NO_VALUE else value


class EventTranslator:
    def __init__(self) -> None:
        self._held: frozenset[int] = frozenset()

    @property
    def held_actions(self) -> frozenset[int]:
        """The UDP Actions currently held down."""
        return self._held

    def release_all(self, timestamp: float) -> list[GameEvent]:
        """Release every held action: for when the session the presses belong to is gone."""
        return self._buttons(frozenset(), timestamp)

    def translate(self, packet: PacketEvent, timestamp: float) -> list[GameEvent]:
        code, detail = packet.code, packet.detail
        if isinstance(detail, Buttons):
            return self._buttons(udp_actions(detail.status), timestamp)

        def event(
            kind: GameEventType, car_index: int | None = None, **data: Any
        ) -> list[GameEvent]:
            return [GameEvent(type=kind, timestamp=timestamp, car_index=car_index, data=data)]

        if code in _SIMPLE:
            return event(_SIMPLE[code])
        if isinstance(detail, FastestLap):
            return event(
                GameEventType.FASTEST_LAP,
                _car(detail.vehicle_index),
                lap_time_ms=round(detail.lap_time_s * 1000),
            )
        if isinstance(detail, Retirement):
            return event(
                GameEventType.RETIREMENT, _car(detail.vehicle_index), reason_code=detail.reason
            )
        if isinstance(detail, Penalty):
            return event(
                GameEventType.PENALTY_ISSUED,
                _car(detail.vehicle_index),
                penalty=gamedata.PENALTY.get(detail.penalty_type),
                penalty_code=detail.penalty_type,
                infringement_code=detail.infringement_type,
                other_car_index=_car(detail.other_vehicle_index),
                time_s=_optional(detail.time_s),
                lap=_optional(detail.lap_num),
                places_gained=_optional(detail.places_gained),
            )
        if isinstance(detail, SafetyCar):
            return event(
                GameEventType.SAFETY_CAR,
                status=gamedata.SAFETY_CAR.get(detail.safety_car_type),
                phase=SAFETY_CAR_PHASES.get(detail.event_type),
            )
        if isinstance(detail, Overtake):
            return event(
                GameEventType.OVERTAKE,
                _car(detail.overtaking_vehicle_index),
                overtaken_car_index=_car(detail.being_overtaken_vehicle_index),
            )
        if isinstance(detail, Collision):
            return event(
                GameEventType.COLLISION,
                _car(detail.vehicle1_index),
                other_car_index=_car(detail.vehicle2_index),
            )
        if isinstance(detail, DrsDisabled):
            return event(GameEventType.DRS_DISABLED, reason_code=detail.reason)
        # Speed trap, start lights, team mate in pits, race winner, served penalties,
        # flashback and unknown codes have no GameEvent.
        return []

    def _buttons(self, held: frozenset[int], timestamp: float) -> list[GameEvent]:
        released = sorted(self._held - held)
        pressed = sorted(held - self._held)
        self._held = held
        return [
            GameEvent(
                type=GameEventType.UDP_ACTION,
                timestamp=timestamp,
                data={"action": action, "pressed": is_pressed},
            )
            for actions, is_pressed in ((released, False), (pressed, True))
            for action in actions
        ]
