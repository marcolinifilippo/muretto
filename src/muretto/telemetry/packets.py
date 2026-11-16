"""The game's UDP packets, format 2025, as plain Python records.

Written from EA's public UDP specification. Records keep the game's own numbers
(ids, wheel order, units): turning them into the shared types is the state
builder's job. The mapping tables for ids live in ``gamedata.py``.

Every record declares its binary layout next to its fields, with ``struct`` codes
in ``Annotated``. The same declaration is used to read packets and to write them
(the simulator sends real packets), so the two cannot drift apart.

Per-wheel arrays are in the game's order: rear left, rear right, front left,
front right.
"""

from __future__ import annotations

import dataclasses
import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Annotated, Any, get_type_hints

# --------------------------------------------------------------------------- layout

U8 = Annotated[int, "B"]
I8 = Annotated[int, "b"]
I16 = Annotated[int, "h"]
U16 = Annotated[int, "H"]
U32 = Annotated[int, "I"]
U64 = Annotated[int, "Q"]
F32 = Annotated[float, "f"]
F64 = Annotated[float, "d"]
Name = Annotated[str, "32s"]  # UTF-8, null-terminated
PerWheelU8 = Annotated[tuple[int, ...], "4B"]
PerWheelU16 = Annotated[tuple[int, ...], "4H"]
PerWheelF32 = Annotated[tuple[float, ...], "4f"]
Stints = Annotated[tuple[int, ...], "8B"]

_SCALAR, _TEXT = 0, -1


class Layout[T]:
    """Reads and writes one record type, following its ``Annotated`` struct codes."""

    def __init__(self, cls: type[T]) -> None:
        hints = get_type_hints(cls, include_extras=True)
        self.cls = cls
        self._kinds: list[int] = []  # per field: _SCALAR, _TEXT, or the array length
        codes = "<"
        for field in dataclasses.fields(cls):  # type: ignore[arg-type]
            code: str = hints[field.name].__metadata__[0]
            codes += code
            if code.endswith("s"):
                self._kinds.append(_TEXT)
            elif len(code) > 1:
                self._kinds.append(int(code[:-1]))
            else:
                self._kinds.append(_SCALAR)
        self._struct = struct.Struct(codes)
        self.size = self._struct.size
        self._plain = all(kind == _SCALAR for kind in self._kinds)

    def unpack(self, data: bytes, offset: int = 0) -> T:
        values = self._struct.unpack_from(data, offset)
        if self._plain:
            return self.cls(*values)
        fields: list[Any] = []
        position = 0
        for kind in self._kinds:
            if kind == _SCALAR:
                fields.append(values[position])
                position += 1
            elif kind == _TEXT:
                fields.append(_decode_text(values[position]))
                position += 1
            else:
                fields.append(values[position : position + kind])
                position += kind
        return self.cls(*fields)

    def unpack_array(self, data: bytes, offset: int, count: int) -> tuple[T, ...]:
        return tuple(self.unpack(data, offset + i * self.size) for i in range(count))

    def pack(self, record: T) -> bytes:
        values: list[Any] = []
        for field, kind in zip(dataclasses.fields(record), self._kinds, strict=True):  # type: ignore[arg-type]
            value = getattr(record, field.name)
            if kind == _SCALAR:
                values.append(value)
            elif kind == _TEXT:
                values.append(value.encode("utf-8"))  # struct pads with nulls
            else:
                values.extend(value)
        return self._struct.pack(*values)


