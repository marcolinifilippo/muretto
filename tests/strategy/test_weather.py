from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    ForecastSample,
    GameEvent,
    GameEventType,
    PitStatus,
    RaceState,
    Stint,
    VisualCompound,
    Weather,
)
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import weather
from muretto.strategy.rules.weather import rain_level

SOFT, MEDIUM, INTER, WET = (VisualCompound.SOFT, VisualCompound.MEDIUM,
                            VisualCompound.INTERMEDIATE, VisualCompound.WET)  # fmt: skip
PLAYER = 5
LAP_S = 90.0


def at(t: float, now: Weather, forecast: dict[int, Weather | None] | None = None, lap: int = 12):
    state = sample_race_state()
    samples = tuple(
        ForecastSample(minutes_ahead=minutes, weather=w) for minutes, w in (forecast or {}).items()
    )
    player = replace(state.player, current_lap=lap)
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + t,
        session=replace(state.session, weather_now=now, forecast=samples),
        player=player,
        cars=tuple(player if car.is_player else car for car in state.cars),
    )


def engine(started: bool = True) -> StrategyEngine:
    e = StrategyEngine(weather.RULES, weather.SPECS)
    if started:
        e.on_game_event(GameEvent(type=GameEventType.LIGHTS_OUT, timestamp=SAMPLE_TIMESTAMP))
    return e


def said(events) -> list[tuple[str, dict]]:
    return [(event.type, dict(event.data)) for event in events]


def feed(e: StrategyEngine, *states: RaceState) -> list[tuple[str, dict]]:
    found = []
    for state in states:
        found.extend(said(e.on_state(state)))
    return found


DRY, LIGHT, HEAVY = Weather.LIGHT_CLOUD, Weather.LIGHT_RAIN, Weather.HEAVY_RAIN


def test_rain_level():
    assert [rain_level(w) for w in (None, Weather.CLEAR, Weather.OVERCAST, LIGHT, HEAVY,
                                    Weather.STORM)] == [None, 0, 0, 1, 2, 2]  # fmt: skip


# ------------------------------------------------------------------------ forecast


def test_rain_soon_once_in_ten_minutes():
    e = engine()
    e.on_state(at(0, DRY))  # a state before, so no rain change is seen
    found = feed(e, at(1, DRY, {5: DRY, 10: LIGHT}), at(60, DRY, {5: LIGHT}),
                 at(602, DRY, {5: LIGHT}))  # fmt: skip
    assert found == [("weather.rain_soon", {"minutes": 10}), ("weather.rain_soon", {"minutes": 5})]


def test_no_rain_soon_when_too_far_or_after_the_finish():
    assert feed(engine(), at(0, DRY, {5: DRY, 15: LIGHT})) == []
    # Lap 27 of 27: about a minute and a half left.
    assert feed(engine(), at(0, DRY, {5: LIGHT}, lap=27)) == []


def test_no_forecast_calls_before_the_start_or_on_the_first_lap():
    assert feed(engine(started=False), at(0, DRY, {5: LIGHT})) == []
    assert feed(engine(), at(0, DRY, {5: LIGHT}, lap=1)) == []


def test_dry_soon():
    forecast = {5: LIGHT, 10: Weather.OVERCAST, 15: Weather.OVERCAST, 20: DRY, 30: LIGHT}
    assert feed(engine(), at(0, LIGHT, forecast)) == [("weather.dry_soon", {"minutes": 10})]


@pytest.mark.parametrize(
    "forecast",
    [
        {5: LIGHT, 10: DRY, 20: LIGHT},  # a break, then rain again within 15 minutes
        {5: LIGHT, 10: DRY, 15: None},  # unknown after it: not sure
        {5: LIGHT, 10: LIGHT, 15: DRY},  # dry too far
    ],
)
def test_no_dry_soon(forecast):
    assert feed(engine(), at(0, HEAVY, forecast)) == []


# -------------------------------------------------------------------- rain changes


def test_rain_starting_getting_heavier_lighter_and_stopping():
    found = feed(engine(), at(0, DRY), at(1, LIGHT), at(200, HEAVY), at(400, LIGHT),
                 at(600, DRY), at(601, Weather.CLEAR))  # fmt: skip
    assert [kind for kind, _ in found] == [
        "weather.rain_started",
        "weather.rain_heavier",
        "weather.rain_lighter",
        "weather.rain_stopped",
    ]


