"""Who to compare with, in order: the teammate, a car of similar pace, the others.

The teammate has the same car, so every second between the two is the driver's. A
car of similar pace is next best: its top speed and its lap time are close to the
driver's, so what it does better in a corner is within reach. The rest come last:
a much faster car shows what the car is worth, not what the driver can do.

"Similar" is judged on the two laps being compared: top speed within
``TOP_SPEED_KPH`` and lap time within ``LAP_TIME_SHARE``. The top speed ignores the
points where DRS is open or a car is close ahead (slipstream), which lift it.
"""

from __future__ import annotations

from muretto.coach.disturbance import point_reasons
from muretto.core.types import LapTrace

TEAMMATE, SIMILAR, OTHER = 0, 1, 2
TIERS = (TEAMMATE, SIMILAR, OTHER)
TOP_SPEED_KPH = 3.0  # top speeds this close are alike
LAP_TIME_SHARE = 0.01  # lap times this close (as a share of the lap) are alike


def top_speed(trace: LapTrace) -> float | None:
    """The highest speed of the lap where nothing helped the car: no DRS, no slipstream."""
    speeds = [
        speed
        for i, speed in enumerate(trace.speed_kph)
        if speed is not None and not point_reasons(trace, i)
    ]
    return max(speeds) if speeds else None


def is_teammate(lap: LapTrace, other: LapTrace) -> bool:
    a, b = lap.context, other.context
    return (
        a.team is not None
        and a.team == b.team
        and a.session_uid == b.session_uid
        and a.car_index != b.car_index
    )


def is_similar(lap: LapTrace, other: LapTrace) -> bool:
    """Alike in top speed and lap time. Unknown on either side is not alike."""
    mine, theirs = top_speed(lap), top_speed(other)
    own_time, other_time = lap.context.lap_time_ms, other.context.lap_time_ms
    if mine is None or theirs is None or not own_time or not other_time:
        return False
    return abs(mine - theirs) <= TOP_SPEED_KPH and (
        abs(own_time - other_time) <= LAP_TIME_SHARE * own_time
    )


def tier(lap: LapTrace, other: LapTrace) -> int:
    """``TEAMMATE``, ``SIMILAR`` or ``OTHER``: the lower, the better a reference."""
    if is_teammate(lap, other):
        return TEAMMATE
    if is_similar(lap, other):
        return SIMILAR
    return OTHER
