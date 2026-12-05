"""Official corner numbers for the corners found in the laps.

The numbers and their distances from the line come from the real circuits
(``data/corners.json``, see THIRD_PARTY_NOTICES.md), scaled to the game's track
length. Each official corner goes to the found corner whose slowest point is nearest,
within ``MAX_DISTANCE_M``, if it lies between where that corner's braking starts
and ``AFTER_APEX_M`` after its slowest point. A found corner can take several
("16-17": Vale and Club taken as one); official corners taken flat out get none.
A found corner left without a number takes the nearest one with a "b" ("13b").
Without data for a track the corners keep their order: 1, 2, 3...

The official markers sit before the slowest point (the apex comes 20-70 m later on
the tracks checked), hence the tolerance after the apex.
"""

from __future__ import annotations

import json
from dataclasses import replace
from functools import cache
from pathlib import Path

from muretto.coach.corners import CornerMap

MAX_DISTANCE_M = 150.0
AFTER_APEX_M = 100.0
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
    if not official or not corner_map.corners:
        return corner_map
    corners = corner_map.corners
    # Each official corner goes to the found corner whose slowest point is nearest,
    # if it lies between where that corner's braking starts and a little after it.
    names: list[list[str]] = [[] for _ in corners]
    for number, at in official:
        fits = [
            (abs(at - corner.apex_m), position)
            for position, corner in enumerate(corners)
            if corner.entry_m <= at <= corner.apex_m + AFTER_APEX_M
            and abs(at - corner.apex_m) <= MAX_DISTANCE_M
        ]
        if fits:
            names[min(fits)[1]].append(number)
    numbered = []
    extras: dict[str, int] = {}
    for corner, found in zip(corners, names, strict=True):
        if found:
            label = found[0] if len(found) == 1 else f"{found[0]}-{found[-1]}"
        else:
            # A corner the real circuit does not number (or numbers elsewhere): the
            # nearest official number with a letter ("6b", then "6c"), so it never
            # looks like another one and no two corners share a label.
            nearest = min(official, key=lambda item: abs(item[1] - corner.apex_m))[0]
            extras[nearest] = extras.get(nearest, 0) + 1
            label = f"{nearest}{chr(ord('a') + extras[nearest])}"
        numbered.append(replace(corner, number=label))
    return replace(corner_map, corners=tuple(numbered))


def label_at(track_name: str | None, track_length_m: float, at_m: float) -> str | None:
    """The official corner nearest to a point of the lap, within ``MAX_DISTANCE_M``."""
    official = official_corners(track_name, track_length_m)
    near = [(abs(d - at_m), n) for n, d in official if abs(d - at_m) <= MAX_DISTANCE_M]
    return min(near)[1] if near else None