def test_rain_changes_need_both_readings():
    assert feed(engine(), at(0, None), at(1, LIGHT), at(2, None)) == []  # type: ignore[arg-type]


# ----------------------------------------------------------------------- crossover


def field(lap: int, player: tuple, others: list[tuple]) -> RaceState:
    """``player`` and each of ``others`` is (compound, last lap in seconds, stint start lap)."""
    state = sample_race_state()
    rows = iter(others)
    cars = []
    for car in state.cars:
        row = player if car.index == PLAYER else next(rows, None)
        if row is None:
            fields = {"compound_visual": None, "last_lap_ms": None}
        else:
            compound, last_s, start = row
            fields = {
                "compound_visual": compound,
                "last_lap_ms": None if last_s is None else round(last_s * 1000),
                "stints": (Stint(compound_visual=compound, start_lap=start),),
            }
        cars.append(replace(car, current_lap=lap, **fields))
    me = next(car for car in cars if car.is_player)
    return replace(state, timestamp=SAMPLE_TIMESTAMP + lap * LAP_S, player=me, cars=tuple(cars))


def crossover(lap: int, player: tuple, others: list[tuple]) -> list[tuple[str, dict]]:
    e = StrategyEngine(weather.RULES, weather.SPECS)
    before = field(lap - 1, player, others)
    e.on_state(before)
    return [x for x in feed(e, field(lap, player, others)) if x[0].startswith("tyre.")]


def test_the_cars_on_inters_are_faster():
    others = [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 95.0, 8), (INTER, 96.0, 8), (WET, 97.0, 8)]
    assert crossover(12, (MEDIUM, 101.0, 1), others) == [
        ("tyre.crossover_wet", {"compound": "intermediate", "gain_s": 4.0})
    ]


def test_the_cars_on_slicks_are_faster():
    others = [(INTER, 95.0, 5)] * 4 + [(SOFT, 91.0, 10), (MEDIUM, 92.0, 10), (MEDIUM, 92.5, 9)]
    assert crossover(14, (INTER, 95.5, 5), others) == [
        ("tyre.crossover_dry", {"compound": "medium", "gain_s": 3.0})
    ]


def test_with_few_cars_on_the_player_tyres_the_player_is_the_reference():
    others = [(INTER, 95.0, 8)] * 6 + [(MEDIUM, 90.0, 1)]
    assert crossover(12, (MEDIUM, 99.0, 1), others) == [
        ("tyre.crossover_wet", {"compound": "intermediate", "gain_s": 4.0})
    ]


@pytest.mark.parametrize(
    ("lap", "player", "others"),
    [
        (12, (MEDIUM, 100.0, 1), [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 95.0, 8)]),  # one car only
        (12, (MEDIUM, 100.0, 1), [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 99.2, 8)] * 2),  # 0.8 s
        # the cars on inters just stopped: their last lap is an in or out lap
        (12, (MEDIUM, 100.0, 1), [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 80.0, 11)] * 3),
        (12, (MEDIUM, 100.0, 11), [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 95.0, 8)] * 3),  # player too
        (2, (MEDIUM, 100.0, 1), [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 95.0, 1)] * 3),  # lap 1 time
        (12, (MEDIUM, None, 1), [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 95.0, 8)] * 3),  # no time
        (12, (None, 100.0, 1), [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 95.0, 8)] * 3),  # no compound
    ],
)
def test_no_crossover(lap, player, others):
    assert crossover(lap, player, others) == []


def test_no_crossover_from_cars_in_the_pit_lane():
    others = [(MEDIUM, 100.0, 1)] * 5 + [(INTER, 95.0, 8)] * 3
    state = field(12, (MEDIUM, 100.0, 1), others)
    cars = tuple(
        replace(car, pit_status=PitStatus.PITTING) if car.compound_visual is INTER else car
        for car in state.cars
    )
    e = StrategyEngine(weather.RULES, weather.SPECS)
    e.on_state(field(11, (MEDIUM, 100.0, 1), others))
    assert [x for x in said(e.on_state(replace(state, cars=cars))) if x[0].startswith("tyre")] == []
