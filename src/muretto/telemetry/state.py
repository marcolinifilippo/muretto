"""Builds ``RaceState`` from the stream of packets.

The builder keeps the latest packet of each kind and a little memory of its own
(tyre stints of every car, the player's laps). ``snapshot()`` turns all of it into
an immutable ``RaceState``. It describes, it never judges: no advice in here.

Packets may be lost or arrive after a gap: everything is derived from differences
between "what I saw last" and "what I see now", never from counting packets.

Sessions, as seen on a real console:
- a new ``session_uid`` starts a new session and everything is forgotten;
- in the menus the game sends packets with uid 0, which belong to no session;
- after a session ends the game keeps sending its results under the old uid for a
  while. To be safe against one arriving late, a uid that was left is never taken
  back;
- the session clock going backwards means a flashback or a restart: laps and tyre
  stints that have been undone are dropped.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from muretto.core.types import (
    ActualCompound,
    CarLap,
    CarState,
    ForecastSample,
    LapRecord,
    RaceState,
    SessionInfo,
    SessionType,
    Stint,
    TyreSet,
    VisualCompound,
)
from muretto.telemetry import gamedata
from muretto.telemetry.packets import (
    NUM_CARS,
    LapData,
    Packet,
    PacketCarDamage,
    PacketCarStatus,
    PacketCarTelemetry,
    PacketFinalClassification,
    PacketLapData,
    PacketMotion,
    PacketParticipants,
    PacketSession,
    PacketSessionHistory,
    PacketTyreSets,
)

_INVALID = 0  # LapData.result_status of an empty slot
_GRID_UNKNOWN = 255
_STINT_RUNNING = 255
# The session clock going back by more than this is a flashback or a restart.
# Packets of the same frame carry the same time, so reordering cannot trigger it.
_REWIND_S = 1.0


@dataclass(slots=True)
class _StintTracker:
    """Follows the tyres of one car and notices when they are changed."""

    stints: list[Stint] = field(default_factory=list)
    _age: int | None = None

    def update(
        self,
        visual: VisualCompound | None,
        actual: ActualCompound | None,
        age: int,
        lap: int,
        lap_distance_m: float,
        track_length_m: float,
    ) -> None:
        if visual is None and actual is None:
            return  # no tyre data for this car (restricted telemetry)
        if not self.stints:
            start = lap - age
            self.stints.append(
                Stint(
                    compound_visual=visual,
                    compound_actual=actual,
                    start_lap=start if start >= 1 else None,
                )
            )
        else:
            current = self.stints[-1]
            changed = (current.compound_visual, current.compound_actual) != (visual, actual)
            if changed or (self._age is not None and age < self._age):
                # Tyres fitted after the line belong to the new lap; fitted in a pit
                # box before the line, they start with the next one.
                before_line = track_length_m > 0 and lap_distance_m > track_length_m / 2
                last_lap = lap if before_line else lap - 1
                fresh = Stint(
                    compound_visual=visual, compound_actual=actual, start_lap=last_lap + 1
                )
                if current.start_lap is not None and last_lap < current.start_lap:
                    # The old set never completed a lap (tyres swapped on the grid
                    # or after a restart): it was not a stint.
                    self.stints[-1] = fresh
                else:
                    self.stints[-1] = replace(current, end_lap=last_lap)
                    self.stints.append(fresh)
        self._age = age

    def rewind(self, lap: int) -> None:
        """The car is back on ``lap`` (flashback, restart): undo what came after.

        A stint that began on this very lap is dropped too: if its tyres are still
        on the car, the next update sees the change and adds it again.
        """
        while len(self.stints) > 1 and (self.stints[-1].start_lap or 0) >= lap:
            self.stints.pop()
        if self.stints and self.stints[-1].end_lap is not None:
            self.stints[-1] = replace(self.stints[-1], end_lap=None)
        self._age = None  # the age going down is not a tyre change this time


class StateBuilder:
    def __init__(self) -> None:
        self.session_uid: int | None = None
        self.stale_packets = 0  # packets of a session that was already left
        self._left: set[int] = set()
        self._reset()

    def restart(self) -> None:
        """Forget everything about the current session: the game has restarted it."""
        self._reset()

    def has_left(self, session_uid: int) -> bool:
        """True for a session that was current once and is not any more."""
        return session_uid in self._left

    @property
    def session_time_s(self) -> float:
        """The game's session clock in the latest packet."""
        return self._session_time

    def _reset(self) -> None:
        self._session_time = 0.0
        self._rewound = False
        self._timestamp: float | None = None
        self._player_index: int | None = None
        self._session: PacketSession | None = None
        self._lap_data: PacketLapData | None = None
        self._participants: PacketParticipants | None = None
        self._telemetry: PacketCarTelemetry | None = None
        self._status: PacketCarStatus | None = None
        self._damage: PacketCarDamage | None = None
        self._motion: PacketMotion | None = None
        self._tyre_sets: dict[int, PacketTyreSets] = {}  # by car index
        self._history: dict[int, PacketSessionHistory] = {}
        # The CarLap tuple of each car, rebuilt only when its history packet is replaced.
        self._car_laps: dict[int, tuple[PacketSessionHistory, tuple[CarLap, ...]]] = {}
        self._stints: dict[int, _StintTracker] = {}
        self._laps: dict[int, LapRecord] = {}  # the player's completed laps
        self._player_lap: LapData | None = None  # the player's lap data before the latest
        self.final_classification: PacketFinalClassification | None = None

    # ------------------------------------------------------------------- feeding

    def feed(self, packet: Packet, timestamp: float) -> bool:
        """Take in one packet, received at ``timestamp`` (Unix seconds).

        Returns False for a packet that belongs to no session or to one already left.
        """
        header = packet.header
        uid = header.session_uid
        if uid == 0:
            return False
        if uid != self.session_uid:
            if uid in self._left:
                self.stale_packets += 1
                return False
            if self.session_uid is not None:
                self._left.add(self.session_uid)
            self.session_uid = uid
            self._reset()
        elif header.session_time_s < self._session_time - _REWIND_S:
            self._rewound = True
            # The game's history still describes the undone laps for a moment.
            self._history.clear()
            self._car_laps.clear()
        self._session_time = header.session_time_s
        self._timestamp = timestamp
        self._player_index = header.player_car_index

        if isinstance(packet, PacketLapData):
            self._on_lap_data(packet)
        elif isinstance(packet, PacketCarStatus):
            self._status = packet
            self._update_stints()
        elif isinstance(packet, PacketSession):
            self._session = packet
        elif isinstance(packet, PacketCarTelemetry):
            self._telemetry = packet
        elif isinstance(packet, PacketCarDamage):
            self._damage = packet
        elif isinstance(packet, PacketMotion):
            self._motion = packet
        elif isinstance(packet, PacketTyreSets):
            if packet.car_index < NUM_CARS:
                self._tyre_sets[packet.car_index] = packet
        elif isinstance(packet, PacketParticipants):
            self._participants = packet
        elif isinstance(packet, PacketSessionHistory):
            if packet.car_index < NUM_CARS:
                self._history[packet.car_index] = packet
        elif isinstance(packet, PacketFinalClassification):
            self.final_classification = packet
        return True

    def _on_lap_data(self, packet: PacketLapData) -> None:
        self._lap_data = packet
        index = self._player_index
        if index is None or index >= NUM_CARS:
            self._rewound = False
            return
        now = packet.cars[index]
        if self._rewound:
            self._rewound = False
            for car_index, tracker in self._stints.items():
                tracker.rewind(packet.cars[car_index].current_lap_num)
            self._laps = {n: r for n, r in self._laps.items() if n < now.current_lap_num}
            self._player_lap = None
        before = self._player_lap
        if before is not None:
            if now.current_lap_num == before.current_lap_num + 1:
                self._record_lap(before, now)
            elif now.current_lap_num < before.current_lap_num:
                # Gone back (flashback, restart): forget the laps that are undone.
                self._laps = {n: r for n, r in self._laps.items() if n < now.current_lap_num}
        self._player_lap = now

    def _record_lap(self, before: LapData, now: LapData) -> None:
        """The player has just crossed the line: keep what the car looked like."""
        index = self._player_index
        assert index is not None
        lap_time = now.last_lap_time_ms or None
        sectors: tuple[int, ...] = ()
        if lap_time and before.sector1_ms and before.sector2_ms:
            third = lap_time - before.sector1_ms - before.sector2_ms
            if third > 0:
                sectors = (before.sector1_ms, before.sector2_ms, third)
        status = self._status.cars[index] if self._status else None
        damage = self._damage.cars[index] if self._damage else None
        self._laps[before.current_lap_num] = LapRecord(
            lap=before.current_lap_num,
            lap_time_ms=lap_time,
            sector_times_ms=sectors,
            compound_visual=(
                gamedata.VISUAL_COMPOUND.get(status.visual_tyre_compound) if status else None
            ),
            compound_actual=(
                gamedata.ACTUAL_COMPOUND.get(status.actual_tyre_compound) if status else None
            ),
            wear_pct=gamedata.wheels(damage.tyres_wear_pct) if damage else None,
            fuel_kg=status.fuel_in_tank_kg if status else None,
            position=now.car_position or None,
        )

    def _update_stints(self) -> None:
        if self._status is None or self._lap_data is None:
            return
        track_length = self._session.track_length_m if self._session else 0
        for index, status in enumerate(self._status.cars):
            lap = self._lap_data.cars[index]
            if lap.result_status == _INVALID:
                continue
            self._stints.setdefault(index, _StintTracker()).update(
                gamedata.VISUAL_COMPOUND.get(status.visual_tyre_compound),
                gamedata.ACTUAL_COMPOUND.get(status.actual_tyre_compound),
                status.tyres_age_laps,
                lap.current_lap_num,
                lap.lap_distance_m,
                track_length,
            )

    # ------------------------------------------------------------------ snapshot

    def snapshot(self) -> RaceState | None:
        """The current state, or None while there is not enough to describe a session.

        None also when there is no player car: in the menus and when spectating.
        """
        session, lap_data, index = self._session, self._lap_data, self._player_index
        if session is None or lap_data is None or self._timestamp is None:
            return None
        if index is None or index >= NUM_CARS or session.is_spectating:
            return None
        if lap_data.cars[index].result_status == _INVALID:
            return None

        info = self._session_info(session, index)
        cars = [
            self._car(i, info.session_type, is_player=i == index)
            for i, lap in enumerate(lap_data.cars)
            if lap.result_status != _INVALID
        ]
        cars.sort(key=lambda car: (car.position is None, car.position or 0, car.index))
        player = next(car for car in cars if car.is_player)
        return RaceState(
            timestamp=self._timestamp,
            session=info,
            player=player,
            cars=tuple(cars),
            lap_history=self._lap_history(index),
        )

    def session_info(self) -> SessionInfo | None:
        """What is known about the session, also before there is a full state."""
        if self._session is None:
            return None
        return self._session_info(self._session, self._player_index)

    def _session_info(self, session: PacketSession, player_index: int | None) -> SessionInfo:
        kind = gamedata.session_type(session.session_type)
        has_player = player_index is not None and player_index < NUM_CARS
        status = self._status.cars[player_index] if self._status and has_player else None
        return SessionInfo(
            session_uid=session.header.session_uid,
            session_type=kind,
            track_id=session.track_id if session.track_id >= 0 else None,
            track_name=gamedata.TRACKS.get(session.track_id),
            track_length_m=float(session.track_length_m) if session.track_length_m else None,
            qualifying_part=gamedata.qualifying_part(session.session_type),
            one_shot_qualifying=gamedata.one_shot_qualifying(session.session_type),
            total_laps=session.total_laps if kind is SessionType.RACE else None,
            time_left_s=float(session.time_left_s),
            weather_now=gamedata.WEATHER.get(session.weather),
            track_temp_c=float(session.track_temp_c),
            air_temp_c=float(session.air_temp_c),
            # The game sends the forecast of the whole weekend: keep this session's.
            forecast=tuple(
                ForecastSample(
                    minutes_ahead=sample.time_offset_min,
                    weather=gamedata.WEATHER.get(sample.weather),
                    rain_probability_pct=float(sample.rain_pct),
                    track_temp_c=float(sample.track_temp_c),
                    air_temp_c=float(sample.air_temp_c),
                )
                for sample in session.forecast
                if sample.session_type == session.session_type
            ),
            safety_car=gamedata.SAFETY_CAR.get(session.safety_car_status),
            # The flag shown to the player: the game has no single flag for the track.
            flag=gamedata.FLAG.get(status.vehicle_fia_flags) if status else None,
            pit_speed_limit_kph=float(session.pit_speed_limit_kph) or None,
            pit_window_ideal_lap=session.pit_window_ideal_lap or None,
            pit_window_latest_lap=session.pit_window_latest_lap or None,
            pit_rejoin_position=session.pit_rejoin_position or None,
            is_online=bool(session.network_game),
            packet_format=session.header.packet_format,
        )

    def _tyre_set_list(self, index: int) -> tuple[TyreSet, ...] | None:
        """The sets the game lists for the car, or None if it has not sent them yet."""
        packet = self._tyre_sets.get(index)
        if packet is None:
            return None
        session_code = self._session.session_type if self._session else 0
        return tuple(
            TyreSet(
                compound_visual=gamedata.VISUAL_COMPOUND.get(one.visual_compound),
                compound_actual=gamedata.ACTUAL_COMPOUND.get(one.actual_compound),
                wear_pct=float(one.wear_pct),
                available=bool(one.available),
                fitted=number == packet.fitted_index,
                life_left_laps=one.life_left_laps,
                usable_laps=one.usable_life_laps,
                lap_delta_ms=one.lap_delta_ms,
                recommended=bool(session_code) and one.recommended_session == session_code,
            )
            for number, one in enumerate(packet.sets)
            if one.actual_compound in gamedata.ACTUAL_COMPOUND  # the rest is padding
        )

    def _car(self, index: int, kind: SessionType, *, is_player: bool) -> CarState:
        assert self._lap_data is not None
        lap = self._lap_data.cars[index]
        participant = self._participants.participants[index] if self._participants else None
        # Online, a driver may hide their car data from the others: the game then
        # sends placeholders, which must not be passed on as real values.
        restricted = not is_player and participant is not None and participant.your_telemetry == 0
        status = self._status.cars[index] if self._status and not restricted else None
        damage = self._damage.cars[index] if self._damage and not restricted else None
        telemetry = self._telemetry.cars[index] if self._telemetry and not restricted else None
        history = self._history.get(index)
        motion = self._motion.cars[index] if self._motion else None
        stints = self._stints_of(index)
        is_race = kind is SessionType.RACE
        leader = lap.car_position == 1

        visual = gamedata.VISUAL_COMPOUND.get(status.visual_tyre_compound) if status else None
        actual = gamedata.ACTUAL_COMPOUND.get(status.actual_tyre_compound) if status else None
        if status is not None and (visual is not None or actual is not None):
            tyre_age: int | None = status.tyres_age_laps
        elif stints and stints[-1].start_lap is not None:
            tyre_age = max(lap.current_lap_num - stints[-1].start_lap, 0)
        else:
            tyre_age = None

        sectors: tuple[int, ...] = ()
        if lap.sector >= 1 and lap.sector1_ms:
            sectors = (lap.sector1_ms,)
            if lap.sector >= 2 and lap.sector2_ms:
                sectors = (lap.sector1_ms, lap.sector2_ms)

        best_lap = None
        if history is not None and 1 <= history.best_lap_time_lap_num <= len(history.laps):
            best_lap = history.laps[history.best_lap_time_lap_num - 1].lap_time_ms or None

        return CarState(
            index=index,
            is_player=is_player,
            driver_name=(participant.name or None) if participant else None,
            team=gamedata.TEAMS.get(participant.team_id) if participant else None,
            is_ai=bool(participant.ai_controlled) if participant else None,
            position=lap.car_position or None,
            # The game counts the grid from 0.
            grid_position=(
                lap.grid_position + 1 if is_race and lap.grid_position != _GRID_UNKNOWN else None
            ),
            current_lap=lap.current_lap_num,
            sector=lap.sector + 1,
            lap_distance_m=lap.lap_distance_m,
            world_x_m=motion.world_position_x_m if motion else None,
            world_z_m=motion.world_position_z_m if motion else None,
            result_status=gamedata.RESULT_STATUS.get(lap.result_status),
            last_lap_ms=lap.last_lap_time_ms or None,
            best_lap_ms=best_lap,
            current_lap_ms=lap.current_lap_time_ms,
            sector_times_ms=sectors,
            laps=self._car_lap_list(index, restricted),
            best_sectors_ms=self._best_sectors(index, restricted),
            # Gaps only mean something in a race. A zero for a car that is not
            # leading is the game's "not available" (seen while cars are in the pits).
            gap_to_leader_ms=(
                (0 if leader else lap.delta_to_race_leader_ms or None) if is_race else None
            ),
            gap_to_ahead_ms=(
                (lap.delta_to_car_in_front_ms or None) if is_race and not leader else None
            ),
            compound_visual=visual,
            compound_actual=actual,
            tyre_age_laps=tyre_age,
            wear_pct=gamedata.wheels(damage.tyres_wear_pct) if damage else None,
            tyre_damage_pct=gamedata.wheels(damage.tyres_damage_pct) if damage else None,
            tyre_sets=self._tyre_set_list(index) if is_player else None,
            surface_temp_c=gamedata.wheels(telemetry.tyres_surface_temp_c) if telemetry else None,
            inner_temp_c=gamedata.wheels(telemetry.tyres_inner_temp_c) if telemetry else None,
            pit_status=gamedata.PIT_STATUS.get(lap.pit_status),
            pit_stops=lap.num_pit_stops,
            stints=stints,
            fuel_kg=status.fuel_in_tank_kg if status else None,
            fuel_remaining_laps=status.fuel_remaining_laps if status else None,
            ers_store_pct=(
                min(max(status.ers_store_energy_j / gamedata.ERS_STORE_MAX_J * 100, 0.0), 100.0)
                if status
                else None
            ),
            ers_mode=gamedata.ERS_MODE.get(status.ers_deploy_mode) if status else None,
            ers_deployed_lap_mj=status.ers_deployed_this_lap_j / 1e6 if status else None,
            ers_harvested_lap_mj=(
                (status.ers_harvested_this_lap_mguk_j + status.ers_harvested_this_lap_mguh_j) / 1e6
                if status
                else None
            ),
            drs_allowed=bool(status.drs_allowed) if status else None,
            front_left_wing_damage_pct=(
                float(damage.front_left_wing_damage_pct) if damage else None
            ),
            front_right_wing_damage_pct=(
                float(damage.front_right_wing_damage_pct) if damage else None
            ),
            rear_wing_damage_pct=float(damage.rear_wing_damage_pct) if damage else None,
            floor_damage_pct=float(damage.floor_damage_pct) if damage else None,
            engine_damage_pct=float(damage.engine_damage_pct) if damage else None,
            gearbox_damage_pct=float(damage.gearbox_damage_pct) if damage else None,
            penalties_s=lap.penalties_s,
            warnings=lap.total_warnings,
            unserved_drive_through=lap.num_unserved_drive_through,
            unserved_stop_go=lap.num_unserved_stop_go,
            speed_kph=float(telemetry.speed_kph) if telemetry and is_player else None,
            throttle=telemetry.throttle if telemetry and is_player else None,
            brake=telemetry.brake if telemetry and is_player else None,
            steer=telemetry.steer if telemetry and is_player else None,
            gear=telemetry.gear if telemetry and is_player else None,
        )

    def _car_lap_list(self, index: int, restricted: bool) -> tuple[CarLap, ...]:
        """The completed laps of a car from its history (the lap in progress is left out)."""
        history = self._history.get(index)
        if history is None or restricted:
            return ()
        cached = self._car_laps.get(index)
        if cached is not None and cached[0] is history:
            return cached[1]
        laps = []
        for number, timed in enumerate(history.laps, start=1):
            if not timed.lap_time_ms:
                continue  # the lap in progress, or one the game did not time
            sectors = (timed.sector1_ms or None, timed.sector2_ms or None, timed.sector3_ms or None)
            flags = timed.valid_flags
            laps.append(
                CarLap(
                    lap=number,
                    lap_time_ms=timed.lap_time_ms,
                    sector_times_ms=sectors,
                    valid=bool(flags & 1),
                    sectors_valid=(bool(flags & 2), bool(flags & 4), bool(flags & 8)),
                )
            )
        result = tuple(laps)
        self._car_laps[index] = (history, result)
        return result

    def _best_sectors(self, index: int, restricted: bool) -> tuple[int | None, ...]:
        """The best time of each sector over the session, from the laps the game names."""
        history = self._history.get(index)
        if history is None or restricted:
            return (None, None, None)
        best: list[int | None] = []
        for number, attr in (
            (history.best_sector1_lap_num, "sector1_ms"),
            (history.best_sector2_lap_num, "sector2_ms"),
            (history.best_sector3_lap_num, "sector3_ms"),
        ):
            timed = history.laps[number - 1] if 1 <= number <= len(history.laps) else None
            best.append((getattr(timed, attr) or None) if timed is not None else None)
        return (best[0], best[1], best[2])

    def _stints_of(self, index: int) -> tuple[Stint, ...]:
        """The stints seen by the tracker, completed with the earlier ones from the
        game's own history when muretto was started with the race already running."""
        tracker = self._stints.get(index)
        tracked = list(tracker.stints) if tracker else []
        history = self._history.get(index)
        missing = len(history.tyre_stints) - len(tracked) if history else 0
        if history is None or missing <= 0:
            return tuple(tracked)
        earlier: list[Stint] = []
        start = 1
        for stint in history.tyre_stints[:missing]:
            if stint.end_lap == _STINT_RUNNING:
                break
            # The game's end lap is one less than the last lap driven on the set
            # (checked on a real race at Silverstone).
            end = stint.end_lap + 1
            earlier.append(
                Stint(
                    compound_visual=gamedata.VISUAL_COMPOUND.get(stint.visual_compound),
                    compound_actual=gamedata.ACTUAL_COMPOUND.get(stint.actual_compound),
                    start_lap=start,
                    end_lap=end,
                )
            )
            start = end + 1
        if earlier and tracked and len(earlier) == missing:
            tracked[0] = replace(tracked[0], start_lap=start)
        return (*earlier, *tracked)

    def _lap_history(self, index: int) -> tuple[LapRecord, ...]:
        """The player's completed laps: what was seen at the line, with the game's
        own times on top (they also cover laps driven before muretto started)."""
        assert self._lap_data is not None
        current_lap = self._lap_data.cars[index].current_lap_num
        history = self._history.get(index)
        records: list[LapRecord] = []
        # The game's history only has a time for laps that are complete, so it also
        # tells about the last lap of the race, after which the lap count stands still.
        timed_laps = sum(1 for lap in history.laps if lap.lap_time_ms) if history else 0
        for number in range(1, max(current_lap, timed_laps + 1)):
            record = self._laps.get(number)
            timed = history.laps[number - 1] if history and number <= len(history.laps) else None
            if timed is not None and timed.lap_time_ms:
                record = record or LapRecord(lap=number)
                sectors = (timed.sector1_ms, timed.sector2_ms, timed.sector3_ms)
                record = replace(
                    record,
                    lap_time_ms=timed.lap_time_ms,
                    sector_times_ms=sectors if all(sectors) else record.sector_times_ms,
                )
            if record is not None:
                records.append(record)
        return tuple(records)
