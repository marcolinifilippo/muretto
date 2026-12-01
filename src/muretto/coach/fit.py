"""Is a lap fit to compare with, and if not, why.

A lap seen with small holes (a few lost packets) is still good: holes of up to
``MAX_HOLE_M`` are filled by interpolation before the coach uses the lap. Longer
holes are never filled, nothing is invented there: the lap is dropped and the
reason is kept, so that the coach can say it.

The lap files are not touched: they keep the holes the game left, ``mend`` works on
the copy the coach reads.
"""

from __future__ import annotations

import dataclasses
import itertools
from dataclasses import dataclass
from typing import Any

from muretto.core.types import LapTrace, Wheels

MAX_HOLE_M = 50.0  # the longest stretch without data that is bridged

PIT_LANE = "pit_lane"
INVALID = "invalid"
HOLE = "hole"
TIME = "time"

# Channels the interpolation can fill: every one with a value per grid point.
_CHANNELS = tuple(
    field.name
    for field in dataclasses.fields(LapTrace)
    if field.name not in ("context", "step_m", "distance_m")
)


@dataclass(frozen=True, slots=True)
class Unfit:
    """Why a lap cannot be compared. ``hole_m``: the longest stretch with no data."""

    code: str
    hole_m: float | None = None

    def text(self) -> str:
        """In English, for the language model and the logs."""
        if self.code == PIT_LANE:
            return "it went through the pit lane"
        if self.code == INVALID:
            return "the game cancelled it"
        if self.code == HOLE:
            return (
                f"{self.hole_m:.0f} m in a row are missing from the telemetry "
                f"(up to {MAX_HOLE_M:.0f} m are filled in)"
            )
        return "its times do not add up (they go back)"


def mend(trace: LapTrace) -> LapTrace:
    """The lap with every hole up to ``MAX_HOLE_M`` filled by interpolation. A hole at
    the start or the end of the lap, or longer than that, stays as it is."""
    changes: dict[str, Any] = {}
    for name in _CHANNELS:
        column = getattr(trace, name)
        if column is None or None not in column:
            continue
        mended = _fill(column, trace.step_m)
        if mended is not column:
            changes[name] = mended
    return dataclasses.replace(trace, **changes) if changes else trace


def unfit(trace: LapTrace) -> Unfit | None:
    """None if the lap can be compared with: seen whole, valid, no pit lane, a time
    that only goes forward."""
    context = trace.context
    if context.pit_lane is not False:
        return Unfit(PIT_LANE)
    if context.valid is not True:
        return Unfit(INVALID)
    hole = longest_hole_m(trace)
    if hole > 0:
        return Unfit(HOLE, hole)
    times = [t for t in trace.time_s if t is not None]
    if any(b < a for a, b in itertools.pairwise(times)):
        return Unfit(TIME)
    return None


def longest_hole_m(trace: LapTrace) -> float:
    """The longest run without time or speed, in metres from the last known point to
    the next one (a lap that starts or ends in a hole counts to its edge). 0 if none."""
    longest = run = 0
    for time, speed in zip(trace.time_s, trace.speed_kph, strict=True):
        run = run + 1 if time is None or speed is None else 0
        longest = max(longest, run)
    return (longest + 1) * trace.step_m if longest else 0.0


def _fill(column: tuple[Any, ...], step_m: float) -> tuple[Any, ...]:
    out = list(column)
    changed = False
    last: int | None = None  # the index of the last known value
    for i, value in enumerate(column):
        if value is None:
            continue
        if last is not None and i - last > 1 and (i - last) * step_m <= MAX_HOLE_M:
            for k in range(last + 1, i):
                out[k] = _between(column[last], value, (k - last) / (i - last))
            changed = True
        last = i
    return tuple(out) if changed else column


def _between(a: Any, b: Any, share: float) -> Any:
    if isinstance(a, Wheels):
        return Wheels(
            a.front_left + (b.front_left - a.front_left) * share,
            a.front_right + (b.front_right - a.front_right) * share,
            a.rear_left + (b.rear_left - a.rear_left) * share,
            a.rear_right + (b.rear_right - a.rear_right) * share,
        )
    if isinstance(a, float) and isinstance(b, float):
        return a + (b - a) * share
    return a if share < 0.5 else b  # gear, DRS, ERS mode: the nearer one
