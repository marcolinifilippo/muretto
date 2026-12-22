import pytest

from muretto.core.types import SafetyCarStatus, VisualCompound
from muretto.strategy import pitmodel
from muretto.strategy.pitloss import pit_loss_s
from muretto.strategy.pitmodel import best_by_stops, plans, stint_cost_s, wear_rates

SOFT, MEDIUM, HARD = VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD


def test_wear_rates_follow_the_ratios():
    rates = wear_rates(SOFT, 10.0)
    assert rates[SOFT] == pytest.approx(10.0)
    assert rates[MEDIUM] == pytest.approx(10.0 / 1.45)
    assert rates[HARD] == pytest.approx(10.0 / 1.45 * 0.72)
    assert wear_rates(VisualCompound.INTERMEDIATE, 5.0) == {}
    assert wear_rates(MEDIUM, 0.0) == {}


def test_stint_cost():
    # 10 laps of hard from new at 4 points a lap: 10 * 0.40 + 0.018 * 10 * 20 (average wear).
    assert stint_cost_s(10, HARD, 0.0, 4.0) == pytest.approx(4.0 + 3.6)


def test_every_plan_keeps_the_tyres_within_the_limit_and_uses_two_compounds():
    rates = wear_rates(MEDIUM, 4.0)
    found = plans(30, MEDIUM, 10.0, rates, 20.0)
    assert found
    for plan in found:
        assert plan.finish_wear_pct <= pitmodel.WEAR_LIMIT_PCT
        assert len({MEDIUM, *(stop.compound for stop in plan.stops)} & set(pitmodel.DRY)) >= 2
        laps = [stop.after_laps for stop in plan.stops]
        assert laps == sorted(laps) and all(0 < n < 30 for n in laps)
    assert [p.time_s for p in found] == sorted(p.time_s for p in found)


def test_no_stop_needs_the_second_compound_already_used_or_no_rule():
    rates = wear_rates(MEDIUM, 2.0)
    assert 0 not in best_by_stops(plans(10, MEDIUM, 20.0, rates, 20.0))
    assert 0 in best_by_stops(plans(10, MEDIUM, 20.0, rates, 20.0, used=(SOFT,)))
    assert 0 in best_by_stops(plans(10, MEDIUM, 20.0, rates, 20.0, compound_rule=False))


def test_cheap_stops_and_hungry_tyres_mean_more_stops():
    rates = wear_rates(SOFT, 12.0)
    cheap = plans(30, SOFT, 0.0, rates, 5.0)
    dear = plans(30, SOFT, 0.0, rates, 40.0)
    assert len(cheap[0].stops) >= len(dear[0].stops)
    # 30 laps at these rates cannot be done on one set of hards after a short soft stint.
    assert all(len(plan.stops) >= 1 for plan in dear)


def test_the_real_softs_at_silverstone():
    # Start of lap 5 of 13 (9 laps left), front left at 44 percent, about 11.7 points
    # a lap on softs: box at the end of lap 6 for mediums. Filippo boxed after lap 5.
    best = plans(9, SOFT, 44.0, wear_rates(SOFT, 11.7), pit_loss_s(7))[0]
    assert [(s.after_laps, s.compound) for s in best.stops] == [(2, MEDIUM)]


def test_nothing_to_plan():
    assert plans(0, MEDIUM, 10.0, wear_rates(MEDIUM, 3.0), 20.0) == []
    assert plans(10, MEDIUM, 10.0, {}, 20.0) == []
    assert plans(10, MEDIUM, 80.0, wear_rates(MEDIUM, 3.0), 20.0, max_stops=0) == []


def test_best_by_stops():
    found = plans(20, MEDIUM, 10.0, wear_rates(MEDIUM, 4.0), 20.0)
    best = best_by_stops(found)
    for stops, plan in best.items():
        assert plan == min((p for p in found if len(p.stops) == stops), key=lambda p: p.time_s)


def test_pit_loss():
    assert pit_loss_s(7) == round(20.93 * 0.85, 2)
    # Neutralised: a share of the green loss, estimated from our own recordings.
    assert pit_loss_s(7, SafetyCarStatus.FULL) == round(20.93 * 0.85 * 0.85, 2)
    assert pit_loss_s(7, SafetyCarStatus.VIRTUAL) == round(20.93 * 0.85 * 0.75, 2)
    assert pit_loss_s(None) == round(21.5 * 0.85, 2)
    assert pit_loss_s(999) == round(21.5 * 0.85, 2)
