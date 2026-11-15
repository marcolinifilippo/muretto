"""Start and finish: the briefing before the start, the last laps, the result."""

from __future__ import annotations

from collections.abc import Iterator

from muretto.core.types import EngineerEvent, GameEventType, Priority, ResultStatus
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import ONCE, EventSpec
from muretto.strategy.rules.common import (
    RAIN,
    is_racing,
    laps_to_go,
    race_minutes_left,
    rain_expected_in,
)

_GRID = {"position": 6, "total_laps": 27, "compound": "soft"}

# Before the start. Without a formation lap the start comes a few seconds after
# the first state (6 s in the race at Silverstone), so these do not last long.
START = EventSpec(  # no forecast at all
    type="race.start", priority=Priority.NORMAL, valid_for_s=20, cooldown_s=ONCE, example=_GRID
)
START_DRY = EventSpec(  # forecast dry until the end
    type="race.start_dry", priority=Priority.NORMAL, valid_for_s=20, cooldown_s=ONCE, example=_GRID
)
START_RAIN = EventSpec(  # dry now, rain forecast before the end
    type="race.start_rain",
    priority=Priority.NORMAL,
    valid_for_s=20,
    cooldown_s=ONCE,
    example=_GRID | {"minutes": 15},
)
START_WET = EventSpec(  # raining at the start
    type="race.start_wet", priority=Priority.NORMAL, valid_for_s=20, cooldown_s=ONCE, example=_GRID
)

LAPS_TO_GO = EventSpec(
    type="race.laps_to_go",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=ONCE,  # once per count, the count is in the dedupe key
    example={"laps": 5},
)
LAST_LAP = EventSpec(type="race.last_lap", priority=Priority.HIGH, valid_for_s=30, cooldown_s=ONCE)

WON = EventSpec(type="race.won", priority=Priority.HIGH, valid_for_s=120, cooldown_s=ONCE)
PODIUM = EventSpec(
    type="race.finished_podium",
    priority=Priority.HIGH,
    valid_for_s=120,
    cooldown_s=ONCE,
    example={"position": 3},
)
POINTS = EventSpec(
    type="race.finished_points",
    priority=Priority.HIGH,
    valid_for_s=120,
    cooldown_s=ONCE,
    example={"position": 7},
)
FINISHED = EventSpec(
    type="race.finished",
    priority=Priority.HIGH,
    valid_for_s=120,
    cooldown_s=ONCE,
    example={"position": 14},
)

SPECS = (START, START_DRY, START_RAIN, START_WET, LAPS_TO_GO, LAST_LAP, WON, PODIUM, POINTS,
         FINISHED)  # fmt: skip

# Countdowns said at the start of a lap, and the shortest race that gets each.
COUNTDOWN = {5: 10, 3: 6}
POINTS_POSITIONS = 10


def start_briefing(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """Before the lights go out: grid slot, tyres, race length and the weather to expect.

    Only if muretto saw the start coming: on lap 1 and before the lights out. If the
    compound is not known yet the briefing waits for a state that has it.
    """
    state = ctx.state
    player, session = state.player, state.session
    if GameEventType.LIGHTS_OUT in ctx.seen or player.current_lap != 1:
        return
    position = player.grid_position or player.position
    compound = player.compound_visual
    if position is None or session.total_laps is None or compound is None:
        return
    grid = {"position": position, "total_laps": session.total_laps, "compound": compound.value}
    if session.weather_now in RAIN:
        yield START_WET.make(state, grid)
    elif not session.forecast:
        yield START.make(state, grid)
    elif (minutes := rain_expected_in(session, race_minutes_left(session, player))) is not None:
        yield START_RAIN.make(state, grid | {"minutes": minutes})
    else:
        yield START_DRY.make(state, grid)


def countdown(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """A few laps from the end, and the last lap."""
    state = ctx.state
    if not ctx.new_lap or not is_racing(state.player):
        return
    laps = laps_to_go(state.session, state.player)
    total = state.session.total_laps
    if laps is None or total is None:
        return
    if laps == 1 and total > 1:
        yield LAST_LAP.make(state)
    elif laps in COUNTDOWN and total >= COUNTDOWN[laps]:
        yield LAPS_TO_GO.make(state, {"laps": laps}, key=str(laps))


def result(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """When the player crosses the line at the end. Taken from the state, not from the
    chequered flag event: what that event means online is not verified yet."""
    state, previous = ctx.state, ctx.previous
    if previous is None or previous.player.result_status is ResultStatus.FINISHED:
        return
    if state.player.result_status is not ResultStatus.FINISHED:
        return
    position = state.player.position
    if position is None:
        return
    if position == 1:
        yield WON.make(state)
    elif position <= 3:
        yield PODIUM.make(state, {"position": position})
    elif position <= POINTS_POSITIONS:
        yield POINTS.make(state, {"position": position})
    else:
        yield FINISHED.make(state, {"position": position})


RULES = (
    Rule(name="race.start_briefing", on_state=start_briefing),
    Rule(name="race.countdown", on_state=countdown),
    Rule(name="race.result", on_state=result),
)
