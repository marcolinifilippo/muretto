"""Turns the simulated race into the packets the game would send."""

from __future__ import annotations

import math

from muretto.sim.race import (
    DRIVERS,
    PIT_SPEED_LIMIT_KPH,
    PLAYER_INDEX,
    TRACK_ID,
    TRACK_LENGTH_M,
    SimCar,
    SimEvent,
    SimRace,
)
from muretto.telemetry import packets as p

_RACE = 15  # the game's session type
_FORECAST_MINUTES = (0, 5, 10, 15, 30, 45, 60)
_POINTS = (25, 18, 15, 12, 10, 8, 6, 4, 2, 1)
_ERS_MAX_J = 4_000_000.0
_EMPTY_LAP = p._LAP_DATA.unpack(bytes(p._LAP_DATA.size))
_EMPTY_STATUS = p._CAR_STATUS.unpack(bytes(p._CAR_STATUS.size))
_EMPTY_DAMAGE = p._CAR_DAMAGE.unpack(bytes(p._CAR_DAMAGE.size))
_EMPTY_TELEMETRY = p._CAR_TELEMETRY.unpack(bytes(p._CAR_TELEMETRY.size))
_EMPTY_PARTICIPANT = p._PARTICIPANT.unpack(bytes(p._PARTICIPANT.size))


