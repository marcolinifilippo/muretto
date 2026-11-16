"""Official corner numbers for the corners found in the laps.

The numbers and their distances from the line come from the real circuits
(``data/corners.json``, see THIRD_PARTY_NOTICES.md), scaled to the game's track
length. A corner found in the laps takes the number of the nearest official
corner within ``MAX_DISTANCE_M`` of its slowest point; an official corner between
its entry and its slowest point joins it ("16-17": Vale and Club taken as one).
Official corners taken flat out get no corner of their own. Without data for a
track the corners keep their order: 1, 2, 3...
"""

from __future__ import annotations

import json
from dataclasses import replace
from functools import cache
from pathlib import Path

from muretto.coach.corners import CornerMap

MAX_DISTANCE_M = 150.0
DATA = Path(__file__).parent / "data" / "corners.json"


@cache
def official_corners(
    track_name: str | None, track_length_m: float
) -> tuple[tuple[str, float], ...]:
    """(number, distance on the game's track) of each official corner, or ()."""
    if not track_name:
        return ()
    tracks = json.loads(DATA.read_text(encoding="utf-8"))["tracks"]
    data = tracks.get(track_name)
    if data is None:
        return ()
    scale = track_length_m / data["length_m"]
    return tuple((str(number), distance * scale) for number, distance in data["corners"])


def number_corners(corner_map: CornerMap, track_name: str | None) -> CornerMap:
    official = official_corners(track_name, corner_map.track_length_m)
    if not official:
        return corner_map
    taken: set[str] = set()
    numbered = []
    for corner in corner_map.corners:
        free = [(n, d) for n, d in official if n not in taken]
        near = [
            (abs(d - corner.apex_m), n, d)
            for n, d in free
            if abs(d - corner.apex_m) <= MAX_DISTANCE_M
        ]
        if not near:
            numbered.append(corner)
            continue
        _, number, at = min(near)
        joined = [
            (d, n)
            for gap, n, d in near
            if n != number and corner.entry_m <= d < at  # on the way in to the slowest point
        ]
        names = [n for _, n in sorted([*joined, (at, number)])]
        taken.update(names)
        label = names[0] if len(names) == 1 else f"{names[0]}-{names[-1]}"
        numbered.append(replace(corner, number=label))
    return replace(corner_map, corners=tuple(numbered))
