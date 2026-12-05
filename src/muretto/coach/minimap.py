"""What the live minimap of the dashboard draws, as plain JSON-ready dictionaries.

Two parts. The *layout* of a track is its outline (ready made, see ``outlines.py``) and
its corners, each with the place of its apex. Everything is placed by lap distance: a
point of the outline is where a car is after ``distance / length`` of the lap, for the
cars and for the corners alike, so the dot of a car passes over the number of a corner
when the car is there. The layout is read once per session and never redrawn; only the
colours of the corners change, with ``losses``. The *cars* are where every car is right
now, and they come with every state. A value the game did not give stays ``None``:
nothing is made up.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from muretto.coach import outlines
from muretto.coach.compare import LapComparison
from muretto.coach.corners import Corner
from muretto.coach.fit import mend
from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.shape import fields
from muretto.coach.trackmap import StoredMap, map_path, read_map
from muretto.core.types import LapContext, LapTrace, RaceState, SessionType

logger = logging.getLogger(__name__)

# The roles a car can have on the map.
ME, AHEAD, BEHIND, GHOST, OTHER = "me", "ahead", "behind", "ghost", "other"


@dataclass(frozen=True, slots=True)
class _Cached:
    stamp: tuple[str, float | None, tuple[int, int] | None]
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


def _corner(corner: Corner, outline: outlines.Outline, length_m: float) -> dict[str, Any]:
    x, y = outline.at(corner.apex_m / length_m)
    return {
        "label": corner.label,
        "apex_m": round(corner.apex_m),
        "x": round(x, 1),
        "z": round(y, 1),
        **{k: v for k, v in fields(corner).items() if k != "corner"},
    }


def layout(
    library: LapLibrary | None,
    track_name: str | None,
    track_id: int | None,
    length_m: float | None = None,
) -> dict[str, Any] | None:
    """The outline and the corners of the track, or None when there is nothing to draw yet.

    The outline is the ready-made one of the track; a track without one gets the line of
    the lap its corner map was made from (worked out once). The corners come from the
    corner map kept in the library, when there is one. ``length_m`` is the length of the
    lap in the game, from the session; everything is placed as a fraction of it."""
    folder = outlines.folder_for(track_name, track_id)  # of the outline
    if folder is None:
        return None
    laps_folder = track_folder(  # of the laps and the corner map of the track
        LapContext(car_index=0, lap=0, track_id=track_id, track_name=track_name)
    )
    stored, path, stamp = None, None, None
    if library is not None:
        path = map_path(library, laps_folder)
        try:
            status = path.stat()
            stamp = (status.st_mtime_ns, status.st_size)
        except OSError:
            path = None
    key = (folder, length_m, stamp)
    cached = _cache.get(folder)
    if cached is not None and cached.stamp == key:
        return cached.layout
    if path is not None and library is not None:
        stored = read_map(path)
    outline = outlines.load(folder)
    source = "outline"
    if outline is None and stored is not None and library is not None:
        trace = _source_trace(library, laps_folder, stored)
        outline = (
            None if trace is None else outlines.from_trace(trace, stored.corners.track_length_m)
        )
        source = "lap"
        if outline is None:
            logger.info(
                "No outline for the minimap of %s: no file, and its lap cannot be read", folder
            )
    found: dict[str, Any] | None = None
    if outline is not None:
        length = length_m or (stored.corners.track_length_m if stored is not None else None)
        length = length or _packaged_length(folder)
        if length:
            found = {
                "track": track_name,
                "length_m": round(length),
                "source": source,
                "outline": outline.as_lists(),
                "corners": []
                if stored is None
                else [_corner(c, outline, length) for c in stored.corners.corners],
            }
    _cache[folder] = _Cached(key, found)
    return found


def _packaged_length(folder: str) -> float | None:
    try:
        path = outlines.DIRECTORY / f"{folder}.json"
        value = json.loads(path.read_text(encoding="utf-8")).get("game_length_m")
        return float(value) if value else None
    except (OSError, ValueError, TypeError):
        return None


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
