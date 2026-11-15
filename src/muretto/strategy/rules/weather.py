"""Weather: rain on the way, rain starting or stopping, and when to change tyres.

The forecast is the game's (``SessionInfo.forecast``): how far to trust it is an
open question, so the phrases present it as "the radar".

The tyre call does not guess from the weather alone: like engenheiro (MIT, the
idea only), it compares the last lap of the cars on the other kind of tyre (dry
or wet) with the cars on the player's kind, and calls the change when the others
are more than a second a lap faster.
"""

from __future__ import annotations

import statistics
from collections import Counter
from collections.abc import Iterator

from muretto.core.types import (
    CarState,
    EngineerEvent,
    GameEventType,
    Priority,
    RaceState,
    SessionType,
    VisualCompound,
    Weather,
)
from muretto.strategy.engine import RACE_SESSIONS, Rule, RuleContext
from muretto.strategy.events import EventSpec
from muretto.strategy.rules.common import (
    RAIN,
    in_pits,
    is_racing,
    race_minutes_left,
    rain_expected_in,
)

RAIN_SOON_WITHIN_MIN = 10
DRY_SOON_WITHIN_MIN = 10
DRY_FOR_MIN = 15  # "drying soon" only if no rain is forecast for this long
CROSSOVER_GAIN_S = 1.0
CROSSOVER_MIN_CARS = 2
# Weather is told in the race and in qualifying and practice (not in time trial).
WEATHER_SESSIONS = RACE_SESSIONS | {SessionType.QUALIFYING, SessionType.PRACTICE}

DRY_TYRES = frozenset({VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD})
WET_TYRES = frozenset({VisualCompound.INTERMEDIATE, VisualCompound.WET})

RAIN_SOON = EventSpec(
    type="weather.rain_soon",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=600,
    example={"minutes": 10},
)
DRY_SOON = EventSpec(
    type="weather.dry_soon",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=600,
    example={"minutes": 10},
)
RAIN_STARTED = EventSpec(
    type="weather.rain_started", priority=Priority.NORMAL, valid_for_s=30, cooldown_s=120
)
RAIN_HEAVIER = EventSpec(
    type="weather.rain_heavier", priority=Priority.NORMAL, valid_for_s=30, cooldown_s=120
)
RAIN_LIGHTER = EventSpec(
    type="weather.rain_lighter", priority=Priority.LOW, valid_for_s=30, cooldown_s=120
)
RAIN_STOPPED = EventSpec(
    type="weather.rain_stopped", priority=Priority.NORMAL, valid_for_s=30, cooldown_s=120
)
_CROSSOVER = {"compound": "intermediate", "gain_s": 4.2}
CROSSOVER_WET = EventSpec(  # on slicks, the cars on wet tyres are faster
    type="tyre.crossover_wet",
    priority=Priority.HIGH,
    valid_for_s=60,
    cooldown_s=120,
    example=_CROSSOVER,
)
CROSSOVER_DRY = EventSpec(  # on wet tyres, the cars on slicks are faster
    type="tyre.crossover_dry",
    priority=Priority.HIGH,
    valid_for_s=60,
    cooldown_s=120,
    example=_CROSSOVER | {"compound": "medium"},
)

SPECS = (RAIN_SOON, DRY_SOON, RAIN_STARTED, RAIN_HEAVIER, RAIN_LIGHTER, RAIN_STOPPED,
         CROSSOVER_WET, CROSSOVER_DRY)  # fmt: skip


def rain_level(weather: Weather | None) -> int | None:
    """0 dry, 1 light rain, 2 heavy rain or storm; None if unknown."""
    if weather is None:
        return None
    if weather in (Weather.HEAVY_RAIN, Weather.STORM):
        return 2
    return 1 if weather in RAIN else 0


def _horizon(state: RaceState, minutes: float) -> float:
    """``minutes``, or less if the race (or the session clock) ends before."""
    session = state.session
    if session.session_type in RACE_SESSIONS:
        left = race_minutes_left(session, state.player)
    else:
        left = session.time_left_s / 60 if session.time_left_s is not None else None
    return minutes if left is None else min(minutes, left)


