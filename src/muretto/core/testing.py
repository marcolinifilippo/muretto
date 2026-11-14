"""Fake objects for the tests of every area. No game, no audio, no network needed.

Everything here is deterministic: same arguments, same result. To vary a sample use
``dataclasses.replace``, for example ``replace(state.player, fuel_kg=None)``.
"""

from __future__ import annotations

from collections.abc import Iterator

from muretto.core.types import (
    ActualCompound,
    CarState,
    EngineerEvent,
    ErsMode,
    Flag,
    ForecastSample,
    GameEvent,
    GameEventType,
    LapRecord,
    PitStatus,
    Priority,
    RaceState,
    ResultStatus,
    SafetyCarStatus,
    SessionInfo,
    SessionType,
    Stint,
    VisualCompound,
    Weather,
    Wheels,
)

SAMPLE_TIMESTAMP = 1_800_000_000.0  # fixed, so tests never depend on the clock
BASE_LAP_MS = 82_500

_GRID = (
    ("Verstappen", "Red Bull Racing"),
    ("Norris", "McLaren"),
    ("Leclerc", "Ferrari"),
    ("Piastri", "McLaren"),
    ("Russell", "Mercedes"),
    ("Hamilton", "Ferrari"),
    ("Antonelli", "Mercedes"),
    ("Alonso", "Aston Martin"),
    ("Sainz", "Williams"),
    ("Albon", "Williams"),
    ("Gasly", "Alpine"),
    ("Tsunoda", "Red Bull Racing"),
    ("Hulkenberg", "Kick Sauber"),
    ("Ocon", "Haas"),
    ("Bearman", "Haas"),
    ("Stroll", "Aston Martin"),
    ("Lawson", "Racing Bulls"),
    ("Hadjar", "Racing Bulls"),
    ("Bortoleto", "Kick Sauber"),
    ("Colapinto", "Alpine"),
)


def sample_session(total_laps: int = 27) -> SessionInfo:
    return SessionInfo(
        session_uid=1234567890,
        session_type=SessionType.RACE,
        track_id=11,
        track_name="Monza",
        track_length_m=5793.0,
        total_laps=total_laps,
        time_left_s=None,  # a race counts laps, not time
        weather_now=Weather.LIGHT_CLOUD,
        track_temp_c=34.0,
        air_temp_c=25.0,
        forecast=(
            ForecastSample(
                minutes_ahead=5,
                weather=Weather.LIGHT_CLOUD,
                rain_probability_pct=10.0,
                track_temp_c=34.0,
                air_temp_c=25.0,
            ),
            ForecastSample(
                minutes_ahead=15,
                weather=Weather.OVERCAST,
                rain_probability_pct=35.0,
                track_temp_c=32.0,
                air_temp_c=24.0,
            ),
            ForecastSample(
                minutes_ahead=30,
                weather=Weather.LIGHT_RAIN,
                rain_probability_pct=70.0,
                track_temp_c=29.0,
                air_temp_c=22.0,
            ),
        ),
        safety_car=SafetyCarStatus.NONE,
        flag=Flag.NONE,
        pit_speed_limit_kph=80.0,
        is_online=False,
        packet_format=2025,
    )


def sample_race_state(
    player_position: int = 6, current_lap: int = 12, total_laps: int = 27
) -> RaceState:
    """A 20-car dry race, mid-distance, nobody has pitted yet.

    The player is ``player_position``-th and has full data. Opponents have no
    driving inputs, and the last four have no tyre wear, fuel or ERS, as happens
    online when a driver restricts their telemetry.
    """
    if not 1 <= player_position <= len(_GRID):
        raise ValueError(f"player_position must be between 1 and {len(_GRID)}")
    completed = current_lap - 1
    cars: list[CarState] = []
    for position, (name, team) in enumerate(_GRID, start=1):
        is_player = position == player_position
        restricted = not is_player and position > len(_GRID) - 4
        wear = 2.0 + completed * 2.5 + position * 0.2
        cars.append(
            CarState(
                index=position - 1,
                is_player=is_player,
                driver_name=name,
                team=team,
                is_ai=not is_player,
                position=position,
                grid_position=position,
                current_lap=current_lap,
                sector=2,
                lap_distance_m=2900.0 - position * 60.0,
                result_status=ResultStatus.ACTIVE,
                last_lap_ms=BASE_LAP_MS + position * 90,
                best_lap_ms=BASE_LAP_MS + position * 60,
                current_lap_ms=41_000 - position * 850,
                sector_times_ms=(27_300 + position * 30,),
                gap_to_leader_ms=(position - 1) * 1_800,
                gap_to_ahead_ms=None if position == 1 else 1_800,
                compound_visual=VisualCompound.MEDIUM,
                compound_actual=ActualCompound.C4,
                tyre_age_laps=completed,
                wear_pct=None if restricted else Wheels(wear + 3, wear + 2, wear, wear + 1),
                surface_temp_c=None if restricted else Wheels(98.0, 96.0, 102.0, 101.0),
                inner_temp_c=None if restricted else Wheels(101.0, 100.0, 105.0, 104.0),
                pit_status=PitStatus.NONE,
                pit_stops=0,
                stints=(
                    Stint(
                        compound_visual=VisualCompound.MEDIUM,
                        compound_actual=ActualCompound.C4,
                        start_lap=1,
                    ),
                ),
                fuel_kg=None if restricted else 110.0 - completed * 3.9,
                fuel_remaining_laps=None if restricted else total_laps - completed + 0.4,
                ers_store_pct=None if restricted else 62.0,
                ers_mode=None if restricted else ErsMode.MEDIUM,
                drs_allowed=False,
                front_left_wing_damage_pct=0.0,
                front_right_wing_damage_pct=0.0,
                rear_wing_damage_pct=0.0,
                floor_damage_pct=0.0,
                engine_damage_pct=None if restricted else 4.0,
                gearbox_damage_pct=None if restricted else 3.0,
                penalties_s=0,
                warnings=0,
                unserved_drive_through=0,
                unserved_stop_go=0,
                speed_kph=284.0 if is_player else None,
                throttle=1.0 if is_player else None,
                brake=0.0 if is_player else None,
                steer=-0.02 if is_player else None,
                gear=7 if is_player else None,
            )
        )
    player = cars[player_position - 1]
    lap_history = tuple(
        LapRecord(
            lap=lap,
            # The first lap is slow (standing start); the rest drift up as tyres wear.
            lap_time_ms=BASE_LAP_MS + (6_000 if lap == 1 else lap * 45),
            sector_times_ms=(
                27_400,
                28_300,
                BASE_LAP_MS + (6_000 if lap == 1 else lap * 45) - 55_700,
            ),
            compound_visual=VisualCompound.MEDIUM,
            compound_actual=ActualCompound.C4,
            wear_pct=Wheels(5 + lap * 2.5, 4 + lap * 2.5, 2 + lap * 2.5, 3 + lap * 2.5),
            fuel_kg=110.0 - lap * 3.9,
            position=player_position,
        )
        for lap in range(1, current_lap)
    )
    return RaceState(
        timestamp=SAMPLE_TIMESTAMP,
        session=sample_session(total_laps),
        player=player,
        cars=tuple(cars),
        lap_history=lap_history,
    )


