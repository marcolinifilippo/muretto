"""The first mistake behind a loss, and what it cost until the lap was back on pace.

A mistake is followed along the lap, not corner by corner: braking early makes the
apex slower, a slower apex a slower exit, a slower exit a slower straight, and when
the car is still slower as it reaches the next corner, that corner's loss is the same
mistake carried on. So the lap is scanned for stretches where it is slower than the
reference:

- a stretch opens where the lap's speed drops ``speed_kph`` below the reference's;
- it closes where the two speeds stay within ``speed_kph`` for ``settle_m`` (the lap
  is back on pace), or at the start of a later corner the lap reaches no slower than
  the reference (whatever goes wrong there is a new mistake);
- its cost is the time the lap loses over the stretch against one reference lap, the
  one of the corner where it opened: what the lap would gain if that stretch were
  replaced by the reference's. The speeds match at both ends, so the swap is fair.

The problem is the cause of the corner where the stretch opened (or the lift, when it
opens at a lift); its impact the slowest and exit speed against the reference; its
consequence the time and the corners the stretch runs through.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from muretto.coach.compare import LIFT, CornerResult, LapComparison, _lifting
from muretto.core.types import LapTrace

IMPACT_AT = ("braking", "apex", "exit", "straight")
APEX_M = 40.0  # this close to the apex is "apex"
EXIT_M = 150.0  # up to this far after the apex is "exit", then "straight"
LEAD_M = 100.0  # a stretch opening this close before a corner belongs to that corner


@dataclass(frozen=True, slots=True)
class ChainLimits:
    speed_kph: float = 3.0  # slower than this is "slower"; within it, "on pace"
    settle_m: float = 50.0  # on pace this long: the lap has recovered
    min_cost_s: float = 0.05  # cheaper stretches are noise


@dataclass(frozen=True, slots=True)
class Mistake:
    """One mistake and everything it cost."""

    corner: str  # where it started: a corner's label, or a lift's
    cause: str | None  # the problem: the corner's first cause, or "lift"; None if unknown
    start_m: float
    end_m: float  # where the lap was back on pace (or reached the next mistake)
    cost_s: float  # time lost over the stretch against the reference
    min_speed_kph: float | None  # impact: slowest speed against the reference, lap minus it
    exit_speed_kph: float | None  # impact: exit speed, lap minus reference
    corners: tuple[str, ...]  # the corners the stretch runs through, the first included
    result: CornerResult  # the corner where it started
    # Impact: the most speed the lap gives away in the stretch, and where (one of
    # IMPACT_AT): braking, apex, exit or straight, measured from the corner's apex.
    impact_kph: float | None = None
    impact_at: str | None = None

    @property
    def length_m(self) -> float:
        return self.end_m - self.start_m


def mistakes(comparison: LapComparison, limits: ChainLimits | None = None) -> list[Mistake]:
    """The mistakes of a lap, the costliest first."""
    limits = limits or ChainLimits()
    lap = comparison.lap
    if not lap.complete or not comparison.corners:
        return []
    owners = _owners(comparison, len(lap))
    starts = {_index(r.corner.entry_m, lap): p for p, r in enumerate(comparison.corners)}
    settle = max(1, round(limits.settle_m / lap.step_m))
    lead = round(LEAD_M / lap.step_m)
    first_entry = _index(comparison.corners[0].corner.entry_m, lap)
    found: list[Mistake] = []
    k, size, floor = 0, len(lap), 0
    while k < size:
        if not _slower(lap, comparison.reference.laps[owners[k]], k, limits):
            k += 1
            continue
        # Slower just before a corner while braking or lifting for it (braking early):
        # that corner's mistake. Still on full throttle, or before the apex of the
        # corner the point belongs to, it is that corner's.
        position = owners[k]
        corner = comparison.corners[position].corner
        # From the line to the first corner the last tract goes on, past its apex.
        past_apex = k * lap.step_m > corner.apex_m or k < first_entry
        if past_apex and _lifting(lap, k):
            position = next((starts[e] for e in sorted(starts) if k <= e <= k + lead), position)
        reference = comparison.reference.laps[position]
        if not _slower(lap, reference, k, limits):
            k += 1
            continue
        entry = _index(comparison.corners[position].corner.entry_m, lap)
        floor = max(floor, entry - lead if entry - lead <= k else floor)
        start = max(_back_to_pace(lap, reference, k, limits), floor)
        end = _end(lap, reference, k, size, settle, starts, limits)
        cost = (
            _time(lap, end) - _time(lap, start) - (_time(reference, end) - _time(reference, start))
        )
        if cost >= limits.min_cost_s:
            found.append(_mistake(comparison, position, start, end, cost, starts))
        k = max(end, k + 1)
        floor = k
    return sorted(_merged(found, 2 * limits.settle_m), key=lambda m: m.cost_s, reverse=True)


def _merged(found: list[Mistake], gap_m: float) -> list[Mistake]:
    """Two stretches of the same corner a few metres apart are one mistake."""
    merged: list[Mistake] = []
    for mistake in found:
        last = merged[-1] if merged else None
        if (
            last is not None
            and last.corner == mistake.corner
            and mistake.start_m - last.end_m <= gap_m
        ):
            merged[-1] = replace(
                last,
                end_m=mistake.end_m,
                cost_s=last.cost_s + mistake.cost_s,
                corners=tuple(dict.fromkeys(last.corners + mistake.corners)),
            )
        else:
            merged.append(mistake)
    return merged


def _owners(comparison: LapComparison, size: int) -> list[int]:
    """For every grid point, the position of the corner whose tract holds it."""
    owners = [len(comparison.corners) - 1] * size  # before the first corner: the last tract
    corners = comparison.corners
    for position, result in enumerate(corners):
        begin = _index(result.corner.entry_m, comparison.lap)
        stop = size
        if position + 1 < len(corners):
            stop = _index(corners[position + 1].corner.entry_m, comparison.lap)
        for k in range(begin, stop):
            owners[k] = position
    return owners


def _slower(lap: LapTrace, reference: LapTrace, k: int, limits: ChainLimits) -> bool:
    a, b = lap.speed_kph[k], reference.speed_kph[k]
    return a is not None and b is not None and a < b - limits.speed_kph


def _back_to_pace(lap: LapTrace, reference: LapTrace, k: int, limits: ChainLimits) -> int:
    """Where the stretch begins: the last point before ``k`` still on pace."""
    while k > 0 and _slower(lap, reference, k - 1, limits):
        k -= 1
    return max(0, k - 1)


def _end(
    lap: LapTrace,
    reference: LapTrace,
    k: int,
    size: int,
    settle: int,
    starts: dict[int, int],
    limits: ChainLimits,
) -> int:
    on_pace = 0
    j = k
    while j < size - 1:
        j += 1
        if j in starts and not _slower(lap, reference, j, limits):
            return j  # a later corner reached no slower: what follows is a new mistake
        a, b = lap.speed_kph[j], reference.speed_kph[j]
        if a is not None and b is not None and abs(a - b) <= limits.speed_kph:
            on_pace += 1
            if on_pace >= settle:
                return j - settle + 1
        else:
            on_pace = 0
    return size - 1


def _mistake(
    comparison: LapComparison,
    position: int,
    start: int,
    end: int,
    cost: float,
    starts: dict[int, int],
) -> Mistake:
    result = comparison.corners[position]
    step = comparison.lap.step_m
    lift = result.lift
    if lift is not None and start * step >= lift.start_m - 2 * step:
        label, cause = lift.label or f"{result.corner.label}b", LIFT
        min_speed = exit_speed = None
    else:
        label, cause = result.corner.label, result.cause
        min_speed = _minus(result.lap.min_speed_kph, result.reference.min_speed_kph)
        exit_speed = _minus(result.lap.exit_speed_kph, result.reference.exit_speed_kph)
    impact_kph, impact_at = _impact(comparison, position, start, end, cause == LIFT)
    through = [label]
    for index in sorted(starts):
        name = comparison.corners[starts[index]].corner.label
        if start < index <= end and name not in through and name != result.corner.label:
            through.append(name)
    return Mistake(
        corner=label,
        cause=cause,
        start_m=start * step,
        end_m=end * step,
        cost_s=cost,
        min_speed_kph=min_speed,
        exit_speed_kph=exit_speed,
        corners=tuple(through),
        result=result,
        impact_kph=impact_kph,
        impact_at=impact_at,
    )


def _impact(
    comparison: LapComparison, position: int, start: int, end: int, lift: bool
) -> tuple[float | None, str | None]:
    lap, reference = comparison.lap, comparison.reference.laps[position]
    worst, at = None, None
    for k in range(start, end + 1):
        a, b = lap.speed_kph[k], reference.speed_kph[k]
        if a is not None and b is not None and (worst is None or b - a > worst):
            worst, at = b - a, k
    if worst is None or at is None or worst <= 0:
        return None, None
    if lift:
        return worst, "straight"
    offset = at * lap.step_m - comparison.corners[position].corner.apex_m
    if offset < -APEX_M:
        where = "braking"
    elif offset <= APEX_M:
        where = "apex"
    elif offset <= EXIT_M:
        where = "exit"
    else:
        where = "straight"
    return worst, where


def _time(trace: LapTrace, k: int) -> float:
    value = trace.time_s[k]
    assert value is not None  # complete laps only
    return value


def _index(at_m: float, trace: LapTrace) -> int:
    return min(max(round(at_m / trace.step_m), 0), len(trace) - 1)


def _minus(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else a - b
