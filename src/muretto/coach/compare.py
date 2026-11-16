"""One lap against a reference, corner by corner: where time goes, and why.

Everything is measured on the distance grid both laps share. For each corner of the
map the lap and the reference get the same measures (where the braking starts, how
slow the corner is, when the throttle is fully back...) and the time of the tract.
The probable cause is chosen by declared rules on the differences, with thresholds
in ``Thresholds``; when no rule fits, the cause is unknown and only the time is told.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from muretto.coach.corners import BRAKE_ON, FULL_THROTTLE, Corner, CornerMap
from muretto.core.types import LapTrace

# Probable causes, as stable keys (the phrases translate them).
BRAKES_EARLY = "brakes_early"
OVERSHOOTS = "overshoots"  # brakes later but comes out slower: arrives too fast
SLOW_APEX = "slow_apex"
LATE_THROTTLE = "late_throttle"
SLOW_EXIT = "slow_exit"
LINE = "line"
CAUSES = (BRAKES_EARLY, OVERSHOOTS, SLOW_APEX, LATE_THROTTLE, SLOW_EXIT, LINE)

APEX_WINDOW_M = 80.0  # the slowest point is looked for this far around the map's apex
BRAKE_LOOKBACK_M = 300.0  # how far before the apex a braking point can be
EXIT_AFTER_M = 150.0  # exit speed is taken this far after the map's apex


@dataclass(frozen=True, slots=True)
class Thresholds:
    """When a difference counts. Starting values, to be tuned on real laps."""

    brake_point_m: float = 10.0
    min_speed_kph: float = 3.0
    throttle_m: float = 10.0
    exit_speed_kph: float = 3.0
    line_m: float = 2.0


@dataclass(frozen=True, slots=True)
class CornerMeasures:
    """How one lap took one corner. None where the lap has no data there."""

    brake_point_m: float | None  # first point braking, None for a corner taken lifting
    brake_peak: float | None  # 0 to 1
    brake_length_m: float | None
    lift_point_m: float | None  # first point off full throttle
    min_speed_kph: float | None
    min_speed_at_m: float | None
    throttle_on_m: float | None  # first point back on full throttle after the slowest
    exit_speed_kph: float | None
    min_gear: int | None
    tract_time_s: float | None


@dataclass(frozen=True, slots=True)
class CornerResult:
    corner: Corner
    lap: CornerMeasures
    reference: CornerMeasures
    time_delta_s: float | None  # lap minus reference: above 0, time lost
    entry_delta_s: float | None  # from the start of the tract to the slowest point
    exit_delta_s: float | None  # from the slowest point to the end of the tract
    line_offset_m: float | None  # how far the cars are apart at the slowest point
    causes: tuple[str, ...]  # most likely first; empty when no rule fits

    @property
    def cause(self) -> str | None:
        return self.causes[0] if self.causes else None


@dataclass(frozen=True, slots=True)
class Reference:
    """What a lap is compared with: one lap, or for the ideal lap the best lap of
    each corner. ``laps`` has one trace per corner of the map."""

    kind: str  # "chosen", "ideal", "best", or "lap" for one given by hand
    laps: tuple[LapTrace, ...]
    lap_time_s: float | None  # for the ideal lap, the sum of its best tracts

    @classmethod
    def of(cls, trace: LapTrace, corner_map: CornerMap, kind: str = "lap") -> Reference:
        return cls(kind, (trace,) * len(corner_map.corners), trace.time_s[-1])


@dataclass(frozen=True, slots=True)
class LapComparison:
    lap: LapTrace
    reference: Reference
    corners: tuple[CornerResult, ...]
    lap_delta_s: float | None  # whole lap, lap minus reference; None for a partial lap
    differences: tuple[str, ...] = field(default=())  # what makes the two laps unalike

    def losses(self, minimum_s: float = 0.0) -> list[CornerResult]:
        """Corners where time was lost, the costliest first."""
        found = [
            r for r in self.corners if r.time_delta_s is not None and r.time_delta_s > minimum_s
        ]
        return sorted(found, key=lambda r: r.time_delta_s or 0.0, reverse=True)


def measure(trace: LapTrace, corner_map: CornerMap, position: int) -> CornerMeasures:
    corner = corner_map.corners[position]
    step = trace.step_m
    apex = _index(corner.apex_m, step, len(trace))
    window = int(APEX_WINDOW_M / step)
    lo, hi = max(0, apex - window), min(len(trace) - 1, apex + window)
    speeds = [(trace.speed_kph[k], k) for k in range(lo, hi + 1) if trace.speed_kph[k] is not None]
    if speeds:
        slowest_speed, slowest = min(speeds)
    else:
        slowest_speed, slowest = None, apex

    start = max(0, apex - int(BRAKE_LOOKBACK_M / step))
    previous = position - 1
    if previous >= 0:  # do not reach back into the previous corner
        start = max(start, _index(corner_map.corners[previous].apex_m, step, len(trace)) + 1)
    brake_on = _first(trace.brake, start, slowest, lambda b: b > BRAKE_ON)
    lift = _first(trace.throttle, start, slowest, lambda t: t < FULL_THROTTLE)
    brake_peak = brake_length = None
    if brake_on is not None:
        off = _first(trace.brake, brake_on, len(trace) - 1, lambda b: b <= BRAKE_ON)
        off = slowest if off is None else off
        values = [b for b in trace.brake[brake_on : off + 1] if b is not None]
        brake_peak = max(values) if values else None
        brake_length = (off - brake_on) * step
    tract_end = _index(corner_map.tract(position)[1], step, len(trace))
    throttle_on = _first(trace.throttle, slowest, tract_end, lambda t: t >= FULL_THROTTLE)
    exit_at = _index(corner.apex_m + EXIT_AFTER_M, step, len(trace))
    gears = [g for g in trace.gear[lo : hi + 1] if g is not None and g > 0]
    return CornerMeasures(
        brake_point_m=_at(brake_on, step),
        brake_peak=brake_peak,
        brake_length_m=brake_length,
        lift_point_m=_at(lift, step),
        min_speed_kph=slowest_speed,
        min_speed_at_m=_at(slowest, step) if slowest_speed is not None else None,
        throttle_on_m=_at(throttle_on, step),
        exit_speed_kph=trace.speed_kph[exit_at],
        min_gear=min(gears) if gears else None,
        tract_time_s=tract_time(trace, corner_map, position),
    )


def tract_time(trace: LapTrace, corner_map: CornerMap, position: int) -> float | None:
    """Seconds the lap took over the tract of a corner, None if part of it is missing."""
    total = 0.0
    for start, end in corner_map.tract_parts(position):
        a = trace.time_s[_index(start, trace.step_m, len(trace))]
        b = trace.time_s[_index(end, trace.step_m, len(trace))]
        if a is None or b is None:
            return None
        total += b - a
    return total


def compare(
    lap: LapTrace,
    reference: Reference | LapTrace,
    corner_map: CornerMap,
    *,
    thresholds: Thresholds | None = None,
    differences: tuple[str, ...] = (),
) -> LapComparison:
    if isinstance(reference, LapTrace):
        reference = Reference.of(reference, corner_map)
    if len(reference.laps) != len(corner_map.corners):
        raise ValueError("the reference does not have a lap for every corner")
    for other in reference.laps:
        if lap.step_m != other.step_m or len(lap) != len(other):
            raise ValueError("the two laps are not on the same grid")
    limits = thresholds or Thresholds()
    results = []
    for position, corner in enumerate(corner_map.corners):
        ref = reference.laps[position]
        mine = measure(lap, corner_map, position)
        theirs = measure(ref, corner_map, position)
        delta = _minus(mine.tract_time_s, theirs.tract_time_s)
        entry, exit_ = _split(lap, ref, corner_map, position, mine, theirs)
        offset = _offset(lap, ref, mine.min_speed_at_m or corner.apex_m)
        results.append(
            CornerResult(
                corner=corner,
                lap=mine,
                reference=theirs,
                time_delta_s=delta,
                entry_delta_s=entry,
                exit_delta_s=exit_,
                line_offset_m=offset,
                causes=_causes(mine, theirs, entry, exit_, offset, limits),
            )
        )
    return LapComparison(
        lap=lap,
        reference=reference,
        corners=tuple(results),
        # A lap seen only in part has no lap time to compare: its corners still do.
        lap_delta_s=_minus(lap.time_s[-1], reference.lap_time_s) if lap.complete else None,
        differences=differences,
    )


def _causes(
    mine: CornerMeasures,
    theirs: CornerMeasures,
    entry: float | None,
    exit_: float | None,
    offset: float | None,
    limits: Thresholds,
) -> tuple[str, ...]:
    """The rules, in the order they are checked. The half of the corner where most
    time went decides which causes come first."""
    entry_causes: list[str] = []
    brake = _minus(mine.brake_point_m, theirs.brake_point_m)  # below 0: brakes earlier
    slower = _minus(theirs.min_speed_kph, mine.min_speed_kph)  # above 0: slower apex
    if brake is not None and brake <= -limits.brake_point_m:
        entry_causes.append(BRAKES_EARLY)
    if (
        brake is not None
        and brake >= limits.brake_point_m
        and slower is not None
        and slower >= limits.min_speed_kph
    ):
        entry_causes.append(OVERSHOOTS)
    elif slower is not None and slower >= limits.min_speed_kph:
        entry_causes.append(SLOW_APEX)

    exit_causes: list[str] = []
    late = _minus(mine.throttle_on_m, theirs.throttle_on_m)
    if late is not None and late >= limits.throttle_m:
        exit_causes.append(LATE_THROTTLE)
    exit_slower = _minus(theirs.exit_speed_kph, mine.exit_speed_kph)
    if exit_slower is not None and exit_slower >= limits.exit_speed_kph and not exit_causes:
        exit_causes.append(SLOW_EXIT)

    line = [LINE] if offset is not None and offset >= limits.line_m else []
    if (exit_ or 0.0) > (entry or 0.0):
        return tuple(exit_causes + entry_causes + line)
    return tuple(entry_causes + exit_causes + line)


def _split(
    lap: LapTrace,
    reference: LapTrace,
    corner_map: CornerMap,
    position: int,
    mine: CornerMeasures,
    theirs: CornerMeasures,
) -> tuple[float | None, float | None]:
    """Time lost before and after the corner's slowest point (the map's apex, the
    same point on both laps)."""
    start = corner_map.tract(position)[0]
    apex = corner_map.corners[position].apex_m
    size = len(lap)

    def between(trace: LapTrace, a_m: float, b_m: float) -> float | None:
        a = trace.time_s[_index(a_m, trace.step_m, size)]
        b = trace.time_s[_index(b_m, trace.step_m, size)]
        return None if a is None or b is None else b - a

    entry = _minus(between(lap, start, apex), between(reference, start, apex))
    exit_ = _minus(mine.tract_time_s, theirs.tract_time_s)
    if exit_ is not None and entry is not None:
        exit_ -= entry
    return entry, exit_


def _offset(lap: LapTrace, reference: LapTrace, at_m: float) -> float | None:
    i = _index(at_m, lap.step_m, len(lap))
    points = (lap.x_m[i], lap.z_m[i], reference.x_m[i], reference.z_m[i])
    if any(value is None for value in points):
        return None
    x1, z1, x2, z2 = points
    return math.hypot(x1 - x2, z1 - z2)  # type: ignore[operator]


def _first(values, start: int, end: int, test) -> int | None:
    for k in range(start, end + 1):
        value = values[k]
        if value is not None and test(value):
            return k
    return None


def _index(distance_m: float, step_m: float, size: int) -> int:
    return min(max(round(distance_m / step_m), 0), size - 1)


def _at(index: int | None, step_m: float) -> float | None:
    return None if index is None else index * step_m


def _minus(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b
