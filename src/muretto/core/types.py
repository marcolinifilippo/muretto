"""Shared data types exchanged between modules.

This file is the source of truth for docs/CONTRACTS.md: change both together.

Rules:
- Every type is immutable. Receivers never modify what they get.
- A missing value is ``None``, never a made-up zero. Consumers must handle ``None``.
- Units are part of the field name: ``_s`` seconds, ``_ms`` milliseconds, ``_m`` metres,
  ``_kph`` km/h, ``_kg`` kilograms, ``_pct`` percent (0-100), ``_c`` degrees Celsius,
  ``_laps`` laps.
- ``timestamp`` fields are Unix time in seconds, taken when the data was received.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import IntEnum, StrEnum
from typing import Any

# --------------------------------------------------------------------------- enums


class SessionType(StrEnum):
    PRACTICE = "practice"
    QUALIFYING = "qualifying"
    SPRINT = "sprint"
    RACE = "race"
    TIME_TRIAL = "time_trial"
    UNKNOWN = "unknown"


class Weather(StrEnum):
    CLEAR = "clear"
    LIGHT_CLOUD = "light_cloud"
    OVERCAST = "overcast"
    LIGHT_RAIN = "light_rain"
    HEAVY_RAIN = "heavy_rain"
    STORM = "storm"


class SafetyCarStatus(StrEnum):
    NONE = "none"
    FULL = "full"
    VIRTUAL = "virtual"
    FORMATION = "formation"


class Flag(StrEnum):
    NONE = "none"
    GREEN = "green"
    BLUE = "blue"
    YELLOW = "yellow"
    RED = "red"


class PitStatus(StrEnum):
    NONE = "none"
    PITTING = "pitting"
    IN_PIT_AREA = "in_pit_area"


class ResultStatus(StrEnum):
    INVALID = "invalid"
    INACTIVE = "inactive"
    ACTIVE = "active"
    FINISHED = "finished"
    DNF = "dnf"
    DSQ = "dsq"
    NOT_CLASSIFIED = "not_classified"
    RETIRED = "retired"


class VisualCompound(StrEnum):
    """The compound as shown on screen (the colour of the tyre)."""

    SOFT = "soft"
    MEDIUM = "medium"
    HARD = "hard"
    INTERMEDIATE = "intermediate"
    WET = "wet"


class ActualCompound(StrEnum):
    """The real compound behind the colour. C1 is the hardest."""

    C1 = "c1"
    C2 = "c2"
    C3 = "c3"
    C4 = "c4"
    C5 = "c5"
    C6 = "c6"
    INTERMEDIATE = "intermediate"
    WET = "wet"


class ErsMode(StrEnum):
    NONE = "none"
    MEDIUM = "medium"
    HOTLAP = "hotlap"
    OVERTAKE = "overtake"


class TractionControl(StrEnum):
    OFF = "off"
    MEDIUM = "medium"
    FULL = "full"


class BrakingAssist(StrEnum):
    OFF = "off"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RacingLine(StrEnum):
    OFF = "off"
    CORNERS = "corners"
    FULL = "full"


class Priority(IntEnum):
    """Lower value is more urgent, so sorting ascending puts CRITICAL first."""

    CRITICAL = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3


class MessageSource(StrEnum):
    RULE = "rule"
    LLM = "llm"
    SYSTEM = "system"


class GameEventType(StrEnum):
    SESSION_STARTED = "session_started"
    SESSION_ENDED = "session_ended"
    LIGHTS_OUT = "lights_out"
    CHEQUERED_FLAG = "chequered_flag"
    FASTEST_LAP = "fastest_lap"
    RETIREMENT = "retirement"
    PENALTY_ISSUED = "penalty_issued"
    SAFETY_CAR = "safety_car"
    RED_FLAG = "red_flag"
    OVERTAKE = "overtake"
    COLLISION = "collision"
    DRS_ENABLED = "drs_enabled"
    DRS_DISABLED = "drs_disabled"
    # data: {"action": int 1-12, "pressed": bool (True on press, False on release)}
    UDP_ACTION = "udp_action"


# ----------------------------------------------------------------------- RaceState


@dataclass(frozen=True, slots=True)
class Wheels:
    """One value per wheel, named so nobody has to remember the game's ordering."""

    front_left: float
    front_right: float
    rear_left: float
    rear_right: float

    @property
    def max(self) -> float:
        return max(self.front_left, self.front_right, self.rear_left, self.rear_right)

    @property
    def min(self) -> float:
        return min(self.front_left, self.front_right, self.rear_left, self.rear_right)


