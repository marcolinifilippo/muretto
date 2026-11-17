from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    ForecastSample,
    GameEvent,
    GameEventType,
    PitStatus,
    Priority,
    RaceState,
    SessionType,
    Weather,
)
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import session, weather
from muretto.strategy.rules.pace import lap_time_text

PLAYER = 5
QUALI = SessionType.QUALIFYING


def quali(
    t: float,
    *,
    lap: int = 1,
    best: int | None = None,
    position: int = 8,
    distance: float = 1000.0,
    speed: float = 300.0,
    time_left: float = 600.0,
    kind: SessionType = QUALI,
    cars: dict[int, dict] | None = None,
    **player_fields,
) -> RaceState:
    state = sample_race_state()
    others = {c.index: {"best_lap_ms": 90_000 + c.index * 100, "lap_distance_m": 3000.0}
              for c in state.cars}  # fmt: skip
    for index, fields in (cars or {}).items():
        others[index] |= fields
    new_cars = []
    for car in state.cars:
        fields = others[car.index] | {"current_lap": lap}
        if car.index == PLAYER:
            fields |= {"best_lap_ms": best, "position": position, "lap_distance_m": distance,
                       "speed_kph": speed} | player_fields  # fmt: skip
        new_cars.append(replace(car, **fields))
    player = next(c for c in new_cars if c.is_player)
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + t,
        session=replace(state.session, session_type=kind, total_laps=None, time_left_s=time_left),
        player=player,
        cars=tuple(new_cars),
    )


def run(*steps: RaceState | GameEvent, rules=session) -> list[tuple[str, dict, Priority]]:
    engine = StrategyEngine(rules.RULES, rules.SPECS)
    found = []
    for step in steps:
        if isinstance(step, GameEvent):
            found.extend(engine.on_game_event(step))
        else:
            found.extend(engine.on_state(step))
    return [(e.type, dict(e.data), e.priority) for e in found]


def test_lap_time_with_thousandths():
    assert lap_time_text(89_905, digits=3) == "1:29.905"
    assert lap_time_text(60_000, digits=3) == "1:00.000"
    assert lap_time_text(89_905) == "1:29.9"


# --------------------------------------------------------------------- best lap


def test_a_personal_best_with_position_and_gap():
    said = run(quali(0), quali(1, best=90_870, position=6))
    # The fastest of the others is 1:30.000 (car 0): 0.870 behind.
    assert said == [
        ("session.personal_best", {"lap_time": "1:30.870", "position": 6, "gap_s": 0.87},
         Priority.NORMAL),
    ]  # fmt: skip


def test_the_fastest():
    assert run(quali(0, best=90_870), quali(1, best=89_905, position=1)) == [
        ("session.fastest", {"lap_time": "1:29.905"}, Priority.NORMAL)
    ]


def test_a_slower_lap_or_the_same_best_says_nothing():
    assert run(quali(0, best=90_500), quali(1, best=90_500), quali(2, best=None)) == []


def test_in_practice_too_but_not_in_the_race():
    assert run(
        quali(0, kind=SessionType.PRACTICE), quali(1, best=95_000, kind=SessionType.PRACTICE)
    )
    assert run(quali(0, kind=SessionType.RACE), quali(1, best=95_000, kind=SessionType.RACE)) == []


# ----------------------------------------------------------------- invalidated


def penalty(kind: str | None, car: int = PLAYER) -> GameEvent:
    return GameEvent(type=GameEventType.PENALTY_ISSUED, timestamp=SAMPLE_TIMESTAMP + 5,
                     car_index=car, data={"penalty": kind})  # fmt: skip


@pytest.mark.parametrize(
    "kind",
    ["lap_invalidated", "this_and_next_lap_invalidated", "this_and_previous_lap_invalidated"],
)
def test_lap_invalidated(kind):
    assert run(quali(0), penalty(kind)) == [("session.lap_invalidated", {}, Priority.HIGH)]


@pytest.mark.parametrize(
    "event", [penalty("warning"), penalty(None), penalty("lap_invalidated", 3)]
)
def test_not_an_invalidated_lap_of_the_player(event):
    assert run(quali(0), event) == []


