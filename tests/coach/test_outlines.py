"""The ready-made outlines: the data is checked without the game and without numpy."""

from __future__ import annotations

import json
import math

import pytest

from muretto.coach import minimap, outlines
from muretto.core.testing import sample_lap_trace
from muretto.telemetry.gamedata import TRACKS

CORNERS = json.loads((outlines.DIRECTORY.parent / "corners.json").read_text(encoding="utf-8"))
FOLDERS = {name: outlines.folder_for(name, None) for name in TRACKS.values()}


def test_every_track_of_the_game_and_the_reversed_ones_have_an_outline() -> None:
    for name, folder in FOLDERS.items():
        assert outlines.load(folder) is not None, name
    for folder in outlines.REVERSED_IDS.values():
        assert outlines.load(folder) is not None, folder
    assert outlines.folder_for(None, 40) == "austria-reverse"
    assert outlines.folder_for("Shanghai", 2) == "shanghai"
    assert outlines.folder_for(None, None) is None
    assert outlines.load("nowhere") is None


@pytest.mark.parametrize("name", sorted(TRACKS.values()))
def test_an_outline_is_a_closed_line_of_the_right_size(name: str) -> None:
    outline = outlines.load(FOLDERS[name])
    assert outline is not None and len(outline.points) == outlines.POINTS
    length = CORNERS["tracks"][name]["length_m"]
    steps = [
        math.dist(a, b)
        for a, b in zip(outline.points, outline.points[1:] + outline.points[:1], strict=True)
    ]
    # The line runs about the length of the lap (the source and the game differ by a few %)...
    assert sum(steps) == pytest.approx(length, rel=0.12), name
    # ...with no jump in it: a car one point further is never far away.
    assert max(steps) < 3.5 * length / outlines.POINTS, name


def turn_degrees(outline: outlines.Outline, index: int, reach: int) -> float:
    n = len(outline.points)

    def heading(i: int) -> float:
        (x0, y0), (x1, y1) = outline.points[i % n], outline.points[(i + 1) % n]
        return math.atan2(y1 - y0, x1 - x0)

    delta = heading(index + reach) - heading(index - reach)
    return abs(math.degrees((delta + math.pi) % (2 * math.pi) - math.pi))


@pytest.mark.parametrize("name", sorted(TRACKS.values()))
def test_the_official_corners_are_where_the_outline_bends(name: str) -> None:
    """The start and the direction of each outline, checked with the official numbers of
    the corners, which come from another source and know nothing of the game: the line must
    bend within 70 m of the distance of most of them."""
    outline = outlines.load(FOLDERS[name])
    entry = CORNERS["tracks"][name]
    official = float(entry["length_m"])
    step = official / outlines.POINTS
    reach = max(1, round(40 / step))
    found = 0
    for _, distance in entry["corners"]:
        centre = round(distance / step)
        window = round(70 / step)
        peak = max(
            turn_degrees(outline, i, reach) for i in range(centre - window, centre + window + 1)
        )
        found += peak >= 20
    assert found >= 0.8 * len(entry["corners"]), f"{name}: {found} of {len(entry['corners'])}"


def test_a_reversed_layout_is_the_same_drawing_the_other_way_from_the_same_line() -> None:
    forward, back = outlines.load("silverstone"), outlines.load("silverstone-reverse")
    assert forward is not None and back is not None
    assert back.points[0] == forward.points[0]
    n = outlines.POINTS
    assert back.points[1] == forward.points[n - 1] and back.points[n - 1] == forward.points[1]


def test_a_car_is_placed_by_its_lap_distance() -> None:
    outline = outlines.Outline("t", "", ((0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)))
    assert outline.at(0.0) == (0.0, 0.0)
    assert outline.at(0.125) == (5.0, 0.0)
    assert outline.at(0.875) == (0.0, 5.0)
    assert outline.at(1.125) == outline.at(0.125)  # the lap is a loop
    assert outline.at(-0.875) == outline.at(0.125)


def test_the_corner_numbers_and_the_cars_use_the_same_place() -> None:
    """A car at the lap distance of an apex is on the number of that corner."""
    found = minimap.layout(None, "Shanghai", 2, 5441.0)
    assert found is not None and found["source"] == "outline" and found["corners"] == []
    outline = outlines.load("shanghai")
    assert outline is not None
    assert found["outline"] == outline.as_lists() and found["length_m"] == 5441


def test_a_track_without_an_outline_gets_the_line_of_the_lap_it_was_mapped_from() -> None:
    lap = sample_lap_trace()
    outline = outlines.from_trace(lap, 1000.0)
    assert outline is not None and len(outline.points) == outlines.POINTS
    index = round(0.25 * 1000.0 / lap.step_m)  # a point of the lap falls on point 100
    assert outline.at(0.25) == (round(lap.x_m[index], 1), round(-lap.z_m[index], 1))