@dataclass(frozen=True, slots=True, kw_only=True)
class ForecastSample:
    minutes_ahead: int
    weather: Weather | None = None
    rain_probability_pct: float | None = None
    track_temp_c: float | None = None
    air_temp_c: float | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionInfo:
    session_uid: int | None = None
    session_type: SessionType = SessionType.UNKNOWN
    track_id: int | None = None
    track_name: str | None = None
    track_length_m: float | None = None
    total_laps: int | None = None
    time_left_s: float | None = None
    weather_now: Weather | None = None
    track_temp_c: float | None = None
    air_temp_c: float | None = None
    forecast: tuple[ForecastSample, ...] = ()
    # None means "not known yet"; SafetyCarStatus.NONE / Flag.NONE mean "known, none out".
    safety_car: SafetyCarStatus | None = None
    flag: Flag | None = None
    pit_speed_limit_kph: float | None = None
    # The game's own pit window (race laps) and where it says the player rejoins. None when
    # the game sends 0: no window, which is also what it sends while the player is in the pits.
    pit_window_ideal_lap: int | None = None
    pit_window_latest_lap: int | None = None
    pit_rejoin_position: int | None = None
    is_online: bool | None = None
    packet_format: int | None = None
    # Qualifying and sprint shootout only (None elsewhere): which part is on, 1 to 3, and
    # whether it is the one-lap kind where every car drives a single flying lap. None for
    # the short formats, which have no parts.
    qualifying_part: int | None = None
    one_shot_qualifying: bool | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class TyreSet:
    """One set of tyres of the player, as the game lists them (new or used, fitted or not)."""

    compound_visual: VisualCompound | None = None
    compound_actual: ActualCompound | None = None
    wear_pct: float | None = None  # 0 = new
    available: bool | None = None  # False once used up or not in the garage
    fitted: bool | None = None  # True for the set on the car now
    life_left_laps: int | None = None  # laps the game says the set can still do
    usable_laps: int | None = None  # laps the game recommends for this compound
    lap_delta_ms: int | None = None  # lap time against the fitted set, as the game estimates
    # The game marks the set as recommended for this kind of session: its own strategy.
    recommended: bool | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Stint:
    """One stretch on a set of tyres. ``end_lap`` is None while the stint is running."""

    compound_visual: VisualCompound | None = None
    compound_actual: ActualCompound | None = None
    start_lap: int | None = None
    end_lap: int | None = None

    @property
    def laps(self) -> int | None:
        if self.start_lap is None or self.end_lap is None:
            return None
        return self.end_lap - self.start_lap + 1


@dataclass(frozen=True, slots=True, kw_only=True)
class CarLap:
    """A completed lap of any car, from the game's session history."""

    lap: int  # 1-based
    lap_time_ms: int | None = None
    # The three sector times; a sector the game did not time is None.
    sector_times_ms: tuple[int | None, int | None, int | None] = (None, None, None)
    valid: bool | None = None  # the lap counts (no track limits, no cut)
    sectors_valid: tuple[bool, bool, bool] = (True, True, True)


