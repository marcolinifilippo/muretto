"""One lap against a reference, corner by corner: where time goes, and why.

Everything is measured on the distance grid both laps share. For each corner of the
map the lap and the reference get the same measures (where the braking starts, how
slow the corner is, when the throttle is fully back...) and the time of the tract.
The probable cause is chosen by declared rules on the differences, with thresholds
in ``Thresholds``; when no rule fits, the cause is unknown and only the time is told.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from muretto.coach.corners import BRAKE_ON, FULL_THROTTLE, Corner, CornerMap
from muretto.coach.energy import CornerEnergy, LapEnergy
from muretto.coach.regrid import regrid, same_grid
from muretto.coach.tyres import CornerTyres
from muretto.core.types import LapTrace

if TYPE_CHECKING:  # setup.py works on laps and the reference: no import in this direction
    from muretto.coach.setup import SetupReport

# Probable causes, as stable keys (the phrases translate them).
BRAKES_EARLY = "brakes_early"
OVERSHOOTS = "overshoots"  # brakes later but comes out slower: arrives too fast
SLOW_APEX = "slow_apex"
LATE_THROTTLE = "late_throttle"
SLOW_EXIT = "slow_exit"
LINE = "line"
BRAKES_SOFT = "brakes_soft"  # brakes with much less pressure than the reference
LIFT = "lift"  # off full throttle where the reference stays flat out (its own finding)
LOCKUP = "lockup"  # a wheel locks under braking, longer than in the reference (analysis.py)
LESS_ENERGY = "less_energy"  # slower out of the corner, the reference deployed more there
CAUSES = (
    BRAKES_EARLY,
    BRAKES_SOFT,
    OVERSHOOTS,
    SLOW_APEX,
    LATE_THROTTLE,
    SLOW_EXIT,
    LINE,
    LIFT,
    LOCKUP,
    LESS_ENERGY,
)

APEX_WINDOW_M = 80.0  # the slowest point is looked for this far around the map's apex
BRAKE_LOOKBACK_M = 300.0  # how far before the apex a braking point can be
EXIT_AFTER_M = 150.0  # exit speed is taken this far after the map's apex


@dataclass(frozen=True, slots=True)
class Thresholds:
    """When a difference counts. Tuned on five time-trial laps at Spa: on the good
    laps the cars are up to 2.5 m apart at the apex, and distances come in steps of
    the 5 m grid (10 m is two steps)."""

    brake_point_m: float = 10.0
    min_speed_kph: float = 3.0
    throttle_m: float = 10.0
    exit_speed_kph: float = 3.0
    line_m: float = 4.0
    brake_peak: float = 0.15  # brake pressure, 0 to 1
    lift_m: float = 10.0  # shortest lift that counts
    # A cause is told only where time went: braking when the entry lost at least
    # this much, the throttle and the exit speed when the exit did, a slow apex when
    # the corner did. A slower exit speed means nothing if the exit took as long.
    half_s: float = 0.03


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
class Lift:
    """Off full throttle (or on the brake) where the reference is flat out, after a
    corner and before the next one: at Spa, a lift in Eau Rouge after La Source.

    Its time is from the start of the lift to the end of the tract: what the lift
    lost is carried along the straight that follows.
    """

    start_m: float
    length_m: float
    loss_s: float
    label: str | None = None  # the nearest official corner, set by the analysis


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
    lift: Lift | None = None  # a lift later in the tract, told on its own

    @property
    def cause(self) -> str | None:
        return self.causes[0] if self.causes else None

    @property
    def own_delta_s(self) -> float | None:
        """The tract's time without what a lift later in it cost."""
        if self.time_delta_s is None or self.lift is None:
            return self.time_delta_s
        return self.time_delta_s - self.lift.loss_s


@dataclass(frozen=True, slots=True)
class Loss:
    """One thing that cost time: a corner, or a lift after it."""

    label: str
    loss_s: float
    causes: tuple[str, ...]
    result: CornerResult
    is_lift: bool = False

    @property
    def cause(self) -> str | None:
        return self.causes[0] if self.causes else None


