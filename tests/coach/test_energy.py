"""Where the battery goes along a lap."""

from dataclasses import replace

import pytest

from muretto.coach.analysis import track_map
from muretto.coach.corners import corner_map
from muretto.coach.energy import energy_map
from muretto.core.testing import sample_lap_trace
from muretto.core.types import ErsMode
from muretto.telemetry.laps import traces_from_recording

from .conftest import SAMPLE

LAP = sample_lap_trace()  # 1.2 MJ spent, 0.4 recovered, battery 80% to 60%
MAP = corner_map([LAP])  # one corner: its tract runs over the line


def test_the_lap_and_its_one_corner():
    energy = energy_map(LAP, MAP)
    assert energy.simulated
    assert energy.deployed_mj == pytest.approx(1.2) and energy.harvested_mj == pytest.approx(0.4)
    assert energy.balance_pct == pytest.approx(-20.0)
    assert energy.limit_reached_at_m is None
    [corner] = energy.corners
    # Over the line: both stretches count, the battery ends at the line.
    assert corner.deployed_mj == pytest.approx(1.2)
    assert corner.battery_end_pct == pytest.approx(60.0)
    assert corner.mode_m == {"medium": 1000.0}
    assert corner.empty_flat_out_m == 0


def test_the_allowance_running_out_and_an_empty_battery():
    deployed = tuple(min(4.0, 6.0 * d / 1000) for d in LAP.distance_m)  # 4 MJ at 667 m
    store = tuple(0.5 if d >= 700 else v for d, v in zip(LAP.distance_m, LAP.ers_store_pct,
                                                          strict=True))  # fmt: skip
    lap = replace(LAP, ers_deployed_mj=deployed, ers_store_pct=store)
    energy = energy_map(lap, MAP)
    assert energy.limit_reached_at_m == pytest.approx(665.0)
    [corner] = energy.corners
    assert corner.empty_flat_out_m == 300.0  # from 700 m to the line, flat out
    assert corner.battery_min_pct == 0.5


def test_overtake_mode_is_counted_in_metres():
    modes = tuple(ErsMode.OVERTAKE if 650 <= d < 750 else m for d, m in
                  zip(LAP.distance_m, LAP.ers_mode, strict=True))  # fmt: skip
    [corner] = energy_map(replace(LAP, ers_mode=modes), MAP).corners
    assert corner.mode_m == {"medium": 900.0, "overtake": 100.0}


def test_no_battery_data_no_map_and_a_time_trial_has_nothing_to_say():
    assert energy_map(replace(LAP, ers_store_pct=None), MAP) is None
    full = tuple(100.0 for _ in LAP.distance_m)
    zero = tuple(0.0 for _ in LAP.distance_m)
    trial = replace(LAP, ers_store_pct=full, ers_deployed_mj=zero, ers_harvested_mj=zero)
    assert not energy_map(trial, MAP).simulated


def test_silverstone_qualifying_spends_the_whole_allowance_before_the_line():
    traces = list(traces_from_recording(SAMPLE))
    lap = next(t for t in traces if t.context.is_player)
    energy = energy_map(lap, track_map(lap, traces))
    assert energy.deployed_mj == pytest.approx(4.0, abs=0.01)
    assert 5600 < energy.limit_reached_at_m < 5890  # into Club, the last corner
    spent = {c.corner.label: c.deployed_mj for c in energy.corners}
    assert sum(spent.values()) == pytest.approx(energy.deployed_mj, abs=0.02)
    modes = {mode for c in energy.corners for mode in c.mode_m}
    assert modes == {"hotlap", "overtake"}
