"""In a race, the driver against themselves on the same set of tyres.

The comparison with the other cars (see ``reference.session_reference``) says what is
possible out there. This one says what the driver did before on the same tyres: their
best earlier lap of the stint. A lap on newer tyres, or other tyres, would say nothing
of the driving.

Two laps are of the same stint when they are on the same compound and the tyres aged
by exactly the laps between them: the age at the start of a lap is in its context.
Only the driver's own clean laps, earlier than the one being compared.
"""

from __future__ import annotations

from collections.abc import Iterable

from muretto.coach.reference import clean
from muretto.core.types import LapTrace, SessionType

STINT = "stint"


def same_set_of_tyres(lap: LapTrace, other: LapTrace) -> bool:
    """On the same set: same compound, and the age grew by the laps in between. A lap
    whose age or compound is not known is not matched."""
    a, b = lap.context, other.context
    if None in (a.tyre_age_laps, b.tyre_age_laps) or None in (a.compound_visual, b.compound_visual):
        return False
    return (
        a.compound_visual == b.compound_visual
        and a.lap - b.lap == a.tyre_age_laps - b.tyre_age_laps  # type: ignore[operator]
    )


def stint_reference(lap: LapTrace, own_laps: Iterable[LapTrace]) -> LapTrace | None:
    """The driver's best earlier lap of the same stint, or None (not a race, no such lap)."""
    if lap.context.session_type is not SessionType.RACE:
        return None
    found = [
        other
        for other in own_laps
        if other.context.car_index == lap.context.car_index
        and other.context.session_uid == lap.context.session_uid
        and other.context.lap < lap.context.lap
        and len(other) == len(lap)
        and other.step_m == lap.step_m
        and other.time_s[-1] is not None
        and clean(other)
        and same_set_of_tyres(lap, other)
    ]
    if not found:
        return None
    return min(found, key=lambda o: o.time_s[-1])  # type: ignore[arg-type,return-value]
