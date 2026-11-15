"""Tyre wear, how long the tyres will last, and overheating.

Starting values from engenheiro (MIT): wear warnings at 40, 60 and 70 percent,
75 percent as the limit, the wear rate as the mean of the last laps of the stint,
overheating when a tyre's surface is at 125 C or more for 8 percent of a lap.
They are to be tuned on real races.

Only the player: online the other cars' tyre data is often hidden.
"""

from __future__ import annotations

import itertools
import statistics
from collections.abc import Iterator

from muretto.core.types import CarState, EngineerEvent, LapRecord, Priority, RaceState, Wheels
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import ONCE, EventSpec
from muretto.strategy.rules.common import in_pits, is_racing, laps_to_go

WEAR_WARNINGS = {40: Priority.LOW, 60: Priority.NORMAL, 70: Priority.HIGH}
WEAR_LIMIT_PCT = 75
BOX_IF_MORE_THAN_LAPS = 3  # at the limit with fewer laps to go: bring it home
RATE_LAPS = 6  # laps of the stint the wear rate is taken from
RATE_MIN_LAPS = 3  # completed laps of the stint before a rate is trusted
HOT_SURFACE_C = 125
HOT_SHARE = 0.08  # share of the lap's samples above HOT_SURFACE_C
MIN_SAMPLES = 20  # a lap seen through fewer states says nothing about temperatures

WHEELS = ("front_left", "front_right", "rear_left", "rear_right")

_WEAR = {"wheel": "front_left", "wear_pct": 62}

WEAR = EventSpec(  # priority by threshold, see WEAR_WARNINGS
    type="tyre.wear", priority=Priority.NORMAL, valid_for_s=40, cooldown_s=ONCE, example=_WEAR
)
WEAR_TO_FINISH = EventSpec(  # at this rate the tyres make it to the end
    type="tyre.wear_to_finish",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=ONCE,
    example=_WEAR | {"finish_pct": 71},
)
WEAR_LIMIT_IN = EventSpec(  # at this rate they reach the limit in some laps
    type="tyre.wear_limit_in",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=ONCE,
    example=_WEAR | {"limit_pct": WEAR_LIMIT_PCT, "laps": 4},
)
AT_LIMIT = EventSpec(  # box now
    type="tyre.at_limit",
    priority=Priority.CRITICAL,
    valid_for_s=30,
    cooldown_s=ONCE,
    example={"wear_pct": 76},
)
OVERHEATING_FRONT = EventSpec(
    type="tyre.overheating_front",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=300,
    example={"wheel": "front_left"},
)
OVERHEATING_REAR = EventSpec(
    type="tyre.overheating_rear",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=300,
    example={"wheel": "rear_right"},
)

SPECS = (WEAR, WEAR_TO_FINISH, WEAR_LIMIT_IN, AT_LIMIT, OVERHEATING_FRONT, OVERHEATING_REAR)


def worst_wheel(wear: Wheels) -> tuple[str, float]:
    """The most worn wheel and its wear. On a tie, the first in WHEELS order."""
    values = [(name, getattr(wear, name)) for name in WHEELS]
    return max(values, key=lambda item: item[1])


def stint_laps(state: RaceState) -> list[LapRecord]:
    """The completed laps of the current stint that have a wear reading."""
    player = state.player
    start = player.stints[-1].start_lap if player.stints else None
    if start is None:
        return []
    return [r for r in state.lap_history if r.lap >= start and r.wear_pct is not None]


def wear_rate(laps: list[LapRecord]) -> float | None:
    """Mean wear per lap of the most worn wheel over the last laps of the stint."""
    if len(laps) < RATE_MIN_LAPS:
        return None
    worst = [r.wear_pct.max for r in laps[-RATE_LAPS:] if r.wear_pct is not None]
    steps = [b - a for a, b in itertools.pairwise(worst) if b >= a]
    return statistics.mean(steps) if steps else None


def _stint_key(player: CarState) -> str:
    return str(player.pit_stops or 0)


def wear_warnings(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """At the line, when the most worn tyre passes 40, 60 or 70 percent. Once each per stint;
    with a rate from the stint, how the tyres will end the race or when they hit the limit."""
    state = ctx.state
    player = state.player
    if not ctx.new_lap or player.wear_pct is None or in_pits(player) or not is_racing(player):
        return
    wheel, wear = worst_wheel(player.wear_pct)
    passed = [threshold for threshold in WEAR_WARNINGS if wear >= threshold]
    if not passed:
        return
    threshold = max(passed)  # joining late, only the highest
    data = {"wheel": wheel, "wear_pct": round(wear)}
    key = f"{_stint_key(player)}:{threshold}"
    priority = WEAR_WARNINGS[threshold]
    rate = wear_rate(stint_laps(state))
    left = laps_to_go(state.session, player)
    if rate is None or rate <= 0.05 or left is None or left < 1:
        yield WEAR.make(state, data, key=key, priority=priority)
        return
    finish = wear + rate * left
    if finish <= WEAR_LIMIT_PCT:
        data |= {"finish_pct": round(finish)}
        yield WEAR_TO_FINISH.make(state, data, key=key, priority=priority)
        return
    laps = int((WEAR_LIMIT_PCT - wear) / rate) if wear < WEAR_LIMIT_PCT else 0
    if laps >= 2:  # one lap or less: the limit call below says it
        data |= {"limit_pct": WEAR_LIMIT_PCT, "laps": laps}
        yield WEAR_LIMIT_IN.make(state, data, key=key, priority=priority)
    else:
        yield WEAR.make(state, data, key=key, priority=priority)


def at_limit(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The most worn tyre is at the limit with more than a few laps to go: box."""
    state = ctx.state
    player = state.player
    if not ctx.new_lap or player.wear_pct is None or in_pits(player) or not is_racing(player):
        return
    _, wear = worst_wheel(player.wear_pct)
    left = laps_to_go(state.session, player)
    if wear >= WEAR_LIMIT_PCT and left is not None and left > BOX_IF_MORE_THAN_LAPS:
        yield AT_LIMIT.make(state, {"wear_pct": round(wear)}, key=_stint_key(player))


def overheating(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """In the lap just completed, a tyre's surface was too hot for too long."""
    if not ctx.new_lap:
        return
    lap = ctx.state.player.current_lap
    samples = ctx.player_laps.get(lap - 1) if lap is not None else None
    if not samples or lap is None or lap - 1 < 2:  # lap 1 is the start, temperatures settle
        return
    if any(in_pits(car) for car in samples):
        return  # in and out laps run at other temperatures
    temps = [car.surface_temp_c for car in samples if car.surface_temp_c is not None]
    if len(temps) < MIN_SAMPLES:
        return
    shares = {
        name: sum(getattr(t, name) >= HOT_SURFACE_C for t in temps) / len(temps) for name in WHEELS
    }
    wheel = max(WHEELS, key=lambda name: shares[name])
    if shares[wheel] < HOT_SHARE:
        return
    spec = OVERHEATING_FRONT if wheel.startswith("front") else OVERHEATING_REAR
    yield spec.make(ctx.state, {"wheel": wheel}, key=wheel)


RULES = (
    Rule(name="tyres.wear", on_state=wear_warnings),
    Rule(name="tyres.limit", on_state=at_limit),
    Rule(name="tyres.overheating", on_state=overheating),
)
