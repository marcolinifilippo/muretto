"""One corner map for each track, kept on disk, so a corner never changes number.

The corners used to be found again at every lap from whatever laps were at hand: the
same track gave 15 corners from a ghost lap and 8 from the driver's own laps, and the
numbers moved from one lap to the next. Now the map of a track is worked out once, from
a single lap, and saved next to the laps of the track (``laps/<track>/corners.json``):

- the lap is the reference chosen for the track; without one, the driver's best clean
  lap; without that, the first clean lap that ends;
- the map is worked out again only when the reference changes (a map made from a best
  lap gives way to a reference the day one is set). A faster lap of the driver does not
  change it; neither does clearing the reference;
- each rebuild is told in the log, once.

The file holds all it needs: if the lap it came from leaves the library the map stays.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from muretto.coach.corners import Corner, CornerMap, CornerShape, Neighbour, corner_map
from muretto.coach.fit import mend
from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary, lap_name, track_folder
from muretto.coach.numbering import number_corners
from muretto.coach.reference import clean
from muretto.coach.shape import with_shapes
from muretto.core.types import LapTrace

logger = logging.getLogger(__name__)

FILE = "corners.json"
FORMAT = 2
LENGTH_TOLERANCE_M = 25.0  # a saved map of a track this much longer or shorter is another layout
REFERENCE, BEST, FIRST = "reference", "best", "first"
# A corner is kept if half of the laps of about the pace of the source lap have it: a
# lap taken near flat out may miss one that slower laps brake for. Laps of other paces
# do not vote: the driver's many slow laps must not outvote a fast reference.
PEER_PACE = 0.03


@dataclass(frozen=True, slots=True)
class MapSource:
    """The lap a map was made from."""

    kind: str  # reference, best or first
    lap: str  # file name of the lap, as in the library
    lap_time_ms: int | None
    car_index: int
    lap_number: int


@dataclass(frozen=True, slots=True)
class StoredMap:
    track: str
    source: MapSource
    corners: CornerMap


def map_path(library: LapLibrary, track: str) -> Path:
    return library.root / track / FILE


def read_map(path: Path) -> StoredMap | None:
    """The saved map, or None if there is none or it cannot be used (damaged, other format)."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw["format"] != FORMAT:
            return None
        source = raw["source"]
        corners = tuple(
            Corner(
                index=int(c["index"]),
                apex_m=float(c["apex_m"]),
                entry_m=float(c["entry_m"]),
                min_speed_kph=float(c["min_speed_kph"]),
                number=None if c.get("number") is None else str(c["number"]),
                shape=_read_shape(c.get("shape")),
            )
            for c in raw["corners"]
        )
        found = StoredMap(
            track=str(raw["track"]),
            source=MapSource(
                kind=str(source["kind"]),
                lap=str(source["lap"]),
                lap_time_ms=None
                if source.get("lap_time_ms") is None
                else int(source["lap_time_ms"]),
                car_index=int(source["car_index"]),
                lap_number=int(source["lap_number"]),
            ),
            corners=CornerMap(track_length_m=float(raw["track_length_m"]), corners=corners),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return found if corners else None


def _read_neighbour(raw: object) -> Neighbour | None:
    if not isinstance(raw, dict):
        return None
    return Neighbour(
        what=str(raw["what"]),
        distance_m=float(raw["distance_m"]),
        corner=None if raw.get("corner") is None else str(raw["corner"]),
        corner_kind=None if raw.get("corner_kind") is None else str(raw["corner_kind"]),
    )


def _read_shape(raw: object) -> CornerShape | None:
    if not isinstance(raw, dict):
        return None
    turn = raw.get("heading_change_deg")
    return CornerShape(
        direction=None if raw.get("direction") is None else str(raw["direction"]),
        gear=_optional_int(raw.get("gear")),
        kind=None if raw.get("kind") is None else str(raw["kind"]),
        heading_change_deg=None if turn is None else float(turn),
        before=_read_neighbour(raw.get("before")),
        after=_read_neighbour(raw.get("after")),
        name=None if raw.get("name") is None else str(raw["name"]),
    )


def _neighbour_data(neighbour: Neighbour | None) -> dict[str, object] | None:
    if neighbour is None:
        return None
    return {
        "what": neighbour.what,
        "distance_m": neighbour.distance_m,
        "corner": neighbour.corner,
        "corner_kind": neighbour.corner_kind,
    }


def _shape_data(shape: CornerShape | None) -> dict[str, object] | None:
    if shape is None:
        return None
    return {
        "direction": shape.direction,
        "gear": shape.gear,
        "kind": shape.kind,
        "heading_change_deg": shape.heading_change_deg,
        "before": _neighbour_data(shape.before),
        "after": _neighbour_data(shape.after),
        "name": shape.name,
    }


def _optional_int(value: object) -> int | None:
    return None if value is None else int(value)  # type: ignore[call-overload]


def write_map(path: Path, stored: StoredMap) -> None:
    data = {
        "format": FORMAT,
        "track": stored.track,
        "track_length_m": stored.corners.track_length_m,
        "source": {
            "kind": stored.source.kind,
            "lap": stored.source.lap,
            "lap_time_ms": stored.source.lap_time_ms,
            "car_index": stored.source.car_index,
            "lap_number": stored.source.lap_number,
        },
        "corners": [
            {
                "index": c.index,
                "number": c.number,
                "apex_m": c.apex_m,
                "entry_m": c.entry_m,
                "min_speed_kph": c.min_speed_kph,
                "shape": _shape_data(c.shape),
            }
            for c in stored.corners.corners
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def stable_map(
    library: LapLibrary,
    lap: LapTrace,
    candidates: Sequence[LapTrace] = (),
    *,
    store: bool = True,
) -> CornerMap:
    """The corner map of the lap's track: the saved one, or made now and saved.

    ``candidates``: laps of the track at hand, for the driver's best when there is no
    reference. With ``store=False`` nothing is written (for commands that only look).
    Without a clean lap to make a map from, the corners of the lap alone are returned
    and nothing is saved.
    """
    track = track_folder(lap.context)
    path = map_path(library, track)
    stored = read_map(path)
    reference = library.reference(track)
    reason = "no map yet"
    if stored is not None:
        if not _same_layout(stored, lap):
            reason = f"track length changed ({stored.corners.track_length_m:.0f} m before)"
        elif reference is not None and stored.source.kind != REFERENCE:
            reason = "reference set"
        elif reference is not None and stored.source.lap != reference.name:
            reason = "reference changed"
        else:
            return stored.corners
    built = _build(library, track, lap, candidates, reference, keep_stored=stored is not None)
    if built is None:
        if stored is not None:  # the reference cannot be read now: keep what there is
            return stored.corners
        from muretto.coach.analysis import track_map

        return track_map(lap, candidates)
    if store:
        try:
            write_map(path, built)
        except OSError as exc:
            logger.warning("Corner map of %s not saved: %s", track, exc)
        else:
            _tell(built, reason)
    return built.corners


def fresh_map(
    library: LapLibrary, lap: LapTrace, candidates: Sequence[LapTrace] = ()
) -> StoredMap | None:
    """What the map would be if it were made now. Nothing is read from or written to disk."""
    track = track_folder(lap.context)
    return _build(library, track, lap, candidates, library.reference(track), keep_stored=False)


def _same_layout(stored: StoredMap, lap: LapTrace) -> bool:
    length = lap.context.track_length_m
    return length is None or abs(stored.corners.track_length_m - length) <= LENGTH_TOLERANCE_M


def _build(
    library: LapLibrary,
    track: str,
    lap: LapTrace,
    candidates: Sequence[LapTrace],
    reference: Path | None,
    *,
    keep_stored: bool,
) -> StoredMap | None:
    source: LapTrace | None = None
    kind = REFERENCE
    name = ""
    pool = [mend(t) for t in candidates] + [mend(lap)]
    pool.extend(trace for _, trace in library.laps(track))
    if reference is not None:
        try:
            source, name = library.load(reference), reference.name
        except (OSError, LapFileError) as exc:
            logger.warning("Reference lap of %s not read for the corner map: %s", track, exc)
            if keep_stored:  # better the map there is than one from another lap
                return None
    if source is None:
        kind = BEST
        own = [t for t in pool if t.context.is_player and clean(t) and t.time_s[-1] is not None]
        if own:
            source = min(own, key=lambda t: t.time_s[-1])  # type: ignore[arg-type,return-value]
        elif clean(lap):
            source, kind = lap, FIRST
        else:
            return None
        name = lap_name(source.context)
    try:
        found = corner_map([source, *_peers(source, pool)])
    except ValueError:
        return None
    track_name = source.context.track_name or lap.context.track_name
    numbered = with_shapes(number_corners(found, track_name), source, track_name)
    context = source.context
    return StoredMap(
        track=track,
        source=MapSource(
            kind=kind,
            lap=name,
            lap_time_ms=context.lap_time_ms,
            car_index=context.car_index,
            lap_number=context.lap,
        ),
        corners=numbered,
    )


def _peers(source: LapTrace, pool: Sequence[LapTrace]) -> list[LapTrace]:
    """Other clean laps of the source lap's pace, on the same grid, one per car and lap."""
    pace = source.time_s[-1]
    if pace is None:
        return []
    seen = {_key(source)}
    found: list[LapTrace] = []
    for trace in pool:
        time = trace.time_s[-1]
        key = _key(trace)
        if (
            key in seen
            or time is None
            or abs(time - pace) > pace * PEER_PACE
            or (len(trace), trace.step_m) != (len(source), source.step_m)
            or not clean(trace)
        ):
            continue
        seen.add(key)
        found.append(trace)
    return found


def _key(trace: LapTrace) -> tuple[int | None, int, int]:
    context = trace.context
    return context.session_uid, context.car_index, context.lap


def _tell(stored: StoredMap, reason: str) -> None:
    source = stored.source
    logger.info(
        "Corner map of %s: built from %s lap %d of car %d (%s), %d corners",
        stored.track,
        source.kind,
        source.lap_number,
        source.car_index,
        reason,
        len(stored.corners.corners),
    )