def _split(milliseconds: int) -> tuple[int, int]:
    """Milliseconds as the game's (ms part, minutes part)."""
    milliseconds = max(milliseconds, 0)
    return milliseconds % 60_000, min(milliseconds // 60_000, 255)


def _slots(records: list, empty: object) -> tuple:
    return (*records, *[empty] * (p.NUM_CARS - len(records)))


class Encoder:
    def __init__(self, race: SimRace) -> None:
        self.race = race
        self.frame = 0

    def _header(self, packet_id: int) -> p.Header:
        return p.Header(
            packet_format=p.PACKET_FORMAT_2025,
            game_year=25,
            game_major_version=1,
            game_minor_version=0,
            packet_version=1,
            packet_id=packet_id,
            session_uid=self.race.session_uid,
            session_time_s=self.race.time_s,
            frame=self.frame,
            overall_frame=self.frame,
            player_car_index=PLAYER_INDEX,
            secondary_player_car_index=p.NO_CAR,
        )

    def tick(self, events: list[SimEvent]) -> list[bytes]:
        """The datagrams for the current instant: events first, then the state.

        Like the game, the fast packets go out every time and the slow ones in turn.
        """
        frame = self.frame
        packets: list[p.Packet] = [self.event(event) for event in events]
        packets += [self.lap_data(), self.car_telemetry(), self.car_status()]
        if frame % 2 == 0:
            packets.append(self.car_damage())
        if frame % 10 == 0:
            packets.append(self.session())
        if frame % 100 == 0:
            packets.append(self.participants())
        if self.race.finished:
            # The last word on everybody, whatever the turn was.
            packets += [self.session_history(car.index) for car in self.race.cars]
            packets.append(self.final_classification())
        else:
            packets.append(self.session_history(frame % len(self.race.cars)))
        self.frame += 1
        return [p.encode(packet) for packet in packets]

    # ------------------------------------------------------------------ packets

    def event(self, event: SimEvent) -> p.PacketEvent:
        layout = p.EVENT_DETAILS.get(event.code)
        detail = layout.cls(*event.values) if layout is not None else None
        return p.PacketEvent(self._header(p.PacketId.EVENT), event.code, detail)

    def session(self) -> p.PacketSession:
        race = self.race
        now = race.time_s
        flag = 3 if race.safety_car else 0  # yellow
        return p.PacketSession(
            header=self._header(p.PacketId.SESSION),
            weather=race.weather,
            track_temp_c=race.track_temp_at(now),
            air_temp_c=race.track_temp_at(now) - 9,
            total_laps=race.total_laps,
            track_length_m=round(TRACK_LENGTH_M),
            session_type=_RACE,
            track_id=TRACK_ID,
            formula=0,
            time_left_s=max(7200 - round(now), 0),
            duration_s=7200,
            pit_speed_limit_kph=PIT_SPEED_LIMIT_KPH,
            game_paused=0,
            is_spectating=0,
            spectator_car_index=p.NO_CAR,
            marshal_zones=tuple(p.MarshalZone(zone / 14, flag) for zone in range(14)),
            safety_car_status=race.safety_car,
            network_game=0,
            forecast=tuple(
                p.ForecastEntry(
                    session_type=_RACE,
                    time_offset_min=minutes,
                    weather=race.weather_at(now + minutes * 60),
                    track_temp_c=race.track_temp_at(now + minutes * 60),
                    track_temp_change=2,
                    air_temp_c=race.track_temp_at(now + minutes * 60) - 9,
                    air_temp_change=2,
                    rain_pct=race.rain_pct_at(now + minutes * 60),
                )
                for minutes in _FORECAST_MINUTES
            ),
            forecast_accuracy=0,
            ai_difficulty=80,
            pit_window_ideal_lap=race.total_laps // 2,
            pit_window_latest_lap=race.total_laps // 2 + 2,
            pit_rejoin_position=0,
        )

    def lap_data(self) -> p.PacketLapData:
        race = self.race
        records = []
        for car in race.cars:
            sector1 = _split(car.sector1_ms)
            sector2 = _split(car.sector2_ms)
            ahead = _split(car.gap_ahead_ms)
            leader = _split(car.gap_leader_ms)
            in_pits = {"in": 1, "box": 2, "out": 1}.get(car.pit_state or "", 0)
            records.append(
                p.LapData(
                    last_lap_time_ms=car.last_lap_ms,
                    current_lap_time_ms=(
                        0
                        if not car.racing
                        else max(round((race.time_s - car.lap_started_s) * 1000), 0)
                    ),
                    sector1_ms_part=sector1[0],
                    sector1_minutes_part=sector1[1],
                    sector2_ms_part=sector2[0],
                    sector2_minutes_part=sector2[1],
                    delta_to_car_in_front_ms_part=ahead[0],
                    delta_to_car_in_front_minutes_part=ahead[1],
                    delta_to_race_leader_ms_part=leader[0],
                    delta_to_race_leader_minutes_part=leader[1],
                    lap_distance_m=car.lap_distance_m,
                    total_distance_m=car.total_m,
                    safety_car_delta_s=0.0,
                    car_position=car.position,
                    current_lap_num=car.lap,
                    pit_status=in_pits,
                    num_pit_stops=car.stops,
                    sector=car.sector,
                    current_lap_invalid=0,
                    penalties_s=car.penalties_s,
                    total_warnings=0,
                    corner_cutting_warnings=0,
                    num_unserved_drive_through=0,
                    num_unserved_stop_go=0,
                    grid_position=car.grid - 1,  # the game counts the grid from 0
                    driver_status=4 if not car.pit_state else 2,
                    result_status=7 if car.retired else 3 if car.finished else 2,
                    pit_lane_timer_active=1 if car.pit_state else 0,
                    pit_lane_time_in_lane_ms=0,
                    pit_stop_timer_ms=0,
                    pit_stop_should_serve_pen=0,
                    speed_trap_fastest_kph=0.0,
                    speed_trap_fastest_lap=0,
                )
            )
        return p.PacketLapData(self._header(p.PacketId.LAP_DATA), _slots(records, _EMPTY_LAP))

    def car_telemetry(self) -> p.PacketCarTelemetry:
        race = self.race
        records = []
        for car in race.cars:
            profile = race.speed_profile(car)
            kph = car.speed_mps * 3.6 * profile
            wave = (profile - 1.0) / 0.35  # -1 braking zones, +1 flat out
            surface = round(88 + car.wear_pct * 0.15 - (14 if race.raining else 0))
            records.append(
                p.CarTelemetry(
                    speed_kph=round(kph),
                    throttle=0.0 if kph == 0 else 1.0 if wave >= 0 else 0.25,
                    steer=round(0.4 * math.sin(car.lap_distance_m / 150), 3),
                    brake=0.8 if wave < -0.7 else 0.0,
                    clutch=0,
                    gear=0 if kph == 0 else min(max(int(kph // 42) + 1, 1), 8),
                    engine_rpm=4000 + round(kph * 25) if kph else 3500,
                    drs=0,
                    rev_lights_pct=min(round(kph / 3.4), 100),
                    rev_lights_bits=0,
                    brakes_temp_c=(450, 450, 600, 600),
                    tyres_surface_temp_c=(surface, surface - 2, surface + 6, surface + 1),
                    tyres_inner_temp_c=(surface + 8, surface + 6, surface + 12, surface + 8),
                    engine_temp_c=110,
                    tyres_pressure_psi=(21.5, 21.5, 23.0, 23.0),
                    surface_type=(0, 0, 0, 0),
                )
            )
        return p.PacketCarTelemetry(
            self._header(p.PacketId.CAR_TELEMETRY), _slots(records, _EMPTY_TELEMETRY)
        )

    def car_status(self) -> p.PacketCarStatus:
        race = self.race
        records = []
        for car in race.cars:
            lap_fraction = (car.lap_distance_m % TRACK_LENGTH_M) / TRACK_LENGTH_M
            laps_left = race.total_laps - (car.lap - 1) - lap_fraction
            close = 0 < car.gap_ahead_ms < 1000
            records.append(
                p.CarStatus(
                    traction_control=0,
                    anti_lock_brakes=0,
                    fuel_mix=1,
                    front_brake_bias_pct=56,
                    pit_limiter_status=1 if car.pit_state else 0,
                    fuel_in_tank_kg=car.fuel_kg,
                    fuel_capacity_kg=110.0,
                    fuel_remaining_laps=car.fuel_kg / 1.8 - laps_left,
                    max_rpm=13000,
                    idle_rpm=3500,
                    max_gears=9,
                    drs_allowed=1 if race.drs_enabled and close and not car.pit_state else 0,
                    drs_activation_distance_m=0,
                    actual_tyre_compound=car.compound[1],
                    visual_tyre_compound=car.compound[0],
                    tyres_age_laps=car.tyre_age,
                    vehicle_fia_flags=3 if race.safety_car else 0,
                    engine_power_ice_w=500_000.0,
                    engine_power_mguk_w=0.0 if race.safety_car else 120_000.0,
                    ers_store_energy_j=_ERS_MAX_J
                    * (0.25 + 0.6 * abs(math.sin(math.pi * lap_fraction))),
                    ers_deploy_mode=0 if race.safety_car else 1,
                    ers_harvested_this_lap_mguk_j=0.0,
                    ers_harvested_this_lap_mguh_j=0.0,
                    ers_deployed_this_lap_j=0.0,
                    network_paused=0,
                )
            )
        return p.PacketCarStatus(
            self._header(p.PacketId.CAR_STATUS), _slots(records, _EMPTY_STATUS)
        )

    def car_damage(self) -> p.PacketCarDamage:
        records = []
        for car in self.race.cars:
            wear = car.wear_pct
            # Game order: rear left, rear right, front left, front right.
            per_wheel = tuple(min(wear * share, 100.0) for share in (0.8, 0.7, 1.3, 1.0))
            records.append(
                p.CarDamage(
                    per_wheel,
                    (0, 0, 0, 0),
                    (0, 0, 0, 0),
                    (0, 0, 0, 0),
                    car.wing_damage_pct,
                    *([0] * 17),
                )
            )
        return p.PacketCarDamage(
            self._header(p.PacketId.CAR_DAMAGE), _slots(records, _EMPTY_DAMAGE)
        )

    def participants(self) -> p.PacketParticipants:
        records = [
            p.Participant(
                ai_controlled=0 if car.index == PLAYER_INDEX else 1,
                driver_id=car.index,
                network_id=255,
                team_id=car.team_id,
                my_team=0,
                race_number=car.race_number,
                nationality=0,
                name=car.name,
                your_telemetry=1,
                show_online_names=1,
                tech_level=0,
                platform=255,
                num_colours=0,
                livery_colours=(0,) * 12,
            )
            for car in self.race.cars
        ]
        return p.PacketParticipants(
            self._header(p.PacketId.PARTICIPANTS), len(DRIVERS), _slots(records, _EMPTY_PARTICIPANT)
        )

    def session_history(self, index: int) -> p.PacketSessionHistory:
        car = self.race.cars[index]
        laps = [
            p.LapHistory(
                lap.lap_ms,
                *_split(lap.sector1_ms),
                *_split(lap.sector2_ms),
                *_split(lap.sector3_ms),
                0x0F,
            )
            for lap in car.laps
        ]
        if car.racing:
            laps.append(p.LapHistory(0, 0, 0, 0, 0, 0, 0, 0x0F))  # the lap in progress
        times = [lap.lap_ms for lap in car.laps]

        def best(values: list[int]) -> int:
            return values.index(min(values)) + 1 if values else 0

        return p.PacketSessionHistory(
            header=self._header(p.PacketId.SESSION_HISTORY),
            car_index=index,
            num_laps=len(laps),
            best_lap_time_lap_num=best(times),
            best_sector1_lap_num=best([lap.sector1_ms for lap in car.laps]),
            best_sector2_lap_num=best([lap.sector2_ms for lap in car.laps]),
            best_sector3_lap_num=best([lap.sector3_ms for lap in car.laps]),
            laps=tuple(laps),
            tyre_stints=self._stints(car),
        )

    @staticmethod
    def _stints(car: SimCar) -> tuple[p.TyreStint, ...]:
        # The game's end lap is one less than the last lap driven on the set.
        return tuple(
            p.TyreStint(
                end_lap=255 if stint.end_lap is None else max(stint.end_lap - 1, 0),
                actual_compound=stint.compound[1],
                visual_compound=stint.compound[0],
            )
            for stint in car.stints
        )

    def final_classification(self) -> p.PacketFinalClassification:
        records = []
        for car in self.race.cars:
            stints = self._stints(car)
            pad = [0] * (p.MAX_TYRE_STINTS - len(stints))
            records.append(
                p.FinalClassification(
                    position=car.position,
                    num_laps=len(car.laps),
                    grid_position=car.grid - 1,
                    points=_POINTS[car.position - 1] if car.position <= 10 and car.finished else 0,
                    num_pit_stops=car.stops,
                    result_status=7 if car.retired else 3,
                    result_reason=0,
                    best_lap_time_ms=car.best_lap_ms,
                    total_race_time_s=sum(lap.lap_ms for lap in car.laps) / 1000,
                    penalties_time_s=car.penalties_s,
                    num_penalties=1 if car.penalties_s else 0,
                    num_tyre_stints=len(stints),
                    tyre_stints_actual=(*[s.actual_compound for s in stints], *pad),
                    tyre_stints_visual=(*[s.visual_compound for s in stints], *pad),
                    tyre_stints_end_laps=(*[s.end_lap for s in stints], *pad),
                )
            )
        empty = p._FINAL_CLASSIFICATION.unpack(bytes(p._FINAL_CLASSIFICATION.size))
        return p.PacketFinalClassification(
            self._header(p.PacketId.FINAL_CLASSIFICATION), len(DRIVERS), _slots(records, empty)
        )
