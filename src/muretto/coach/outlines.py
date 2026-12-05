"""The outline of each track, ready made, for the live minimap.

``data/outlines/<track>.json`` holds, for each track of the game, ``POINTS`` points of the
track line: point ``j`` is where a car is after ``j / POINTS`` of the lap, counted from the
start line and in the direction of the lap. A car is therefore put on the map from its lap
distance alone, ``distance / lap length``: no coordinate of the game is needed, and the
same call places the numbers of the corners (from the distance of their apex).

The files are made by ``tools/build_outlines.py`` from bacinger/f1-circuits (MIT, see
``THIRD_PARTY_NOTICES.md``) and described in ``docs/formats/outlines.md``. A track that has
no file gets an outline of its own: ``from_trace`` takes it from a lap of the game, once.

Coordinates are metres, x east and y north (a drawing with y up is the real track, not its
mirror image: the x, z of the game are a mirror image of it, so ``from_trace`` turns z).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from muretto.coach.library import track_folder
from muretto.core.types import LapContext, LapTrace

logger = logging.getLogger(__name__)

DIRECTORY = Path(__file__).parent / "data" / "outlines"
FORMAT = 1
POINTS = 400
# The reversed layouts of the game have no name in the packets, only an id.
REVERSED_IDS = {39: "silverstone-reverse", 40: "austria-reverse", 41: "zandvoort-reverse"}


@dataclass(frozen=True, slots=True)
class Outline:
    track: str
    source: str
    points: tuple[tuple[float, float], ...]

    def at(self, fraction: float) -> tuple[float, float]:
        """Where a car is after ``fraction`` of the lap (any number: the lap is a loop)."""
        count = len(self.points)
        position = (fraction % 1.0) * count
        i = int(position) % count
        t = position - int(position)
        (x0, y0), (x1, y1) = self.points[i], self.points[(i + 1) % count]
        return x0 + (x1 - x0) * t, y0 + (y1 - y0) * t

    def as_lists(self) -> list[list[float]]:
        return [[x, y] for x, y in self.points]


def folder_for(track_name: str | None, track_id: int | None) -> str | None:
    """The name of the outline file of a track, or None when the track is not known."""
    if track_id in REVERSED_IDS:
        return REVERSED_IDS[track_id]
    if track_name is None and track_id is None:
        return None
    return track_folder(LapContext(car_index=0, lap=0, track_id=track_id, track_name=track_name))


@lru_cache(maxsize=64)
def load(folder: str) -> Outline | None:
    """The packaged outline of a track, or None (no file, or one that cannot be used)."""
    path = DIRECTORY / f"{folder}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        points = tuple((float(x), float(y)) for x, y in data["points"])
        if data.get("format") != FORMAT or len(points) < 3:
            raise ValueError("unknown format or too few points")
        return Outline(str(data.get("track", folder)), str(data.get("source", "")), points)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Outline %s not used: %s", path.name, exc)
        return None


def from_trace(trace: LapTrace, length_m: float | None = None) -> Outline | None:
    """An outline from the x, z of a lap of the game: the line the car drove, sampled at
    the same fractions of the lap as the packaged files. None if the lap has no positions."""
    step = trace.step_m
    count = len(trace.x_m)
    length = length_m or count * step
    if count < 3 or step <= 0 or length <= 0:
        return None
    points: list[tuple[float, float]] = []
    for j in range(POINTS):
        position = min(j / POINTS * length / step, count - 1.0001)
        i = max(int(position), 0)
        t = position - i
        here = _nearest_with_position(trace, i)
        there = _nearest_with_position(trace, i + 1)
        if here is None or there is None:
            return None
        x = here[0] + (there[0] - here[0]) * t
        z = here[1] + (there[1] - here[1]) * t
        points.append((round(x, 1), round(-z, 1)))  # z turned: not a mirror image
    return Outline("", "lap of the game", tuple(points))


def _nearest_with_position(trace: LapTrace, index: int) -> tuple[float, float] | None:
    # The nearest point that has a position: a hole in the data is not a place.
    for offset in range(0, 6):
        for i in (index - offset, index + offset):
            if 0 <= i < len(trace.x_m) and trace.x_m[i] is not None and trace.z_m[i] is not None:
                return float(trace.x_m[i]), float(trace.z_m[i])  # type: ignore[arg-type]
    return None
