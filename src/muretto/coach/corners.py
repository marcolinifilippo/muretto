"""Where the corners are, found from the laps themselves.

A corner is a dip in speed of at least ``min_drop_kph`` below the peaks around it,
with a brake or a lift before the slowest point: corners taken flat out are not
corners for the coach. One lap can miss a corner (a driver who barely lifts) or
find one too many (traffic at the start), so the map of a track is made from
several laps: a corner is kept if at least half of them have it.

The lap is cut into tracts, one per corner: from where the cars start slowing
for it to where they start slowing for the next one. A tract holds the braking,
the corner and the straight after it, so a poor exit counts against the corner
that caused it, and the tracts of a lap add up to the whole lap.
"""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from muretto.core.types import LapTrace

MIN_DROP_KPH = 20.0  # how far below the peaks around it the slowest point must be
WINDOW_M = 400.0  # how far around the slowest point the peaks are looked for
MERGE_M = 100.0  # two slowest points closer than this are one corner
BRAKE_ON = 0.1
FULL_THROTTLE = 0.9


@dataclass(frozen=True, slots=True)
class Neighbour:
    """What is just before or just after a corner."""

    what: str  # "long_straight", "straight" or "corner"
    distance_m: float  # length of the straight, or metres from this apex to the other one
    corner: str | None = None  # label of the corner, when what is "corner"
    corner_kind: str | None = None  # its kind (hairpin, slow, ...)


@dataclass(frozen=True, slots=True)
class CornerShape:
    """How a corner is made, measured on the lap the map comes from (see ``shape.py``)."""

    direction: str | None  # "left" or "right", from the steering at the slowest point
    gear: int | None  # at the slowest point
    kind: str | None  # hairpin, chicane, slow, medium, fast or almost_flat
    heading_change_deg: float | None  # how far the car turns through the corner
    before: Neighbour | None
    after: Neighbour | None
    name: str | None = None  # the name the corner is known by, when it has one


@dataclass(frozen=True, slots=True)
class Corner:
    index: int  # 1 for the first corner after the line
    apex_m: float  # where the cars are slowest, median over the laps
    entry_m: float  # where they start slowing for it: the tract begins here
    min_speed_kph: float  # median slowest speed, to tell slow corners from fast ones
    number: str | None = None  # the official number, such as "7" or "16-17", when known
    shape: CornerShape | None = None  # how the corner is made, when the map has it

    @property
    def label(self) -> str:
        return self.number or str(self.index)


@dataclass(frozen=True, slots=True)
class CornerMap:
    track_length_m: float
    corners: tuple[Corner, ...]

    def tract(self, position: int) -> tuple[float, float]:
        """Start and end of the tract of the corner at ``position`` (0-based).

        The last tract runs to the line; the stretch from the line to the first
        corner belongs to it too, see ``tract_parts``.
        """
        start = self.corners[position].entry_m
        if position + 1 < len(self.corners):
            return start, self.corners[position + 1].entry_m
        return start, self.track_length_m

    def tract_parts(self, position: int) -> tuple[tuple[float, float], ...]:
        start, end = self.tract(position)
        if position == len(self.corners) - 1 and self.corners[0].entry_m > 0:
            return ((start, end), (0.0, self.corners[0].entry_m))
        return ((start, end),)


@dataclass(frozen=True, slots=True)
class _Dip:
    apex: int  # grid index of the slowest point
    peak: int  # grid index of the highest speed before it


def find_dips(
    trace: LapTrace,
    *,
    min_drop_kph: float = MIN_DROP_KPH,
    window_m: float = WINDOW_M,
    merge_m: float = MERGE_M,
) -> list[_Dip]:
    """The corners of one lap. Points with no data are never corners."""
    speed = trace.speed_kph
    size = len(speed)
    window = max(1, int(window_m / trace.step_m))
    found: list[_Dip] = []
    for i in range(1, size - 1):
        here, before, after = speed[i], speed[i - 1], speed[i + 1]
        if here is None or before is None or after is None:
            continue
        if not (here <= before and here < after):
            continue
        left = [k for k in range(max(0, i - window), i) if speed[k] is not None]
        right = [speed[k] for k in range(i + 1, min(size, i + window + 1)) if speed[k] is not None]
        if not left or not right:
            continue
        # The last point at the top speed: where the slowing for this corner starts.
        peak = max(left, key=lambda k: (speed[k], k))  # type: ignore[arg-type,return-value]
        drop = min(speed[peak], max(right)) - here  # type: ignore[operator,type-var]
        if drop < min_drop_kph or not _slowed(trace, peak, i):
            continue
        if found and (i - found[-1].apex) * trace.step_m < merge_m:
            if here < speed[found[-1].apex]:  # type: ignore[operator]
                found[-1] = _Dip(apex=i, peak=found[-1].peak)
            continue
        found.append(_Dip(apex=i, peak=peak))
    return found


def _slowed(trace: LapTrace, start: int, end: int) -> bool:
    """True if the driver braked or lifted between ``start`` and ``end``."""
    for k in range(start, end + 1):
        brake, throttle = trace.brake[k], trace.throttle[k]
        if (brake is not None and brake > BRAKE_ON) or (
            throttle is not None and throttle < FULL_THROTTLE
        ):
            return True
    return False


def corner_map(traces: Sequence[LapTrace], *, merge_m: float = MERGE_M) -> CornerMap:
    """The corners of a track, agreed by at least half of ``traces``.

    All traces must be of the same track and on the same grid.
    """
    if not traces:
        raise ValueError("at least one lap is needed to find the corners")
    first = traces[0]
    length = first.context.track_length_m or first.distance_m[-1]
    step = first.step_m
    dips = [(trace, dip) for trace in traces for dip in find_dips(trace)]
    dips.sort(key=lambda item: item[1].apex)
    # Group the slowest points of all laps that are close to the first of a group:
    # chaining each to the previous one would join two corners 150 m apart through
    # the laps that fall in between.
    groups: list[list[tuple[LapTrace, _Dip]]] = []
    for item in dips:
        if groups and (item[1].apex - groups[-1][0][1].apex) * step < merge_m:
            groups[-1].append(item)
        else:
            groups.append([item])
    needed = len(traces) / 2
    corners: list[Corner] = []
    for group in groups:
        if len({id(trace) for trace, _ in group}) < needed:
            continue
        apexes = [dip.apex * step for _, dip in group]
        entries = [dip.peak * step for _, dip in group]
        slowest = [trace.speed_kph[dip.apex] for trace, dip in group]
        corners.append(
            Corner(
                index=len(corners) + 1,
                apex_m=statistics.median(apexes),
                entry_m=_on_grid(statistics.median(entries), step),
                min_speed_kph=statistics.median(slowest),  # type: ignore[arg-type]
            )
        )
    # An entry cannot come before the previous corner's apex: then it starts there.
    fixed: list[Corner] = []
    for corner in corners:
        if fixed and corner.entry_m <= fixed[-1].apex_m:
            corner = Corner(
                index=corner.index,
                apex_m=corner.apex_m,
                entry_m=_on_grid(fixed[-1].apex_m + step, step),
                min_speed_kph=corner.min_speed_kph,
            )
        fixed.append(corner)
    return CornerMap(track_length_m=length, corners=tuple(fixed))


def _on_grid(distance_m: float, step_m: float) -> float:
    return round(distance_m / step_m) * step_m