@dataclass(frozen=True, slots=True)
class Reference:
    """What a lap is compared with: one lap, or for the ideal lap the best lap of
    each corner. ``laps`` has one trace per corner of the map."""

    kind: str  # "chosen", "session", "ideal", "best", or "lap" for one given by hand
    laps: tuple[LapTrace, ...]
    lap_time_s: float | None  # for the ideal lap, the sum of its best tracts
    # Corners (label, reasons) where the driver's own lap was not driven alone (traffic,
    # slipstream, DRS, safety car): the reference there is the lap itself, so nothing is
    # lost or gained, and the coach says nothing about those corners.
    left_out: tuple[tuple[str, tuple[str, ...]], ...] = ()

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
    # What each corner did to the tyres (phase C), aligned with ``corners``: None for
    # a lap without wheel slip, and for a reference corner whose lap has none.
    tyres: tuple[CornerTyres, ...] | None = None
    reference_tyres: tuple[CornerTyres | None, ...] | None = None
    # Where the battery went (phase D), for the lap and its reference corner by corner.
    energy: LapEnergy | None = None
    reference_energy: tuple[CornerEnergy | None, ...] | None = None
    # In a race, the same lap against the driver's best earlier lap on the same set of
    # tyres (``stint.py``); None where there is no such lap.
    stint: LapComparison | None = None
    # Brake bias and differential: advice and the effect of a change (``setup.py``).
    setup: SetupReport | None = None

    def losses(self, minimum_s: float = 0.0) -> list[CornerResult]:
        """Corners where time was lost, the costliest first."""
        found = [
            r for r in self.corners if r.time_delta_s is not None and r.time_delta_s > minimum_s
        ]
        return sorted(found, key=lambda r: r.time_delta_s or 0.0, reverse=True)

    def items(self, minimum_s: float = 0.0) -> list[Loss]:
        """Corners and lifts that cost more than ``minimum_s``, the costliest first.
        Together they add up to the corners' time."""
        found: list[Loss] = []
        for result in self.corners:
            own = result.own_delta_s
            if own is not None and own > minimum_s:
                found.append(Loss(result.corner.label, own, result.causes, result))
            lift = result.lift
            if lift is not None and lift.loss_s > minimum_s:
                label = lift.label or f"{result.corner.label}b"
                found.append(Loss(label, lift.loss_s, (LIFT,), result, is_lift=True))
        return sorted(found, key=lambda item: item.loss_s, reverse=True)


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


def _on_grid(reference: Reference, lap: LapTrace) -> Reference:
    """The reference with every lap on the grid of ``lap``. Raises ``GridError`` if one
    cannot be (a different track, or too little of it)."""
    if all(same_grid(other, lap) for other in reference.laps):
        return reference
    done: dict[int, LapTrace] = {}
    laps = []
    for other in reference.laps:
        if id(other) not in done:
            done[id(other)] = regrid(other, lap)
        laps.append(done[id(other)])
    return replace(reference, laps=tuple(laps))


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
    reference = _on_grid(reference, lap)
    limits = thresholds or Thresholds()
    results = []
    for position, corner in enumerate(corner_map.corners):
        ref = reference.laps[position]
        mine = measure(lap, corner_map, position)
        theirs = measure(ref, corner_map, position)
        delta = _minus(mine.tract_time_s, theirs.tract_time_s)
        entry, exit_ = _split(lap, ref, corner_map, position, mine, theirs)
        offset = _offset(lap, ref, mine.min_speed_at_m or corner.apex_m)
        lift = _lift(lap, ref, corner_map, position, mine, theirs, limits)
        if lift is not None and exit_ is not None:
            exit_ -= lift.loss_s  # the lift is told on its own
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
                lift=lift,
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
    lost = None if entry is None or exit_ is None else entry + exit_
    entry_causes = _entry_causes(mine, theirs, limits, entry, lost)
    exit_causes = _exit_causes(mine, theirs, limits, exit_)
    line = [LINE] if offset is not None and offset >= limits.line_m else []
    if (exit_ or 0.0) > (entry or 0.0):
        return tuple(exit_causes + entry_causes + line)
    return tuple(entry_causes + exit_causes + line)


# The history (area 14) asks why a pass lost time, from measures it kept of two laps.
causes_of = _causes