def fake_game_events(start: float = SAMPLE_TIMESTAMP) -> Iterator[GameEvent]:
    """A short race told through game events, including one push-to-talk press."""
    script: tuple[tuple[float, GameEventType, int | None, dict], ...] = (
        (0.0, GameEventType.SESSION_STARTED, None, {}),
        (5.0, GameEventType.LIGHTS_OUT, None, {}),
        (95.0, GameEventType.DRS_ENABLED, None, {}),
        (140.0, GameEventType.OVERTAKE, 5, {"overtaken_index": 4}),
        (180.0, GameEventType.FASTEST_LAP, 0, {"lap_time_ms": 81_950}),
        (200.0, GameEventType.UDP_ACTION, None, {"action": 1, "pressed": True}),
        (203.5, GameEventType.UDP_ACTION, None, {"action": 1, "pressed": False}),
        (260.0, GameEventType.COLLISION, 12, {"other_index": 13}),
        (262.0, GameEventType.SAFETY_CAR, None, {"status": "full"}),
        (263.0, GameEventType.DRS_DISABLED, None, {}),
        (300.0, GameEventType.PENALTY_ISSUED, 12, {"penalty_s": 5}),
        (420.0, GameEventType.RETIREMENT, 13, {}),
        (900.0, GameEventType.CHEQUERED_FLAG, None, {}),
        (960.0, GameEventType.SESSION_ENDED, None, {}),
    )
    for offset, event_type, car_index, data in script:
        yield GameEvent(type=event_type, timestamp=start + offset, car_index=car_index, data=data)


def fake_engineer_events(start: float = SAMPLE_TIMESTAMP) -> Iterator[EngineerEvent]:
    """Engineer events of every priority, with one repeated ``dedupe_key``.

    The types and data keys are examples: the real ones are defined by the strategy area.
    """
    script: tuple[tuple[float, str, Priority, float, str, int, dict], ...] = (
        (0.0, "gap.ahead_closing", Priority.LOW, 20.0, "gap.ahead", 8,
         {"driver": "Russell", "gap_s": 1.4}),
        (30.0, "tyre.wear_high", Priority.NORMAL, 60.0, "tyre.wear", 9,
         {"wheel": "front_left", "wear_pct": 62.0}),
        (35.0, "tyre.wear_high", Priority.NORMAL, 60.0, "tyre.wear", 9,
         {"wheel": "front_left", "wear_pct": 62.5}),
        (90.0, "weather.rain_soon", Priority.HIGH, 120.0, "weather.rain", 10,
         {"minutes": 10, "rain_probability_pct": 70.0}),
        (150.0, "pit.window_open", Priority.HIGH, 90.0, "pit.window", 11,
         {"compound": "hard", "from_lap": 12, "to_lap": 15}),
        (200.0, "safety_car.deployed", Priority.CRITICAL, 15.0, "safety_car", 12,
         {"status": "full"}),
    )  # fmt: skip
    for offset, event_type, priority, valid_for_s, dedupe_key, lap, data in script:
        yield EngineerEvent(
            type=event_type,
            priority=priority,
            timestamp=start + offset,
            valid_for_s=valid_for_s,
            dedupe_key=dedupe_key,
            data=data,
            lap=lap,
        )
