"""The game's numeric ids (format 2025) translated to the shared types.

An id that is not in a table becomes ``None``: never guess.
"""

from __future__ import annotations

from muretto.core.types import (
    ActualCompound,
    ErsMode,
    Flag,
    PitStatus,
    ResultStatus,
    SafetyCarStatus,
    SessionType,
    VisualCompound,
    Weather,
    Wheels,
)

ERS_STORE_MAX_J = 4_000_000.0


ONE_SHOT_QUALIFYING = 9  # in the 5-9 range of qualifying sessions


def session_type(value: int) -> SessionType:
    if 1 <= value <= 4:
        return SessionType.PRACTICE
    if 5 <= value <= 14:  # 5-9 qualifying, 10-14 sprint shootout
        return SessionType.QUALIFYING
    if 15 <= value <= 17:
        return SessionType.RACE
    if value == 18:
        return SessionType.TIME_TRIAL
    return SessionType.UNKNOWN


def qualifying_part(value: int) -> int | None:
    """1, 2 or 3 for Q1-Q3 (5-7) and the sprint shootout parts (10-12); None otherwise."""
    if 5 <= value <= 7:
        return value - 4
    if 10 <= value <= 12:
        return value - 9
    return None


def one_shot_qualifying(value: int) -> bool | None:
    """True for the one-lap qualifying (9) and shootout (14), False for the other
    qualifying sessions, None for sessions that are not qualifying."""
    if 5 <= value <= 14:
        return value in (9, 14)
    return None


WEATHER = {
    0: Weather.CLEAR,
    1: Weather.LIGHT_CLOUD,
    2: Weather.OVERCAST,
    3: Weather.LIGHT_RAIN,
    4: Weather.HEAVY_RAIN,
    5: Weather.STORM,
}

SAFETY_CAR = {
    0: SafetyCarStatus.NONE,
    1: SafetyCarStatus.FULL,
    2: SafetyCarStatus.VIRTUAL,
    3: SafetyCarStatus.FORMATION,
}

# The flag shown to one car. -1 (unknown) is not in the table on purpose.
FLAG = {0: Flag.NONE, 1: Flag.GREEN, 2: Flag.BLUE, 3: Flag.YELLOW}

PIT_STATUS = {0: PitStatus.NONE, 1: PitStatus.PITTING, 2: PitStatus.IN_PIT_AREA}

RESULT_STATUS = {
    0: ResultStatus.INVALID,
    1: ResultStatus.INACTIVE,
    2: ResultStatus.ACTIVE,
    3: ResultStatus.FINISHED,
    4: ResultStatus.DNF,
    5: ResultStatus.DSQ,
    6: ResultStatus.NOT_CLASSIFIED,
    7: ResultStatus.RETIRED,
}

VISUAL_COMPOUND = {
    16: VisualCompound.SOFT,
    17: VisualCompound.MEDIUM,
    18: VisualCompound.HARD,
    7: VisualCompound.INTERMEDIATE,
    8: VisualCompound.WET,
}

# The game also has 21 (C0), which the shared types do not know: it becomes None.
ACTUAL_COMPOUND = {
    16: ActualCompound.C5,
    17: ActualCompound.C4,
    18: ActualCompound.C3,
    19: ActualCompound.C2,
    20: ActualCompound.C1,
    22: ActualCompound.C6,
    7: ActualCompound.INTERMEDIATE,
    8: ActualCompound.WET,
}

ERS_MODE = {0: ErsMode.NONE, 1: ErsMode.MEDIUM, 2: ErsMode.HOTLAP, 3: ErsMode.OVERTAKE}

# What the stewards decided, by the game's penalty type. From the specification;
# only "retired" has been seen in a real recording so far.
PENALTY = {
    0: "drive_through",
    1: "stop_go",
    2: "grid_penalty",
    3: "penalty_reminder",
    4: "time_penalty",
    5: "warning",
    6: "disqualified",
    7: "removed_from_formation_lap",
    8: "parked_too_long_timer",
    9: "tyre_regulations",
    10: "lap_invalidated",
    11: "this_and_next_lap_invalidated",
    12: "lap_invalidated",
    13: "this_and_next_lap_invalidated",
    14: "this_and_previous_lap_invalidated",
    15: "this_and_previous_lap_invalidated",
    16: "retired",
    17: "black_flag_timer",
}

TEAMS = {
    0: "Mercedes",
    1: "Ferrari",
    2: "Red Bull Racing",
    3: "Williams",
    4: "Aston Martin",
    5: "Alpine",
    6: "Racing Bulls",
    7: "Haas",
    8: "McLaren",
    9: "Sauber",
}

TRACKS = {
    0: "Melbourne",
    2: "Shanghai",
    3: "Sakhir",
    4: "Catalunya",
    5: "Monaco",
    6: "Montreal",
    7: "Silverstone",
    9: "Hungaroring",
    10: "Spa",
    11: "Monza",
    12: "Singapore",
    13: "Suzuka",
    14: "Abu Dhabi",
    15: "Texas",
    16: "Brazil",
    17: "Austria",
    19: "Mexico",
    20: "Baku",
    26: "Zandvoort",
    27: "Imola",
    29: "Jeddah",
    30: "Miami",
    31: "Las Vegas",
    32: "Losail",
}


def wheels(values: tuple[float, ...]) -> Wheels:
    """From the game's order (rear left, rear right, front left, front right)."""
    rear_left, rear_right, front_left, front_right = values
    return Wheels(
        front_left=front_left, front_right=front_right, rear_left=rear_left, rear_right=rear_right
    )
