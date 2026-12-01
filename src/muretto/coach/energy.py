"""Where the battery goes along a lap (phase D): measures only, no advice yet.

For every corner of the map, over its tract: the battery at the start, at the end and
at its lowest, the energy spent and recovered (from the game's counters, which start
again at the line), how many metres in each deployment mode, and how many metres flat
out with the battery empty. For the lap: what was spent and recovered, the battery at
the start and at the line, and where the lap's deployment allowance ran out.

The game sends the battery and the mode of every car with public telemetry, the
counters too: an AI lap has its energy map as well.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from muretto.coach.corners import FULL_THROTTLE, Corner, CornerMap
from muretto.core.types import ErsMode, LapTrace

DEPLOY_LIMIT_MJ = 4.0  # what a car may spend in one lap: the game stops there
LIMIT_MARGIN_MJ = 0.01  # the counter stops a hair below the limit
EMPTY_PCT = 2.0  # the battery below this is empty: no electric push


@dataclass(frozen=True, slots=True)
class CornerEnergy:
    """One corner's tract. None where the lap has no data for it. For the last tract,
    which runs over the line to the first corner, the energy counts both stretches and
    the battery ends at the line."""

    corner: Corner
    battery_start_pct: float | None
    battery_end_pct: float | None
    battery_min_pct: float | None
    deployed_mj: float | None
    harvested_mj: float | None
    mode_m: dict[str, float]  # metres in each mode ("none", "medium", "hotlap", "overtake")
    empty_flat_out_m: float | None  # flat out with the battery empty


@dataclass(frozen=True, slots=True)
class LapEnergy:
    deployed_mj: float | None
    harvested_mj: float | None
    battery_start_pct: float | None
    battery_end_pct: float | None
    limit_reached_at_m: float | None  # where the lap's allowance ran out; None if it did not
    corners: tuple[CornerEnergy, ...]

    @property
    def simulated(self) -> bool:
        """False when the battery never moves and nothing is spent: the game does not
        simulate the energy (seen in a time trial at Spa: 100% all lap, counters at 0)."""
        moved = any(
            c.battery_min_pct is not None
            and c.battery_start_pct is not None
            and c.battery_min_pct < c.battery_start_pct
            for c in self.corners
        )
        return moved or bool(self.deployed_mj) or bool(self.harvested_mj)

    @property
    def balance_pct(self) -> float | None:
        """Battery at the line minus battery at the start: below 0, the lap drained it."""
        if self.battery_start_pct is None or self.battery_end_pct is None:
            return None
        return self.battery_end_pct - self.battery_start_pct


def energy_map(lap: LapTrace, corner_map: CornerMap) -> LapEnergy | None:
    """The energy map of a lap, or None for a lap without battery data."""
    if lap.ers_store_pct is None:
        return None
    corners = tuple(
        _corner(lap, corner_map, position) for position in range(len(corner_map.corners))
    )
    store = lap.ers_store_pct
    return LapEnergy(
        deployed_mj=_last(lap.ers_deployed_mj),
        harvested_mj=_last(lap.ers_harvested_mj),
        battery_start_pct=store[0],
        battery_end_pct=store[-1],
        limit_reached_at_m=_limit_reached(lap),
        corners=corners,
    )


def _corner(lap: LapTrace, corner_map: CornerMap, position: int) -> CornerEnergy:
    step = lap.step_m
    parts = list(_parts(lap, corner_map, position))
    points = [k for begin, end in parts for k in range(begin, end)]
    store = lap.ers_store_pct or ()
    levels = [store[k] for k in points if store[k] is not None]
    modes: dict[str, float] = {}
    for k in points:
        mode = lap.ers_mode[k] if lap.ers_mode is not None else None
        if mode is not None:
            key = mode.value if isinstance(mode, ErsMode) else str(mode)
            modes[key] = modes.get(key, 0.0) + step
    empty = None
    if levels:
        empty = sum(
            step
            for k in points
            if store[k] is not None
            and store[k] < EMPTY_PCT  # type: ignore[operator]
            and (lap.throttle[k] or 0.0) >= FULL_THROTTLE
        )
    # The tract over the line ends, for the battery, at the line: its stretch after
    # the line is the start of this same lap, not of the next one.
    first, last = (parts[0][0], parts[0][1]) if parts else (0, 0)
    return CornerEnergy(
        corner=corner_map.corners[position],
        battery_start_pct=store[first] if parts else None,
        battery_end_pct=store[last] if parts else None,
        battery_min_pct=min(levels) if levels else None,
        deployed_mj=_spent(lap.ers_deployed_mj, parts, len(lap)),
        harvested_mj=_spent(lap.ers_harvested_mj, parts, len(lap)),
        mode_m=modes,
        empty_flat_out_m=empty,
    )


def _parts(lap: LapTrace, corner_map: CornerMap, position: int) -> Iterator[tuple[int, int]]:
    """The tract as grid index ranges, the end excluded."""
    size, step = len(lap), lap.step_m
    for start_m, end_m in corner_map.tract_parts(position):
        yield min(round(start_m / step), size - 1), min(round(end_m / step), size - 1)


def _spent(
    counter: tuple[float | None, ...] | None, parts: list[tuple[int, int]], size: int
) -> float | None:
    """How much a counter grew over the tract. The counters start again at the line,
    so each part of a tract that runs over the line is measured on its own."""
    if counter is None or not parts:
        return None
    total = 0.0
    for begin, end in parts:
        a, b = counter[begin], counter[end]
        if a is None or b is None:
            return None
        total += max(0.0, b - a)  # the game's counter sometimes dips by a kilojoule
    return total


def _limit_reached(lap: LapTrace) -> float | None:
    if lap.ers_deployed_mj is None:
        return None
    for k, value in enumerate(lap.ers_deployed_mj):
        if value is not None and value >= DEPLOY_LIMIT_MJ - LIMIT_MARGIN_MJ:
            return k * lap.step_m
    return None


def _last(counter: tuple[float | None, ...] | None) -> float | None:
    if counter is None:
        return None
    return next((v for v in reversed(counter) if v is not None), None)
