from dataclasses import replace

from muretto.core.testing import sample_race_state
from muretto.core.types import VisualCompound
from muretto.strategy.pitmodel import Plan, Stop
from muretto.strategy.planning import PlanKeeper

SOFT, MEDIUM, HARD = VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD


def at(lap: int, stops: int = 0):
    state = sample_race_state(current_lap=lap)
    return replace(state, player=replace(state.player, pit_stops=stops))


def plan(time_s: float, *stops: tuple[int, VisualCompound]) -> Plan:
    return Plan(tuple(Stop(after, compound) for after, compound in stops), time_s, 50.0)


def choose(keeper, lap, found, *, estimate=False, wing=False, stops=0):
    return keeper.choose(at(lap, stops), found, estimate=estimate, wing=wing)


def test_the_first_plan_is_committed_and_said_once():
    keeper = PlanKeeper()
    found = [plan(100.0, (5, MEDIUM)), plan(103.0, (6, MEDIUM))]
    assert choose(keeper, 10, found) == found
    change = keeper.take_change()
    assert change is not None and change.reason is None
    assert keeper.take_change() is None


def test_a_slightly_quicker_plan_does_not_change_the_plan():
    keeper = PlanKeeper()
    choose(keeper, 10, [plan(100.0, (5, MEDIUM)), plan(101.0, (3, MEDIUM))])
    keeper.take_change()
    # Next lap the quickest stops two laps earlier, but only 1 s quicker: the plan stays.
    found = [plan(200.0, (3, MEDIUM)), plan(201.0, (4, MEDIUM))]  # stop at the end of lap 12 / 14
    # lap 11: the committed stop (end of lap 14) is "4 laps from now" = (4, MEDIUM)
    chosen = choose(keeper, 11, found)
    assert chosen[0] is found[1]
    assert keeper.take_change() is None


def test_a_clearly_quicker_plan_wins_and_says_it_is_faster():
    keeper = PlanKeeper()
    choose(keeper, 10, [plan(100.0, (5, MEDIUM))])
    keeper.take_change()
    # Well beyond the settling laps: 3 s quicker with another tyre.
    found = [plan(300.0, (4, HARD)), plan(303.0, (1, MEDIUM))]  # the stop due this lap
    chosen = choose(keeper, 14, found)
    assert chosen[0] is found[0]
    change = keeper.take_change()
    assert change is not None and change.reason == "faster" and change.gain_s == 3.0


def test_just_after_a_commit_the_bar_is_twice_as_high():
    keeper = PlanKeeper()
    choose(keeper, 10, [plan(100.0, (5, MEDIUM))])
    keeper.take_change()
    found = [plan(100.0, (4, HARD)), plan(103.0, (4, MEDIUM))]  # 3 s: enough later, not now
    assert choose(keeper, 11, found)[0] is found[1]


def test_a_plan_that_no_longer_works_is_replaced_and_the_reason_is_the_tyres():
    keeper = PlanKeeper()
    choose(keeper, 10, [plan(100.0, (5, MEDIUM))])
    keeper.take_change()
    # The committed one-stop plan is gone from the list: the tyres would not last.
    found = [plan(120.0, (2, MEDIUM), (8, SOFT)), plan(125.0, (3, MEDIUM), (9, SOFT))]
    choose(keeper, 11, found)
    change = keeper.take_change()
    assert change is not None and change.reason == "tyres"


def test_a_small_forced_move_is_followed_without_saying_anything():
    keeper = PlanKeeper()
    choose(keeper, 10, [plan(100.0, (5, MEDIUM))])  # stop at the end of lap 14
    keeper.take_change()
    found = [plan(100.0, (3, MEDIUM))]  # now the end of lap 13: one lap earlier
    choose(keeper, 11, found)
    assert keeper.take_change() is None


def test_a_damaged_wing_is_the_reason_when_the_plan_changes_for_it():
    keeper = PlanKeeper()
    choose(keeper, 10, [plan(100.0, (8, MEDIUM))])
    keeper.take_change()
    choose(keeper, 11, [plan(110.0, (1, HARD))], wing=True)
    change = keeper.take_change()
    assert change is not None and change.reason == "wing"


def test_the_guess_becomes_the_measured_plan_without_a_reason():
    keeper = PlanKeeper()
    choose(keeper, 3, [plan(100.0, (5, MEDIUM))], estimate=True)
    keeper.take_change()
    choose(keeper, 4, [plan(100.0, (3, HARD))], estimate=False)
    change = keeper.take_change()
    assert change is not None and change.reason is None  # said as the plan, not a change


def test_a_new_stint_starts_from_scratch():
    keeper = PlanKeeper()
    choose(keeper, 10, [plan(100.0, (5, MEDIUM))])
    keeper.take_change()
    found = [plan(50.0, (9, HARD))]
    assert choose(keeper, 20, found, stops=1) == found
    change = keeper.take_change()
    assert change is not None and change.reason is None


def test_without_plans_nothing_is_committed():
    keeper = PlanKeeper()
    assert choose(keeper, 10, []) == []
    assert keeper.take_change() is None