def _decode_text(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("utf-8", errors="replace")


# --------------------------------------------------------------------------- header

PACKET_FORMAT_2025 = 2025
NUM_CARS = 22
NO_CAR = 255  # the game's "no car" index


class PacketId(IntEnum):
    MOTION = 0
    SESSION = 1
    LAP_DATA = 2
    EVENT = 3
    PARTICIPANTS = 4
    CAR_SETUPS = 5
    CAR_TELEMETRY = 6
    CAR_STATUS = 7
    FINAL_CLASSIFICATION = 8
    LOBBY_INFO = 9
    CAR_DAMAGE = 10
    SESSION_HISTORY = 11
    TYRE_SETS = 12
    MOTION_EX = 13
    TIME_TRIAL = 14
    LAP_POSITIONS = 15


@dataclass(frozen=True, slots=True)
class Header:
    packet_format: U16
    game_year: U8
    game_major_version: U8
    game_minor_version: U8
    packet_version: U8
    packet_id: U8
    session_uid: U64
    session_time_s: F32
    frame: U32
    overall_frame: U32  # does not go back after a flashback
    player_car_index: U8
    secondary_player_car_index: U8  # 255 without split screen


HEADER = Layout(Header)

# -------------------------------------------------------------------------- session


@dataclass(frozen=True, slots=True)
class _SessionHead:
    weather: U8
    track_temp_c: I8
    air_temp_c: I8
    total_laps: U8
    track_length_m: U16
    session_type: U8
    track_id: I8
    formula: U8
    time_left_s: U16
    duration_s: U16
    pit_speed_limit_kph: U8
    game_paused: U8
    is_spectating: U8
    spectator_car_index: U8
    sli_pro_native_support: U8
    num_marshal_zones: U8


@dataclass(frozen=True, slots=True)
class MarshalZone:
    zone_start: F32  # fraction of the lap, 0 to 1
    zone_flag: I8


@dataclass(frozen=True, slots=True)
class _SessionMid:
    safety_car_status: U8
    network_game: U8
    num_forecast_samples: U8


@dataclass(frozen=True, slots=True)
class ForecastEntry:
    session_type: U8
    time_offset_min: U8
    weather: U8
    track_temp_c: I8
    track_temp_change: I8
    air_temp_c: I8
    air_temp_change: I8
    rain_pct: U8


@dataclass(frozen=True, slots=True)
class _SessionTail:
    forecast_accuracy: U8
    ai_difficulty: U8
    season_link_id: U32
    weekend_link_id: U32
    session_link_id: U32
    pit_window_ideal_lap: U8
    pit_window_latest_lap: U8
    pit_rejoin_position: U8


@dataclass(frozen=True, slots=True)
class _SessionAssists:
    steering_assist: U8  # 0 off, 1 on
    braking_assist: U8  # 0 off, 1 low, 2 medium, 3 high
    gearbox_assist: U8  # 1 manual, 2 manual with suggested gear, 3 automatic
    pit_assist: U8
    pit_release_assist: U8
    ers_assist: U8
    drs_assist: U8
    dynamic_racing_line: U8  # 0 off, 1 corners only, 2 full
    dynamic_racing_line_type: U8  # 0 2D, 1 3D


_SESSION_HEAD = Layout(_SessionHead)
_MARSHAL_ZONE = Layout(MarshalZone)
_SESSION_MID = Layout(_SessionMid)
_FORECAST = Layout(ForecastEntry)
_SESSION_TAIL = Layout(_SessionTail)
_SESSION_ASSISTS = Layout(_SessionAssists)
_SESSION_ASSISTS_FIELDS = tuple(field.name for field in dataclasses.fields(_SessionAssists))
MAX_MARSHAL_ZONES = 21
MAX_FORECAST_SAMPLES = 64


@dataclass(frozen=True, slots=True)
class PacketSession:
    header: Header
    weather: int
    track_temp_c: int
    air_temp_c: int
    total_laps: int
    track_length_m: int
    session_type: int
    track_id: int
    formula: int
    time_left_s: int
    duration_s: int
    pit_speed_limit_kph: int
    game_paused: int
    is_spectating: int
    spectator_car_index: int
    marshal_zones: tuple[MarshalZone, ...]  # only the zones in use
    safety_car_status: int
    network_game: int
    forecast: tuple[ForecastEntry, ...]  # only the samples in use
    forecast_accuracy: int
    ai_difficulty: int
    pit_window_ideal_lap: int
    pit_window_latest_lap: int
    pit_rejoin_position: int
    # Assists of the player, see _SessionAssists for the values. Zero when not set.
    steering_assist: int = 0
    braking_assist: int = 0
    gearbox_assist: int = 0
    pit_assist: int = 0
    pit_release_assist: int = 0
    ers_assist: int = 0
    drs_assist: int = 0
    dynamic_racing_line: int = 0
    dynamic_racing_line_type: int = 0
    # The rest of the packet (rules, weekend structure) is not read.


# ------------------------------------------------------------------------- lap data


@dataclass(frozen=True, slots=True)
class LapData:
    last_lap_time_ms: U32
    current_lap_time_ms: U32
    sector1_ms_part: U16
    sector1_minutes_part: U8
    sector2_ms_part: U16
    sector2_minutes_part: U8
    delta_to_car_in_front_ms_part: U16
    delta_to_car_in_front_minutes_part: U8
    delta_to_race_leader_ms_part: U16
    delta_to_race_leader_minutes_part: U8
    lap_distance_m: F32  # negative before the line on the first lap
    total_distance_m: F32
    safety_car_delta_s: F32
    car_position: U8
    current_lap_num: U8
    pit_status: U8
    num_pit_stops: U8
    sector: U8  # 0, 1 or 2
    current_lap_invalid: U8
    penalties_s: U8
    total_warnings: U8
    corner_cutting_warnings: U8
    num_unserved_drive_through: U8
    num_unserved_stop_go: U8
    grid_position: U8  # counted from 0 (pole is 0), unlike car_position; 255 if unknown
    driver_status: U8
    result_status: U8
    pit_lane_timer_active: U8
    pit_lane_time_in_lane_ms: U16
    pit_stop_timer_ms: U16
    pit_stop_should_serve_pen: U8
    speed_trap_fastest_kph: F32
    speed_trap_fastest_lap: U8

    @property
    def sector1_ms(self) -> int:
        return self.sector1_minutes_part * 60_000 + self.sector1_ms_part

    @property
    def sector2_ms(self) -> int:
        return self.sector2_minutes_part * 60_000 + self.sector2_ms_part

    @property
    def delta_to_car_in_front_ms(self) -> int:
        return self.delta_to_car_in_front_minutes_part * 60_000 + self.delta_to_car_in_front_ms_part

    @property
    def delta_to_race_leader_ms(self) -> int:
        return self.delta_to_race_leader_minutes_part * 60_000 + self.delta_to_race_leader_ms_part


_LAP_DATA = Layout(LapData)


@dataclass(frozen=True, slots=True)
class PacketLapData:
    header: Header
    cars: tuple[LapData, ...]


# --------------------------------------------------------------------------- events


@dataclass(frozen=True, slots=True)
class FastestLap:
    vehicle_index: U8
    lap_time_s: F32


@dataclass(frozen=True, slots=True)
class Retirement:
    vehicle_index: U8
    reason: U8


@dataclass(frozen=True, slots=True)
class DrsDisabled:
    reason: U8


@dataclass(frozen=True, slots=True)
class Vehicle:
    """Detail of the events that only name a car."""

    vehicle_index: U8


@dataclass(frozen=True, slots=True)
class Penalty:
    penalty_type: U8
    infringement_type: U8
    vehicle_index: U8
    other_vehicle_index: U8
    time_s: U8  # 255 when the penalty has no time
    lap_num: U8
    places_gained: U8


@dataclass(frozen=True, slots=True)
class SpeedTrap:
    vehicle_index: U8
    speed_kph: F32
    is_overall_fastest_in_session: U8
    is_driver_fastest_in_session: U8
    fastest_vehicle_index_in_session: U8
    fastest_speed_in_session_kph: F32


@dataclass(frozen=True, slots=True)
class StartLights:
    num_lights: U8


@dataclass(frozen=True, slots=True)
class StopGoServed:
    vehicle_index: U8
    stop_time_s: F32


@dataclass(frozen=True, slots=True)
class Flashback:
    frame: U32
    session_time_s: F32


@dataclass(frozen=True, slots=True)
class Buttons:
    status: U32  # bit flags, see BUTTON_UDP_ACTION_1


@dataclass(frozen=True, slots=True)
class Overtake:
    overtaking_vehicle_index: U8
    being_overtaken_vehicle_index: U8


@dataclass(frozen=True, slots=True)
class SafetyCar:
    safety_car_type: U8  # 0 none, 1 full, 2 virtual, 3 formation lap
    event_type: U8  # 0 deployed, 1 returning, 2 returned, 3 resume race


@dataclass(frozen=True, slots=True)
class Collision:
    vehicle1_index: U8
    vehicle2_index: U8


EventDetail = (
    FastestLap
    | Retirement
    | DrsDisabled
    | Vehicle
    | Penalty
    | SpeedTrap
    | StartLights
    | StopGoServed
    | Flashback
    | Buttons
    | Overtake
    | SafetyCar
    | Collision
)

# Event code -> layout of its detail. None: the event carries no data.
EVENT_DETAILS: dict[str, Layout[Any] | None] = {
    "SSTA": None,  # session started
    "SEND": None,  # session ended
    "FTLP": Layout(FastestLap),
    "RTMT": Layout(Retirement),
    "DRSE": None,  # DRS enabled
    "DRSD": Layout(DrsDisabled),
    "TMPT": Layout(Vehicle),  # team mate in pits
    "CHQF": None,  # chequered flag
    "RCWN": Layout(Vehicle),  # race winner
    "PENA": Layout(Penalty),
    "SPTP": Layout(SpeedTrap),
    "STLG": Layout(StartLights),
    "LGOT": None,  # lights out
    "DTSV": Layout(Vehicle),  # drive through served
    "SGSV": Layout(StopGoServed),
    "FLBK": Layout(Flashback),
    "BUTN": Layout(Buttons),
    "RDFL": None,  # red flag
    "OVTK": Layout(Overtake),
    "SCAR": Layout(SafetyCar),
    "COLL": Layout(Collision),
}

# Bit of "UDP Action 1" in Buttons.status. Actions 2 to 12 are the next bits up.
BUTTON_UDP_ACTION_1 = 0x00100000
NUM_UDP_ACTIONS = 12


def udp_actions(status: int) -> frozenset[int]:
    """The UDP Actions (1 to 12) held down in a ``Buttons.status`` value."""
    return frozenset(
        action
        for action in range(1, NUM_UDP_ACTIONS + 1)
        if status & (BUTTON_UDP_ACTION_1 << (action - 1))
    )


@dataclass(frozen=True, slots=True)
class PacketEvent:
    header: Header
    code: str  # four letters, such as "FTLP"
    detail: EventDetail | None  # None for events without data and for unknown codes


# --------------------------------------------------------------------- participants


@dataclass(frozen=True, slots=True)
class Participant:
    ai_controlled: U8
    driver_id: U8
    network_id: U8
    team_id: U8
    my_team: U8
    race_number: U8
    nationality: U8
    name: Name
    your_telemetry: U8  # 0 restricted, 1 public
    show_online_names: U8
    tech_level: U16
    platform: U8
    num_colours: U8
    livery_colours: Annotated[tuple[int, ...], "12B"]  # four RGB triplets


_PARTICIPANT = Layout(Participant)


@dataclass(frozen=True, slots=True)
class PacketParticipants:
    header: Header
    num_active_cars: int
    participants: tuple[Participant, ...]  # always 22 slots, only the first ones in use


# -------------------------------------------------------------------- car telemetry


@dataclass(frozen=True, slots=True)
class CarTelemetry:
    speed_kph: U16
    throttle: F32  # 0 to 1
    steer: F32  # -1 full left to 1 full right
    brake: F32  # 0 to 1
    clutch: U8
    gear: I8  # -1 reverse, 0 neutral, 1-8
    engine_rpm: U16
    drs: U8
    rev_lights_pct: U8
    rev_lights_bits: U16
    brakes_temp_c: PerWheelU16
    tyres_surface_temp_c: PerWheelU8
    tyres_inner_temp_c: PerWheelU8
    engine_temp_c: U16
    tyres_pressure_psi: PerWheelF32
    surface_type: PerWheelU8


_CAR_TELEMETRY = Layout(CarTelemetry)


@dataclass(frozen=True, slots=True)
class PacketCarTelemetry:
    header: Header
    cars: tuple[CarTelemetry, ...]
    # The three trailing bytes (MFD panels, suggested gear) are not read.


# ----------------------------------------------------------------------- car status


@dataclass(frozen=True, slots=True)
class CarStatus:
    traction_control: U8
    anti_lock_brakes: U8
    fuel_mix: U8
    front_brake_bias_pct: U8
    pit_limiter_status: U8
    fuel_in_tank_kg: F32
    fuel_capacity_kg: F32
    fuel_remaining_laps: F32
    max_rpm: U16
    idle_rpm: U16
    max_gears: U8
    drs_allowed: U8
    drs_activation_distance_m: U16
    actual_tyre_compound: U8
    visual_tyre_compound: U8
    tyres_age_laps: U8
    vehicle_fia_flags: I8
    engine_power_ice_w: F32
    engine_power_mguk_w: F32
    ers_store_energy_j: F32
    ers_deploy_mode: U8
    ers_harvested_this_lap_mguk_j: F32
    ers_harvested_this_lap_mguh_j: F32
    ers_deployed_this_lap_j: F32
    network_paused: U8


_CAR_STATUS = Layout(CarStatus)


@dataclass(frozen=True, slots=True)
class PacketCarStatus:
    header: Header
    cars: tuple[CarStatus, ...]


# ----------------------------------------------------------------------- car damage


@dataclass(frozen=True, slots=True)
class CarDamage:
    tyres_wear_pct: PerWheelF32
    tyres_damage_pct: PerWheelU8
    brakes_damage_pct: PerWheelU8
    tyre_blisters_pct: PerWheelU8
    front_left_wing_damage_pct: U8
    front_right_wing_damage_pct: U8
    rear_wing_damage_pct: U8
    floor_damage_pct: U8
    diffuser_damage_pct: U8
    sidepod_damage_pct: U8
    drs_fault: U8
    ers_fault: U8
    gearbox_damage_pct: U8
    engine_damage_pct: U8
    engine_mguh_wear_pct: U8
    engine_es_wear_pct: U8
    engine_ce_wear_pct: U8
    engine_ice_wear_pct: U8
    engine_mguk_wear_pct: U8
    engine_tc_wear_pct: U8
    engine_blown: U8
    engine_seized: U8


_CAR_DAMAGE = Layout(CarDamage)


@dataclass(frozen=True, slots=True)
class PacketCarDamage:
    header: Header
    cars: tuple[CarDamage, ...]


# --------------------------------------------------------------------------- tyre sets

NUM_TYRE_SETS = 20  # 13 dry and 7 wet slots, listed whether used or not


@dataclass(frozen=True, slots=True)
class TyreSetData:
    actual_compound: U8
    visual_compound: U8
    wear_pct: U8
    available: U8
    recommended_session: U8
    life_left_laps: U8  # counts down from usable_life_laps as the set is used
    usable_life_laps: U8
    lap_delta_ms: I16  # against the fitted set
    fitted: U8


_TYRE_SET = Layout(TyreSetData)


@dataclass(frozen=True, slots=True)
class PacketTyreSets:
    header: Header
    car_index: int
    sets: tuple[TyreSetData, ...]
    fitted_index: int


# ------------------------------------------------------------------ session history


@dataclass(frozen=True, slots=True)
class LapHistory:
    lap_time_ms: U32
    sector1_ms_part: U16
    sector1_minutes_part: U8
    sector2_ms_part: U16
    sector2_minutes_part: U8
    sector3_ms_part: U16
    sector3_minutes_part: U8
    valid_flags: U8  # bit 0 lap valid, bits 1-3 sectors 1-3 valid

    @property
    def sector1_ms(self) -> int:
        return self.sector1_minutes_part * 60_000 + self.sector1_ms_part

    @property
    def sector2_ms(self) -> int:
        return self.sector2_minutes_part * 60_000 + self.sector2_ms_part

    @property
    def sector3_ms(self) -> int:
        return self.sector3_minutes_part * 60_000 + self.sector3_ms_part


@dataclass(frozen=True, slots=True)
class TyreStint:
    end_lap: U8  # 255 for the stint in progress
    actual_compound: U8
    visual_compound: U8


@dataclass(frozen=True, slots=True)
class _HistoryHead:
    car_index: U8
    num_laps: U8
    num_tyre_stints: U8
    best_lap_time_lap_num: U8
    best_sector1_lap_num: U8
    best_sector2_lap_num: U8
    best_sector3_lap_num: U8


_HISTORY_HEAD = Layout(_HistoryHead)
_LAP_HISTORY = Layout(LapHistory)
_TYRE_STINT = Layout(TyreStint)
MAX_HISTORY_LAPS = 100
MAX_TYRE_STINTS = 8


@dataclass(frozen=True, slots=True)
class PacketSessionHistory:
    """The history of one car. The game sends the cars in turn, one per packet."""

    header: Header
    car_index: int
    num_laps: int  # includes the lap in progress
    best_lap_time_lap_num: int
    best_sector1_lap_num: int
    best_sector2_lap_num: int
    best_sector3_lap_num: int
    laps: tuple[LapHistory, ...]  # only the laps in use
    tyre_stints: tuple[TyreStint, ...]  # only the stints in use


# ------------------------------------------------------------- final classification


@dataclass(frozen=True, slots=True)
class FinalClassification:
    position: U8
    num_laps: U8
    grid_position: U8
    points: U8
    num_pit_stops: U8
    result_status: U8
    result_reason: U8
    best_lap_time_ms: U32
    total_race_time_s: F64
    penalties_time_s: U8
    num_penalties: U8
    num_tyre_stints: U8
    tyre_stints_actual: Stints
    tyre_stints_visual: Stints
    tyre_stints_end_laps: Stints


_FINAL_CLASSIFICATION = Layout(FinalClassification)


@dataclass(frozen=True, slots=True)
class PacketFinalClassification:
    header: Header
    num_cars: int
    cars: tuple[FinalClassification, ...]  # always 22 slots, only the first ones in use


# --------------------------------------------------------------------------- motion

NORMALISED_I16 = 32767.0  # forward and right directions are sent as int16 / 32767


@dataclass(frozen=True, slots=True)
class CarMotion:
    world_position_x_m: F32
    world_position_y_m: F32  # up
    world_position_z_m: F32
    world_velocity_x_mps: F32
    world_velocity_y_mps: F32
    world_velocity_z_mps: F32
    world_forward_dir_x: I16  # normalised, divide by NORMALISED_I16
    world_forward_dir_y: I16
    world_forward_dir_z: I16
    world_right_dir_x: I16
    world_right_dir_y: I16
    world_right_dir_z: I16
    g_force_lateral: F32
    g_force_longitudinal: F32
    g_force_vertical: F32
    yaw_rad: F32
    pitch_rad: F32
    roll_rad: F32


_CAR_MOTION = Layout(CarMotion)


@dataclass(frozen=True, slots=True)
class PacketMotion:
    header: Header
    cars: tuple[CarMotion, ...]


@dataclass(frozen=True, slots=True)
class MotionEx:
    """Extra motion data of the player's car only. Wheel arrays: RL, RR, FL, FR."""

    suspension_position: PerWheelF32
    suspension_velocity: PerWheelF32
    suspension_acceleration: PerWheelF32
    wheel_speed: PerWheelF32
    wheel_slip_ratio: PerWheelF32
    wheel_slip_angle: PerWheelF32  # radians: no unit in the specification, about +-0.3 in a race
    wheel_lat_force: PerWheelF32
    wheel_long_force: PerWheelF32
    height_of_cog_above_ground: F32
    local_velocity_x_mps: F32
    local_velocity_y_mps: F32
    local_velocity_z_mps: F32
    angular_velocity_x: F32  # rad/s
    angular_velocity_y: F32
    angular_velocity_z: F32
    angular_acceleration_x: F32  # rad/s/s
    angular_acceleration_y: F32
    angular_acceleration_z: F32
    front_wheels_angle_rad: F32
    wheel_vert_force: PerWheelF32
    front_aero_height: F32
    rear_aero_height: F32
    front_roll_angle: F32
    rear_roll_angle: F32
    chassis_yaw_rad: F32  # relative to the direction of motion
    chassis_pitch_rad: F32
    wheel_camber_rad: PerWheelF32
    wheel_camber_gain_rad: PerWheelF32


_MOTION_EX = Layout(MotionEx)


@dataclass(frozen=True, slots=True)
class PacketMotionEx:
    header: Header
    car: MotionEx  # the player's car


# ----------------------------------------------------------------------- car setups


@dataclass(frozen=True, slots=True)
class CarSetup:
    front_wing: U8
    rear_wing: U8
    on_throttle_pct: U8  # differential on throttle
    off_throttle_pct: U8  # differential off throttle
    front_camber: F32
    rear_camber: F32
    front_toe: F32
    rear_toe: F32
    front_suspension: U8
    rear_suspension: U8
    front_anti_roll_bar: U8
    rear_anti_roll_bar: U8
    front_ride_height: U8
    rear_ride_height: U8
    brake_pressure_pct: U8
    brake_bias_pct: U8
    engine_braking_pct: U8
    tyre_pressure_rl_psi: F32  # this record names the wheels one by one, in game order
    tyre_pressure_rr_psi: F32
    tyre_pressure_fl_psi: F32
    tyre_pressure_fr_psi: F32
    ballast: U8
    fuel_load_kg: F32


_CAR_SETUP = Layout(CarSetup)


@dataclass(frozen=True, slots=True)
class PacketCarSetups:
    header: Header
    cars: tuple[CarSetup, ...]
    next_front_wing: float  # front wing after the next pit stop, player only


# ----------------------------------------------------------------------- time trial


@dataclass(frozen=True, slots=True)
class TimeTrialDataSet:
    car_index: U8
    team_id: U8
    lap_time_ms: U32
    sector1_ms: U32
    sector2_ms: U32
    sector3_ms: U32
    traction_control: U8  # 0 off, 1 on
    gearbox_assist: U8  # 0 off, 1 on
    anti_lock_brakes: U8  # 0 off, 1 on
    equal_car_performance: U8  # 0 realistic, 1 equal
    custom_setup: U8
    valid: U8


_TIME_TRIAL_SET = Layout(TimeTrialDataSet)


@dataclass(frozen=True, slots=True)
class PacketTimeTrial:
    header: Header
    player_session_best: TimeTrialDataSet
    personal_best: TimeTrialDataSet
    rival: TimeTrialDataSet


# --------------------------------------------------------------------------- parser

Packet = (
    PacketMotion
    | PacketMotionEx
    | PacketCarSetups
    | PacketTimeTrial
    | PacketSession
    | PacketLapData
    | PacketEvent
    | PacketParticipants
    | PacketCarTelemetry
    | PacketCarStatus
    | PacketCarDamage
    | PacketTyreSets
    | PacketSessionHistory
    | PacketFinalClassification
)

_H = HEADER.size


def _parse_session(header: Header, data: bytes) -> PacketSession:
    head = _SESSION_HEAD.unpack(data, _H)
    offset = _H + _SESSION_HEAD.size
    zones = _MARSHAL_ZONE.unpack_array(data, offset, min(head.num_marshal_zones, MAX_MARSHAL_ZONES))
    offset += MAX_MARSHAL_ZONES * _MARSHAL_ZONE.size
    mid = _SESSION_MID.unpack(data, offset)
    offset += _SESSION_MID.size
    forecast = _FORECAST.unpack_array(
        data, offset, min(mid.num_forecast_samples, MAX_FORECAST_SAMPLES)
    )
    offset += MAX_FORECAST_SAMPLES * _FORECAST.size
    tail = _SESSION_TAIL.unpack(data, offset)
    assists = _SESSION_ASSISTS.unpack(data, offset + _SESSION_TAIL.size)
    return PacketSession(
        header=header,
        weather=head.weather,
        track_temp_c=head.track_temp_c,
        air_temp_c=head.air_temp_c,
        total_laps=head.total_laps,
        track_length_m=head.track_length_m,
        session_type=head.session_type,
        track_id=head.track_id,
        formula=head.formula,
        time_left_s=head.time_left_s,
        duration_s=head.duration_s,
        pit_speed_limit_kph=head.pit_speed_limit_kph,
        game_paused=head.game_paused,
        is_spectating=head.is_spectating,
        spectator_car_index=head.spectator_car_index,
        marshal_zones=zones,
        safety_car_status=mid.safety_car_status,
        network_game=mid.network_game,
        forecast=forecast,
        forecast_accuracy=tail.forecast_accuracy,
        ai_difficulty=tail.ai_difficulty,
        pit_window_ideal_lap=tail.pit_window_ideal_lap,
        pit_window_latest_lap=tail.pit_window_latest_lap,
        pit_rejoin_position=tail.pit_rejoin_position,
        **{name: getattr(assists, name) for name in _SESSION_ASSISTS_FIELDS},
    )


def _parse_lap_data(header: Header, data: bytes) -> PacketLapData:
    return PacketLapData(header, _LAP_DATA.unpack_array(data, _H, NUM_CARS))


def _parse_event(header: Header, data: bytes) -> PacketEvent:
    code = data[_H : _H + 4].decode("ascii", errors="replace")
    layout = EVENT_DETAILS.get(code)
    detail = layout.unpack(data, _H + 4) if layout is not None else None
    return PacketEvent(header, code, detail)


def _parse_participants(header: Header, data: bytes) -> PacketParticipants:
    return PacketParticipants(header, data[_H], _PARTICIPANT.unpack_array(data, _H + 1, NUM_CARS))


def _parse_car_telemetry(header: Header, data: bytes) -> PacketCarTelemetry:
    return PacketCarTelemetry(header, _CAR_TELEMETRY.unpack_array(data, _H, NUM_CARS))


def _parse_car_status(header: Header, data: bytes) -> PacketCarStatus:
    return PacketCarStatus(header, _CAR_STATUS.unpack_array(data, _H, NUM_CARS))


def _parse_car_damage(header: Header, data: bytes) -> PacketCarDamage:
    return PacketCarDamage(header, _CAR_DAMAGE.unpack_array(data, _H, NUM_CARS))


def _parse_tyre_sets(header: Header, data: bytes) -> PacketTyreSets:
    sets_at = _H + 1
    return PacketTyreSets(
        header=header,
        car_index=data[_H],
        sets=_TYRE_SET.unpack_array(data, sets_at, NUM_TYRE_SETS),
        fitted_index=data[sets_at + NUM_TYRE_SETS * _TYRE_SET.size],
    )


def _parse_session_history(header: Header, data: bytes) -> PacketSessionHistory:
    head = _HISTORY_HEAD.unpack(data, _H)
    laps_at = _H + _HISTORY_HEAD.size
    stints_at = laps_at + MAX_HISTORY_LAPS * _LAP_HISTORY.size
    return PacketSessionHistory(
        header=header,
        car_index=head.car_index,
        num_laps=head.num_laps,
        best_lap_time_lap_num=head.best_lap_time_lap_num,
        best_sector1_lap_num=head.best_sector1_lap_num,
        best_sector2_lap_num=head.best_sector2_lap_num,
        best_sector3_lap_num=head.best_sector3_lap_num,
        laps=_LAP_HISTORY.unpack_array(data, laps_at, min(head.num_laps, MAX_HISTORY_LAPS)),
        tyre_stints=_TYRE_STINT.unpack_array(
            data, stints_at, min(head.num_tyre_stints, MAX_TYRE_STINTS)
        ),
    )


def _parse_final_classification(header: Header, data: bytes) -> PacketFinalClassification:
    return PacketFinalClassification(
        header, data[_H], _FINAL_CLASSIFICATION.unpack_array(data, _H + 1, NUM_CARS)
    )


def _parse_motion(header: Header, data: bytes) -> PacketMotion:
    return PacketMotion(header, _CAR_MOTION.unpack_array(data, _H, NUM_CARS))


def _parse_motion_ex(header: Header, data: bytes) -> PacketMotionEx:
    return PacketMotionEx(header, _MOTION_EX.unpack(data, _H))


def _parse_car_setups(header: Header, data: bytes) -> PacketCarSetups:
    cars = _CAR_SETUP.unpack_array(data, _H, NUM_CARS)
    (next_front_wing,) = struct.unpack_from("<f", data, _H + NUM_CARS * _CAR_SETUP.size)
    return PacketCarSetups(header, cars, next_front_wing)


def _parse_time_trial(header: Header, data: bytes) -> PacketTimeTrial:
    best, personal, rival = _TIME_TRIAL_SET.unpack_array(data, _H, 3)
    return PacketTimeTrial(header, best, personal, rival)


# Packet id -> (exact size in bytes, parser). A parser of None means "known, not used":
# for those the size is not checked.
_FORMAT_2025: dict[int, tuple[int, Any]] = {
    PacketId.MOTION: (1349, _parse_motion),
    PacketId.SESSION: (753, _parse_session),
    PacketId.LAP_DATA: (1285, _parse_lap_data),
    PacketId.EVENT: (45, _parse_event),
    PacketId.PARTICIPANTS: (1284, _parse_participants),
    PacketId.CAR_SETUPS: (1133, _parse_car_setups),
    PacketId.CAR_TELEMETRY: (1352, _parse_car_telemetry),
    PacketId.CAR_STATUS: (1239, _parse_car_status),
    PacketId.FINAL_CLASSIFICATION: (1042, _parse_final_classification),
    PacketId.LOBBY_INFO: (0, None),
    PacketId.CAR_DAMAGE: (1041, _parse_car_damage),
    PacketId.SESSION_HISTORY: (1460, _parse_session_history),
    PacketId.TYRE_SETS: (231, _parse_tyre_sets),
    PacketId.MOTION_EX: (273, _parse_motion_ex),
    PacketId.TIME_TRIAL: (101, _parse_time_trial),
    PacketId.LAP_POSITIONS: (0, None),
}

# One table per packet format the game can send. Format 2026 will be a second entry.
FORMATS: dict[int, dict[int, tuple[int, Any]]] = {PACKET_FORMAT_2025: _FORMAT_2025}


@dataclass(slots=True)
class ParserStats:
    parsed: int = 0
    ignored: int = 0  # a known packet we do not use
    unknown: int = 0  # a packet id that is not in the specification
    malformed: int = 0  # too short, or not the size the specification says
    unsupported_format: int = 0  # the game is set to a format we do not read


class Parser:
    """Turns datagrams into packets. Never raises: what cannot be read is counted."""

    def __init__(self) -> None:
        self.stats = ParserStats()

    def parse(self, data: bytes) -> Packet | None:
        stats = self.stats
        if len(data) < _H:
            stats.malformed += 1
            return None
        header = HEADER.unpack(data)
        table = FORMATS.get(header.packet_format)
        if table is None:
            stats.unsupported_format += 1
            return None
        entry = table.get(header.packet_id)
        if entry is None:
            stats.unknown += 1
            return None
        size, parse = entry
        if parse is None:
            stats.ignored += 1
            return None
        if len(data) != size:
            stats.malformed += 1
            return None
        stats.parsed += 1
        return parse(header, data)


# -------------------------------------------------------------------------- encoder


def _padded(layout: Layout[Any], records: tuple[Any, ...], slots: int) -> bytes:
    """``records`` followed by zeroed slots, ``slots`` in all."""
    body = b"".join(layout.pack(record) for record in records[:slots])
    return body.ljust(slots * layout.size, b"\x00")


def encode(packet: Packet) -> bytes:
    """The datagram the game would send for ``packet``: the reverse of ``Parser.parse``.

    The parts of a packet that muretto does not read are written as zeros.
    """
    header = HEADER.pack(packet.header)
    size = FORMATS[packet.header.packet_format][packet.header.packet_id][0]
    if isinstance(packet, PacketSession):
        head = _SessionHead(
            packet.weather,
            packet.track_temp_c,
            packet.air_temp_c,
            packet.total_laps,
            packet.track_length_m,
            packet.session_type,
            packet.track_id,
            packet.formula,
            packet.time_left_s,
            packet.duration_s,
            packet.pit_speed_limit_kph,
            packet.game_paused,
            packet.is_spectating,
            packet.spectator_car_index,
            0,
            len(packet.marshal_zones),
        )
        mid = _SessionMid(packet.safety_car_status, packet.network_game, len(packet.forecast))
        tail = _SessionTail(
            packet.forecast_accuracy,
            packet.ai_difficulty,
            0,
            0,
            0,
            packet.pit_window_ideal_lap,
            packet.pit_window_latest_lap,
            packet.pit_rejoin_position,
        )
        body = (
            _SESSION_HEAD.pack(head)
            + _padded(_MARSHAL_ZONE, packet.marshal_zones, MAX_MARSHAL_ZONES)
            + _SESSION_MID.pack(mid)
            + _padded(_FORECAST, packet.forecast, MAX_FORECAST_SAMPLES)
            + _SESSION_TAIL.pack(tail)
            + _SESSION_ASSISTS.pack(
                _SessionAssists(*(getattr(packet, name) for name in _SESSION_ASSISTS_FIELDS))
            )
        )
    elif isinstance(packet, PacketLapData):
        body = _padded(_LAP_DATA, packet.cars, NUM_CARS) + bytes([NO_CAR, NO_CAR])
    elif isinstance(packet, PacketEvent):
        layout = EVENT_DETAILS.get(packet.code)
        detail = layout.pack(packet.detail) if layout and packet.detail is not None else b""
        body = packet.code.encode("ascii") + detail
    elif isinstance(packet, PacketParticipants):
        body = bytes([packet.num_active_cars]) + _padded(
            _PARTICIPANT, packet.participants, NUM_CARS
        )
    elif isinstance(packet, PacketCarTelemetry):
        body = _padded(_CAR_TELEMETRY, packet.cars, NUM_CARS)
    elif isinstance(packet, PacketCarStatus):
        body = _padded(_CAR_STATUS, packet.cars, NUM_CARS)
    elif isinstance(packet, PacketCarDamage):
        body = _padded(_CAR_DAMAGE, packet.cars, NUM_CARS)
    elif isinstance(packet, PacketTyreSets):
        body = (
            bytes([packet.car_index])
            + _padded(_TYRE_SET, packet.sets, NUM_TYRE_SETS)
            + bytes([packet.fitted_index])
        )
    elif isinstance(packet, PacketSessionHistory):
        head = _HistoryHead(
            packet.car_index,
            packet.num_laps,
            len(packet.tyre_stints),
            packet.best_lap_time_lap_num,
            packet.best_sector1_lap_num,
            packet.best_sector2_lap_num,
            packet.best_sector3_lap_num,
        )
        body = (
            _HISTORY_HEAD.pack(head)
            + _padded(_LAP_HISTORY, packet.laps, MAX_HISTORY_LAPS)
            + _padded(_TYRE_STINT, packet.tyre_stints, MAX_TYRE_STINTS)
        )
    elif isinstance(packet, PacketFinalClassification):
        body = bytes([packet.num_cars]) + _padded(_FINAL_CLASSIFICATION, packet.cars, NUM_CARS)
    elif isinstance(packet, PacketMotion):
        body = _padded(_CAR_MOTION, packet.cars, NUM_CARS)
    elif isinstance(packet, PacketMotionEx):
        body = _MOTION_EX.pack(packet.car)
    elif isinstance(packet, PacketCarSetups):
        body = _padded(_CAR_SETUP, packet.cars, NUM_CARS) + struct.pack(
            "<f", packet.next_front_wing
        )
    elif isinstance(packet, PacketTimeTrial):
        body = b"".join(
            _TIME_TRIAL_SET.pack(one)
            for one in (packet.player_session_best, packet.personal_best, packet.rival)
        )
    else:  # pragma: no cover - every Packet type is handled above
        raise TypeError(f"cannot encode {type(packet).__name__}")
    return (header + body).ljust(size, b"\x00")
