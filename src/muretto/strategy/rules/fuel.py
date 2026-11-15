"""Fuel: is there enough to finish?

The margin is the game's own (``CarState.fuel_remaining_laps``, the value on the
MFD): laps of fuel beyond the finish, negative when short. At Silverstone it read
+2.4 on lap 2 of 13 with 27 kg in the tank.

Read at the line from lap 2 on: on the grid the game shows the planned load. The
state (short, on target, plenty) follows the margin with some hysteresis so that
a value hovering at a boundary does not flip it every lap. A change of state is
said once; being short is repeated every few minutes while it lasts.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from enum import StrEnum

from muretto.core.types import EngineerEvent, Priority, RaceState
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import EventSpec
from muretto.strategy.rules.common import is_racing, laps_to_go


class FuelState(StrEnum):
    SHORT = "short"
    ON_TARGET = "on_target"
    PLENTY = "plenty"


SHORT_BELOW = -0.2  # laps: short below this...
SHORT_CLEARED_AT = 0.0  # ...and back on target only from here
PLENTY_FROM = 1.0  # laps: plenty from this...
PLENTY_LOST_BELOW = 0.6  # ...and back on target only below this
CRITICAL_LAPS_TO_GO = 3  # short this close to the end is critical

SAVE = EventSpec(
    type="fuel.save",
    priority=Priority.HIGH,
    valid_for_s=40,
    cooldown_s=300,
    example={"short_laps": 0.4},
)
ON_TARGET = EventSpec(type="fuel.on_target", priority=Priority.LOW, valid_for_s=40, cooldown_s=60)
PLENTY = EventSpec(
    type="fuel.plenty",
    priority=Priority.LOW,
    valid_for_s=40,
    cooldown_s=60,
    example={"margin_laps": 1.5},
)

SPECS = (SAVE, ON_TARGET, PLENTY)


def _margin(state: RaceState) -> float | None:
    player = state.player
    if not is_racing(player):
        return None
    return player.fuel_remaining_laps


def next_state(before: FuelState | None, margin: float) -> FuelState:
    """The fuel state after ``before`` for this margin, with the hysteresis."""
    if before is FuelState.SHORT and margin < SHORT_CLEARED_AT:
        return FuelState.SHORT
    if before is FuelState.PLENTY and margin >= PLENTY_LOST_BELOW:
        return FuelState.PLENTY
    if margin < SHORT_BELOW:
        return FuelState.SHORT
    if margin >= PLENTY_FROM:
        return FuelState.PLENTY
    return FuelState.ON_TARGET


def fuel_states(lap_starts: Mapping[int, RaceState]) -> dict[int, FuelState]:
    """The fuel state at the start of every lap, replayed in order.

    The first lap seen is left out: it is the grid, or, when muretto joins a race
    already running, a state from the middle of a lap. Laps without a margin are
    skipped and the state carries on.
    """
    found: dict[int, FuelState] = {}
    current: FuelState | None = None
    if not lap_starts:
        return found
    first = min(lap_starts)
    for lap in sorted(n for n in lap_starts if n > first and n >= 2):
        margin = _margin(lap_starts[lap])
        if margin is None:
            continue
        current = next_state(current, margin)
        found[lap] = current
    return found


def fuel(ctx: RuleContext) -> Iterator[EngineerEvent]:
    state = ctx.state
    lap = state.player.current_lap
    if not ctx.new_lap or lap is None or lap < 2:
        return
    states = fuel_states(ctx.lap_starts)
    now = states.get(lap)
    if now is None:
        return
    before = [states[n] for n in states if n < lap]
    changed = not before or before[-1] is not now
    margin = _margin(ctx.lap_starts[lap])  # the reading fuel_states used for this lap
    if margin is None:
        return
    if now is FuelState.SHORT:
        left = laps_to_go(state.session, state.player)
        critical = left is not None and left <= CRITICAL_LAPS_TO_GO
        priority = Priority.CRITICAL if critical else None
        short = round(-margin, 1)
        # A margin just under zero still reads as a tenth short, never "0.0 short".
        data = {"short_laps": max(short, 0.1)}
        yield SAVE.make(state, data, priority=priority, key="critical" if critical else None)
    elif changed and now is FuelState.ON_TARGET:
        yield ON_TARGET.make(state)
    elif changed and now is FuelState.PLENTY:
        yield PLENTY.make(state, {"margin_laps": round(margin, 1)})


RULES = (Rule(name="fuel", on_state=fuel),)
