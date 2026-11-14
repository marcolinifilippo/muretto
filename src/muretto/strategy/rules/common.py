"""Small facts about the race that several rule families need."""

from __future__ import annotations

from muretto.core.types import CarState, ResultStatus, SessionInfo, Weather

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
