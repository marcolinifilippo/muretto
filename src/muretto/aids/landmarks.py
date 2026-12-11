"""Braking boards (150, 100, 50) as the driver marks them, and braking advice given with them.

The game does not send where the boards are. The driver shows muretto: on a slow lap, with the
calibration on, one press of a UDP Action each time a board goes by. The press gives the lap
distance; the corner is the next one of the track's corner map; the board is, in the order the
driver passes them, the 150, the 100 and the 50. Everything is stored per track in
``laps/landmarks.json``, which can be exported as it is and given to a friend.

Pure logic and a small file store: no audio, no asyncio.
"""

from __future__ import annotations

import json
import logging
import math
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from muretto.coach.corners import CornerMap

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1
FILE_NAME = "landmarks.json"
BOARDS = (150, 100, 50)  # in the order the driver passes them
MAX_AHEAD_M = 450.0  # a press further than this from the next corner's apex is for nothing
MAX_GAP_M = 140.0  # two boards of one corner are never further apart than this
NEAREST_BOARD_M = 60.0  # the board a braking point is told against: at most this far from it
ROUND_M = 5.0  # advice is given in steps of this many metres
AT_M = 5.0  # closer than this to a board is "at the board"
MAX_TRACKS = 200
MAX_CORNERS = 60


class LandmarkError(Exception):
    """The file is not a landmarks file. The message is meant for the user."""


@dataclass(slots=True)
class TrackLandmarks:
    length_m: float
    # Corner label -> board (150, 100, 50) -> lap distance in metres.
    corners: dict[str, dict[int, float]] = field(default_factory=dict)

    def board_for(self, label: str, at_m: float) -> tuple[int, float] | None:
        """The board of the corner nearest to ``at_m`` (along the lap, the line wraps), with the
        signed distance from it to ``at_m`` (positive: ``at_m`` is further on). None if the corner
        has no boards or none is within ``NEAREST_BOARD_M``."""
        best: tuple[int, float] | None = None
        for board, distance in self.corners.get(label, {}).items():
            offset = _signed(at_m - distance, self.length_m)
            if abs(offset) <= NEAREST_BOARD_M and (best is None or abs(offset) < abs(best[1])):
                best = (board, offset)
        return best


def _signed(delta: float, length: float) -> float:
    """``delta`` brought into (-length / 2, length / 2]: the shorter way round the lap."""
    delta = delta % length
    return delta - length if delta > length / 2 else delta


