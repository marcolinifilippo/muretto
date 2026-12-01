"""The first mistake behind a loss, followed until the lap is back on pace."""

from pathlib import Path

import pytest

from muretto.coach.analysis import review, track_map
from muretto.coach.compare import BRAKES_EARLY, LIFT, compare
from muretto.coach.corners import corner_map
from muretto.coach.lapfile import read_lap
from muretto.coach.rootcause import mistakes
from muretto.core.testing import sample_lap_trace

REFERENCE = sample_lap_trace()
MAP = corner_map([REFERENCE])
DATA = Path(__file__).parent / "data" / "spa"


def test_braking_early_is_one_mistake_worth_the_whole_loss():
    lap = sample_lap_trace(brake_at_m=380.0, lap=4)
    result = compare(lap, REFERENCE, MAP)
    [mistake] = mistakes(result)
    assert (mistake.corner, mistake.cause) == ("1", BRAKES_EARLY)
    assert mistake.start_m <= 380.0 <= mistake.end_m
    assert mistake.corners == ("1",)
    # The mistake costs what was lost until the speeds match again at the apex; the
    # made-up lap then accelerates 20 m earlier too and wins part of it back.
    assert mistake.end_m <= 520.0
    assert mistake.cost_s > result.lap_delta_s + 0.1


def test_a_lap_like_the_reference_has_no_mistake():
    assert mistakes(compare(sample_lap_trace(lap=4), REFERENCE, MAP)) == []


@pytest.fixture(scope="module")
def spa():
    laps = {n: read_lap(DATA / f"spa_lap{n}.mulap").trace for n in (1, 2, 4, 5)}
    corners = track_map(laps[5], list(laps.values()))
    results = {}
    for n, lap in laps.items():
        others = [other for k, other in laps.items() if k != n]
        results[n] = review(lap, others, corners=corners, order=("ideal",))
    return results


def test_spa_the_mistakes_add_up_to_the_lap(spa):
    # What the mistakes cost, less what the lap gains elsewhere, is about the lap's
    # delta. Not all of it: a lap a little slower everywhere (under 3 km/h) loses time
    # that is no mistake (0.15 s of 1.43 on lap 1).
    for result in spa.values():
        total = sum(m.cost_s for m in mistakes(result))
        assert result.lap_delta_s - 0.2 <= total <= result.lap_delta_s + 0.25
    total = sum(m.cost_s for m in mistakes(spa[5]))
    assert total == pytest.approx(spa[5].lap_delta_s, abs=0.1)


def test_spa_the_two_mistakes_on_purpose(spa):
    found = {m.corner: m for m in mistakes(spa[5])}
    assert found["1"].cause == BRAKES_EARLY and found["1"].cost_s > 0.5
    assert found["1"].start_m < 265.0  # braking before the corner's usual braking point
    assert found["2"].cause == LIFT and found["2"].cost_s > 0.45
    assert found["2"].corners == ("2",)


def test_spa_a_slow_pouhon_carries_on_to_the_next_corners(spa):
    first = mistakes(spa[5])[0]
    assert first.corner == "10" and first.min_speed_kph < -40
    assert first.corners[:3] == ("10", "11", "12-13")
    assert first.cost_s > 0.6


def test_spa_the_impact_of_each_mistake(spa):
    found = {m.corner: m for m in mistakes(spa[5])}
    assert found["10"].impact_at == "apex" and found["10"].impact_kph > 40
    assert found["1"].impact_at == "braking" and found["1"].impact_kph > 30
    assert found["2"].impact_at == "straight" and found["2"].impact_kph > 20
