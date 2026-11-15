"""Pace at the end of a lap: a personal best, or a lap clearly slower than the
driver's own reference and the sector where most of it went.

The only feedback on the driving in the first version, so it is kept light: LOW
priority, and only laps that say something. Left out: lap 1 (standing start), the
laps into and out of the pits, laps with a safety car.

The reference is the best lap of the same set of tyres. A lap is "slower" when it
loses more than half a second to it beyond what the extra wear explains (the
0.018 s per point of the pit stop model).
"""

from __future__ import annotations

from collections.abc import Iterator

from muretto.core.types import EngineerEvent, LapRecord, Priority, RaceState
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import EventSpec
from muretto.strategy.pitmodel import LOSS_PER_WEAR_POINT_S
from muretto.strategy.rules.common import green_flag, in_pits

SLOWER_BY_S = 0.5  # beyond the wear: less than this is noise
SECTORS = 3

PERSONAL_BEST = EventSpec(
    type="pace.personal_best",
    priority=Priority.LOW,
    valid_for_s=30,
    cooldown_s=60,
    example={"lap_time": "1:31.8"},
)
SLOWER = EventSpec(
    type="pace.slower",
    priority=Priority.LOW,
    valid_for_s=30,
    cooldown_s=180,
    example={"loss_s": 0.8, "sector": 2},
)

SPECS = (PERSONAL_BEST, SLOWER)


def lap_time_text(ms: int, digits: int = 1) -> str:
    """91844 ms as "1:31.8" (or "1:31.844" with three digits, for qualifying)."""
    unit = 10 ** (3 - digits)
    units = round(ms / unit)
    per_second = 10**digits
    minutes, units = divmod(units, 60 * per_second)
    seconds, fraction = divmod(units, per_second)
    return f"{minutes}:{seconds:02d}.{fraction:0{digits}d}"


def _pit_laps(state: RaceState) -> set[int]:
    """Laps into and out of the pits: a set started on lap n makes n-1 and n such laps."""
    found: set[int] = set()
    for stint in state.player.stints[1:]:
        if stint.start_lap is not None:
            found |= {stint.start_lap - 1, stint.start_lap}
    return found


def _green_lap(ctx: RuleContext, lap: int) -> bool:
    """No safety car at either end of the lap."""
    start, end = ctx.lap_starts.get(lap), ctx.lap_starts.get(lap + 1)
    return (
        start is not None
        and end is not None
        and green_flag(start.session)
        and green_flag(end.session)
    )


def _clean(ctx: RuleContext, record: LapRecord, pit_laps: set[int]) -> bool:
    if record.lap < 2 or record.lap in pit_laps or record.lap_time_ms is None:
        return False
    return _green_lap(ctx, record.lap)


def _stint_start(state: RaceState, lap: int) -> int | None:
    """First lap of the set the player ran on ``lap``."""
    start = None
    for stint in state.player.stints:
        if stint.start_lap is not None and stint.start_lap <= lap:
            start = stint.start_lap
    return start


def pace(ctx: RuleContext) -> Iterator[EngineerEvent]:
    state = ctx.state
    lap = state.player.current_lap
    if not ctx.new_lap or lap is None or not state.lap_history:
        return
    record = state.lap_history[-1]
    if record.lap != lap - 1:
        return  # the lap just completed is not in the history yet
    samples = ctx.player_laps.get(record.lap, ())
    if any(in_pits(car) for car in samples):
        return
    pit_laps = _pit_laps(state)
    if not _clean(ctx, record, pit_laps):
        return
    time_ms = record.lap_time_ms
    assert time_ms is not None  # a clean lap has a time
    earlier = {r.lap: r for r in state.lap_history[:-1] if _clean(ctx, r, pit_laps)}
    times = {n: r.lap_time_ms for n, r in earlier.items() if r.lap_time_ms is not None}
    if not times or time_ms < min(times.values()):
        if times:  # the first clean lap is a best by default: not news
            yield PERSONAL_BEST.make(state, {"lap_time": lap_time_text(time_ms)})
        return
    start = _stint_start(state, record.lap)
    same_set = {n: ms for n, ms in times.items() if start is not None and n >= start}
    if not same_set:
        return
    reference = earlier[min(same_set, key=lambda n: same_set[n])]
    loss_s = (time_ms - same_set[reference.lap]) / 1000
    worn = 0.0
    if record.wear_pct is not None and reference.wear_pct is not None:
        worn = max(record.wear_pct.max - reference.wear_pct.max, 0.0) * LOSS_PER_WEAR_POINT_S
    if loss_s - worn < SLOWER_BY_S:
        return
    if len(record.sector_times_ms) != SECTORS or len(reference.sector_times_ms) != SECTORS:
        return
    losses = [a - b for a, b in zip(record.sector_times_ms, reference.sector_times_ms, strict=True)]
    sector = max(range(SECTORS), key=lambda n: losses[n]) + 1
    yield SLOWER.make(state, {"loss_s": round(loss_s, 1), "sector": sector})


RULES = (Rule(name="pace", on_state=pace),)
