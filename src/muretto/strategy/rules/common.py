"""Small facts about the race that several rule families need."""

from __future__ import annotations

from muretto.core.types import (
    CarState,
    PitStatus,
    RaceState,
    ResultStatus,
    SafetyCarStatus,
    SessionInfo,
    SessionType,
    Weather,
)

RAIN = frozenset({Weather.LIGHT_RAIN, Weather.HEAVY_RAIN, Weather.STORM})

# A rough average speed, only to guess how long a race lasts before any lap is
# timed: a bit slow on purpose, so the guess errs on the long side.
_GUESS_SPEED_MPS = 60.0


def is_racing(car: CarState) -> bool:
    """Still in the race. An unknown status counts as racing."""
    return car.result_status in (None, ResultStatus.ACTIVE)


def laps_to_go(session: SessionInfo, car: CarState) -> int | None:
    """Laps left including the one being driven: 1 on the last lap."""
    if session.total_laps is None or car.current_lap is None:
        return None
    return session.total_laps - car.current_lap + 1


def race_minutes_left(session: SessionInfo, car: CarState) -> float | None:
    """A guess of the minutes left, from the laps to go and the lap times so far."""
    laps = laps_to_go(session, car)
    if laps is None:
        return None
    lap_ms = car.best_lap_ms or car.last_lap_ms
    if lap_ms:
        lap_s = lap_ms / 1000
    elif session.track_length_m:
        lap_s = session.track_length_m / _GUESS_SPEED_MPS
    else:
        return None
    return laps * lap_s / 60


# Forecast rain this much after the time left is rain the driver will not see.
AFTER_END_MARGIN_MIN = 2


def minutes_left(session: SessionInfo, car: CarState) -> float | None:
    """Minutes to the end of the session: the clock, or for a race a guess from the laps."""
    if session.session_type in (SessionType.RACE, SessionType.SPRINT):
        return race_minutes_left(session, car)
    return session.time_left_s / 60 if session.time_left_s else None


def rain_after_the_end(session: SessionInfo, car: CarState, rain_in_min: float) -> bool:
    left = minutes_left(session, car)
    return left is not None and rain_in_min > left + AFTER_END_MARGIN_MIN


def rain_expected_in(session: SessionInfo, within_min: float | None = None) -> int | None:
    """Minutes until the first forecast sample with rain, if any within ``within_min``.

    The sample "now" (0 minutes ahead) is left out: that is ``weather_now``.
    """
    for sample in sorted(session.forecast, key=lambda s: s.minutes_ahead):
        if sample.minutes_ahead <= 0:
            continue
        if within_min is not None and sample.minutes_ahead > within_min:
            break
        if sample.weather in RAIN:
            return sample.minutes_ahead
    return None


def car_by_index(state: RaceState, index: int | None) -> CarState | None:
    if index is None:
        return None
    for car in state.cars:
        if car.index == index:
            return car
    return None


def display_name(state: RaceState, car: CarState) -> str | None:
    """How to call a car: the driver's name, or the team when the name is hidden.

    Online the game gives the same generic name to the players who hide it, so a
    name shared by two cars is treated as hidden. The game writes names in capitals
    ("PIASTRI"): they are turned into "Piastri", or a voice may spell them out.
    """
    name = car.driver_name
    if name and sum(other.driver_name == name for other in state.cars) == 1:
        return name.title() if name.isupper() else name
    return car.team


def in_pits(car: CarState) -> bool:
    return car.pit_status not in (None, PitStatus.NONE)


def green_flag(session: SessionInfo) -> bool:
    """No safety car of any kind. Unknown counts as green."""
    return session.safety_car in (None, SafetyCarStatus.NONE)
