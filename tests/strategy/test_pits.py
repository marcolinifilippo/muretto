from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    ForecastSample,
    LapRecord,
    PitStatus,
    Priority,
    RaceState,
    SafetyCarStatus,
    Stint,
    VisualCompound,
    Weather,
    Wheels,
)
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.pitloss import pit_loss_s
from muretto.strategy.planning import keeper
from muretto.strategy.rules import pits

SOFT, MEDIUM, HARD = VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD
PLAYER, AHEAD, BEHIND = 5, 4, 6
LAP_S = 90.0
MONZA = 11


def race(
    lap: int,
    rate: float = 4.0,
    *,
    total: int = 27,
    compound: VisualCompound = MEDIUM,
    stint_start: int = 1,
    used: tuple[VisualCompound, ...] = (),
    weather: Weather = Weather.LIGHT_CLOUD,
    sc: SafetyCarStatus = SafetyCarStatus.NONE,
    t: float | None = None,
    gaps_behind_s: tuple[float, ...] | None = None,
    cars: dict[int, dict] | None = None,
    **player_fields,
) -> RaceState:
    """The player starting ``lap`` on a set that wears ``rate`` points a lap since
    ``stint_start``. ``gaps_behind_s`` are the gaps of the cars behind to the player."""
    state = sample_race_state(total_laps=total)
    laps_on_set = lap - stint_start
    history = tuple(
        LapRecord(lap=n, wear_pct=_wear(rate * (n - stint_start + 1)), compound_visual=compound)
        for n in range(stint_start, lap)
    )
    stints = (
        *(Stint(compound_visual=c, start_lap=1) for c in used),
        Stint(compound_visual=compound, start_lap=stint_start),
    )
    changes = {index: dict(fields) for index, fields in (cars or {}).items()}
    if gaps_behind_s is not None:  # the cars not listed are far behind
        for n, index in enumerate(range(PLAYER + 1, 20)):
            gap = gaps_behind_s[n] if n < len(gaps_behind_s) else 100.0 + n
            changes.setdefault(index, {})["gap_to_leader_ms"] = 9_000 + round(gap * 1000)
    new_cars = []
    for car in state.cars:
        fields = {"current_lap": lap} | changes.get(car.index, {})
        if car.index == PLAYER:
            fields |= {
                "compound_visual": compound,
                "wear_pct": _wear(rate * laps_on_set),
                "stints": stints,
                "pit_stops": len(used),
            } | player_fields
        new_cars.append(replace(car, **fields))
    player = next(car for car in new_cars if car.is_player)
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + (t if t is not None else lap * LAP_S),
        session=replace(state.session, track_id=MONZA, weather_now=weather, safety_car=sc),
        player=player,
        cars=tuple(sorted(new_cars, key=lambda car: car.position or 99)),
        lap_history=history,
    )


def _wear(value: float) -> Wheels:
    return Wheels(value, value - 1, value - 2, value - 1.5)


def run(*states: RaceState) -> list:
    """Each state starts a lap; the engine sees the lap before the first one."""
    engine = StrategyEngine(pits.RULES, pits.SPECS)
    first = states[0]
    # The lap before, with no lap history: no plan can be made from it.
    before = replace(first.player, current_lap=first.player.current_lap - 1)
    engine.on_state(
        replace(first, timestamp=first.timestamp - LAP_S, player=before, lap_history=())
    )
    found = []
    for state in states:
        found.extend(engine.on_state(state))
    return found


def said(events) -> list[tuple[int | None, str, dict]]:
    return [(event.lap, event.type, dict(event.data)) for event in events]


# --------------------------------------------------------------------------- plan


def test_the_plan_is_said_when_the_wear_can_first_be_measured():
    # Laps 1-3 of the stint give the first rate at the start of lap 4.
    events = [e for e in run(race(3), race(4), race(5)) if e.type.startswith("pit.plan")]
    # Lap 3 has only an estimate; lap 4 has the measured rate and confirms it.
    assert events[0].type.startswith("pit.plan_estimate")
    assert len(events) == 2
    event = events[1]
    assert event.lap == 4 and event.priority is Priority.NORMAL
    best, _ = pits.plan_for(race(4))
    assert event.type == ("pit.plan_one_vs" if len(best.stops) == 1 else "pit.plan_two_vs")
    assert event.data["lap"] == 4 + best.stops[0].after_laps - 1
    assert event.data["compound"] == str(best.stops[0].compound)


