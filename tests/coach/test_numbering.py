import json

import pytest

from muretto.coach.corners import Corner, CornerMap
from muretto.coach.numbering import DATA, number_corners, official_corners
from muretto.telemetry.gamedata import TRACKS

DATA_TRACKS = json.loads(DATA.read_text(encoding="utf-8"))["tracks"]


def test_every_track_of_the_game_has_official_corners():
    assert set(TRACKS.values()) == set(DATA_TRACKS)


@pytest.mark.parametrize("name", sorted(DATA_TRACKS))
def test_the_data_of_each_track_is_sane(name):
    track = DATA_TRACKS[name]
    distances = [distance for _, distance in track["corners"]]
    assert len(track["corners"]) >= 8
    assert distances == sorted(distances) and len(set(distances)) == len(distances)
    assert distances[0] > 0 and distances[-1] < track["length_m"]
    labels = [number for number, _ in track["corners"]]
    assert len(set(labels)) == len(labels)
    assert track["layout_year"] >= 2019 and track["grand_prix"]


def test_distances_are_scaled_to_the_length_of_the_game_track():
    full = dict(official_corners("Shanghai", 5451.0))
    short = dict(official_corners("Shanghai", 5451.0 / 2))
    assert short["5"] == pytest.approx(full["5"] / 2)


def test_a_track_without_data_keeps_the_order():
    assert official_corners("Silverstone (reverse)", 5900.0) == ()
    assert official_corners(None, 5900.0) == ()
    plain = CornerMap(1000.0, (Corner(1, 300.0, 200.0, 80.0), Corner(2, 600.0, 500.0, 90.0)))
    assert [c.label for c in number_corners(plain, "Nowhere").corners] == ["1", "2"]


def test_found_corners_with_no_official_number_never_share_a_label():
    # Three corners near official 5 and 6 of Shanghai: only two numbers to give.
    corners = tuple(
        Corner(i + 1, apex, apex - 80.0, 100.0)
        for i, apex in enumerate((1335.0, 1560.0, 1640.0, 1700.0))
    )
    labels = [c.label for c in number_corners(CornerMap(5451.0, corners), "Shanghai").corners]
    assert len(set(labels)) == len(labels)
    assert labels[0] == "5"
