from dataclasses import replace
from itertools import pairwise

import pytest

from muretto.coach.corners import corner_map, find_dips
from muretto.coach.numbering import number_corners
from muretto.core.testing import sample_lap_trace
from muretto.telemetry.laps import traces_from_recording

from .conftest import SAMPLE


def test_the_one_corner_of_the_sample_circuit():
    [corner] = corner_map([sample_lap_trace()]).corners
    assert corner.apex_m == 600.0  # the end of the slow part, where it speeds up again
    assert corner.entry_m == 400.0  # where the braking starts
    assert corner.min_speed_kph == 120.0 and corner.label == "1"


def test_a_dip_without_braking_or_lifting_is_not_a_corner():
    trace = sample_lap_trace()
    flat_out = replace(
        trace, brake=tuple(0.0 for _ in trace.brake), throttle=tuple(1.0 for _ in trace.throttle)
    )
    assert find_dips(flat_out) == []


def test_a_small_dip_is_not_a_corner():
    assert find_dips(sample_lap_trace(min_speed_kph=290.0)) == []


def test_the_map_keeps_what_half_of_the_laps_agree_on():
    lap = sample_lap_trace()
    flat = replace(lap, brake=(0.0,) * len(lap), throttle=(1.0,) * len(lap))
    other = replace(lap, context=replace(lap.context, lap=4))
    assert len(corner_map([lap, other, flat]).corners) == 1
    assert len(corner_map([lap, flat, flat]).corners) == 0


def test_missing_data_is_never_a_corner():
    lap = sample_lap_trace()
    speeds = zip(lap.distance_m, lap.speed_kph, strict=True)
    holed = replace(lap, speed_kph=tuple(None if 500 <= d <= 700 else v for d, v in speeds))
    assert find_dips(holed) == []


@pytest.fixture(scope="module")
def flying_laps():
    return [trace for trace in traces_from_recording(SAMPLE) if trace.complete]


def test_silverstone_corners_from_the_three_flying_laps(flying_laps):
    corners = number_corners(corner_map(flying_laps), "Silverstone").corners
    labels = [corner.label for corner in corners]
    # Village, Loop, Brooklands, Luffield, Copse, Stowe, Vale and Club. Two of the
    # three laps barely slow for Becketts: with them it joins Chapel as "13-14".
    assert labels == ["3", "4", "6", "7", "9", "13-14", "15", "16-17"]
    assert all(a.apex_m < b.entry_m <= b.apex_m for a, b in pairwise(corners))


def test_tracts_cover_the_whole_lap(flying_laps):
    corners = corner_map(flying_laps)
    covered = sum(end - start for i in range(len(corners.corners))
                  for start, end in corners.tract_parts(i))  # fmt: skip
    assert covered == pytest.approx(corners.track_length_m)


def test_without_data_for_the_track_corners_keep_their_order(flying_laps):
    corners = number_corners(corner_map(flying_laps), "Nowhere").corners
    assert [c.label for c in corners] == [str(n) for n in range(1, len(corners) + 1)]


def test_each_found_corner_gets_its_own_number_at_spa():
    from muretto.coach.corners import Corner, CornerMap

    def corner(index, entry, apex):
        return Corner(index=index, apex_m=apex, entry_m=entry, min_speed_kph=200.0)

    # Pouhon in two parts, Fagnes, then a corner the real circuit does not number.
    found = CornerMap(7004.0, (corner(1, 3765.0, 3930.0), corner(2, 3935.0, 4055.0),
                               corner(3, 4405.0, 4575.0), corner(4, 4580.0, 4685.0)))  # fmt: skip
    labels = [c.label for c in number_corners(found, "Spa").corners]
    assert labels == ["10", "11", "12-13", "13b"]


def test_a_point_of_the_lap_is_named_after_the_nearest_official_corner():
    from muretto.coach.numbering import label_at

    assert label_at("Spa", 7004.0, 1100.0) == "2"  # Eau Rouge
    assert label_at("Spa", 7004.0, 2000.0) is None  # the Kemmel straight
    assert label_at("Nowhere", 7004.0, 1100.0) is None
