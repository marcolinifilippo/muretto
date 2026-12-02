from dataclasses import replace
from itertools import pairwise

import pytest

from muretto.coach import compare as c
from muretto.coach.corners import corner_map
from muretto.core.testing import sample_lap_trace
from muretto.telemetry.laps import traces_from_recording

from .conftest import SAMPLE

REFERENCE = sample_lap_trace()
MAP = corner_map([REFERENCE])


def one_corner(lap):
    result = c.compare(lap, REFERENCE, MAP)
    return result, result.corners[0]


def test_braking_early_costs_time_and_says_so():
    result, corner = one_corner(sample_lap_trace(brake_at_m=380.0))
    assert corner.lap.brake_point_m == 380.0 and corner.reference.brake_point_m == 400.0
    assert corner.time_delta_s > 0.1
    assert corner.cause == c.BRAKES_EARLY
    assert result.lap_delta_s == pytest.approx(corner.time_delta_s)
    assert result.losses() == [corner]


def test_a_slower_corner_is_a_slow_apex():
    _, corner = one_corner(sample_lap_trace(min_speed_kph=110.0))
    assert corner.lap.min_speed_kph == 110.0
    assert corner.cause == c.SLOW_APEX
    assert corner.time_delta_s > 0


def test_braking_later_and_coming_out_slower_is_overshooting():
    _, corner = one_corner(sample_lap_trace(brake_at_m=420.0, min_speed_kph=110.0))
    # On the sample circuit braking later moves the whole corner on, so most of the
    # time goes on the way out; arriving too fast is still found.
    assert c.OVERSHOOTS in corner.causes and c.BRAKES_EARLY not in corner.causes


def late_throttle(lap, slower_kph):
    late = replace(lap, throttle=tuple(0.3 if 600 <= d < 640 else v for d, v in
                                       zip(lap.distance_m, lap.throttle, strict=True)))  # fmt: skip
    return with_speed(late, lambda d, v: v - slower_kph if 640 <= d < 700 else v)


def test_late_throttle():
    _, corner = one_corner(late_throttle(sample_lap_trace(), slower_kph=20.0))
    assert corner.lap.throttle_on_m == 640.0
    assert corner.exit_delta_s > 0.03
    assert corner.cause == c.LATE_THROTTLE


def test_a_difference_that_costs_nothing_is_no_cause():
    # Same speeds, later throttle: the exit took as long, there is nothing to say.
    _, corner = one_corner(late_throttle(sample_lap_trace(), slower_kph=0.0))
    assert corner.lap.throttle_on_m == 640.0
    assert corner.time_delta_s == pytest.approx(0.0) and corner.causes == ()


def test_a_different_line():
    lap = sample_lap_trace()
    wide = replace(lap, x_m=tuple(x + 5.0 for x in lap.x_m))
    _, corner = one_corner(wide)
    assert corner.line_offset_m == pytest.approx(5.0)
    assert corner.causes == (c.LINE,)
    assert corner.time_delta_s == 0.0


def test_the_same_lap_loses_nothing():
    result, corner = one_corner(REFERENCE)
    assert corner.time_delta_s == 0.0 and corner.causes == ()
    assert result.losses() == []


def test_thresholds_can_be_changed():
    lap = sample_lap_trace(brake_at_m=380.0)
    result = c.compare(lap, REFERENCE, MAP, thresholds=c.Thresholds(brake_point_m=30.0))
    assert c.BRAKES_EARLY not in result.corners[0].causes


def test_a_partial_lap_has_no_lap_delta_and_no_time_where_data_is_missing():
    lap = sample_lap_trace(brake_at_m=380.0)
    holed = replace(lap, time_s=(None, *lap.time_s[1:]))
    result = c.compare(holed, REFERENCE, MAP)
    assert result.lap_delta_s is None
    assert result.corners[0].time_delta_s is None  # the last tract runs through the line


def test_a_reference_on_another_grid_is_resampled_not_refused():
    result = c.compare(sample_lap_trace(step_m=10.0), REFERENCE, MAP)
    assert len(result.reference.laps[0]) == len(result.lap)


def test_real_laps_add_up_to_the_lap_time():
    laps = {t.context.car_index: t for t in traces_from_recording(SAMPLE) if t.complete}
    corners = corner_map(list(laps.values()))
    result = c.compare(laps[3], laps[19], corners)  # Tsunoda against Leclerc
    assert result.lap_delta_s == pytest.approx(92.087 - 89.905, abs=0.001)
    assert sum(r.time_delta_s for r in result.corners) == pytest.approx(result.lap_delta_s)
    assert result.losses()[0].time_delta_s > 0.3


def with_speed(trace, change):
    """``trace`` with its speeds changed by ``change(distance, speed)``, timed again."""
    speeds = [change(d, v) for d, v in zip(trace.distance_m, trace.speed_kph, strict=True)]
    times = [0.0]
    for a, b in pairwise(speeds):
        times.append(times[-1] + trace.step_m / ((a + b) / 2 / 3.6))
    return replace(trace, speed_kph=tuple(speeds), time_s=tuple(times))


def lift_between(trace, start_m, end_m, slower_kph=15.0):
    pairs = zip(trace.distance_m, trace.throttle, strict=True)
    lifted = replace(trace, throttle=tuple(0.5 if start_m <= d < end_m else v for d, v in pairs))
    return with_speed(lifted, lambda d, v: v - slower_kph if d > start_m else v)


def test_a_lift_on_the_straight_is_told_on_its_own():
    reference = with_speed(REFERENCE, lambda d, v: v)
    corners = corner_map([reference])
    result = c.compare(lift_between(reference, 700.0, 750.0), reference, corners)
    corner = result.corners[0]
    assert corner.lift is not None
    assert (corner.lift.start_m, corner.lift.length_m) == (700.0, 50.0)
    assert corner.lift.loss_s == pytest.approx(corner.time_delta_s, abs=0.001)
    assert abs(corner.own_delta_s) < 0.001  # the corner itself was as good
    [item] = result.items(0.01)
    assert item.is_lift and item.causes == (c.LIFT,) and item.label == "1b"
    assert sum(i.loss_s for i in result.items(-9)) == pytest.approx(corner.time_delta_s)


def test_braking_for_the_next_corner_is_not_a_lift():
    reference = with_speed(REFERENCE, lambda d, v: v)
    corners = corner_map([reference])
    late = lift_between(reference, 985.0, 1001.0)  # runs into the end of the tract
    assert c.compare(late, reference, corners).corners[0].lift is None


def test_a_short_lift_does_not_count():
    reference = with_speed(REFERENCE, lambda d, v: v)
    corners = corner_map([reference])
    blip = lift_between(reference, 700.0, 705.0, slower_kph=1.0)
    assert c.compare(blip, reference, corners).corners[0].lift is None


def test_braking_softer():
    soft = replace(REFERENCE, brake=tuple(b * 0.6 for b in REFERENCE.brake))
    # The entry has to cost time for the braking to be told.
    soft = with_speed(soft, lambda d, v: v - 20.0 if 420 <= d < 495 else v)
    _, corner = one_corner(soft)
    assert c.BRAKES_SOFT in corner.causes
