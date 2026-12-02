"""A lap put on the grid of another lap.

Two laps of one track are rarely the same number of points: a lap imported from another
tool (F1Laps) measures the track a few metres shorter or longer than the game does, and
the grid has one point every ``step_m``. To compare them the reference is resampled on
the grid of the lap: the same fraction of the lap goes to the same point, so the corners
stay where they are to within a few metres.

Nothing is invented: a value between two points is interpolated only when both points
have it, and a channel that is missing stays missing.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from muretto.core.types import LapTrace, Wheels

MAX_LENGTH_DIFF = 0.02  # laps whose length differs by more than this are not the same track

# Channels that take the value of the nearer point instead of an interpolated one.
_NEAREST = {"gear", "drs_open", "ers_mode", "safety_car"}
_SKIP = {"context", "step_m", "distance_m"}


class GridError(ValueError):
    """A lap cannot be put on the grid of another one."""


def same_grid(a: LapTrace, b: LapTrace) -> bool:
    return a.step_m == b.step_m and len(a) == len(b)


def regrid(trace: LapTrace, like: LapTrace) -> LapTrace:
    """``trace`` on the grid of ``like``. The same object if it already is."""
    if same_grid(trace, like):
        return trace
    if len(trace) < 2 or len(like) < 2:
        raise GridError("a lap with fewer than two points cannot be resampled")
    source, target = trace.distance_m[-1], like.distance_m[-1]
    if source <= 0 or target <= 0 or abs(source - target) / target > MAX_LENGTH_DIFF:
        raise GridError(
            f"the laps are {source:.0f} m and {target:.0f} m long: "
            "too different to be the same track"
        )
    scale = (len(trace) - 1) / (len(like) - 1)
    changes: dict[str, Any] = {"step_m": like.step_m, "distance_m": like.distance_m}
    for field in dataclasses.fields(LapTrace):
        if field.name in _SKIP:
            continue
        column = getattr(trace, field.name)
        if column is not None:
            changes[field.name] = _resample(column, len(like), scale, field.name in _NEAREST)
    return dataclasses.replace(trace, **changes)


def _resample(column: tuple[Any, ...], count: int, scale: float, nearest: bool) -> tuple[Any, ...]:
    last = len(column) - 1
    out = []
    for k in range(count):
        position = k * scale
        i = min(int(position), last - 1)
        fraction = position - i
        a, b = column[i], column[i + 1]
        if nearest:
            out.append(a if fraction < 0.5 else b)
        elif fraction == 0.0:
            out.append(a)
        elif fraction == 1.0:
            out.append(b)
        else:
            out.append(_between(a, b, fraction))
    return tuple(out)


def _between(a: Any, b: Any, fraction: float) -> Any:
    if a is None or b is None:
        return None
    if isinstance(a, Wheels):
        return Wheels(
            *(
                x + (y - x) * fraction
                for x, y in zip(dataclasses.astuple(a), dataclasses.astuple(b), strict=True)
            )
        )
    return a + (b - a) * fraction