def forecast(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """Rain coming while it is dry, or dry weather coming while it rains.

    In a race only from lap 2: before the start the race briefing tells the
    forecast, and the first lap is no time to talk about it.
    """
    state = ctx.state
    lap = state.player.current_lap
    racing = state.session.session_type in RACE_SESSIONS
    if racing and (GameEventType.LIGHTS_OUT not in ctx.seen or lap is None or lap < 2):
        return
    level = rain_level(state.session.weather_now)
    if level == 0:
        minutes = rain_expected_in(state.session, _horizon(state, RAIN_SOON_WITHIN_MIN))
        if minutes is not None:
            yield RAIN_SOON.make(state, {"minutes": minutes})
    elif level is not None:
        minutes = dry_expected_in(state)
        if minutes is not None:
            yield DRY_SOON.make(state, {"minutes": minutes})


def dry_expected_in(state: RaceState) -> int | None:
    """Minutes to the first dry sample, if it comes soon and no rain follows it."""
    samples = sorted(
        (s for s in state.session.forecast if s.minutes_ahead > 0), key=lambda s: s.minutes_ahead
    )
    horizon = _horizon(state, DRY_SOON_WITHIN_MIN)
    for n, sample in enumerate(samples):
        if sample.minutes_ahead > horizon:
            return None
        if sample.weather is None or sample.weather in RAIN:
            continue
        until = sample.minutes_ahead + DRY_FOR_MIN
        later = [s for s in samples[n + 1 :] if s.minutes_ahead <= until]
        if any(s.weather is None or s.weather in RAIN for s in later):
            return None
        return sample.minutes_ahead
    return None


_CHANGES = {  # (before, now) -> spec
    (0, 1): RAIN_STARTED,
    (0, 2): RAIN_STARTED,
    (1, 2): RAIN_HEAVIER,
    (2, 1): RAIN_LIGHTER,
    (1, 0): RAIN_STOPPED,
    (2, 0): RAIN_STOPPED,
}


def rain_changes(ctx: RuleContext) -> Iterator[EngineerEvent]:
    if ctx.previous is None:
        return
    before = rain_level(ctx.previous.session.weather_now)
    now = rain_level(ctx.state.session.weather_now)
    if before is None or now is None:
        return
    spec = _CHANGES.get((before, now))
    if spec is not None:
        yield spec.make(ctx.state)


def _just_pitted(car: CarState) -> bool:
    """Its last lap was an in or out lap, or it is in the pit lane now."""
    if in_pits(car):
        return True
    start = car.stints[-1].start_lap if car.stints else None
    return start is not None and car.current_lap is not None and start >= car.current_lap - 1


def crossover(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """At the line: are the cars on the other kind of tyre faster by more than a second?"""
    state = ctx.state
    player = state.player
    lap = player.current_lap
    if not ctx.new_lap or lap is None or lap < 3 or not is_racing(player):
        return  # lap 1 is the start: its time says nothing
    mine = player.compound_visual
    if mine in DRY_TYRES:
        theirs_kind, spec = WET_TYRES, CROSSOVER_WET
    elif mine in WET_TYRES:
        theirs_kind, spec = DRY_TYRES, CROSSOVER_DRY
    else:
        return
    if _just_pitted(player) or player.last_lap_ms is None:
        return
    same: list[int] = []
    other: list[CarState] = []
    for car in state.cars:
        if car.is_player or not is_racing(car) or _just_pitted(car):
            continue
        if car.last_lap_ms is None or car.current_lap is None or car.current_lap < lap - 1:
            continue  # no time, or a lap from long ago (lapped)
        if car.compound_visual in theirs_kind:
            other.append(car)
        elif car.compound_visual is not None:
            same.append(car.last_lap_ms)
    if len(other) < CROSSOVER_MIN_CARS:
        return
    # Against the cars on the player's own kind of tyre if there are enough, so the
    # player's pace against the AI does not count; else against the player.
    reference = statistics.median(same) if len(same) >= CROSSOVER_MIN_CARS else player.last_lap_ms
    gain_s = (reference - statistics.median(car.last_lap_ms for car in other)) / 1000
    if gain_s <= CROSSOVER_GAIN_S:
        return
    compound = Counter(car.compound_visual for car in other).most_common(1)[0][0]
    data = {"compound": str(compound), "gain_s": round(gain_s, 1)}
    yield spec.make(state, data)


RULES = (
    Rule(name="weather.forecast", on_state=forecast, sessions=WEATHER_SESSIONS),
    Rule(name="weather.rain_changes", on_state=rain_changes, sessions=WEATHER_SESSIONS),
    Rule(name="weather.crossover", on_state=crossover),
)
