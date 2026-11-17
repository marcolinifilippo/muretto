"""Gaps to the cars around the player, how they change, and overtakes.

Gaps are read at the line, from the first state of each lap: mid-lap values swing
with every corner. Nothing is said under a safety car or while the player or the
other car is in the pit lane: the gaps mean nothing then.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator

from muretto.core.types import (
    CarState,
    EngineerEvent,
    GameEvent,
    GameEventType,
    Priority,
    RaceState,
)
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import EventSpec
from muretto.strategy.rules.common import (
    car_by_index,
    display_name,
    green_flag,
    in_pits,
    is_racing,
)

CLOSE_S = 1.0  # within this the car ahead can be attacked, the one behind attacks
SIDE_BY_SIDE_S = 0.1  # closer than this they are alongside: the overtake will tell
PIT_QUIET_S = 25.0  # no overtake calls this long after the player was in the pit lane
TREND_LAPS = 3  # laps over which a gap is followed
TREND_MIN_CHANGE_S = 0.6  # over the whole window: 0.2 s a lap
TREND_NOISE_S = 0.1  # a single lap may go the other way by this much
TREND_RANGE_S = (CLOSE_S, 8.0)  # gaps followed; closer is "close", farther is not a fight

_GAP = {"driver": "Russell", "gap_s": 0.8}
_TREND = {"driver": "Russell", "gap_s": 2.4, "rate_s": 0.3}

AHEAD_CLOSE = EventSpec(
    type="gap.ahead_close", priority=Priority.NORMAL, valid_for_s=30, cooldown_s=120, example=_GAP
)
BEHIND_CLOSE = EventSpec(
    type="gap.behind_close", priority=Priority.NORMAL, valid_for_s=30, cooldown_s=120, example=_GAP
)
AHEAD_CLOSING = EventSpec(  # catching the car ahead
    type="gap.ahead_closing",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=300,
    example=_TREND,
)
AHEAD_PULLING_AWAY = EventSpec(
    type="gap.ahead_pulling_away",
    priority=Priority.LOW,
    valid_for_s=40,
    cooldown_s=300,
    example=_TREND,
)
BEHIND_CLOSING = EventSpec(  # the car behind is catching up
    type="gap.behind_closing",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=300,
    example=_TREND,
)
BEHIND_DROPPING = EventSpec(  # pulling away from the car behind
    type="gap.behind_dropping",
    priority=Priority.LOW,
    valid_for_s=40,
    cooldown_s=300,
    example=_TREND,
)
OVERTAKE_MADE = EventSpec(
    type="overtake.made",
    priority=Priority.LOW,
    valid_for_s=10,
    cooldown_s=30,
    example={"driver": "Russell", "position": 5},
)
OVERTAKE_LOST = EventSpec(
    type="overtake.lost",
    priority=Priority.NORMAL,
    valid_for_s=10,
    cooldown_s=30,
    example={"driver": "Russell", "position": 6},
)

SPECS = (AHEAD_CLOSE, BEHIND_CLOSE, AHEAD_CLOSING, AHEAD_PULLING_AWAY, BEHIND_CLOSING,
         BEHIND_DROPPING, OVERTAKE_MADE, OVERTAKE_LOST)  # fmt: skip


def _ahead(state: RaceState) -> tuple[CarState | None, int | None]:
    return state.car_ahead, state.player.gap_to_ahead_ms


def _behind(state: RaceState) -> tuple[CarState | None, int | None]:
    car = state.car_behind
    return car, car.gap_to_ahead_ms if car is not None else None


_SIDES = {"ahead": _ahead, "behind": _behind}


def _gap_s(state: RaceState, side: str) -> tuple[CarState, float] | None:
    """The car on that side and the gap to it in seconds, if it means something."""
    car, gap_ms = _SIDES[side](state)
    if car is None or gap_ms is None or not green_flag(state.session):
        return None
    if in_pits(state.player) or in_pits(car) or not (is_racing(state.player) and is_racing(car)):
        return None
    return car, round(gap_ms / 1000, 1)


def close_gaps(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """A car comes within a second, ahead or behind. Said when it happens, not every lap."""
    lap = ctx.state.player.current_lap
    if not ctx.new_lap or lap is None or lap < 2:
        return
    before = ctx.lap_starts.get(lap - 1)
    for side, spec in (("ahead", AHEAD_CLOSE), ("behind", BEHIND_CLOSE)):
        now = _gap_s(ctx.state, side)
        if now is None or not SIDE_BY_SIDE_S <= now[1] < CLOSE_S:
            continue
        car, gap = now
        then = _gap_s(before, side) if before is not None else None
        if then is not None and then[0].index == car.index and then[1] < CLOSE_S:
            continue  # was already close a lap ago
        name = display_name(ctx.state, car)
        if name is not None:
            yield spec.make(ctx.state, {"driver": name, "gap_s": gap}, key=str(car.index))


_TRENDS = {
    # side: (spec when the gap shrinks, spec when it grows)
    "ahead": (AHEAD_CLOSING, AHEAD_PULLING_AWAY),
    "behind": (BEHIND_CLOSING, BEHIND_DROPPING),
}


def _followed(window: list[RaceState], side: str) -> tuple[CarState, list[float]] | None:
    """The car on that side and its gaps, if it is the same car all along, nobody
    stopped, and every gap means something."""
    found = [_gap_s(state, side) for state in window]
    if any(item is None for item in found):
        return None
    pairs = [item for item in found if item is not None]
    cars = [car for car, _ in pairs]
    if len({car.index for car in cars}) != 1 or len({car.pit_stops for car in cars}) != 1:
        return None
    if len({state.player.pit_stops for state in window}) != 1:
        return None
    return cars[-1], [gap for _, gap in pairs]


def gap_trends(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The same car ahead or behind for the last laps, and the gap moving one way."""
    lap = ctx.state.player.current_lap
    if not ctx.new_lap or lap is None or lap - TREND_LAPS < 2:  # lap 1 starts from the grid
        return
    window = [ctx.lap_starts.get(n) for n in range(lap - TREND_LAPS, lap + 1)]
    states = [state for state in window if state is not None]
    if len(states) != len(window):
        return
    for side, (shrinking, growing) in _TRENDS.items():
        followed = _followed(states, side)
        if followed is None:
            continue
        car, gaps = followed
        if not TREND_RANGE_S[0] <= gaps[-1] <= TREND_RANGE_S[1]:
            continue
        # Gaps are in tenths: round the differences too, or 2.4 - 3.0 misses -0.6.
        change = round(gaps[-1] - gaps[0], 1)
        steps = [round(b - a, 1) for a, b in itertools.pairwise(gaps)]
        if change <= -TREND_MIN_CHANGE_S and all(step <= TREND_NOISE_S for step in steps):
            spec = shrinking
        elif change >= TREND_MIN_CHANGE_S and all(step >= -TREND_NOISE_S for step in steps):
            spec = growing
        else:
            continue
        name = display_name(ctx.state, car)
        if name is None:
            continue
        data = {"driver": name, "gap_s": gaps[-1], "rate_s": round(abs(change) / TREND_LAPS, 1)}
        yield spec.make(ctx.state, data, key=str(car.index))


