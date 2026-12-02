"""Traffic, DRS and safety car: where a lap was not driven alone."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from muretto.coach.corners import Corner, CornerMap
from muretto.coach.disturbance import (
    DRS,
    SAFETY_CAR,
    TRAFFIC,
    corner_reasons,
    reasons_between,
    undisturbed_corners,
)
from muretto.coach.fit import mend
from muretto.coach.lapfile import read_lap, write_lap
from muretto.core.testing import sample_lap_trace
from muretto.telemetry.laps import traces_from_recording

SILVERSTONE = Path(__file__).parent / "data" / "silverstone_laps.murec.gz"

# Two corners on the 1 km test lap: the tract of the first is 0-500 m, of the second
# 500-1000 m.
CORNERS = CornerMap(
    track_length_m=1000.0,
    corners=(
        Corner(index=1, apex_m=450.0, entry_m=0.0, min_speed_kph=120.0),
        Corner(index=2, apex_m=900.0, entry_m=500.0, min_speed_kph=120.0),
    ),
)


def lap_with(**channels):
    base = dataclasses.replace(sample_lap_trace(), drs_open=None)  # the sample opens the DRS
    size = len(base)
    made = {}
    for name, (start_m, end_m, value, other) in channels.items():
        made[name] = tuple(value if start_m <= d < end_m else other for d in base.distance_m[:size])
    return dataclasses.replace(base, **made)


def test_a_lap_without_the_channels_is_undisturbed():
    trace = dataclasses.replace(sample_lap_trace(), drs_open=None)
    assert corner_reasons(trace, CORNERS) == {}
    assert undisturbed_corners(trace, CORNERS) == {1, 2}


def test_a_car_close_ahead_is_traffic_only_in_its_corner():
    trace = lap_with(gap_ahead_s=(100, 300, 0.6, 4.0))
    assert corner_reasons(trace, CORNERS) == {1: (TRAFFIC,)}
    assert undisturbed_corners(trace, CORNERS) == {2}


def test_a_gap_of_a_second_or_more_is_not_traffic():
    trace = lap_with(gap_ahead_s=(0, 1000, 1.0, 1.0))
    assert corner_reasons(trace, CORNERS) == {}


def test_an_unknown_gap_is_not_traffic():
    trace = lap_with(gap_ahead_s=(0, 1000, None, None))
    assert corner_reasons(trace, CORNERS) == {}


def test_drs_and_safety_car_are_named():
    trace = lap_with(drs_open=(600, 800, True, False), safety_car=(0, 1000, True, False))
    assert corner_reasons(trace, CORNERS) == {
        1: (SAFETY_CAR,),
        2: (DRS, SAFETY_CAR),
    }


def test_less_than_twenty_metres_do_not_count():
    trace = lap_with(gap_ahead_s=(100, 115, 0.5, 4.0))  # three points
    assert corner_reasons(trace, CORNERS) == {}
    trace = lap_with(gap_ahead_s=(100, 120, 0.5, 4.0))  # four points: 20 m
    assert corner_reasons(trace, CORNERS) == {1: (TRAFFIC,)}


def test_the_stretch_before_the_first_corner_belongs_to_the_last_tract():
    corners = CornerMap(
        track_length_m=1000.0,
        corners=(
            Corner(index=1, apex_m=250.0, entry_m=200.0, min_speed_kph=120.0),
            Corner(index=2, apex_m=700.0, entry_m=600.0, min_speed_kph=120.0),
        ),
    )
    trace = lap_with(gap_ahead_s=(0, 100, 0.5, 4.0))
    assert corner_reasons(trace, corners) == {2: (TRAFFIC,)}
    assert reasons_between(trace, 200.0, 600.0) == ()


def test_filling_holes_keeps_the_new_channels():
    trace = lap_with(gap_ahead_s=(0, 1000, 0.5, 0.5), safety_car=(0, 1000, False, False))
    gap = list(trace.gap_ahead_s)
    gap[10:12] = [None, None]
    mended = mend(dataclasses.replace(trace, gap_ahead_s=tuple(gap)))
    assert mended.gap_ahead_s[10] == pytest.approx(0.5)
    assert mended.safety_car == trace.safety_car


def test_the_channels_survive_the_lap_file(tmp_path):
    trace = lap_with(gap_ahead_s=(100, 300, 0.6, None), safety_car=(0, 100, True, False))
    path = tmp_path / "lap.mulap"
    write_lap(path, trace, saved_at=1_800_000_000.0)
    back = read_lap(path).trace
    assert back.gap_ahead_s == trace.gap_ahead_s
    assert back.safety_car == trace.safety_car


def test_a_lap_file_from_before_has_no_new_channels(tmp_path):
    path = tmp_path / "lap.mulap"
    write_lap(path, sample_lap_trace(), saved_at=1_800_000_000.0)
    back = read_lap(path).trace
    assert back.gap_ahead_s is None and back.safety_car is None


def test_a_real_lap_has_the_gap_the_game_gave():
    """Silverstone, qualifying and race laps: the gap to the car ahead is there for
    cars with a car in front, the leader and a lap without a gap have none, and the
    game's 0 ("no gap") is not read as touching."""
    traces = list(traces_from_recording(SILVERSTONE))
    with_gap = [t for t in traces if t.gap_ahead_s is not None]
    assert with_gap
    for trace in with_gap:
        known = [g for g in trace.gap_ahead_s if g is not None]
        assert known and min(known) > 0
        assert trace.safety_car is not None and not any(trace.safety_car)
    piastri = next(t for t in traces if t.context.driver_name == "PIASTRI")
    known = [g for g in piastri.gap_ahead_s if g is not None]
    assert 0.2 < min(known) < max(known) < 0.6