class LandmarkStore:
    """``laps/landmarks.json``: every track the driver has calibrated."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def read(self) -> dict[str, TrackLandmarks]:
        """All tracks. A missing file is empty; a damaged one is empty too, and said once."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        except OSError as exc:
            logger.warning("Landmarks not read (%s): %s", self.path, exc)
            return {}
        try:
            return parse(text)
        except LandmarkError as exc:
            logger.warning("Landmarks file ignored (%s): %s", self.path, exc)
            return {}

    def track(self, track: str) -> TrackLandmarks | None:
        return self.read().get(track)

    def save(self, tracks: Mapping[str, TrackLandmarks]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(self.path.name + ".tmp")
        temporary.write_text(dump(tracks), encoding="utf-8")
        os.replace(temporary, self.path)

    def set_corner(
        self, track: str, length_m: float, label: str, boards: Mapping[int, float]
    ) -> None:
        tracks = self.read()
        found = tracks.get(track)
        if found is None or abs(found.length_m - length_m) > 1.0:
            found = tracks[track] = TrackLandmarks(length_m)  # another layout: start again
        found.corners[label] = dict(boards)
        self.save(tracks)

    def overview(self) -> list[dict[str, Any]]:
        return [
            {
                "track": track,
                "corners": len(found.corners),
                "complete": sum(len(b) == len(BOARDS) for b in found.corners.values()),
            }
            for track, found in sorted(self.read().items())
        ]

    def export_text(self) -> str:
        tracks = self.read()
        if not tracks:
            raise LandmarkError("Non ci sono cartelli da esportare.")
        return dump(tracks)

    def merge(self, text: str) -> dict[str, int]:
        """Take in an exported file. What the driver has marked here is kept: the file only
        fills tracks and corners that are missing. Raises ``LandmarkError``."""
        incoming = parse(text)
        tracks = self.read()
        added = kept = 0
        for track, theirs in incoming.items():
            mine = tracks.get(track)
            if mine is None or (abs(mine.length_m - theirs.length_m) > 1.0 and not mine.corners):
                tracks[track] = theirs
                added += len(theirs.corners)
                continue
            if abs(mine.length_m - theirs.length_m) > 1.0:
                kept += len(theirs.corners)  # another layout of the same track: not mixed
                continue
            for label, boards in theirs.corners.items():
                if label in mine.corners:
                    kept += 1
                else:
                    mine.corners[label] = boards
                    added += 1
        if added:
            self.save(tracks)
        return {"added": added, "kept": kept}


def dump(tracks: Mapping[str, TrackLandmarks]) -> str:
    data = {
        "version": FORMAT_VERSION,
        "tracks": {
            track: {
                "length_m": round(found.length_m, 1),
                "corners": {
                    label: {str(board): round(d, 1) for board, d in sorted(boards.items())}
                    for label, boards in found.corners.items()
                },
            }
            for track, found in sorted(tracks.items())
        },
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def parse(text: str) -> dict[str, TrackLandmarks]:
    """The tracks of a landmarks file, checked: anything not as expected is an error."""
    try:
        raw = json.loads(text)
    except ValueError as exc:
        raise LandmarkError("Il file non è un JSON valido.") from exc
    if not isinstance(raw, dict) or raw.get("version") != FORMAT_VERSION:
        raise LandmarkError("Non è un file di cartelli di Muretto (versione non riconosciuta).")
    tracks_raw = raw.get("tracks")
    if not isinstance(tracks_raw, dict) or len(tracks_raw) > MAX_TRACKS:
        raise LandmarkError("Il file non ha un elenco di piste valido.")
    tracks: dict[str, TrackLandmarks] = {}
    for track, body in tracks_raw.items():
        if not isinstance(track, str) or not _slug(track) or not isinstance(body, dict):
            raise LandmarkError(f"Pista non valida: {track!r}.")
        length = _number(body.get("length_m"))
        corners_raw = body.get("corners")
        if length is None or length < 500 or length > 20000 or not isinstance(corners_raw, dict):
            raise LandmarkError(f"{track}: lunghezza o curve non valide.")
        if len(corners_raw) > MAX_CORNERS:
            raise LandmarkError(f"{track}: troppe curve.")
        found = TrackLandmarks(length)
        for label, boards_raw in corners_raw.items():
            if (
                not isinstance(label, str)
                or not 0 < len(label) <= 8
                or not isinstance(boards_raw, dict)
            ):
                raise LandmarkError(f"{track}: curva non valida: {label!r}.")
            boards: dict[int, float] = {}
            for key, value in boards_raw.items():
                distance = _number(value)
                if key not in {str(b) for b in BOARDS} or distance is None:
                    raise LandmarkError(f"{track}, curva {label}: cartello non valido.")
                if not 0 <= distance < length:
                    raise LandmarkError(f"{track}, curva {label}: distanza fuori dal giro.")
                boards[int(key)] = distance
            if boards:
                found.corners[label] = boards
        tracks[track] = found
    return tracks


def _slug(track: str) -> bool:
    return 0 < len(track) <= 60 and all((c.isalnum() and c.isascii()) or c in "-_" for c in track)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


# --- the calibration ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Press:
    status: str  # "ok", "far" (no corner near), "full" (the corner has its three boards)
    board: int | None = None
    corner: str | None = None
    distance_m: float = 0.0


class Calibrator:
    """Turns presses into boards, corner by corner. ``corners`` is the track's stable map."""

    def __init__(self, corners: CornerMap, length_m: float | None = None) -> None:
        self.corners = corners
        self.length_m = length_m or corners.track_length_m
        # What this calibration has marked so far, by corner label.
        self.marked: dict[str, dict[int, float]] = {}

    def press(self, distance_m: float) -> Press:
        length = self.length_m
        distance_m %= length
        ahead = [(((c.apex_m - distance_m) % length), c.label) for c in self.corners.corners]
        if not ahead:
            return Press("far", distance_m=distance_m)
        gap, label = min(ahead)
        if gap > MAX_AHEAD_M:
            return Press("far", distance_m=distance_m)
        boards = self.marked.get(label, {})
        if boards:
            last = boards[BOARDS[len(boards) - 1]]
            step = (distance_m - last) % length
            if 0 < step <= MAX_GAP_M:
                if len(boards) == len(BOARDS):
                    return Press("full", None, label, distance_m)
            else:
                boards = {}  # another pass, or a skipped corner: start the corner again
        board = BOARDS[len(boards)]
        self.marked[label] = {**boards, board: distance_m}
        return Press("ok", board, label, distance_m)

    def complete(self) -> list[str]:
        return [label for label, boards in self.marked.items() if len(boards) == len(BOARDS)]

    def missing(self) -> list[str]:
        """Corners of the map with no three boards yet, in lap order."""
        done = set(self.complete())
        return [c.label for c in self.corners.corners if c.label not in done]


def spoken_sign(
    terms: Mapping[str, str], track: TrackLandmarks | None, label: str, brake_m: float
) -> str | None:
    """The braking point ``brake_m`` told against the nearest board of the corner: "10 metres
    after the 100". None if the corner has no board near the point."""
    if track is None:
        return None
    found = track.board_for(label, brake_m)
    if found is None:
        return None
    board, offset = found
    metres = round(abs(offset) / ROUND_M) * ROUND_M
    side = "at" if metres < AT_M else "after" if offset > 0 else "before"
    template = terms.get(side)
    if template is None:
        return None
    return template.format(m=f"{metres:.0f}", board=board)


def labels(items: Iterable[Any]) -> list[str]:
    return [str(item) for item in items]
