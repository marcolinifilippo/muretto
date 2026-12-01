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


# ------------------------------------------------------------------------- rules

from muretto.coach import energy as e  # noqa: E402


def test_the_rules_on_one_lap():
    store = tuple(0.5 if d >= 700 else v for d, v in zip(LAP.distance_m, LAP.ers_store_pct,
                                                          strict=True))  # fmt: skip
    modes = tuple(ErsMode.OVERTAKE if 400 <= d < 500 else m for d, m in
                  zip(LAP.distance_m, LAP.ers_mode, strict=True))  # fmt: skip
    found = e.issues(energy_map(replace(LAP, ers_store_pct=store, ers_mode=modes), MAP),
                     flying=False)  # fmt: skip
    kinds = {issue.kind: issue for issue in found}
    assert kinds[e.EMPTY_BATTERY].data == {"metres": 300.0}
    # 400-500 m is braking: overtake mode there spends energy for nothing.
    assert kinds[e.OVERTAKE_OFF_THROTTLE].data == {"metres": 100.0}
    assert kinds[e.EMPTY_BATTERY].corner == "1"


def test_a_flying_lap_ending_with_energy_unspent():
    # 1.2 MJ of 4 spent, 60% left in the battery: 2.4 MJ could still have been used.
    [issue] = e.issues(energy_map(LAP, MAP), flying=True)
    assert issue.kind == e.UNSPENT and issue.corner is None
    assert issue.data == {"unspent_mj": 2.4, "battery_pct": 60.0}
    assert not e.issues(energy_map(LAP, MAP), flying=False)


def test_a_race_draining_the_battery_lap_after_lap():
    energy = energy_map(LAP, MAP)  # -20 points this lap, 60% left
    [issue] = e.issues(energy, flying=False, balances=(-10.0, -15.0))
    assert issue.kind == e.DRAINING
    assert issue.data == {"loss_pct_per_lap": 15.0, "laps_to_empty": 4.0}
    assert not e.issues(energy, flying=False, balances=(-10.0, 2.0))


def test_less_energy_is_a_cause_out_of_the_corner():
    from muretto.coach.analysis import review
    from muretto.coach.compare import LESS_ENERGY, Reference
    from muretto.coach.summary import summarize

    # Slower out of the corner, having spent 0.3 MJ less in its tract than the reference.
    slower = replace(LAP, ers_deployed_mj=tuple(0.9 * d / 1000 for d in LAP.distance_m),
                     context=replace(LAP.context, lap=4))  # fmt: skip
    slower = _slower_exit(slower)
    result = review(slower, [], reference=Reference.of(LAP, MAP), corners=MAP)
    # Another cause comes first when there is one: less energy is added at the end.
    assert result.corners[0].causes[-1] == LESS_ENERGY
    summary = summarize(result, now=0.0)
    lines = [line for line in summary.text.splitlines() if line.startswith("Energy")]
    assert lines and "MJ deployed" in lines[0]


def _slower_exit(trace):
    from itertools import pairwise

    pairs = zip(trace.distance_m, trace.speed_kph, strict=True)
    speeds = [v - 15.0 if 620 <= d < 800 else v for d, v in pairs]
    times = [0.0]
    for a, b in pairwise(speeds):
        times.append(times[-1] + trace.step_m / ((a + b) / 2 / 3.6))
    return replace(trace, speed_kph=tuple(speeds), time_s=tuple(times))
