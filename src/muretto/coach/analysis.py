"""From a lap and the laps known for its track to a corner-by-corner comparison.

The corner map is made from every clean lap of the track, any car's: the more laps,
the steadier it is. The reference is the driver's choice, their ideal lap or their
best lap (see ``reference.py``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from muretto.coach.compare import (
    LOCKUP,
    CornerResult,
    LapComparison,
    Reference,
    Thresholds,
    compare,
)
from muretto.coach.corners import CornerMap, corner_map
from muretto.coach.numbering import label_at, number_corners
from muretto.coach.reference import FUEL, ORDER, choose, clean, differences, same_lap
from muretto.coach.tyres import WHEELS, CornerTyres, tyre_measures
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
    reference = reference or choose(
        lap, own_laps, corners, chosen=chosen, order=order, others=track_laps
    )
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
    return _with_tyres(_name_lifts(result, corners), corners, thresholds or Thresholds())


MIN_LOCK_M = 10.0  # two grid points: a lockup shorter than this is a flicker


def _with_tyres(result: LapComparison, corners: CornerMap, limits: Thresholds) -> LapComparison:
    """The tyre measures of the lap and of its reference, and a lockup as the cause of
    time lost on the way in when a wheel locks for longer than in the reference."""
    mine = tyre_measures(result.lap, corners)
    if mine is None:
        return result
    measured: dict[int, tuple[CornerTyres, ...] | None] = {}
    theirs: list[CornerTyres | None] = []
    for position, ref in enumerate(result.reference.laps):
        if same_lap(ref.context, result.lap.context):
            theirs.append(None)  # the ideal takes this corner from the lap itself
            continue
        if id(ref) not in measured:
            measured[id(ref)] = tyre_measures(ref, corners)
        ref_tyres = measured[id(ref)]
        theirs.append(ref_tyres[position] if ref_tyres is not None else None)
    named = tuple(
        _lockup(item, mine[k], theirs[k], limits) for k, item in enumerate(result.corners)
    )
    return replace(result, corners=named, tyres=mine, reference_tyres=tuple(theirs))


def _lockup(
    item: CornerResult, mine: CornerTyres, theirs: CornerTyres | None, limits: Thresholds
) -> CornerResult:
    if item.entry_delta_s is None or item.entry_delta_s < limits.half_s:
        return item
    for name in WHEELS:
        locked = mine.wheel(name).lock_m or 0.0
        before = (theirs.wheel(name).lock_m or 0.0) if theirs is not None else 0.0
        if locked >= MIN_LOCK_M and locked - before >= MIN_LOCK_M:
            exit_first = (item.exit_delta_s or 0.0) > item.entry_delta_s
            causes = list(item.causes)
            causes.insert(1 if exit_first and causes else 0, LOCKUP)
            return replace(item, causes=tuple(causes))
    return item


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