@dataclass(frozen=True, slots=True, kw_only=True)
class CarState:
    # identity
    index: int
    is_player: bool = False
    driver_name: str | None = None
    team: str | None = None
    is_ai: bool | None = None

    # race
    position: int | None = None
    grid_position: int | None = None
    current_lap: int | None = None
    sector: int | None = None  # 1, 2 or 3
    lap_distance_m: float | None = None
    # Where the car is on the track, in the game's world metres (top view: x and z).
    # None when the game sends no Motion packet yet.
    world_x_m: float | None = None
    world_z_m: float | None = None
    result_status: ResultStatus | None = None

    # times
    last_lap_ms: int | None = None
    best_lap_ms: int | None = None
    current_lap_ms: int | None = None
    # Sectors already completed in the current lap (zero, one or two values).
    sector_times_ms: tuple[int, ...] = ()
    # Completed laps from the game's session history, oldest first, and the best time of
    # each sector over the session. Empty / None when the game gives no history for the
    # car (online, a driver may hide their data).
    laps: tuple[CarLap, ...] = ()
    best_sectors_ms: tuple[int | None, int | None, int | None] = (None, None, None)

    # gaps
    gap_to_leader_ms: int | None = None
    gap_to_ahead_ms: int | None = None

    # tyres
    compound_visual: VisualCompound | None = None
    compound_actual: ActualCompound | None = None
    tyre_age_laps: int | None = None
    wear_pct: Wheels | None = None
    surface_temp_c: Wheels | None = None
    inner_temp_c: Wheels | None = None
    # Structural damage of each tyre, 0 = intact. A puncture shows here first.
    tyre_damage_pct: Wheels | None = None
    # The sets still listed by the game (player only). None = not known yet.
    tyre_sets: tuple[TyreSet, ...] | None = None

    # pit
    pit_status: PitStatus | None = None
    pit_stops: int | None = None
    stints: tuple[Stint, ...] = ()

    # fuel
    fuel_kg: float | None = None
    fuel_remaining_laps: float | None = None

    # energy
    ers_store_pct: float | None = None
    ers_mode: ErsMode | None = None
    # Energy since the line, megajoules, as the game counts it: spent (deployed) and
    # recovered (MGU-K plus MGU-H). None when the game does not say (hidden online data).
    ers_deployed_lap_mj: float | None = None
    ers_harvested_lap_mj: float | None = None
    drs_allowed: bool | None = None

    # damage (0 = intact, 100 = destroyed)
    front_left_wing_damage_pct: float | None = None
    front_right_wing_damage_pct: float | None = None
    rear_wing_damage_pct: float | None = None
    floor_damage_pct: float | None = None
    engine_damage_pct: float | None = None
    gearbox_damage_pct: float | None = None

    # penalties
    penalties_s: int | None = None
    warnings: int | None = None
    unserved_drive_through: int | None = None
    unserved_stop_go: int | None = None

    # driving inputs (player only)
    speed_kph: float | None = None
    throttle: float | None = None  # 0.0 to 1.0
    brake: float | None = None  # 0.0 to 1.0
    steer: float | None = None  # -1.0 full left to 1.0 full right
    gear: int | None = None  # -1 reverse, 0 neutral, 1-8


@dataclass(frozen=True, slots=True, kw_only=True)
class LapRecord:
    """One completed lap of the player. Wear, fuel and position are taken at the line."""

    lap: int
    lap_time_ms: int | None = None
    sector_times_ms: tuple[int, ...] = ()
    compound_visual: VisualCompound | None = None
    compound_actual: ActualCompound | None = None
    wear_pct: Wheels | None = None
    fuel_kg: float | None = None
    position: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RaceState:
    """A consistent snapshot of the session. Only ``telemetry`` builds it."""

    timestamp: float
    session: SessionInfo
    player: CarState
    cars: tuple[CarState, ...]  # sorted by position, cars without a position last
    lap_history: tuple[LapRecord, ...] = ()

    def car_at(self, position: int) -> CarState | None:
        for car in self.cars:
            if car.position == position:
                return car
        return None

    @property
    def car_ahead(self) -> CarState | None:
        if self.player.position is None or self.player.position <= 1:
            return None
        return self.car_at(self.player.position - 1)

    @property
    def car_behind(self) -> CarState | None:
        if self.player.position is None:
            return None
        return self.car_at(self.player.position + 1)


# ------------------------------------------------------------------------ LapTrace


@dataclass(frozen=True, slots=True, kw_only=True)
class Assists:
    """Driving aids active during a lap. Laps compare fairly only with the same aids."""

    traction_control: TractionControl | None = None
    anti_lock_brakes: bool | None = None
    braking_assist: BrakingAssist | None = None
    steering_assist: bool | None = None
    automatic_gears: bool | None = None
    racing_line: RacingLine | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CarSetup:
    """The car setup as the game reports it. Only brake bias and the on-throttle
    differential can be changed from the wheel during a lap; the rest is garage setup."""

    front_wing: int | None = None
    rear_wing: int | None = None
    diff_on_throttle_pct: float | None = None
    diff_off_throttle_pct: float | None = None
    front_camber_deg: float | None = None
    rear_camber_deg: float | None = None
    front_toe_deg: float | None = None
    rear_toe_deg: float | None = None
    front_suspension: int | None = None
    rear_suspension: int | None = None
    front_anti_roll_bar: int | None = None
    rear_anti_roll_bar: int | None = None
    front_ride_height: int | None = None
    rear_ride_height: int | None = None
    brake_pressure_pct: float | None = None
    front_brake_bias_pct: float | None = None
    engine_braking_pct: float | None = None
    tyre_pressure_psi: Wheels | None = None
    ballast: int | None = None
    fuel_load_kg: float | None = None


