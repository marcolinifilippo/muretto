"""From a lap and the laps known for its track to a corner-by-corner comparison.

The corner map is made from every clean lap of the track, any car's: the more laps,
the steadier it is. The reference is the driver's choice, their ideal lap or their
best lap (see ``reference.py``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from muretto.coach.compare import LapComparison, Reference, Thresholds, compare
from muretto.coach.corners import CornerMap, corner_map
from muretto.coach.numbering import label_at, number_corners
from muretto.coach.reference import FUEL, ORDER, choose, clean, differences
from muretto.core.types import LapTrace


def track_map(lap: LapTrace, track_laps: Sequence[LapTrace]) -> CornerMap:
    """The corners of the lap's track, from its clean laps (or the lap alone)."""
    usable = [
        other
        for other in (lap, *track_laps)
        if clean(other) and len(other) == len(lap) and other.step_m == lap.step_m
    ]
    return number_corners(corner_map(usable or [lap]), lap.context.track_name)


def review(
    lap: LapTrace,
    own_laps: Sequence[LapTrace],
    track_laps: Sequence[LapTrace] = (),
    *,
    chosen: LapTrace | None = None,
    reference: Reference | None = None,
    order: Sequence[str] = ORDER,
    thresholds: Thresholds | None = None,
    corners: CornerMap | None = None,
) -> LapComparison | None:
    """Compare ``lap`` with its reference. None when there is nothing to compare with.

    ``own_laps``: the driver's laps of the track; ``track_laps``: any other laps of
    the track, used only to find the corners. ``reference`` skips the choice.
    """
    if lap.context.pit_lane:
        return None  # a lap through the pits says nothing about driving
    # A lap the game cancelled is still reviewed (a driver who runs wide wants to
    # know what it cost); it is never a reference.
    corners = corners or track_map(lap, [*own_laps, *track_laps, *([chosen] if chosen else [])])
    if not corners.corners:
        return None
    reference = reference or choose(lap, own_laps, corners, chosen=chosen, order=order)
    if reference is None:
        return None
    unlike = sorted(
        {
            difference
            for ref in reference.laps
            for difference in differences(lap.context, ref.context)
            # Within one session the fuel goes down lap after lap: nothing to say.
            if not (difference == FUEL and ref.context.session_uid == lap.context.session_uid)
        }
    )
    result = compare(lap, reference, corners, thresholds=thresholds, differences=tuple(unlike))
    return _name_lifts(result, corners)


def _name_lifts(result: LapComparison, corners: CornerMap) -> LapComparison:
    """A lift is named after the official corner where it happens (Eau Rouge is "2"
    at Spa, even though it is no corner of the map: the reference takes it flat)."""
    track = result.lap.context.track_name
    named = []
    for item in result.corners:
        lift = item.lift
        if lift is not None:
            label = label_at(track, corners.track_length_m, lift.start_m)
            item = replace(item, lift=replace(lift, label=label))
        named.append(item)
    return replace(result, corners=tuple(named))
