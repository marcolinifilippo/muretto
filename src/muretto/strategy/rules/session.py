"""Qualifying and practice: only the essentials (times, traffic, the clock).

Weather is told in every session by ``weather``. Here:

- a new personal best with its position and the gap to the fastest, or being the
  fastest; to the thousandth, as qualifying is decided there;
- a lap invalidated by the stewards;
- traffic ahead as the first timed lap of a run begins;
- three minutes left on the clock.

In these sessions the first timed lap starts on lap 1, after an out lap that the
game counts as lap 1 too (with a negative lap distance). The first timed lap of a
run begins when that distance crosses zero, or, later on, at the line after a lap
that started in the pit lane. The laps after it may be timed laps or cool-down
laps: nothing in the data tells them apart, so traffic is told only at the start
of a run.
"""

from __future__ import annotations

from collections.abc import Iterator

from muretto.core.types import (
    CarState,
    EngineerEvent,
    GameEvent,
    GameEventType,
    Priority,
    RaceState,
    SessionType,
)
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import EventSpec
from muretto.strategy.rules.common import display_name, in_pits
from muretto.strategy.rules.pace import lap_time_text

SESSIONS = frozenset({SessionType.PRACTICE, SessionType.QUALIFYING})
MINUTES_LEFT = 3
TRAFFIC_WITHIN_S = 4.0
TRAFFIC_MIN_M = 30  # closer than this on the track is the same spot (a queue, the pit exit)
PUSHING_KPH = 200  # crossing the line slower than this is not the start of a timed lap
INVALIDATED = frozenset(
    {"lap_invalidated", "this_and_next_lap_invalidated", "this_and_previous_lap_invalidated"}
)

PERSONAL_BEST = EventSpec(
    type="session.personal_best",
    priority=Priority.NORMAL,
    valid_for_s=30,
    cooldown_s=10,
    example={"lap_time": "1:29.905", "position": 2, "gap_s": 0.37},
)
FASTEST = EventSpec(
    type="session.fastest",
    priority=Priority.NORMAL,
    valid_for_s=30,
    cooldown_s=10,
    example={"lap_time": "1:29.905"},
)
LAP_INVALIDATED = EventSpec(
    type="session.lap_invalidated", priority=Priority.HIGH, valid_for_s=15, cooldown_s=30
)
TRAFFIC = EventSpec(
    type="session.traffic",
    priority=Priority.NORMAL,
    valid_for_s=10,
    cooldown_s=60,
    example={"driver": "Hulkenberg", "gap_s": 2.5},
)
MINUTES = EventSpec(
    type="session.minutes_left",
    priority=Priority.NORMAL,
    valid_for_s=30,
    cooldown_s=600,
    example={"minutes": MINUTES_LEFT},
)

SPECS = (PERSONAL_BEST, FASTEST, LAP_INVALIDATED, TRAFFIC, MINUTES)


def best_lap(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The player's best lap improves (the game counts only valid laps)."""
    if ctx.previous is None:
        return
    state = ctx.state
    before, now = ctx.previous.player.best_lap_ms, state.player.best_lap_ms
    if now is None or (before is not None and now >= before):
        return
    text = lap_time_text(now, digits=3)
    others = [c.best_lap_ms for c in state.cars if not c.is_player and c.best_lap_ms]
    position = state.player.position
    if position == 1 or (others and now < min(others)):
        yield FASTEST.make(state, {"lap_time": text})
    elif position is not None and others:
        gap_s = round((now - min(others)) / 1000, 3)
        yield PERSONAL_BEST.make(state, {"lap_time": text, "position": position, "gap_s": gap_s})


def invalidated(event: GameEvent, ctx: RuleContext) -> Iterator[EngineerEvent]:
    if event.type is not GameEventType.PENALTY_ISSUED:
        return
    if event.car_index != ctx.state.player.index or event.data.get("penalty") not in INVALIDATED:
        return
    yield LAP_INVALIDATED.make(ctx.state, timestamp=event.timestamp)


def _run_starts(ctx: RuleContext) -> bool:
    """The first timed lap after leaving the pits begins with this state."""
    if ctx.previous is None:
        return False
    lap = ctx.state.player.current_lap
    if ctx.new_lap and lap is not None and lap >= 3:
        # Lap 1 holds the out lap and the first timed lap: it says nothing.
        return any(in_pits(car) for car in ctx.player_laps.get(lap - 1, ()))
    before, now = ctx.previous.player.lap_distance_m, ctx.state.player.lap_distance_m
    return before is not None and now is not None and before < 0 <= now


def _ahead_m(state: RaceState, car: CarState) -> float | None:
    """How far the car is ahead on the track, whatever lap it is on."""
    mine, theirs = state.player.lap_distance_m, car.lap_distance_m
    if mine is None or theirs is None:
        return None
    ahead = theirs - mine
    length = state.session.track_length_m
    if length:
        ahead %= length
    return ahead if ahead > 0 else None


def traffic(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """As the first timed lap of a run begins, a car on track a few seconds ahead."""
    state = ctx.state
    player = state.player
    if not _run_starts(ctx) or in_pits(player):
        return
    if player.speed_kph is None or player.speed_kph < PUSHING_KPH:
        return
    speed_mps = player.speed_kph / 3.6
    nearest: tuple[float, CarState] | None = None
    for car in state.cars:
        if car.is_player or in_pits(car):
            continue
        ahead = _ahead_m(state, car)
        if ahead is None or ahead < TRAFFIC_MIN_M:
            continue
        gap_s = ahead / speed_mps
        if gap_s <= TRAFFIC_WITHIN_S and (nearest is None or gap_s < nearest[0]):
            nearest = (gap_s, car)
    if nearest is None:
        return
    gap_s, car = nearest
    name = display_name(state, car)
    if name is not None:
        yield TRAFFIC.make(state, {"driver": name, "gap_s": round(gap_s, 1)}, key=str(car.index))


def clock(ctx: RuleContext) -> Iterator[EngineerEvent]:
    if ctx.previous is None:
        return
    before, now = ctx.previous.session.time_left_s, ctx.state.session.time_left_s
    limit = MINUTES_LEFT * 60
    if before is not None and now is not None and before > limit >= now > 0:
        yield MINUTES.make(ctx.state, {"minutes": MINUTES_LEFT})


RULES = (
    Rule(name="session.best_lap", on_state=best_lap, sessions=SESSIONS),
    Rule(name="session.invalidated", on_event=invalidated, sessions=SESSIONS),
    Rule(name="session.traffic", on_state=traffic, sessions=SESSIONS),
    Rule(name="session.clock", on_state=clock, sessions=SESSIONS),
)