def _counts(lost: float | None, limits: Thresholds) -> bool:
    return lost is None or lost >= limits.half_s


def _entry_causes(
    mine: CornerMeasures,
    theirs: CornerMeasures,
    limits: Thresholds,
    entry: float | None,
    lost: float | None,
) -> list[str]:
    """Braking is told when the entry lost time; a slow apex (or arriving too fast)
    when the corner did: its cost often shows only on the way out."""
    causes: list[str] = []
    brake = _minus(mine.brake_point_m, theirs.brake_point_m)  # below 0: brakes earlier
    slower = _minus(theirs.min_speed_kph, mine.min_speed_kph)  # above 0: slower apex
    if _counts(entry, limits):
        if brake is not None and brake <= -limits.brake_point_m:
            causes.append(BRAKES_EARLY)
        softer = _minus(theirs.brake_peak, mine.brake_peak)
        if softer is not None and softer >= limits.brake_peak:
            causes.append(BRAKES_SOFT)
    if not _counts(lost, limits) or slower is None or slower < limits.min_speed_kph:
        return causes
    if brake is not None and brake >= limits.brake_point_m:
        causes.append(OVERSHOOTS)
    else:
        causes.append(SLOW_APEX)
    return causes


def _exit_causes(
    mine: CornerMeasures, theirs: CornerMeasures, limits: Thresholds, exit_: float | None
) -> list[str]:
    if not _counts(exit_, limits):
        return []
    late = _minus(mine.throttle_on_m, theirs.throttle_on_m)
    if late is not None and late >= limits.throttle_m:
        return [LATE_THROTTLE]
    exit_slower = _minus(theirs.exit_speed_kph, mine.exit_speed_kph)
    if exit_slower is not None and exit_slower >= limits.exit_speed_kph:
        return [SLOW_EXIT]
    return []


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


def _lift(
    lap: LapTrace,
    reference: LapTrace,
    corner_map: CornerMap,
    position: int,
    mine: CornerMeasures,
    theirs: CornerMeasures,
    limits: Thresholds,
) -> Lift | None:
    """The first lift of ``lap`` after the corner where ``reference`` is flat out.

    Looked for once both laps are back on full throttle, and not in the last metres
    of the tract: braking a little before the reference for the next corner belongs
    to that corner (its "brakes early"), not to this one.
    """
    if mine.throttle_on_m is None or theirs.throttle_on_m is None:
        return None  # never back on full throttle: that is a late throttle, not a lift
    step, size = lap.step_m, len(lap)
    shortest = max(2, round(limits.lift_m / step))
    for part, (start_m, end_m) in enumerate(corner_map.tract_parts(position)):
        begin = _index(start_m, step, size)
        if part == 0:
            begin = _index(max(mine.throttle_on_m, theirs.throttle_on_m), step, size)
        end = _index(end_m, step, size)
        run_start: int | None = None
        for k in range(begin, end):
            if _lifting(lap, k) and _flat_out(reference, k):
                run_start = k if run_start is None else run_start
                continue
            if run_start is not None and k - run_start >= shortest and end - k > 2:
                return _lift_at(lap, reference, run_start, k, end, step)
            run_start = None
    return None


def _lift_at(
    lap: LapTrace, reference: LapTrace, start: int, stop: int, end: int, step: float
) -> Lift | None:
    values = (lap.time_s[start], reference.time_s[start], lap.time_s[end], reference.time_s[end])
    if any(v is None for v in values):
        return None
    a, b, c, d = values
    loss = (c - d) - (a - b)  # type: ignore[operator]
    if loss <= 0:
        return None
    return Lift(start_m=start * step, length_m=(stop - start) * step, loss_s=loss)


def _lifting(trace: LapTrace, k: int) -> bool:
    throttle, brake = trace.throttle[k], trace.brake[k]
    return (throttle is not None and throttle < FULL_THROTTLE) or (
        brake is not None and brake > BRAKE_ON
    )


def _flat_out(trace: LapTrace, k: int) -> bool:
    throttle, brake = trace.throttle[k], trace.brake[k]
    return (
        throttle is not None and throttle >= FULL_THROTTLE and (brake is None or brake <= BRAKE_ON)
    )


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
