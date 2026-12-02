"""Where a lap was not driven alone: traffic, slipstream, DRS, safety car.

A lap is a fair reference for a corner only if nothing helped or hindered the car
there. The test is per corner, not per lap: a car stuck behind another in one corner
still gives a good lap through the others.

What is read, all from the trace:
- ``gap_ahead_s`` under ``TRAFFIC_GAP_S``: a car close ahead, which is traffic and, on
  a straight, slipstream. The two cannot be told apart from the gap alone, so they
  are one reason, ``TRAFFIC``. The car behind is not looked at (the game gives only
  the gap to the car ahead).
- ``drs_open``: the wing is open, the car is faster than its own driving.
- ``safety_car``: a safety car, a virtual one, or the formation lap.

A value that is not known (``None``) is not a disturbance: nothing is invented, and
a lap without these channels (saved before they existed, or imported) counts as
undisturbed.
"""

from __future__ import annotations

from muretto.coach.corners import CornerMap
from muretto.core.types import LapTrace

TRAFFIC, DRS, SAFETY_CAR = "traffic", "drs", "safety_car"
REASONS = (TRAFFIC, DRS, SAFETY_CAR)

TRAFFIC_GAP_S = 1.0  # a car ahead closer than this
MIN_DISTURBED_M = 20.0  # less than this in a tract does not count


def point_reasons(trace: LapTrace, i: int) -> tuple[str, ...]:
    """Why the grid point ``i`` is disturbed, in the order of ``REASONS``."""
    found = []
    gap = trace.gap_ahead_s[i] if trace.gap_ahead_s is not None else None
    if gap is not None and gap < TRAFFIC_GAP_S:
        found.append(TRAFFIC)
    if trace.drs_open is not None and trace.drs_open[i]:
        found.append(DRS)
    if trace.safety_car is not None and trace.safety_car[i]:
        found.append(SAFETY_CAR)
    return tuple(found)


def reasons_between(trace: LapTrace, start_m: float, end_m: float) -> tuple[str, ...]:
    """The reasons that disturb the stretch from ``start_m`` to ``end_m``: each one
    that covers at least ``MIN_DISTURBED_M`` of it."""
    counts = dict.fromkeys(REASONS, 0)
    for i, d in enumerate(trace.distance_m):
        if start_m <= d < end_m:
            for reason in point_reasons(trace, i):
                counts[reason] += 1
    return tuple(r for r in REASONS if counts[r] * trace.step_m >= MIN_DISTURBED_M)


def corner_reasons(trace: LapTrace, corners: CornerMap) -> dict[int, tuple[str, ...]]:
    """For each corner (``Corner.index``) whose tract was disturbed, the reasons."""
    found: dict[int, tuple[str, ...]] = {}
    for position, corner in enumerate(corners.corners):
        reasons: set[str] = set()
        for start, end in corners.tract_parts(position):
            reasons.update(reasons_between(trace, start, end))
        if reasons:
            found[corner.index] = tuple(r for r in REASONS if r in reasons)
    return found


def undisturbed_corners(trace: LapTrace, corners: CornerMap) -> frozenset[int]:
    """The corners (``Corner.index``) through which the lap was driven alone."""
    disturbed = corner_reasons(trace, corners)
    return frozenset(c.index for c in corners.corners if c.index not in disturbed)