def test_the_plan_is_said_again_when_it_changes():
    # The measured wear jumps from 4 to 7 points a lap: from one stop to two.
    first = race(4, rate=4.0)
    changed = race(5, rate=7.0)
    one, _ = pits.plan_for(first)
    two, _ = pits.plan_for(changed)
    assert (len(one.stops), len(two.stops)) == (1, 2)
    keeper.reset()  # the two calls above were not the race
    events = [e for e in run(first, changed) if e.type.startswith("pit.plan")]
    # (whether the other plan is mentioned depends on how close it is)
    kinds = [e.type.removesuffix("_vs") for e in events]
    # ...and when it changes the engineer says why, just before the new plan.
    assert kinds == ["pit.plan_one", "pit.plan_why", "pit.plan_two"]
    assert events[1].data["why"] in ("tyres", "faster")


def test_no_stop_plan_once_the_second_compound_is_used():
    # 8 laps to go on hards that will last: no stop.
    state = race(20, rate=2.0, compound=HARD, stint_start=14, used=(MEDIUM,))
    (event,) = [e for e in run(state) if e.type.startswith("pit.plan")]
    assert event.type == "pit.plan_none_vs"
    assert event.data["alt_stops"] == 1 and event.data["gain_s"] >= 1.0


@pytest.mark.parametrize(
    "state",
    [
        race(4, compound=VisualCompound.INTERMEDIATE),
        race(4, sc=SafetyCarStatus.VIRTUAL),
        race(4, pit_status=PitStatus.PITTING),
        race(4, wear_pct=None),
        race(27),  # last lap
    ],
)
def test_no_plan(state):
    assert [e for e in run(state) if e.type.startswith("pit.")] == []


# ------------------------------------------------------------------------- window


def stop_in(laps: int, gaps_behind_s: tuple[float, ...] = ()) -> RaceState:
    """A state whose best plan stops after ``laps`` laps (searched, not guessed)."""
    for lap in range(4, 27):
        state = race(lap, gaps_behind_s=gaps_behind_s)
        found = pits.plan_for(state)
        if found and found[0].stops and found[0].stops[0].after_laps == laps:
            return state
    raise AssertionError(f"no lap with the stop {laps} laps away")


def test_the_window_opens_then_box_this_lap():
    window = stop_in(3)
    (opened,) = [e for e in run(window) if e.type == "pit.window_open"]
    assert opened.data["lap"] == window.player.current_lap + 2
    box = stop_in(1)
    events = [e for e in run(box) if e.type.startswith(("pit.box", "pit.exit"))]
    assert [(e.type, e.data["position"]) for e in events] == [("pit.box_now_rejoin", 6)]
    assert events[0].priority is Priority.HIGH


def test_box_call_with_traffic_at_the_exit():
    loss = pit_loss_s(MONZA)
    # Three cars behind within the pit loss, the third 1 s short of it.
    box = stop_in(1, gaps_behind_s=(2.0, 5.0, loss - 1.0, loss + 6.0))
    found = said(e for e in run(box) if e.type.startswith(("pit.box", "pit.exit")))
    assert [kind for _, kind, _ in found] == ["pit.box_now_rejoin", "pit.exit_traffic"]
    assert found[0][2]["position"] == 9
    assert found[1][2] == {"driver": "Sainz"}  # the third car behind, now just ahead


def test_rejoin():
    state = race(10, gaps_behind_s=(2.0, 5.0, 30.0))
    position, car, gap = pits.rejoin(state, 20.0)
    assert (position, car.driver_name, gap) == (8, "Alonso", 15.0)
    assert pits.rejoin(race(10, gaps_behind_s=(25.0,)), 20.0) == (6, None, 0.0)
    unknown = race(10, cars={BEHIND: {"gap_to_leader_ms": None}})
    assert pits.rejoin(unknown, 20.0) is None


# ------------------------------------------------------------------------- rivals


def rival_stops(index: int, *, rate_laps: int = 10, **kw) -> list:
    before = race(12, stint_start=12 - rate_laps, t=1000.0, **kw)
    after = race(12, stint_start=12 - rate_laps, t=1001.0,
                 cars={index: {"pit_status": PitStatus.PITTING}}, **kw)  # fmt: skip
    engine = StrategyEngine(pits.RULES, pits.SPECS)
    engine.on_state(before)
    return said(e for e in engine.on_state(after) if e.type.startswith(("pit.under", "pit.rival")))


def test_the_car_behind_stops_undercut_risk():
    assert rival_stops(BEHIND) == [(12, "pit.undercut_risk", {"driver": "Antonelli"})]


def test_the_car_ahead_stops():
    assert rival_stops(AHEAD) == [(12, "pit.rival_ahead_pitted", {"driver": "Russell"})]