@dataclass(frozen=True, slots=True)
class TimeTrialLap:
    """A lap the time trial shows as a ghost: the rival's, as the game describes it.
    Only times: the game sends no trace of the ghost's car."""

    lap_time_ms: int
    sector_times_ms: tuple[int, int, int]
    team: str | None = None
    traction_control: bool | None = None
    anti_lock_brakes: bool | None = None
    gearbox_assist: bool | None = None
    equal_car_performance: bool | None = None
    custom_setup: bool | None = None
    valid: bool | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class LapContext:
    """Everything a lap was driven with, so two laps are compared only when it is fair."""

    car_index: int
    lap: int  # the game's lap number, 1 for the first lap
    is_player: bool = False
    driver_name: str | None = None
    team: str | None = None

    session_uid: int | None = None
    session_type: SessionType = SessionType.UNKNOWN
    # True in one-shot qualifying: one flying lap per car, so there is nothing to
    # compare with while it is run, only after. None where the game does not say.
    one_shot_qualifying: bool | None = None
    track_id: int | None = None
    track_name: str | None = None
    track_length_m: float | None = None

    # The game's lap time and validity, taken when the car crossed the line.
    lap_time_ms: int | None = None
    valid: bool | None = None  # False once the game has invalidated the lap
    # The game's sector times of the lap, the third worked out from the lap time.
    sector_times_ms: tuple[int, int, int] | None = None
    pit_lane: bool | None = None  # True if the car was in the pit lane during the lap

    weather: Weather | None = None
    track_temp_c: float | None = None
    air_temp_c: float | None = None

    compound_visual: VisualCompound | None = None
    compound_actual: ActualCompound | None = None
    tyre_age_laps: int | None = None  # at the start of the lap
    fuel_kg: float | None = None  # at the start of the lap
    # Tyre wear per wheel, 0 to 100, as the game reports it. It stays 0 where the
    # game does not wear the tyres (time trial). Across a pit stop the end is the
    # new set's: compare the two only for laps without ``pit_lane``.
    tyre_wear_start_pct: Wheels | None = None  # at the start of the lap
    tyre_wear_end_pct: Wheels | None = None  # when the car crossed the line

    assists: Assists | None = None
    setup: CarSetup | None = None  # at the start of the lap
    # True if brake bias or the differential changed during the lap: the lap mixes
    # two settings and should not be used to measure the effect of either.
    setup_changed: bool | None = None
    # Time trial, player only: the rival ghost the game shows, when there is one.
    time_trial_rival: TimeTrialLap | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class LapTrace:
    """One lap of one car, resampled on a fixed grid of lap distance.

    Every channel has one value per grid point, ``distance_m[i] = i * step_m``.
    A value is ``None`` where the car sent no data close enough to that point
    (lost packets, or the lap was joined halfway). The player-only channels are
    ``None`` as a whole when the game does not send them for this car.
    """

    context: LapContext
    step_m: float
    distance_m: tuple[float, ...]
    time_s: tuple[float | None, ...]  # elapsed since the start line
    speed_kph: tuple[float | None, ...]
    throttle: tuple[float | None, ...]  # 0.0 to 1.0
    brake: tuple[float | None, ...]  # 0.0 to 1.0
    steer: tuple[float | None, ...]  # -1.0 full left to 1.0 full right
    gear: tuple[int | None, ...]  # -1 reverse, 0 neutral, 1-8
    # World position in metres, in the game's frame: x and z on the ground, y up.
    x_m: tuple[float | None, ...]
    y_m: tuple[float | None, ...]
    z_m: tuple[float | None, ...]

    drs_open: tuple[bool | None, ...] | None = None
    ers_store_pct: tuple[float | None, ...] | None = None
    ers_mode: tuple[ErsMode | None, ...] | None = None
    # Energy spent and recovered since the line, megajoules, as the game counts them
    # (recovered: MGU-K plus MGU-H). The battery shows only the balance of the two.
    ers_deployed_mj: tuple[float | None, ...] | None = None
    ers_harvested_mj: tuple[float | None, ...] | None = None
    tyre_surface_temp_c: tuple[Wheels | None, ...] | None = None
    # Player only (MotionEx). Slip ratio: 0 rolling, below 0 locking, above 0 spinning.
    wheel_slip_ratio: tuple[Wheels | None, ...] | None = None
    wheel_slip_angle_deg: tuple[Wheels | None, ...] | None = None
    # Player only (MotionEx). Sideways force on each tyre, newtons: with the slip angle it
    # gives the work the tyre does against the road, what wears it.
    wheel_lat_force_n: tuple[Wheels | None, ...] | None = None
    # Time gap to the car ahead, seconds, as the game reports it (LapData). ``None``
    # where there is no car ahead (the leader) or the game does not say.
    gap_ahead_s: tuple[float | None, ...] | None = None
    # True while a safety car, a virtual safety car or the formation lap is out
    # (Session packet: the same for every car).
    safety_car: tuple[bool | None, ...] | None = None

    def __post_init__(self) -> None:
        if self.step_m <= 0:
            raise ValueError("step_m must be positive")
        size = len(self.distance_m)
        for name in _TRACE_CHANNELS:
            channel = getattr(self, name)
            if channel is not None and len(channel) != size:
                raise ValueError(f"{name} has {len(channel)} values, distance_m has {size}")

    def __len__(self) -> int:
        return len(self.distance_m)

    @property
    def complete(self) -> bool:
        """True if time and speed are known at every grid point."""
        return None not in self.time_s and None not in self.speed_kph


