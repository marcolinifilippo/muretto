from dataclasses import replace

from muretto.core.testing import sample_lap_trace
from muretto.engineer.losses import worst_corners


def lap(number, *, player=True, valid=True, **options):
    trace = sample_lap_trace(lap=number, **options)
    context = replace(
        trace.context, is_player=player, valid=valid, pit_lane=False, lap_time_ms=90_000 + number
    )
    return replace(trace, context=context)


def test_a_corner_braked_too_early_on_some_laps_costs_the_average_gap_to_the_best():
    laps = [lap(1), lap(2, brake_at_m=330.0), lap(3, brake_at_m=330.0)]
    found = worst_corners(laps)
    assert len(found) == 1
    assert found[0].label == "1" and found[0].laps == 3
    assert 0.05 < found[0].loss_s < 0.5


def test_one_lap_or_identical_laps_have_nothing_to_tell():
    assert worst_corners([lap(1)]) == ()
    assert worst_corners([lap(1), lap(2), lap(3)]) == ()
    assert worst_corners([]) == ()


def test_other_cars_and_invalid_laps_are_not_counted():
    laps = [lap(1), lap(2, brake_at_m=330.0, player=False), lap(3, brake_at_m=330.0, valid=False)]
    assert worst_corners(laps) == ()


def test_the_worst_come_first_and_at_most_count_are_returned():
    laps = [lap(1), lap(2, brake_at_m=300.0), lap(3, brake_at_m=330.0)]
    found = worst_corners(laps, count=1)
    assert len(found) == 1
