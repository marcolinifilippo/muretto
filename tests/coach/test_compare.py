from dataclasses import replace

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


def test_late_throttle():
    lap = sample_lap_trace()
    late = replace(lap, throttle=tuple(0.3 if 600 <= d < 640 else v for d, v in
                                       zip(lap.distance_m, lap.throttle, strict=True)))  # fmt: skip
    _, corner = one_corner(late)
    assert corner.lap.throttle_on_m == 640.0
    assert c.LATE_THROTTLE in corner.causes


def test_a_different_line():
    lap = sample_lap_trace()
    wide = replace(lap, x_m=tuple(x + 3.0 for x in lap.x_m))
    _, corner = one_corner(wide)
    assert corner.line_offset_m == pytest.approx(3.0)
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


def test_laps_on_another_grid_are_refused():
    with pytest.raises(ValueError, match="same grid"):
        c.compare(sample_lap_trace(step_m=10.0), REFERENCE, MAP)


def test_real_laps_add_up_to_the_lap_time():
    laps = {t.context.car_index: t for t in traces_from_recording(SAMPLE) if t.complete}
    corners = corner_map(list(laps.values()))
    result = c.compare(laps[3], laps[19], corners)  # Tsunoda against Leclerc
    assert result.lap_delta_s == pytest.approx(92.087 - 89.905, abs=0.001)
    assert sum(r.time_delta_s for r in result.corners) == pytest.approx(result.lap_delta_s)
    assert result.losses()[0].time_delta_s > 0.3