_TRACE_CHANNELS = (
    "time_s",
    "speed_kph",
    "throttle",
    "brake",
    "steer",
    "gear",
    "x_m",
    "y_m",
    "z_m",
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
)


# ----------------------------------------------------------------------- coaching


@dataclass(frozen=True, slots=True, kw_only=True)
class CoachFinding:
    """One thing the coach found in a lap, measured, not worded."""

    kind: str  # "mistake", "time", "rival", "stint", "tyres", "energy", "setup" or "setup_effect"
    corner: str | None = None  # the corner's label, such as "7" or "16-17"
    loss_s: float | None = None  # time it cost against the reference
    cause: str | None = None  # stable key, such as "brakes_early"; None when unknown
    data: Mapping[str, Any] = field(default_factory=dict)  # the measures behind it


@dataclass(frozen=True, slots=True, kw_only=True)
class CoachSummary:
    """What the coach knows after the player's last lap. Published by ``coach``."""

    timestamp: float
    session_uid: int | None
    lap: int
    track_name: str | None = None
    reference: str | None = None  # "chosen", "fastest", "ideal", "best"; None: nothing
    # Whose lap the reference is, when it is one lap (not for the ideal).
    reference_driver: str | None = None
    reference_is_player: bool | None = None
    reference_lap: int | None = None
    reference_lap_time_s: float | None = None
    lap_delta_s: float | None = None  # against the reference, whole lap
    differences: tuple[str, ...] = ()  # what makes the lap and the reference unalike
    findings: tuple[CoachFinding, ...] = ()  # the most valuable first
    text: str = ""  # a few lines for the language model, about 400 tokens at most


# -------------------------------------------------------------------------- events


@dataclass(frozen=True, slots=True, kw_only=True)
class GameEvent:
    """A raw event from the game, emitted by ``telemetry``."""

    type: GameEventType
    timestamp: float
    car_index: int | None = None
    data: Mapping[str, Any] = field(default_factory=dict)  # read-only by convention


@dataclass(frozen=True, slots=True, kw_only=True)
class EngineerEvent:
    """A fact derived by the ``strategy`` rules. It carries data, never sentences."""

    type: str  # stable identifier such as "tyre.wear_high"; also the phrase catalog key
    priority: Priority
    timestamp: float
    valid_for_s: float
    dedupe_key: str
    data: Mapping[str, Any] = field(default_factory=dict)  # read-only by convention
    lap: int | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class RadioMessage:
    """Something the radio has to say."""

    text: str
    lang: str
    priority: Priority
    valid_for_s: float
    source: MessageSource
    interrupts: bool = False  # may cut off the message being spoken; CRITICAL only

    def __post_init__(self) -> None:
        if self.interrupts and self.priority is not Priority.CRITICAL:
            raise ValueError("only CRITICAL messages may interrupt")
