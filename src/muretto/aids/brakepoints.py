"""Where the reference lap starts braking for each corner.

The braking point is the one the coach measures (``brake_point_m`` of ``compare.measure``):
the first point, before the slowest point of the corner, where the brake goes over
``BRAKE_ON``. A corner taken lifting has none, and gets no beeps. Nothing here invents a
point: with no reference for the track there is no map.
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from muretto.coach.analysis import track_map
from muretto.coach.compare import LapComparison, measure
from muretto.coach.corners import CornerMap
from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.reference import clean
from muretto.core.types import CoachSummary, LapTrace

logger = logging.getLogger(__name__)

MAX_LIBRARY_LAPS = 40  # laps of the track read to find its corners
WORST_LAPS = 5  # recent laps that count for "the corners where I lose most"
WORST_CORNERS = 5


@dataclass(frozen=True, slots=True)
class BrakePoint:
    label: str  # the corner's label, such as "7" or "16-17"
    distance_m: float  # lap distance of the braking point


@dataclass(frozen=True, slots=True)
class BrakeMap:
    track: str  # folder name of the track (``track_folder``)
    length_m: float
    points: tuple[BrakePoint, ...]  # in lap order
    source: str  # "chosen", "session", "best"...

    def only(self, labels: Iterable[str]) -> BrakeMap:
        """The map with only the corners in ``labels``."""
        wanted = set(labels)
        return BrakeMap(
            self.track,
            self.length_m,
            tuple(p for p in self.points if p.label in wanted),
            self.source,
        )


def _length_m(trace: LapTrace) -> float | None:
    length = trace.context.track_length_m
    if length:
        return float(length)
    return trace.distance_m[-1] + trace.step_m if trace.distance_m else None


def from_comparison(comparison: LapComparison) -> BrakeMap | None:
    """The braking points of the reference the coach has just compared a lap with."""
    length = _length_m(comparison.lap)
    if length is None:
        return None
    points = tuple(
        BrakePoint(result.corner.label, result.reference.brake_point_m)
        for result in comparison.corners
        if result.reference.brake_point_m is not None
    )
    if not points:
        return None
    return BrakeMap(
        track_folder(comparison.lap.context),
        length,
        tuple(sorted(points, key=lambda p: p.distance_m)),
        comparison.reference.kind,
    )


def from_lap(trace: LapTrace, corners: CornerMap, source: str) -> BrakeMap | None:
    """The braking points of one lap, corner by corner of ``corners``."""
    length = _length_m(trace)
    if length is None:
        return None
    points = []
    for position, corner in enumerate(corners.corners):
        found = measure(trace, corners, position).brake_point_m
        if found is not None:
            points.append(BrakePoint(corner.label, found))
    if not points:
        return None
    points.sort(key=lambda p: p.distance_m)
    return BrakeMap(track_folder(trace.context), length, tuple(points), source)


def from_library(library: LapLibrary, track: str, *, prefer: str) -> BrakeMap | None:
    """A map from the saved laps of ``track``: the reference the driver chose (``prefer`` is
    "chosen", then the best own lap) or the best own lap ("best"). Reads files: not for the
    event loop."""
    try:
        laps = library.laps(track)
        chosen = library.reference(track) if prefer == "chosen" else None
        reference = library.load(chosen) if chosen else None
    except (OSError, LapFileError) as exc:
        logger.warning("Lap library not read for %s: %s", track, exc)
        return None
    source = "chosen"
    traces = [lap for _, lap in laps if clean(lap)][-MAX_LIBRARY_LAPS:]
    if reference is None:
        source = "best"
        own = [lap for lap in traces if lap.context.is_player and lap.time_s[-1]]
        if not own:
            return None
        reference = min(own, key=lambda lap: lap.time_s[-1])  # type: ignore[arg-type,return-value]
    corners = track_map(reference, traces)
    return from_lap(reference, corners, source) if corners.corners else None


class WorstCorners:
    """The corners where the last clean laps lost the most time, from the coach's findings."""

    def __init__(self) -> None:
        self._laps: deque[dict[str, float]] = deque(maxlen=WORST_LAPS)

    def clear(self) -> None:
        self._laps.clear()

    def add(self, summary: CoachSummary) -> None:
        lost: dict[str, float] = {}
        for finding in summary.findings:
            if finding.kind == "time" and finding.corner and finding.loss_s:
                lost[finding.corner] = lost.get(finding.corner, 0.0) + finding.loss_s
        self._laps.append(lost)

    def labels(self, limit: int = WORST_CORNERS) -> list[str]:
        """The corners with the most time lost in the recent laps, the costliest first."""
        total: dict[str, float] = {}
        for lap in self._laps:
            for label, loss in lap.items():
                total[label] = total.get(label, 0.0) + loss
        return sorted(total, key=lambda label: total[label], reverse=True)[:limit]


def points_between(points: Sequence[BrakePoint], start_m: float, end_m: float, length_m: float):
    """The points a car passes going from ``start_m`` to ``end_m`` (the line wraps)."""
    span = (end_m - start_m) % length_m
    return [p for p in points if (p.distance_m - start_m) % length_m <= span]
