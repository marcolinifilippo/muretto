"""Builds a ``LapTrace`` for every lap of every car, from the stream of packets.

The game sends, many times per second and for every car, where it is on the lap
(LapData), where it is in the world (Motion) and what the driver is doing
(CarTelemetry). Packets of the same frame are put together and become one sample
per car; at the line the samples of the lap are resampled on a fixed distance grid.

What the real data taught us (see tests/coach/data/README.md):
- time comes from the game (the lap timer in LapData), never from arrival: after a
  Wi-Fi hole the queued packets arrive in a burst, all at once;
- a lap starts where the lap distance comes back near zero, not where the lap number
  changes: in qualifying the out-lap already counts as lap 1, with a negative
  distance, and the flying lap keeps that number;
- the first lap of a race starts after the line, from the grid;
- in the pit lane and before the start the game drives the car and reports its own
  aids and settings (ABS on, full traction control, differential at 90): those
  samples do not count for the lap's aids, setup or ``setup_changed``. The game
  keeps driving for a few hundred metres after the pit exit and no field says when
  it hands back the car, so on a lap with ``pit_lane`` those may still be the game's;
- a restart in a time trial keeps the lap number: the lap timer goes back to zero,
  the car is put on a run-up before the line (at Monaco 543 m, distance 2780 to 3323,
  timer still zero) and the lap begins again at the line. What was driven before the
  restart and the run-up are not part of the lap.

Missing data stays missing: a grid point with no sample close enough on both sides
is None, and a lap seen for less than ``min_coverage`` of its length is dropped.
After a flashback the undone samples are forgotten; a lap already published that
the flashback undoes is published again when it is completed again, with the same
session, car and lap: the later one replaces the earlier.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from muretto.core.types import (
    Assists,
    BrakingAssist,
    CarSetup,
    LapContext,
    LapTrace,
    RacingLine,
    SessionType,
    TimeTrialLap,
    TractionControl,
    Wheels,
)
from muretto.telemetry import gamedata
from muretto.telemetry.packets import (
    NUM_CARS,
    CarMotion,
    CarStatus,
    CarTelemetry,
    LapData,
    MotionEx,
    Packet,
    PacketCarDamage,
    PacketCarSetups,
    PacketCarStatus,
    PacketCarTelemetry,
    PacketEvent,
    PacketLapData,
    PacketMotion,
    PacketMotionEx,
    PacketParticipants,
    PacketSession,
    PacketTimeTrial,
    Parser,
)
from muretto.telemetry.packets import (
    CarSetup as GameCarSetup,
)
from muretto.telemetry.recording import read_recording

STEP_M = 5.0
# Two samples further apart than this are a hole: nothing is drawn between them.
# At 300 km/h the game sends a sample every 4.4 m, so this is about five lost packets.
MAX_GAP_M = 25.0
MIN_COVERAGE = 0.5  # share of the grid that must be known to publish a lap
_REWIND_S = 1.0  # as in state.py: the clock going back this much is a flashback
_START_TIMER_S = 1.0  # a first sample later than this into the lap did not see the line
_RESTART_S = 1.0  # the lap timer going back this much within a lap is a restart
_EMPTY_SLOT = 0  # LapData.result_status
_IN_GARAGE = 0  # LapData.driver_status
_GEARBOX_AUTOMATIC = 3
_GHOST_TOLERANCE_MS = 500  # the ghost's timer at the line against the TimeTrial lap time

_TRACTION_CONTROL = {0: TractionControl.OFF, 1: TractionControl.MEDIUM, 2: TractionControl.FULL}
_BRAKING_ASSIST = {
    0: BrakingAssist.OFF,
    1: BrakingAssist.LOW,
    2: BrakingAssist.MEDIUM,
    3: BrakingAssist.HIGH,
}
_RACING_LINE = {0: RacingLine.OFF, 1: RacingLine.CORNERS, 2: RacingLine.FULL}

# The channels of a trace, in the order a sample stores them, and how a value
# between two samples is found: "linear" interpolates, "step" takes the nearer one.
_CHANNELS: tuple[tuple[str, str], ...] = (
    ("time_s", "linear"),
    ("speed_kph", "linear"),
    ("throttle", "linear"),
    ("brake", "linear"),
    ("steer", "linear"),
    ("gear", "step"),
    ("x_m", "linear"),
    ("y_m", "linear"),
    ("z_m", "linear"),
    ("drs_open", "step"),
    ("ers_store_pct", "linear"),
    ("ers_mode", "step"),
    ("ers_deployed_mj", "linear"),
    ("ers_harvested_mj", "linear"),
    ("tyre_surface_temp_c", "linear"),
    ("wheel_slip_ratio", "linear"),
    ("wheel_slip_angle_deg", "linear"),
    ("wheel_lat_force_n", "linear"),
    ("gap_ahead_s", "linear"),
    ("safety_car", "step"),
)
_TIME = 0
# Channels that are None as a whole when no sample of the lap has them.
_OPTIONAL = {
    "drs_open",
    "ers_store_pct",
    "ers_mode",
    "ers_deployed_mj",
    "ers_harvested_mj",
    "tyre_surface_temp_c",
    "wheel_slip_ratio",
    "wheel_slip_angle_deg",
    "wheel_lat_force_n",
    "gap_ahead_s",
    "safety_car",
}


@dataclass(slots=True)
class _Sample:
    session_time_s: float
    distance_m: float
    values: tuple[Any, ...]  # one per _CHANNELS
    pit_lane: bool
    invalid: bool
    brake_bias_pct: int | None
    diff_on_throttle_pct: int | None

    @property
    def driven(self) -> bool:
        """True if the driver has the car. In the pit lane, and before the lap timer
        starts, the game drives and reports its own aids and settings (seen in the
        data: ABS on, full traction control, differential at 90)."""
        return not self.pit_lane and self.values[_TIME] > 0


@dataclass(slots=True)
class _Lap:
    number: int
    # What the car had at the start of the lap, or, for a lap begun in the pit lane
    # or before the start, when the driver took the car (settled).
    context: dict[str, Any]
    samples: list[_Sample] = field(default_factory=list)
    published: bool = False
    settled: bool = False
    sector1_ms: int = 0  # the game's sector times, as last seen during the lap
    sector2_ms: int = 0
    waiting_for_line: bool = False  # restarted: on the run-up, the timer has not started


@dataclass(slots=True)
class LapStats:
    published: int = 0
    dropped: int = 0  # seen too little, or the track length was unknown
    stale_frames: int = 0  # packets of a frame older than the one being built


class LapTraceBuilder:
    """Feed it every packet; it returns the traces of the laps that just ended."""

    def __init__(
        self,
        *,
        step_m: float = STEP_M,
        max_gap_m: float = MAX_GAP_M,
        min_coverage: float = MIN_COVERAGE,
    ) -> None:
        self.step_m = step_m
        self.max_gap_m = max_gap_m
        self.min_coverage = min_coverage
        self.stats = LapStats()
        self._left: set[int] = set()
        self.session_uid: int | None = None
        self._reset()

    def _reset(self) -> None:
        self._frame: int | None = None
        self._frame_has_laps = False
        self._session_time = 0.0
        self._player_index: int | None = None
        self._session: PacketSession | None = None
        self._participants: PacketParticipants | None = None
        self._lap_data: PacketLapData | None = None
        self._motion: PacketMotion | None = None
        self._motion_ex: PacketMotionEx | None = None
        self._telemetry: PacketCarTelemetry | None = None
        self._status: PacketCarStatus | None = None
        self._setups: PacketCarSetups | None = None
        self._damage: PacketCarDamage | None = None
        self._time_trial: PacketTimeTrial | None = None
        self._laps: dict[int, dict[int, _Lap]] = {}  # car -> lap number -> lap
        # Time trial ghost: car -> (its own lap counter, last distance, last timer). The game never
        # advances the ghost's lap number, so its laps are told apart by the line.
        self._ghost_laps: dict[int, tuple[int, float, float]] = {}
        # The ghost replays the same lap every time the player crosses the line: each
        # (car, lap time) is published once, from the first complete replay.
        self._ghost_done: set[tuple[int, int]] = set()

    # ----------------------------------------------------------------- packets

    def feed(self, packet: Packet) -> list[LapTrace]:
        header = packet.header
        uid = header.session_uid
        if uid == 0 or uid in self._left:
            return []
        done: list[LapTrace] = []
        if uid != self.session_uid:
            if self.session_uid is not None:
                self._left.add(self.session_uid)
            self.session_uid = uid
            self._reset()
        if self._frame is not None and header.overall_frame < self._frame:
            self.stats.stale_frames += 1
            return []
        if self._frame is not None and header.overall_frame != self._frame:
            done = self._end_frame()
        self._frame = header.overall_frame
        if header.session_time_s < self._session_time - _REWIND_S:
            self._rewind(header.session_time_s)
        self._session_time = header.session_time_s
        self._player_index = header.player_car_index

        if isinstance(packet, PacketLapData):
            self._lap_data = packet
            self._frame_has_laps = True
        elif isinstance(packet, PacketMotion):
            self._motion = packet
        elif isinstance(packet, PacketMotionEx):
            self._motion_ex = packet
        elif isinstance(packet, PacketCarTelemetry):
            self._telemetry = packet
        elif isinstance(packet, PacketCarStatus):
            self._status = packet
        elif isinstance(packet, PacketCarSetups):
            self._setups = packet
        elif isinstance(packet, PacketCarDamage):
            self._damage = packet
        elif isinstance(packet, PacketTimeTrial):
            # The game also sends packets with no rival (all zero): keep the last real one.
            if packet.rival.lap_time_ms > 0:
                self._time_trial = packet
        elif isinstance(packet, PacketSession):
            self._session = packet
        elif isinstance(packet, PacketParticipants):
            self._participants = packet
        elif isinstance(packet, PacketEvent):
            if packet.code == "SEND":  # session ended: what is unfinished stays so
                self._left.add(uid)
                self._reset()
            elif packet.code == "SSTA" and self._laps:  # a restart of the same session
                self._reset()
                self._frame = header.overall_frame
        return done

    def flush(self) -> list[LapTrace]:
        """Take in the frame being built. Call it when no packet will follow."""
        done = self._end_frame()
        self._frame = None
        return done

    # ----------------------------------------------------------------- samples

    def _end_frame(self) -> list[LapTrace]:
        if not self._frame_has_laps or self._lap_data is None:
            return []
        self._frame_has_laps = False
        done: list[LapTrace] = []
        for index, lap in enumerate(self._lap_data.cars[:NUM_CARS]):
            ghost = index == self._ghost_index()
            # The ghost's LapData says "invalid result" all the time: it is still driving.
            if not ghost and (lap.result_status == _EMPTY_SLOT or lap.driver_status == _IN_GARAGE):
                continue
            trace = self._take(index, lap)
            if trace is not None:
                done.append(trace)
        return done

    def _take(self, index: int, lap: LapData) -> LapTrace | None:
        """Add the sample of one car. Returns the trace of the lap it just ended."""
        if lap.lap_distance_m < 0:  # before the line: not part of any timed lap yet
            return None
        laps = self._laps.setdefault(index, {})
        ghost = index == self._ghost_index()
        number = self._ghost_number(index, lap) if ghost else lap.current_lap_num
        trace = None
        current = laps.get(number)
        if current is None:
            ended = laps.get(number - 1)
            ended_ms = self._ghost_time(ended) if ghost else lap.last_lap_time_ms
            if ended is not None and not ended.published and ended_ms > 0:
                ended.published = True
                trace = self._trace(index, ended, ended_ms)
                if ghost and trace is not None:
                    seen = (index, ended_ms)
                    if seen in self._ghost_done:
                        trace = None
                    elif trace.complete:
                        self._ghost_done.add(seen)
            current = laps[number] = _Lap(number, self._context(index))
            for old in [n for n in laps if n < number - 1]:
                del laps[old]
        sector1 = lap.sector1_minutes_part * 60_000 + lap.sector1_ms_part
        sector2 = lap.sector2_minutes_part * 60_000 + lap.sector2_ms_part
        if sector1 > 0:
            current.sector1_ms = sector1
        if sector2 > 0:
            current.sector2_ms = sector2
        timer_s = lap.current_lap_time_ms / 1000
        if current.samples and timer_s < current.samples[-1].values[_TIME] - _RESTART_S:
            self._restart(index, current)
        if current.waiting_for_line:
            if timer_s <= 0:
                return trace
            current.waiting_for_line = False
        sample = self._sample(index, lap)
        if not current.samples or sample.distance_m > current.samples[-1].distance_m:
            current.samples.append(sample)
            if not current.settled and sample.driven:
                current.context = self._context(index)
                current.settled = True
        return trace

    def _restart(self, index: int, lap: _Lap) -> None:
        """The driver restarted the lap (time trial): forget it, and the run-up too."""
        lap.samples.clear()
        lap.settled = False
        lap.sector1_ms = lap.sector2_ms = 0
        lap.waiting_for_line = True
        lap.context = self._context(index)

    def _rewind(self, session_time_s: float) -> None:
        """A flashback: forget what happened after the time the game went back to."""
        for laps in self._laps.values():
            for number in list(laps):
                one = laps[number]
                one.samples = [s for s in one.samples if s.session_time_s <= session_time_s]
                if not one.samples:
                    del laps[number]
            if laps:
                # The car is back in this lap: it will end again at the line.
                laps[max(laps)].published = False

    def _ghost_index(self) -> int | None:
        """The car of the time trial ghost, when the game names one other than the player."""
        rival = self._time_trial.rival if self._time_trial else None
        if (
            rival is None
            or rival.lap_time_ms <= 0
            or rival.car_index == self._player_index
            or not 0 <= rival.car_index < NUM_CARS
            or self._session is None
            or gamedata.session_type(self._session.session_type) is not SessionType.TIME_TRIAL
        ):
            return None
        return rival.car_index

    def _ghost_number(self, index: int, lap: LapData) -> int:
        """The ghost's own lap counter. The ghost drives with the player's lap timer, waits on
        the line after its lap, and starts again when the player crosses: a lap ends when its
        timer goes back or its distance falls back to the line."""
        timer_s = lap.current_lap_time_ms / 1000
        number, last_m, last_s = self._ghost_laps.get(index, (1, lap.lap_distance_m, timer_s))
        length = self._session.track_length_m if self._session else 0
        if timer_s < last_s - _RESTART_S or lap.lap_distance_m < last_m - (
            length / 2 if length else 1000.0
        ):
            number += 1
        self._ghost_laps[index] = (number, lap.lap_distance_m, timer_s)
        return number

    def _ghost_time(self, ended: _Lap | None) -> int:
        """The ghost's lap time, from the TimeTrial packet, if the lap just ended is that lap:
        its timer, last read before the line, must be within half a second of it. The ghost
        then waits on the line (distance stays at the track length, the timer goes on until
        the player crosses), so the samples after it are not read. Zero if not that lap."""
        rival = self._time_trial.rival if self._time_trial else None
        length = self._session.track_length_m if self._session else 0
        if rival is None or ended is None or not length:
            return 0
        before_line = [s for s in ended.samples if s.distance_m < length]
        if not before_line:
            return 0
        seen = before_line[-1].values[_TIME]
        if seen is None or abs(seen * 1000 - rival.lap_time_ms) > _GHOST_TOLERANCE_MS:
            return 0
        return rival.lap_time_ms

    def _restricted(self, index: int) -> bool:
        if (
            index == self._player_index
            or index == self._ghost_index()
            or self._participants is None
        ):
            return False
        return self._participants.participants[index].your_telemetry == 0

    def _sample(self, index: int, lap: LapData) -> _Sample:
        restricted = self._restricted(index)
        motion: CarMotion | None = self._motion.cars[index] if self._motion else None
        telemetry: CarTelemetry | None = (
            self._telemetry.cars[index] if self._telemetry and not restricted else None
        )
        status: CarStatus | None = (
            self._status.cars[index] if self._status and not restricted else None
        )
        setup = self._setup_of(index)
        extra: MotionEx | None = (
            self._motion_ex.car if self._motion_ex and index == self._player_index else None
        )
        if telemetry is not None:
            speed: float | None = float(telemetry.speed_kph)
        elif motion is not None:  # the world velocity is public even when telemetry is not
            speed = (
                math.hypot(
                    motion.world_velocity_x_mps,
                    motion.world_velocity_y_mps,
                    motion.world_velocity_z_mps,
                )
                * 3.6
            )
        else:
            speed = None
        values = (
            lap.current_lap_time_ms / 1000,
            speed,
            telemetry.throttle if telemetry else None,
            telemetry.brake if telemetry else None,
            telemetry.steer if telemetry else None,
            telemetry.gear if telemetry else None,
            motion.world_position_x_m if motion else None,
            motion.world_position_y_m if motion else None,
            motion.world_position_z_m if motion else None,
            bool(telemetry.drs) if telemetry else None,
            (
                min(max(status.ers_store_energy_j / gamedata.ERS_STORE_MAX_J * 100, 0.0), 100.0)
                if status
                else None
            ),
            gamedata.ERS_MODE.get(status.ers_deploy_mode) if status else None,
            status.ers_deployed_this_lap_j / 1e6 if status else None,
            (
                (status.ers_harvested_this_lap_mguk_j + status.ers_harvested_this_lap_mguh_j) / 1e6
                if status
                else None
            ),
            gamedata.wheels(telemetry.tyres_surface_temp_c) if telemetry else None,
            gamedata.wheels(extra.wheel_slip_ratio) if extra else None,
            gamedata.wheels(tuple(math.degrees(a) for a in extra.wheel_slip_angle))
            if extra
            else None,
            gamedata.wheels(extra.wheel_lat_force) if extra else None,
            # The game sends 0 when it has no gap to give: the leader, a qualifying lap
            # (seen: 0 for the whole lap), the standing start. Read as touching, that
            # would call every one of those laps traffic.
            (
                lap.delta_to_car_in_front_ms / 1000
                if lap.car_position > 1 and lap.delta_to_car_in_front_ms > 0
                else None
            ),
            self._session.safety_car_status != 0 if self._session else None,
        )
        return _Sample(
            session_time_s=self._session_time,
            distance_m=lap.lap_distance_m,
            values=values,
            pit_lane=lap.pit_status != 0,
            invalid=bool(lap.current_lap_invalid),
            brake_bias_pct=status.front_brake_bias_pct if status else None,
            diff_on_throttle_pct=setup.on_throttle_pct if setup else None,
        )

    def _setup_of(self, index: int) -> GameCarSetup | None:
        if self._setups is None or self._restricted(index):
            return None
        setup = self._setups.cars[index]
        if setup.front_wing == 0 and setup.rear_wing == 0 and setup.fuel_load_kg == 0:
            return None  # an empty slot, or a car whose setup the game hides
        return setup

    def _rival(self, index: int, session_type: SessionType | None) -> TimeTrialLap | None:
        """The ghost the time trial shows the player, when the game names one."""
        rival = self._time_trial.rival if self._time_trial else None
        if (
            rival is None
            or index not in (self._player_index, self._ghost_index())
            or session_type is not SessionType.TIME_TRIAL
            or rival.lap_time_ms <= 0
        ):
            return None
        sectors = (rival.sector1_ms, rival.sector2_ms, rival.sector3_ms)
        return TimeTrialLap(
            lap_time_ms=rival.lap_time_ms,
            sector_times_ms=sectors,
            team=gamedata.TEAMS.get(rival.team_id),
            traction_control=bool(rival.traction_control),
            anti_lock_brakes=bool(rival.anti_lock_brakes),
            gearbox_assist=bool(rival.gearbox_assist),
            equal_car_performance=bool(rival.equal_car_performance),
            custom_setup=bool(rival.custom_setup),
            valid=bool(rival.valid),
        )

    def _wear(self, index: int) -> Wheels | None:
        """Tyre wear of a car now, None if unknown (or hidden by the driver's settings)."""
        if self._damage is None or self._restricted(index):
            return None
        return gamedata.wheels(self._damage.cars[index].tyres_wear_pct)

    # ----------------------------------------------------------------- context

    def _context(self, index: int) -> dict[str, Any]:
        """What the car has at the start of a lap."""
        is_player = index == self._player_index
        restricted = self._restricted(index)
        status = self._status.cars[index] if self._status and not restricted else None
        session = self._session
        participant = self._participants.participants[index] if self._participants else None
        setup = self._setup_of(index)
        assists = None
        if status is not None:
            assists = Assists(
                traction_control=_TRACTION_CONTROL.get(status.traction_control),
                anti_lock_brakes=bool(status.anti_lock_brakes),
            )
            if index == self._ghost_index() and self._time_trial is not None:
                # The aids the ghost was driven with, as the TimeTrial packet says.
                rival = self._time_trial.rival
                level = assists.traction_control
                assists = Assists(
                    traction_control=(
                        TractionControl.OFF
                        if not rival.traction_control
                        else (level if level is not TractionControl.OFF else None)
                    ),
                    anti_lock_brakes=bool(rival.anti_lock_brakes),
                    automatic_gears=bool(rival.gearbox_assist),
                )
            if is_player and session is not None and session.gearbox_assist:
                assists = Assists(
                    traction_control=assists.traction_control,
                    anti_lock_brakes=assists.anti_lock_brakes,
                    braking_assist=_BRAKING_ASSIST.get(session.braking_assist),
                    steering_assist=bool(session.steering_assist),
                    automatic_gears=session.gearbox_assist == _GEARBOX_AUTOMATIC,
                    racing_line=_RACING_LINE.get(session.dynamic_racing_line),
                )
        return {
            "car_index": index,
            "is_player": is_player,
            "driver_name": (participant.name or None) if participant else None,
            "team": gamedata.TEAMS.get(participant.team_id) if participant else None,
            "session_uid": self.session_uid,
            "session_type": gamedata.session_type(session.session_type) if session else None,
            "one_shot_qualifying": (
                session.session_type == gamedata.ONE_SHOT_QUALIFYING if session else None
            ),
            "track_id": session.track_id if session and session.track_id >= 0 else None,
            "track_name": gamedata.TRACKS.get(session.track_id) if session else None,
            "track_length_m": (
                float(session.track_length_m) if session and session.track_length_m else None
            ),
            "weather": gamedata.WEATHER.get(session.weather) if session else None,
            "track_temp_c": float(session.track_temp_c) if session else None,
            "air_temp_c": float(session.air_temp_c) if session else None,
            "compound_visual": (
                gamedata.VISUAL_COMPOUND.get(status.visual_tyre_compound) if status else None
            ),
            "compound_actual": (
                gamedata.ACTUAL_COMPOUND.get(status.actual_tyre_compound) if status else None
            ),
            "tyre_age_laps": status.tyres_age_laps if status else None,
            "fuel_kg": status.fuel_in_tank_kg if status else None,
            "tyre_wear_start_pct": self._wear(index),
            "assists": assists,
            "setup": _setup(setup) if setup else None,
        }

    # ------------------------------------------------------------------- trace

    def _trace(self, index: int, lap: _Lap, lap_time_ms: int) -> LapTrace | None:
        context = dict(lap.context)
        length = context["track_length_m"]
        if length is None and self._session is not None and self._session.track_length_m:
            length = context["track_length_m"] = float(self._session.track_length_m)
        if length is None or not lap.samples:
            self.stats.dropped += 1
            return None
        # Who drives and where do not change during a lap: if they were not known
        # at the start (the lap began before those packets), take them from now.
        fresh = self._context(index)
        for key in _LATE_KEYS:
            if context[key] is None:
                context[key] = fresh[key]
        if context["session_type"] is None:
            context["session_type"] = SessionType.UNKNOWN
        # Called on the first sample of the next lap: the wear now is the lap's end.
        context["tyre_wear_end_pct"] = self._wear(index)
        samples = lap.samples
        ghost = (
            self._rival(index, context["session_type"]) if index == self._ghost_index() else None
        )
        driven = [s for s in samples if s.driven]
        biases = {s.brake_bias_pct for s in driven if s.brake_bias_pct is not None}
        diffs = {s.diff_on_throttle_pct for s in driven if s.diff_on_throttle_pct is not None}
        # The garage bias in CarSetups may not follow the driver's changes; the one in
        # CarStatus is the car's own, so the lap's bias is that at its first driven point.
        live_bias = next((s.brake_bias_pct for s in driven if s.brake_bias_pct is not None), None)
        if live_bias is not None and context["setup"] is not None:
            context["setup"] = replace(context["setup"], front_brake_bias_pct=float(live_bias))
        trace = self._resample(
            samples,
            length,
            LapContext(
                lap=lap.number,
                lap_time_ms=lap_time_ms,
                # The ghost's sectors and validity are in the TimeTrial packet, not in its LapData.
                valid=ghost.valid if ghost else not samples[-1].invalid,
                pit_lane=any(s.pit_lane for s in samples),
                setup_changed=len(biases) > 1 or len(diffs) > 1,
                sector_times_ms=ghost.sector_times_ms if ghost else _sectors(lap, lap_time_ms),
                time_trial_rival=self._rival(index, context["session_type"]),
                **context,
            ),
            lap_time_ms / 1000,
        )
        known = sum(value is not None for value in trace.time_s)
        if known < self.min_coverage * len(trace):
            self.stats.dropped += 1
            return None
        self.stats.published += 1
        return trace

    def _resample(
        self, samples: list[_Sample], length_m: float, context: LapContext, lap_time_s: float
    ) -> LapTrace:
        # The game goes on counting a little past the track length before the lap
        # number changes; the line itself is placed with the official lap time.
        points: list[tuple[float, tuple[Any, ...]]] = [
            (s.distance_m, s.values) for s in samples if s.distance_m < length_m
        ]
        if points:
            first, last = points[0], points[-1]
            # The line is a known point when the car was seen right across it: time
            # is zero at the start and the lap time at the end, the rest is held.
            if 0 < first[0] <= self.max_gap_m and first[1][_TIME] <= _START_TIMER_S:
                points.insert(0, (0.0, (0.0, *first[1][1:])))
            if last[0] >= length_m - self.max_gap_m:
                points.append((length_m, (lap_time_s, *last[1][1:])))
        else:
            points = [(length_m, (None,) * len(_CHANNELS))]
        count = int(length_m // self.step_m) + 1
        grid = [i * self.step_m for i in range(count)]
        columns = _interpolate(points, grid, self.max_gap_m)
        channels: dict[str, tuple[Any, ...] | None] = {}
        for (name, _), column in zip(_CHANNELS, columns, strict=True):
            if name in _OPTIONAL and all(value is None for value in column):
                channels[name] = None
            else:
                channels[name] = tuple(column)
        return LapTrace(context=context, step_m=self.step_m, distance_m=tuple(grid), **channels)


_LATE_KEYS = {
    "driver_name",
    "team",
    "session_type",
    "one_shot_qualifying",
    "track_id",
    "track_name",
    "track_length_m",
    "weather",
    "track_temp_c",
    "air_temp_c",
}


def _sectors(lap: _Lap, lap_time_ms: int) -> tuple[int, int, int] | None:
    """The lap's three sectors, the third from the lap time; None if not all seen."""
    first, second = lap.sector1_ms, lap.sector2_ms
    third = lap_time_ms - first - second
    if first <= 0 or second <= 0 or third <= 0:
        return None
    return first, second, third


def _setup(setup: GameCarSetup) -> CarSetup:
    return CarSetup(
        front_wing=setup.front_wing,
        rear_wing=setup.rear_wing,
        diff_on_throttle_pct=float(setup.on_throttle_pct),
        diff_off_throttle_pct=float(setup.off_throttle_pct),
        front_camber_deg=setup.front_camber,
        rear_camber_deg=setup.rear_camber,
        front_toe_deg=setup.front_toe,
        rear_toe_deg=setup.rear_toe,
        front_suspension=setup.front_suspension,
        rear_suspension=setup.rear_suspension,
        front_anti_roll_bar=setup.front_anti_roll_bar,
        rear_anti_roll_bar=setup.rear_anti_roll_bar,
        front_ride_height=setup.front_ride_height,
        rear_ride_height=setup.rear_ride_height,
        brake_pressure_pct=float(setup.brake_pressure_pct),
        front_brake_bias_pct=float(setup.brake_bias_pct),
        engine_braking_pct=float(setup.engine_braking_pct),
        tyre_pressure_psi=gamedata.wheels(
            (
                setup.tyre_pressure_rl_psi,
                setup.tyre_pressure_rr_psi,
                setup.tyre_pressure_fl_psi,
                setup.tyre_pressure_fr_psi,
            )
        ),
        ballast=setup.ballast,
        fuel_load_kg=setup.fuel_load_kg,
    )


def _interpolate(
    points: list[tuple[float, tuple[Any, ...]]], grid: list[float], max_gap_m: float
) -> list[list[Any]]:
    """One column per channel, one value per grid point. ``points`` go forward."""
    width = len(_CHANNELS)
    kinds = [kind == "linear" for _, kind in _CHANNELS]
    columns: list[list[Any]] = [[] for _ in range(width)]
    missing = (None,) * width
    last = len(points) - 1
    i = 0
    for d in grid:
        while i < last and points[i + 1][0] <= d:
            i += 1
        d0, v0 = points[i]
        if d0 == d:
            row: tuple[Any, ...] = v0
        elif d0 > d or i == last or points[i + 1][0] - d0 > max_gap_m:
            row = missing  # before the first sample, after the last, or in a hole
        else:
            d1, v1 = points[i + 1]
            share = (d - d0) / (d1 - d0)
            row = tuple(
                _between(a, b, share) if linear else (a if share < 0.5 else b)
                for a, b, linear in zip(v0, v1, kinds, strict=True)
            )
        for column, value in zip(columns, row, strict=True):
            column.append(value)
    return columns


def _between(a: Any, b: Any, share: float) -> Any:
    if a is None or b is None:
        return None
    if isinstance(a, Wheels):
        return Wheels(
            a.front_left + (b.front_left - a.front_left) * share,
            a.front_right + (b.front_right - a.front_right) * share,
            a.rear_left + (b.rear_left - a.rear_left) * share,
            a.rear_right + (b.rear_right - a.rear_right) * share,
        )
    return a + (b - a) * share


def traces_from_recording(path: Path | str, **options: float) -> Iterator[LapTrace]:
    """Every lap trace a recording gives, in the order the laps ended."""
    parser = Parser()
    builder = LapTraceBuilder(**options)
    for _, data in read_recording(path):
        packet = parser.parse(data)
        if packet is not None:
            yield from builder.feed(packet)
    yield from builder.flush()
