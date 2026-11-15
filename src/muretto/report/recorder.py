"""Turns what happens on the bus into the files of one session (see ``store.py``).

``SessionRecorder`` is plain logic with no bus and no clock of its own, so it is tested
by feeding it states and events. ``module.py`` connects it to the bus.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from muretto.core.types import (
    CarState,
    EngineerEvent,
    GameEvent,
    GameEventType,
    PitStatus,
    RaceState,
    RadioMessage,
    ResultStatus,
    SafetyCarStatus,
    SessionInfo,
)
from muretto.report import store
from muretto.report.store import SessionWriter

logger = logging.getLogger(__name__)

CHECKPOINT_INTERVAL_S = 30.0  # how often meta.json is refreshed while the session runs
STATUS_PARTIAL = "partial"
STATUS_COMPLETE = "complete"


@dataclass(slots=True)
class _LapTracker:
    """Follows one car and says when it has finished a lap.

    A lap is recorded only when the lap counter goes up by exactly one: after a gap in
    the data (lost packets, recording started late, session restart) the tracker starts
    again from the lap the car is on, rather than guess what the missed laps were.

    The last lap is the exception: after the chequered flag the counter may not go up, so
    a car that turns ``finished`` with a new last lap time has just completed its lap.
    """

    lap: int | None = None
    sectors: tuple[int, ...] = ()
    last_seen: CarState | None = None
    in_pit: bool | None = None
    safety_car: set[SafetyCarStatus] = field(default_factory=set)
    time_seen: int | None = None  # the last lap time the car showed during this lap

    def update(
        self, car: CarState, session: SessionInfo, timestamp: float
    ) -> dict[str, Any] | None:
        lap = car.current_lap
        if lap is None:
            return None
        row = None
        if self.lap is not None and lap == self.lap + 1 and self.last_seen is not None:
            row = self._finished_lap(car, timestamp)
        elif (
            self.lap == lap
            and self.last_seen is not None
            and car.result_status is ResultStatus.FINISHED
            and car.last_lap_ms is not None
            and car.last_lap_ms != self.time_seen
        ):
            row = self._finished_lap(car, timestamp)  # the final lap, closed by the flag
        if self.lap != lap:
            self._start(lap)
        self._observe(car, session)
        return row

    def _start(self, lap: int) -> None:
        self.lap = lap
        self.sectors = ()
        self.in_pit = None
        self.safety_car = set()

    def _observe(self, car: CarState, session: SessionInfo) -> None:
        self.last_seen = car
        self.time_seen = car.last_lap_ms
        if len(car.sector_times_ms) > len(self.sectors):
            self.sectors = car.sector_times_ms
        if car.pit_status is not None:
            self.in_pit = bool(self.in_pit) or car.pit_status is not PitStatus.NONE
        if session.safety_car is not None:
            self.safety_car.add(session.safety_car)

    def _finished_lap(self, now: CarState, timestamp: float) -> dict[str, Any]:
        before = self.last_seen
        assert before is not None
        lap_time_ms = now.last_lap_ms
        sectors = self.sectors
        # The third sector is never reported on its own: it is what is left of the lap.
        if len(sectors) == 2 and lap_time_ms is not None and lap_time_ms > sum(sectors):
            sectors = (*sectors, lap_time_ms - sum(sectors))
        return {
            "car": now.index,
            "driver": now.driver_name or before.driver_name,
            "lap": self.lap,
            "lap_time_ms": lap_time_ms,
            "sector_times_ms": sectors,
            "position": now.position,
            "gap_to_leader_ms": now.gap_to_leader_ms,
            # Tyres and fuel are read before the line: a stop at the end of the lap
            # swaps the tyres in the very next update.
            "compound_visual": before.compound_visual,
            "compound_actual": before.compound_actual,
            "tyre_age_laps": before.tyre_age_laps,
            "wear_pct": before.wear_pct,
            "fuel_kg": before.fuel_kg,
            "pit_stops": now.pit_stops,
            "penalties_s": now.penalties_s,
            "pit": self.in_pit,
            "safety_car": self._safety_car_label(),
            "timestamp": timestamp,
        }

    def _safety_car_label(self) -> str | None:
        if SafetyCarStatus.FULL in self.safety_car:
            return SafetyCarStatus.FULL.value
        if SafetyCarStatus.VIRTUAL in self.safety_car:
            return SafetyCarStatus.VIRTUAL.value
        if SafetyCarStatus.NONE in self.safety_car:
            return SafetyCarStatus.NONE.value
        return None


class SessionRecorder:
    """Records one session. Create it at the start, call ``finish`` at the end."""

    def __init__(
        self,
        writer: SessionWriter,
        info: SessionInfo | None,
        started_at: float,
        driver_name: str,
    ) -> None:
        self.writer = writer
        self._info = info
        self._started_at = started_at
        self._driver_name = driver_name
        self._trackers: dict[int, _LapTracker] = {}
        self._last_state: RaceState | None = None
        self._last_checkpoint: float | None = None
        self.write_meta(STATUS_PARTIAL)

    @property
    def directory(self) -> Path:
        return self.writer.directory

    def on_state(self, state: RaceState) -> None:
        self._last_state = state
        self._info = state.session
        for car in state.cars:
            row = self._trackers.setdefault(car.index, _LapTracker()).update(
                car, state.session, state.timestamp
            )
            if row is not None:
                self.writer.append(store.LAPS, row)
        if (
            self._last_checkpoint is None
            or state.timestamp - self._last_checkpoint >= CHECKPOINT_INTERVAL_S
        ):
            self._last_checkpoint = state.timestamp
            self.write_meta(STATUS_PARTIAL)

    def on_game_event(self, event: GameEvent) -> None:
        if event.type is GameEventType.UDP_ACTION:
            return  # button presses say nothing about the race
        self.writer.append(store.GAME_EVENTS, event)

    def on_engineer_event(self, event: EngineerEvent) -> None:
        self.writer.append(store.ENGINEER_EVENTS, event)

    def on_radio_spoken(self, message: RadioMessage, timestamp: float) -> None:
        self.writer.append(store.RADIO, {"timestamp": timestamp, **_as_dict(message)})

    def finish(self, status: str, ended_at: float | None, info: SessionInfo | None = None) -> None:
        """Write the final ``meta.json`` and close the files."""
        if info is not None:
            self._info = info
        try:
            self.write_meta(status, ended_at)
        finally:
            self.writer.close()

    def write_meta(self, status: str, ended_at: float | None = None) -> None:
        meta: dict[str, Any] = {
            "format_version": store.FORMAT_VERSION,
            "status": status,
            "started_at": self._started_at,
            "driver_name": self._driver_name,
            "session": self._info,
        }
        if ended_at is not None:
            meta["ended_at"] = ended_at
        state = self._last_state
        if state is not None:
            meta["updated_at"] = state.timestamp
            meta["player"] = {
                "index": state.player.index,
                "driver_name": state.player.driver_name,
                "team": state.player.team,
            }
            meta["standings"] = [_standing(car) for car in state.cars]
        self.writer.write_meta(meta)


def _as_dict(message: RadioMessage) -> dict[str, Any]:
    return {
        "text": message.text,
        "lang": message.lang,
        "priority": message.priority,
        "source": message.source,
        "valid_for_s": message.valid_for_s,
        "interrupts": message.interrupts,
    }


def _standing(car: CarState) -> dict[str, Any]:
    return {
        "index": car.index,
        "driver_name": car.driver_name,
        "team": car.team,
        "is_player": car.is_player,
        "is_ai": car.is_ai,
        "position": car.position,
        "grid_position": car.grid_position,
        "result_status": car.result_status,
        "current_lap": car.current_lap,
        "best_lap_ms": car.best_lap_ms,
        "pit_stops": car.pit_stops,
        "penalties_s": car.penalties_s,
        "warnings": car.warnings,
        "stints": car.stints,
    }
