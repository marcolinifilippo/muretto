"""Penalties and damage of the player.

Penalties are read from the counters in the state (``penalties_s``, ``warnings``,
``unserved_drive_through``, ``unserved_stop_go``), not from the penalty events:
online the game sends dozens of those, mostly warnings and invalidated laps, and
the counters say what actually stands. A drop in a counter (a penalty served) is
not news.

Damage is said when a part crosses a threshold, once per threshold until the next
pit stop (a new wing resets it). Starting values: 25 and 50 percent for wings and
floor; 70 and 85 for engine and gearbox, as engenheiro (MIT, the numbers only).
"""

from __future__ import annotations

from collections.abc import Iterator

from muretto.core.types import CarState, EngineerEvent, Priority
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import ONCE, EventSpec
from muretto.strategy.rules.common import in_pits, is_racing, laps_to_go

WARNINGS_FROM = 2  # the first warning is on the driver's screen already
WING_BOX_PCT = 50
BOX_MIN_LAPS_TO_GO = 3

TIME = EventSpec(
    type="penalty.time",
    priority=Priority.HIGH,
    valid_for_s=30,
    cooldown_s=10,
    example={"seconds": 5, "total_s": 5},
)
WARNINGS = EventSpec(
    type="penalty.warnings",
    priority=Priority.NORMAL,
    valid_for_s=30,
    cooldown_s=60,
    example={"count": 2},
)
DRIVE_THROUGH = EventSpec(
    type="penalty.drive_through", priority=Priority.HIGH, valid_for_s=30, cooldown_s=10
)
STOP_GO = EventSpec(type="penalty.stop_go", priority=Priority.HIGH, valid_for_s=30, cooldown_s=10)
DRIVE_THROUGH_DUE = EventSpec(  # reminder while it is not served
    type="penalty.drive_through_due", priority=Priority.HIGH, valid_for_s=40, cooldown_s=150
)
STOP_GO_DUE = EventSpec(
    type="penalty.stop_go_due", priority=Priority.HIGH, valid_for_s=40, cooldown_s=150
)

_DAMAGE = {"damage_pct": 30}
WING = EventSpec(  # priority by threshold
    type="damage.wing",
    priority=Priority.NORMAL,
    valid_for_s=30,
    cooldown_s=ONCE,
    example={"wing": "front"} | _DAMAGE,
)
WING_BOX = EventSpec(
    type="damage.wing_box",
    priority=Priority.HIGH,
    valid_for_s=30,
    cooldown_s=ONCE,
    example={"wing": "front"} | _DAMAGE,
)
FLOOR = EventSpec(
    type="damage.floor", priority=Priority.NORMAL, valid_for_s=30, cooldown_s=ONCE, example=_DAMAGE
)
ENGINE = EventSpec(
    type="damage.engine", priority=Priority.NORMAL, valid_for_s=30, cooldown_s=ONCE, example=_DAMAGE
)
GEARBOX = EventSpec(
    type="damage.gearbox",
    priority=Priority.NORMAL,
    valid_for_s=30,
    cooldown_s=ONCE,
    example=_DAMAGE,
)

SPECS = (TIME, WARNINGS, DRIVE_THROUGH, STOP_GO, DRIVE_THROUGH_DUE, STOP_GO_DUE, WING, WING_BOX,
         FLOOR, ENGINE, GEARBOX)  # fmt: skip

WING_FLOOR_THRESHOLDS = {25: Priority.NORMAL, 50: Priority.HIGH}
POWER_UNIT_THRESHOLDS = {70: Priority.NORMAL, 85: Priority.HIGH}


def _rose(before: int | None, now: int | None) -> int | None:
    """How much a counter went up, if it did."""
    if before is None or now is None or now <= before:
        return None
    return now - before


def penalties(ctx: RuleContext) -> Iterator[EngineerEvent]:
    if ctx.previous is None:
        return
    state = ctx.state
    before, now = ctx.previous.player, state.player
    if not is_racing(now):
        return
    added = _rose(before.penalties_s, now.penalties_s)
    if added is not None:
        yield TIME.make(state, {"seconds": added, "total_s": now.penalties_s})
    if _rose(before.warnings, now.warnings) is not None and (now.warnings or 0) >= WARNINGS_FROM:
        yield WARNINGS.make(state, {"count": now.warnings})
    if _rose(before.unserved_drive_through, now.unserved_drive_through) is not None:
        yield DRIVE_THROUGH.make(state)
    if _rose(before.unserved_stop_go, now.unserved_stop_go) is not None:
        yield STOP_GO.make(state)


def penalties_due(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """At the line, while a drive-through or a stop and go is still to be served."""
    player = ctx.state.player
    if not ctx.new_lap or in_pits(player) or not is_racing(player):
        return
    if (player.unserved_drive_through or 0) > 0:
        yield DRIVE_THROUGH_DUE.make(ctx.state)
    if (player.unserved_stop_go or 0) > 0:
        yield STOP_GO_DUE.make(ctx.state)


def _crossed(
    before: float | None, now: float | None, thresholds: dict[int, Priority]
) -> tuple[int, Priority] | None:
    """The highest threshold crossed since the last state, with its priority."""
    if before is None or now is None:
        return None
    crossed = [t for t in thresholds if before < t <= now]
    if not crossed:
        return None
    top = max(crossed)
    return top, thresholds[top]


def wing_damage(car: CarState, wing: str) -> float | None:
    if wing == "rear":
        return car.rear_wing_damage_pct
    sides = [
        v
        for v in (car.front_left_wing_damage_pct, car.front_right_wing_damage_pct)
        if v is not None
    ]
    return max(sides) if sides else None


def damage(ctx: RuleContext) -> Iterator[EngineerEvent]:
    if ctx.previous is None:
        return
    state = ctx.state
    before, now = ctx.previous.player, state.player
    if not is_racing(now):
        return
    stop = str(now.pit_stops or 0)
    left = laps_to_go(state.session, now)
    for wing in ("front", "rear"):
        hit = _crossed(wing_damage(before, wing), wing_damage(now, wing), WING_FLOOR_THRESHOLDS)
        if hit is None:
            continue
        threshold, priority = hit
        value = wing_damage(now, wing)
        assert value is not None  # it crossed a threshold
        data = {"wing": wing, "damage_pct": round(value)}
        key = f"{wing}:{threshold}:{stop}"
        if threshold >= WING_BOX_PCT and left is not None and left > BOX_MIN_LAPS_TO_GO:
            yield WING_BOX.make(state, data, key=key)
        else:
            yield WING.make(state, data, key=key, priority=priority)
    for spec, attr, thresholds in (
        (FLOOR, "floor_damage_pct", WING_FLOOR_THRESHOLDS),
        (ENGINE, "engine_damage_pct", POWER_UNIT_THRESHOLDS),
        (GEARBOX, "gearbox_damage_pct", POWER_UNIT_THRESHOLDS),
    ):
        hit = _crossed(getattr(before, attr), getattr(now, attr), thresholds)
        if hit is None:
            continue
        threshold, priority = hit
        data = {"damage_pct": round(getattr(now, attr))}
        yield spec.make(state, data, key=f"{threshold}:{stop}", priority=priority)


RULES = (
    Rule(name="penalties.counters", on_state=penalties),
    Rule(name="penalties.due", on_state=penalties_due),
    Rule(name="damage", on_state=damage),
)
