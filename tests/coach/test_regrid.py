"""A reference on another grid than the lap (an imported lap is a few points shorter)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from muretto.coach.analysis import review
from muretto.coach.compare import Reference, compare
from muretto.coach.corners import corner_map
from muretto.coach.lapfile import read_lap
from muretto.coach.regrid import GridError, regrid, same_grid
from muretto.coach.session import SessionCoach
from muretto.core.testing import sample_lap_trace

DATA = Path(__file__).parent / "data" / "melbourne"


def _lap(name: str):
    return read_lap(DATA / name).trace


@pytest.fixture(scope="module")
def mine():
    return _lap("307f845dab5aaf72-car00-lap01.mulap")


@pytest.fixture(scope="module")
def imported():
    return _lap("imported-0fcd650ede06412c-car00-lap01.mulap")


def test_the_melbourne_laps_are_not_on_the_same_grid(mine, imported):
    assert (len(mine), len(imported)) == (1056, 1053)
    assert not same_grid(mine, imported)


def test_a_lap_goes_onto_the_grid_of_another(mine, imported):
    moved = regrid(imported, mine)
    assert same_grid(moved, mine) and moved.distance_m == mine.distance_m
    assert moved.context == imported.context
    assert moved.time_s[0] == imported.time_s[0]
    assert moved.time_s[-1] == pytest.approx(imported.time_s[-1], abs=0.05)
    assert max(v for v in moved.speed_kph if v) == pytest.approx(
        max(v for v in imported.speed_kph if v), abs=2
    )
    assert all(g is None or isinstance(g, int) for g in moved.gear)


def test_nothing_is_invented_for_a_missing_channel(mine, imported):
    moved = regrid(imported, mine)
    assert all(v is None for v in moved.x_m)  # the imported lap has no trajectory


def test_the_same_grid_is_left_alone(mine):
    assert regrid(mine, mine) is mine


def test_a_lap_of_another_length_is_refused(mine):
    short = sample_lap_trace()
    with pytest.raises(GridError, match="too different"):
        regrid(short, mine)


def test_a_hole_is_not_bridged_by_the_resampling(mine, imported):
    speed = list(mine.speed_kph)
    speed[500] = speed[501] = None
    moved = regrid(replace(mine, speed_kph=tuple(speed)), imported)
    assert len(moved) == len(imported) and None in moved.speed_kph


def test_compare_works_with_a_reference_on_another_grid(mine, imported):
    corners = corner_map([mine])
    result = compare(mine, Reference.of(imported, corners, "chosen"), corners)
    assert len(result.reference.laps[0]) == len(mine)
    assert result.lap_delta_s == pytest.approx(mine.time_s[-1] - imported.time_s[-1])


def test_review_with_the_imported_lap_chosen(mine, imported):
    corners = corner_map([mine])
    result = review(mine, [], [], chosen=imported, corners=corners)
    assert result is not None and result.reference.kind == "chosen"


def test_the_coach_compares_with_the_imported_lap_and_goes_on(mine, imported):
    coach = SessionCoach()
    coach.session_uid = mine.context.session_uid
    coach.chosen = imported
    assert coach.add(mine) is not None
    assert coach.why is None


def test_a_lap_that_cannot_be_compared_is_skipped_with_a_reason_and_the_coach_goes_on(mine):
    other_track = sample_lap_trace()
    coach = SessionCoach()
    coach.session_uid = mine.context.session_uid
    coach.chosen = other_track
    assert coach.add(mine) is None
    assert coach.why is not None and "too different" in coach.why and "lap 1" in coach.why
    coach.chosen = None
    second = replace(mine, context=replace(mine.context, lap=2))
    assert coach.add(second) is not None  # compared with lap 1: the coach went on
    assert coach.why is None
