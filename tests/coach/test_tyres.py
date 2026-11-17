from dataclasses import replace

import pytest

from muretto.coach.analysis import track_map
from muretto.coach.corners import corner_map
from muretto.coach.tyres import WHEELS, tyre_measures
from muretto.core.testing import sample_lap_trace
from muretto.core.types import Wheels
from muretto.telemetry.laps import traces_from_recording

from .conftest import SAMPLE

LAP = sample_lap_trace()
MAP = corner_map([LAP])  # one corner: braking from 400 m, slowest 500-600 m


def with_wheel(trace, channel, name, value, start_m, end_m):
    """``trace`` with one wheel of a channel set to ``value`` between two distances."""
    values = []
    for d, wheels in zip(trace.distance_m, getattr(trace, channel), strict=True):
        if start_m <= d < end_m:
            wheels = replace(wheels, **{name: value})
        values.append(wheels)
    return replace(trace, **{channel: tuple(values)})


def measures(trace, name):
    [corner] = tyre_measures(trace, MAP)
    return corner.wheel(name)


def test_a_clean_lap_has_nothing_to_say():
    [corner] = tyre_measures(LAP, MAP)
    assert len(corner.wheels) == len(WHEELS)
    for wheel in corner.wheels:
        assert (wheel.lock_m, wheel.spin_m, wheel.slide_m) == (0, 0, 0)
    # The sample keeps every tyre at one temperature, as a time trial does.
    assert corner.wheel("front_left").temp_peak_c is None


def test_a_front_lockup_under_braking():
    locked = with_wheel(LAP, "wheel_slip_ratio", "front_left", -0.6, 420.0, 450.0)
    wheel = measures(locked, "front_left")
    assert wheel.lock_m == 30.0 and wheel.lock_peak == -0.6
    assert measures(locked, "front_right").lock_m == 0


def test_a_small_slip_under_braking_is_no_lockup():
    limit = with_wheel(LAP, "wheel_slip_ratio", "front_left", -0.2, 420.0, 450.0)
    assert measures(limit, "front_left").lock_m == 0


def test_wheelspin_on_the_throttle():
    spinning = with_wheel(LAP, "wheel_slip_ratio", "rear_right", 0.35, 700.0, 720.0)
    wheel = measures(spinning, "rear_right")
    assert wheel.spin_m == 20.0 and wheel.spin_peak == 0.35


def test_a_rear_slide():
    sliding = with_wheel(LAP, "wheel_slip_angle_deg", "rear_left", -8.0, 520.0, 545.0)
    wheel = measures(sliding, "rear_left")
    assert wheel.slide_m == 25.0 and wheel.slide_peak_deg == 8.0
    # The same angle on a front tyre is ordinary cornering.
    front = with_wheel(LAP, "wheel_slip_angle_deg", "front_left", -8.0, 520.0, 545.0)
    assert measures(front, "front_left").slide_m == 0


def test_temperature_peak_and_rise():
    heated = with_wheel(LAP, "tyre_surface_temp_c", "front_left", 130.0, 430.0, 460.0)
    wheel = measures(heated, "front_left")
    assert wheel.temp_peak_c == 130.0
    assert wheel.temp_rise_c == pytest.approx(130.0 - 95.0)


def test_a_slow_point_does_not_count():
    pairs = zip(LAP.distance_m, LAP.speed_kph, strict=True)
    slow = replace(LAP, speed_kph=tuple(30.0 if 420 <= d < 450 else v for d, v in pairs))
    locked = with_wheel(slow, "wheel_slip_ratio", "front_left", -0.6, 420.0, 450.0)
    assert measures(locked, "front_left").lock_m == 0


def test_a_lap_without_wheel_slip_has_no_measures():
    other = replace(LAP, wheel_slip_ratio=None, wheel_slip_angle_deg=None)
    assert tyre_measures(other, MAP) is None


def test_missing_data_stays_missing():
    holed = replace(LAP, wheel_slip_ratio=tuple(None for _ in LAP.distance_m))
    wheel = measures(holed, "front_left")
    assert wheel.lock_m is None and wheel.lock_peak is None and wheel.spin_m is None
    assert wheel.slide_m == 0  # the slip angle is still there


# ------------------------------------------------------------- a real flying lap


@pytest.fixture(scope="module")
def silverstone():
    traces = list(traces_from_recording(SAMPLE))
    lap = next(t for t in traces if t.context.is_player)
    corners = {c.corner.label: c for c in tyre_measures(lap, track_map(lap, traces))}
    return corners


def test_silverstone_copse_heats_and_scrubs_the_front_left(silverstone):
    copse = silverstone["9"].wheel("front_left")
    assert copse.slide_m >= 50  # understeer through the long right-hander
    assert copse.temp_peak_c > 150 and copse.temp_rise_c > 90
    hottest = max(silverstone.values(), key=lambda c: c.wheel("front_left").temp_peak_c)
    assert hottest.corner.label == "9"


def test_silverstone_flying_lap_has_no_lockup_and_one_wheelspin(silverstone):
    for corner in silverstone.values():
        for wheel in corner.wheels:
            assert wheel.lock_m == 0
    assert silverstone["16-17"].wheel("rear_right").spin_m > 0
    spins = [c.corner.label for c in silverstone.values() if any(w.spin_m for w in c.wheels)]
    assert spins == ["16-17"]


def test_time_trial_temperatures_are_unknown():
    flat = replace(LAP, tyre_surface_temp_c=tuple(Wheels(93.0, 93.0, 93.0, 93.0)
                                                  for _ in LAP.distance_m))  # fmt: skip
    assert measures(flat, "rear_left").temp_peak_c is None