# ---------------------------------------------------------------------- traffic


def test_traffic_as_the_first_timed_lap_begins():
    # 300 km/h is 83 m/s: a car 250 m ahead is 3.0 s away.
    near = {7: {"lap_distance_m": 270.0}}
    said = run(quali(0, distance=-40.0, cars=near), quali(1, distance=20.0, cars=near))
    assert said == [("session.traffic", {"driver": "Alonso", "gap_s": 3.0}, Priority.NORMAL)]


def test_traffic_on_the_far_side_of_the_line():
    # On a 5793 m track the car ahead reads 5893 m, that is 100 m into its next lap;
    # we are at 1 m: 99 m ahead, 1.2 s at 300 km/h.
    near = {7: {"lap_distance_m": 5893.0}}
    said = run(quali(0, distance=-80.0, cars=near), quali(1, distance=1.0, cars=near))
    assert [data["gap_s"] for _, data, _ in said] == [1.2]


@pytest.mark.parametrize(
    ("before", "after", "fields"),
    [
        ({"distance": -40.0}, {"distance": 20.0}, {"cars": {7: {"lap_distance_m": 450.0}}}),  # 5 s
        ({"distance": -40.0}, {"distance": 20.0},
         {"cars": {7: {"lap_distance_m": 200.0, "pit_status": PitStatus.PITTING}}}),
        ({"distance": -40.0}, {"distance": 20.0, "speed": 150.0},
         {"cars": {7: {"lap_distance_m": 200.0}}}),  # not pushing
        ({"distance": 100.0}, {"distance": 120.0}, {"cars": {7: {"lap_distance_m": 200.0}}}),
        # The same spot on the track (a queue at the pit exit): 0.0 s is not traffic.
        ({"distance": -40.0}, {"distance": 20.0}, {"cars": {7: {"lap_distance_m": 20.0}}}),
        ({"distance": -40.0}, {"distance": 20.0}, {"cars": {7: {"lap_distance_m": 35.0}}}),
    ],
)  # fmt: skip
def test_no_traffic(before, after, fields):
    assert run(quali(0, **before, **fields), quali(1, **after, **fields)) == []


def test_traffic_at_the_line_only_after_a_lap_from_the_pits():
    near = {7: {"lap_distance_m": 200.0}}
    out_lap = [quali(t, lap=2, distance=d, cars=near, pit_status=PitStatus.PITTING)
               for t, d in ((0, 3000.0), (1, 3100.0))]  # fmt: skip
    start = quali(2, lap=3, distance=10.0, cars=near)
    assert [kind for kind, _, _ in run(*out_lap, start)] == ["session.traffic"]
    # After a lap on track it may be a cool-down lap: nothing.
    flying = [
        quali(0, lap=2, distance=3000.0, cars=near),
        quali(2, lap=3, distance=10.0, cars=near),
    ]
    assert run(*flying) == []


# ------------------------------------------------------------------------ clock


def test_three_minutes_left():
    said = run(quali(0, time_left=200.0), quali(1, time_left=181.0), quali(2, time_left=179.0),
               quali(3, time_left=170.0))  # fmt: skip
    assert said == [("session.minutes_left", {"minutes": 3}, Priority.NORMAL)]
    assert run(quali(0, time_left=None), quali(1, time_left=170.0)) == []


# ---------------------------------------------------------------------- weather


def test_rain_is_told_in_qualifying_within_the_clock():
    rain = (ForecastSample(minutes_ahead=5, weather=Weather.LIGHT_RAIN),)

    def with_forecast(t: float, time_left: float) -> RaceState:
        state = quali(t, time_left=time_left)
        return replace(state, session=replace(state.session, forecast=rain,
                                               weather_now=Weather.OVERCAST))  # fmt: skip

    assert [k for k, _, _ in run(with_forecast(0, 600.0), rules=weather)] == ["weather.rain_soon"]
    # Four minutes left: the rain in five comes after the flag.
    assert run(with_forecast(0, 240.0), rules=weather) == []
