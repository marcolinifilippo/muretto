"""What the live minimap of the dashboard draws, as plain JSON-ready dictionaries.

Two parts. The *layout* of a track is its outline (the x, z trajectory of the lap the
stored corner map was made from) and its corners, each with the place of its apex.
It changes only when the map does, so it is read once and kept. The *cars* are where
every car is right now, and they come with every state. A value the game did not give
stays ``None``: nothing is made up.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from muretto.coach.compare import LapComparison
from muretto.coach.corners import Corner
from muretto.coach.fit import mend
from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.shape import fields
from muretto.coach.trackmap import StoredMap, map_path, read_map
from muretto.core.types import LapContext, LapTrace, RaceState, SessionType

logger = logging.getLogger(__name__)

# The outline keeps one point in this many of the lap grid (5 m): 10 m is smooth enough
# for a phone and keeps the message small.
OUTLINE_EVERY = 2
# The roles a car can have on the map.
ME, AHEAD, BEHIND, GHOST, OTHER = "me", "ahead", "behind", "ghost", "other"


@dataclass(frozen=True, slots=True)
class _Cached:
    stamp: tuple[int, int]
    layout: dict[str, Any] | None


_cache: dict[str, _Cached] = {}


def _source_trace(library: LapLibrary, track: str, stored: StoredMap) -> LapTrace | None:
    """The lap the map was made from: still in the library, as a reference or as a lap."""
    name = stored.source.lap
    wanted = [p for p in (library.reference(track),) if p is not None and p.name == name]
    wanted.append(library.root / track / name)
    for path in wanted:
        try:
            return mend(library.load(path))
        except (OSError, LapFileError, ValueError):
            continue
    return None


def _point(trace: LapTrace, distance_m: float) -> tuple[float, float] | None:
    index = min(max(round(distance_m / trace.step_m), 0), len(trace.x_m) - 1)
    # The nearest point that has a position: a hole in the data is not a place.
    for offset in range(0, 6):
        for i in (index - offset, index + offset):
            if 0 <= i < len(trace.x_m) and trace.x_m[i] is not None and trace.z_m[i] is not None:
                return float(trace.x_m[i]), float(trace.z_m[i])  # type: ignore[arg-type]
    return None


def _outline(trace: LapTrace) -> list[list[float]]:
    points: list[list[float]] = []
    for i in range(0, len(trace.x_m), OUTLINE_EVERY):
        x, z = trace.x_m[i], trace.z_m[i]
        if x is not None and z is not None:
            points.append([round(x, 1), round(z, 1)])
    return points


def _corner(corner: Corner, trace: LapTrace) -> dict[str, Any]:
    place = _point(trace, corner.apex_m)
    return {
        "label": corner.label,
        "apex_m": round(corner.apex_m),
        "x": None if place is None else round(place[0], 1),
        "z": None if place is None else round(place[1], 1),
        **{k: v for k, v in fields(corner).items() if k != "corner"},
    }


def layout(
    library: LapLibrary | None, track_name: str | None, track_id: int | None
) -> dict[str, Any] | None:
    """The outline and the corners of the track, or None when there is no map yet.

    Read from the corner map kept in the library; the file is read again only when it
    changes."""
    if library is None or (track_name is None and track_id is None):
        return None
    folder = track_folder(LapContext(car_index=0, lap=0, track_id=track_id, track_name=track_name))
    path = map_path(library, folder)
    try:
        status = path.stat()
    except OSError:
        return None
    stamp = (status.st_mtime_ns, status.st_size)
    cached = _cache.get(folder)
    if cached is not None and cached.stamp == stamp:
        return cached.layout
    found: dict[str, Any] | None = None
    stored = read_map(path)
    trace = None if stored is None else _source_trace(library, folder, stored)
    if stored is not None and trace is not None and any(v is not None for v in trace.x_m):
        found = {
            "track": track_name,
            "length_m": stored.corners.track_length_m,
            "outline": _outline(trace),
            "corners": [_corner(c, trace) for c in stored.corners.corners],
        }
    elif stored is not None:
        logger.info("No outline for the minimap of %s: its source lap cannot be read", folder)
    _cache[folder] = _Cached(stamp, found)
    return found


def losses(comparison: LapComparison | None, causes: dict[str, str]) -> dict[str, Any]:
    """Time lost in each corner of the last lap compared, by corner label.

    ``causes`` are the words for the cause keys, in the language of the driver."""
    if comparison is None:
        return {"lap": None, "corners": {}}
    found: dict[str, Any] = {}
    for result in comparison.corners:
        delta = result.time_delta_s
        found[result.corner.label] = {
            "lost_s": None if delta is None else round(delta, 3),
            "cause": result.cause,
            "advice": causes.get(result.cause or ""),
        }
    return {"lap": comparison.lap.context.lap, "corners": found}


def cars(state: RaceState) -> list[dict[str, Any]]:
    """Every car with a known place, with the role it has for the driver. Only the cars
    next to the driver carry a name: the others are dots."""
    ahead, behind = state.car_ahead, state.car_behind
    trial = state.session.session_type is SessionType.TIME_TRIAL
    out: list[dict[str, Any]] = []
    for car in state.cars:
        if car.world_x_m is None or car.world_z_m is None:
            continue
        if car.is_player:
            role = ME
        elif trial:
            role = GHOST  # in a time trial the only other car is the rival's ghost
        elif ahead is not None and car.index == ahead.index:
            role = AHEAD
        elif behind is not None and car.index == behind.index:
            role = BEHIND
        else:
            role = OTHER
        out.append(
            {
                "i": car.index,
                "x": round(car.world_x_m, 1),
                "z": round(car.world_z_m, 1),
                "role": role,
                "pos": car.position,
                "name": car.driver_name if role in (ME, AHEAD, BEHIND) else None,
                "d": None if car.lap_distance_m is None else round(car.lap_distance_m),
            }
        )
    return out
