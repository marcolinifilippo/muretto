"""No burst of warnings: the per-lap limit holds whatever happens at once.

"Fatto quando" of area 2: the limit is respected even with a safety car and rain
together. CRITICAL events are never held back.
"""

import random
from collections import Counter
from dataclasses import replace

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    ForecastSample,
    GameEvent,
    GameEventType,
    Priority,
    RaceState,
    SafetyCarStatus,
    Weather,
    Wheels,
)
from muretto.strategy import rules
from muretto.strategy.config import StrategyConfig
from muretto.strategy.engine import StrategyEngine
from tests.strategy.timeline import SimRun, feed, recording_inputs

LIMIT = StrategyConfig().max_events_per_lap
PLAYER, AHEAD, BEHIND = 5, 4, 6


def non_critical_per_lap(events) -> Counter:
    return Counter(e.lap for e in events if e.priority is not Priority.CRITICAL)


def engine() -> StrategyEngine:
    return StrategyEngine(rules.all_rules(), rules.all_specs())


def test_the_reference_races_respect_the_limit():
    sim = SimRun()
    assert max(non_critical_per_lap(sim.events).values()) <= LIMIT
    real = feed(engine(), recording_inputs())
    assert max(non_critical_per_lap(real).values()) <= LIMIT


def chaos(base: RaceState, t: float, lap: int, **session_fields) -> RaceState:
    """The player in every kind of trouble at once."""
    player = replace(
        base.player,
        current_lap=lap,
        gap_to_ahead_ms=500,
        fuel_remaining_laps=-1.5,
        wear_pct=Wheels(76.0, 70.0, 65.0, 66.0),
        warnings=3,
        penalties_s=5,
        front_left_wing_damage_pct=60.0,
        floor_damage_pct=30.0,
    )
    cars = []
    for car in base.cars:
        if car.is_player:
            car = player
        elif car.index == BEHIND:
            car = replace(car, gap_to_ahead_ms=400, current_lap=lap)
        else:
            car = replace(car, current_lap=lap)
        cars.append(car)
    return replace(
        base,
        timestamp=SAMPLE_TIMESTAMP + t,
        session=replace(base.session, **session_fields),
        player=player,
        cars=tuple(cars),
    )


def test_safety_car_and_rain_together():
    base = sample_race_state()
    e = engine()
    e.on_game_event(GameEvent(type=GameEventType.LIGHTS_OUT, timestamp=SAMPLE_TIMESTAMP))
    calm = replace(base, timestamp=SAMPLE_TIMESTAMP + 1)
    e.on_state(calm)
    rain = (ForecastSample(minutes_ahead=5, weather=Weather.HEAVY_RAIN),)
    storm = chaos(base, 90.0, 13, safety_car=SafetyCarStatus.FULL,
                  weather_now=Weather.LIGHT_RAIN, forecast=rain)  # fmt: skip
    found = e.on_state(storm)
    sc = GameEvent(type=GameEventType.SAFETY_CAR, timestamp=SAMPLE_TIMESTAMP + 91,
                   data={"status": SafetyCarStatus.FULL, "phase": "deployed"})  # fmt: skip
    found += e.on_game_event(sc)
    passed = GameEvent(type=GameEventType.OVERTAKE, timestamp=SAMPLE_TIMESTAMP + 92,
                       car_index=BEHIND, data={"overtaken_car_index": PLAYER})  # fmt: skip
    found += e.on_game_event(passed)
    for n in range(1, 30):  # the rest of the lap, with nothing new
        found += e.on_state(replace(storm, timestamp=storm.timestamp + 2 + n))
    kinds = {event.type for event in found}
    # Everything critical got through...
    assert {"sc.deployed", "tyre.at_limit"} <= kinds
    # ...and the rest stayed within the limit, the most urgent first.
    assert non_critical_per_lap(found)[13] == LIMIT
    assert e.stats.over_budget > 0
    kept = [event.priority for event in found if event.priority is not Priority.CRITICAL]
    assert Priority.LOW not in kept


def test_random_chaos_respects_the_limit():
    rng = random.Random(7)
    base = sample_race_state(total_laps=40)
    e = engine()
    found = e.on_game_event(GameEvent(type=GameEventType.LIGHTS_OUT, timestamp=SAMPLE_TIMESTAMP))
    t = 0.0
    weathers = list(Weather)
    statuses = [SafetyCarStatus.NONE] * 3 + [SafetyCarStatus.FULL, SafetyCarStatus.VIRTUAL]
    for lap in range(1, 41):
        for _ in range(20):
            t += 4.5
            player = replace(
                base.player,
                current_lap=lap,
                gap_to_ahead_ms=rng.choice([300, 800, 1500, 4000, None]),
                fuel_remaining_laps=rng.uniform(-2, 2),
                wear_pct=Wheels(*(rng.uniform(0, 90) for _ in range(4))),
                warnings=rng.randint(0, 6),
                penalties_s=rng.choice([0, 5, 10]),
                rear_wing_damage_pct=rng.uniform(0, 70),
                engine_damage_pct=rng.uniform(0, 95),
            )
            session = replace(
                base.session,
                weather_now=rng.choice(weathers),
                safety_car=rng.choice(statuses),
            )
            cars = tuple(player if c.is_player else replace(c, current_lap=lap) for c in base.cars)
            state = replace(base, timestamp=SAMPLE_TIMESTAMP + t, session=session,
                            player=player, cars=cars)  # fmt: skip
            found += e.on_state(state)
            if rng.random() < 0.3:
                event = GameEvent(
                    type=GameEventType.OVERTAKE,
                    timestamp=state.timestamp,
                    car_index=rng.choice([PLAYER, AHEAD, BEHIND]),
                    data={"overtaken_car_index": rng.choice([PLAYER, AHEAD])},
                )
                found += e.on_game_event(event)
    assert e.stats.rule_failures == 0
    assert e.stats.over_budget > 0  # the chaos did push against the limit
    assert max(non_critical_per_lap(found).values()) <= LIMIT