def overtakes(event: GameEvent, ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The player passes someone or is passed. Not in the pit lane, not when lapping."""
    if event.type is not GameEventType.OVERTAKE:
        return
    state = ctx.state
    player = state.player
    overtaker = car_by_index(state, event.car_index)
    overtaken = car_by_index(state, event.data.get("overtaken_car_index"))
    if overtaker is None or overtaken is None or in_pits(overtaker) or in_pits(overtaken):
        return
    # The pit status lags behind the car, and everyone passes a car that is in the
    # pits or just left them: those are not overtakes worth a call.
    if ctx.last_in_pits is not None and state.timestamp - ctx.last_in_pits < PIT_QUIET_S:
        return
    if overtaker.is_player:
        other, spec = overtaken, OVERTAKE_MADE
    elif overtaken.is_player:
        other, spec = overtaker, OVERTAKE_LOST
    else:
        return
    if player.position is None or other.position is None:
        return
    if player.current_lap is not None and other.current_lap not in (None, player.current_lap):
        return  # lapping or being lapped
    # The state may be from just before or just after the move: either way the
    # player ends up in the better (made) or worse (lost) of the two places.
    if spec is OVERTAKE_MADE:
        position = min(player.position, other.position)
    else:
        position = max(player.position, other.position)
    name = display_name(state, other)
    if name is not None:
        data = {"driver": name, "position": position}
        yield spec.make(state, data, key=str(other.index), timestamp=event.timestamp)


RULES = (
    Rule(name="gaps.close", on_state=close_gaps),
    Rule(name="gaps.trends", on_state=gap_trends),
    Rule(name="gaps.overtakes", on_event=overtakes),
)