@pytest.mark.parametrize(
    "kw",
    [
        {"rate_laps": 3},  # our tyres are fresh
        {"sc": SafetyCarStatus.FULL},  # everybody stops under the safety car
        {"cars": {BEHIND: {"gap_to_ahead_ms": 6_000}}},  # too far to undercut
    ],
)
def test_no_rival_call(kw):
    cars = kw.pop("cars", {})
    before = race(12, stint_start=12 - kw.pop("rate_laps", 10), t=1000.0, cars=cars, **kw)
    after_cars = {i: dict(f) for i, f in cars.items()}
    after_cars.setdefault(BEHIND, {})["pit_status"] = PitStatus.PITTING
    start = before.player.stints[-1].start_lap
    after_cars_state = race(12, stint_start=start, cars=after_cars, **kw).cars
    after = replace(before, timestamp=before.timestamp + 1, cars=after_cars_state)
    engine = StrategyEngine(pits.RULES, pits.SPECS)
    engine.on_state(before)
    assert [e for e in engine.on_state(after) if e.type == "pit.undercut_risk"] == []


def test_an_estimate_is_said_before_the_wear_can_be_measured():
    events = [e for e in run(race(3)) if e.type.startswith("pit.")]
    assert [e.type for e in events] == ["pit.plan_estimate"]
    assert events[0].data["lap"] >= 3


def test_rain_on_slicks_suggests_intermediates_and_no_dry_plan():
    events = [e for e in run(race(4, weather=Weather.LIGHT_RAIN)) if e.type.startswith("pit.")]
    assert [e.type for e in events] == ["pit.plan_inters"]


def test_forecast_rain_replaces_the_dry_plan():
    state = race(4)
    session = replace(
        state.session,
        forecast=(ForecastSample(minutes_ahead=6, weather=Weather.LIGHT_RAIN),),
    )
    events = [e for e in run(replace(state, session=session)) if e.type.startswith("pit.")]
    assert [e.type for e in events] == ["pit.plan_rain"]
    assert events[0].data == {"minutes": 6}


def test_a_wing_to_change_makes_a_stop_at_the_end_of_this_lap():
    state = race(4)
    hurt = replace(state.player, front_left_wing_damage_pct=70.0)
    state = replace(state, player=hurt, cars=tuple(hurt if c.is_player else c for c in state.cars))
    best, _ = pits.plan_for(state)
    assert best.stops and best.stops[0].after_laps == 1
    events = [e for e in run(state) if e.type.startswith("pit.plan")]
    assert events and events[0].data["lap"] == state.player.current_lap


def test_a_light_wing_damage_changes_nothing():
    state = race(4)
    hurt = replace(state.player, front_left_wing_damage_pct=20.0)
    state = replace(state, player=hurt, cars=tuple(hurt if c.is_player else c for c in state.cars))
    assert pits.plan_for(state)[0] == pits.plan_for(race(4))[0]


# ------------------------------------------------------------------ short races


@pytest.mark.parametrize(("total", "lap"), [(3, 2), (5, 3), (5, 4), (10, 4), (10, 6)])
def test_a_short_race_on_one_compound_needs_no_stop(total, lap):
    # Two different compounds are not required in a short race: no stop, no box call.
    state = race(lap, rate=2.0, total=total)
    best, _ = pits.plan_for(state)
    assert best.stops == ()
    keeper.reset()
    events = run(state)
    assert not [e for e in events if e.type in ("pit.box_now", "pit.box_now_rejoin")]
    assert not [e for e in events if e.type in ("pit.window_open", "pit.exit_traffic")]
    plans = [e for e in events if e.type.startswith("pit.plan")]
    assert plans and all(
        e.type.startswith(("pit.plan_none", "pit.plan_estimate_none")) for e in plans
    )


def test_a_short_race_still_stops_when_the_tyres_would_not_last():
    # 10 laps at 8 points a lap: the set cannot reach the flag, the wear limit still counts.
    best, _ = pits.plan_for(race(4, rate=8.0, total=10))
    assert len(best.stops) == 1


def test_the_compound_rule_holds_just_above_a_short_race():
    best, _ = pits.plan_for(race(4, rate=2.0, total=11))
    assert len(best.stops) == 1


def test_a_stop_due_this_lap_is_not_announced_as_a_plan_too():
    # Worn right down: the plan is "box now", which the box call says by itself.
    state = race(12, rate=6.0)
    best, _ = pits.plan_for(state)
    assert best.stops and best.stops[0].after_laps == 1
    keeper.reset()
    events = run(state)
    assert any(e.type.startswith("pit.box_now") for e in events)
    assert not [e for e in events if e.type.startswith("pit.plan")]
