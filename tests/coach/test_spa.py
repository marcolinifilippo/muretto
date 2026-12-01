"""The coach on real laps: a time trial at Spa with two mistakes made on purpose."""

from pathlib import Path

import pytest

from muretto.coach import compare as c
from muretto.coach.analysis import review, track_map
from muretto.coach.lapfile import read_lap

DATA = Path(__file__).parent / "data" / "spa"


@pytest.fixture(scope="module")
def laps():
    return {n: read_lap(DATA / f"spa_lap{n}.mulap").trace for n in (1, 2, 4, 5)}


def against_the_others(laps, n):
    others = [lap for k, lap in laps.items() if k != n]
    corners = track_map(laps[n], list(laps.values()))
    return review(laps[n], others, corners=corners, order=("ideal",))


def test_the_map_has_the_official_numbers(laps):
    labels = [corner.label for corner in track_map(laps[1], list(laps.values())).corners]
    assert labels == ["1", "5-6", "7", "8", "9", "10", "11", "12-13", "13b", "14", "18-19"]


def test_the_two_mistakes_on_purpose_come_first(laps):
    result = against_the_others(laps, 5)
    assert result.reference.kind == "ideal"
    first, second = result.items(0.05)[:2]
    assert (first.label, first.cause, first.is_lift) == ("2", c.LIFT, True)  # Eau Rouge
    assert first.result.lift.length_m >= 100
    assert (second.label, second.cause) == ("1", c.BRAKES_EARLY)  # La Source
    assert first.loss_s > 0.4 and second.loss_s > 0.4
    assert sum(item.loss_s for item in result.items()) <= result.lap_delta_s + 0.01


def test_good_laps_have_no_line_and_no_lift(laps):
    for n in (1, 2, 4):
        result = against_the_others(laps, n)
        for item in result.items(0.05):
            assert not item.is_lift
            assert c.LINE not in item.causes
