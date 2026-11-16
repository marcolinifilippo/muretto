from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import GameEvent, GameEventType, PitStatus, RaceState, SafetyCarStatus
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import gaps

# In the sample race the player (Hamilton, index 5) is sixth, Russell (index 4) is
# fifth and Antonelli (index 6) seventh.
AHEAD, PLAYER, BEHIND = 4, 5, 6
LAP_S = 90.0


def lap_start(
    lap: int,
    ahead_s: float | None = 2.0,
    behind_s: float | None = 2.0,
    *,
    cars: dict[int, dict] | None = None,
    safety_car: SafetyCarStatus = SafetyCarStatus.NONE,
) -> RaceState:
    """The sample race as the player crosses the line to begin ``lap``."""
    state = sample_race_state()
    changes = {index: dict(fields) for index, fields in (cars or {}).items()}
    changes.setdefault(PLAYER, {})["gap_to_ahead_ms"] = _ms(ahead_s)
    changes.setdefault(BEHIND, {})["gap_to_ahead_ms"] = _ms(behind_s)
    new_cars = []
    for car in state.cars:
        car = replace(car, **({"current_lap": lap} | changes.get(car.index, {})))
        new_cars.append(car)
    player = next(car for car in new_cars if car.is_player)
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + lap * LAP_S,
        session=replace(state.session, safety_car=safety_car),
        player=player,
        cars=tuple(sorted(new_cars, key=lambda car: car.position or 99)),
    )


def _ms(seconds: float | None) -> int | None:
    return None if seconds is None else round(seconds * 1000)


def run(*states: RaceState) -> list:
    """Feed lap starts (and one mid-lap state after each) to an engine with the gap rules.

    A lap with nothing to say comes first, so the first state given is a lap start too.
    """
    engine = StrategyEngine(gaps.RULES, gaps.SPECS)
    first = states[0]
    before = lap_start(first.player.current_lap - 1, 9.0, 9.0)
    engine.on_state(replace(before, timestamp=first.timestamp - LAP_S))
    found = []
    for state in states:
        found.extend(engine.on_state(state))
        found.extend(engine.on_state(replace(state, timestamp=state.timestamp + 30)))
    return found


def said(events) -> list[tuple[str, dict]]:
    return [(event.type, dict(event.data)) for event in events]


def laps_with(ahead: list[float | None], behind: list[float | None], first: int = 2, **kw):
    return [
        lap_start(first + n, a, b, **kw) for n, (a, b) in enumerate(zip(ahead, behind, strict=True))
    ]


# ---------------------------------------------------------------------- close gaps


def test_a_car_coming_within_a_second_is_said_once():
    states = laps_with([1.6, 1.3, 0.8, 0.7, 0.9], [2.0] * 5)
    assert said(run(*states)) == [("gap.ahead_close", {"driver": "Russell", "gap_s": 0.8})]


def test_the_car_behind_within_a_second():
    events = run(*laps_with([3.0, 3.0], [1.5, 0.9]))
    assert said(events) == [("gap.behind_close", {"driver": "Antonelli", "gap_s": 0.9})]
    assert events[0].dedupe_key == "gap.behind_close:6"


def test_close_from_the_first_lap_line_on():
    assert said(run(lap_start(2, 0.5, 0.6))) == [
        ("gap.ahead_close", {"driver": "Russell", "gap_s": 0.5}),
        ("gap.behind_close", {"driver": "Antonelli", "gap_s": 0.6}),
    ]
    assert run(lap_start(1, 0.5, 0.6)) == []  # on the grid


def test_a_gap_that_rounds_to_one_second_is_not_close():
    assert run(lap_start(3, 0.96, 3.0)) == []


def test_side_by_side_is_not_a_gap_to_tell():
    assert run(lap_start(3, 0.04, 3.0)) == []


def test_a_different_car_within_a_second_is_new():
    first = lap_start(3, 0.8, 3.0)
    # Antonelli has passed both Russell and the player: now he is the car ahead.
    swapped = lap_start(4, 0.7, 3.0, cars={AHEAD: {"position": 7}, BEHIND: {"position": 5}})
    found = said(run(first, swapped))
    assert [(kind, data["driver"]) for kind, data in found] == [
        ("gap.ahead_close", "Russell"),
        ("gap.ahead_close", "Antonelli"),
    ]


@pytest.mark.parametrize(
    "kw",
    [
        {"safety_car": SafetyCarStatus.FULL},
        {"safety_car": SafetyCarStatus.VIRTUAL},
        {"cars": {PLAYER: {"pit_status": PitStatus.PITTING}}},
        {"cars": {AHEAD: {"pit_status": PitStatus.IN_PIT_AREA}}},
    ],
)
def test_nothing_under_safety_car_or_in_the_pits(kw):
    events = run(lap_start(3, 0.5, 5.0, **kw))
    assert [e for e in events if e.type == "gap.ahead_close"] == []


def test_missing_gaps_say_nothing():
    assert run(lap_start(3, None, None)) == []


def test_a_hidden_name_is_replaced_by_the_team():
    hidden = {AHEAD: {"driver_name": "Player"}, BEHIND: {"driver_name": "Player"}}
    found = said(run(lap_start(3, 0.5, 0.5, cars=hidden)))
    assert [data["driver"] for _, data in found] == ["Mercedes", "Mercedes"]


def test_names_in_capitals_are_written_normally():
    names = {AHEAD: {"driver_name": "HÜLKENBERG"}, BEHIND: {"driver_name": "D'AMBROSIO"}}
    found = said(run(lap_start(3, 0.5, 0.5, cars=names)))
    assert [data["driver"] for _, data in found] == ["Hülkenberg", "D'Ambrosio"]


def test_no_name_and_no_team_says_nothing():
    anonymous = {AHEAD: {"driver_name": None, "team": None}}
    assert said(run(lap_start(3, 0.5, 3.0, cars=anonymous))) == []


# -------------------------------------------------------------------------- trends


def test_catching_the_car_ahead():
    events = run(*laps_with([3.0, 2.7, 2.4, 2.1], [5.0] * 4))
    assert said(events) == [
        ("gap.ahead_closing", {"driver": "Russell", "gap_s": 2.1, "rate_s": 0.3})
    ]
    assert events[0].lap == 5


def test_the_other_three_trends():
    events = run(*laps_with([2.0, 2.4, 2.6, 3.0], [4.0, 3.5, 3.0, 2.5]))
    assert said(events) == [  # most urgent first
        ("gap.behind_closing", {"driver": "Antonelli", "gap_s": 2.5, "rate_s": 0.5}),
        ("gap.ahead_pulling_away", {"driver": "Russell", "gap_s": 3.0, "rate_s": 0.3}),
    ]
    assert said(run(*laps_with([5.0] * 4, [2.0, 2.4, 2.8, 3.2]))) == [
        ("gap.behind_dropping", {"driver": "Antonelli", "gap_s": 3.2, "rate_s": 0.4})
    ]


@pytest.mark.parametrize(
    "ahead",
    [
        [3.0, 2.5, 2.7, 2.3],  # one lap went the other way by 0.2
        [3.0, 2.9, 2.8, 2.6],  # only 0.4 over three laps
        [1.9, 1.6, 1.2, 0.9],  # now within a second: that is "close", said elsewhere
        [12.0, 11.0, 10.0, 9.0],  # too far to matter
    ],
)
def test_no_trend(ahead):
    events = run(*laps_with(ahead, [5.0] * 4))
    assert [e for e in events if e.type in ("gap.ahead_closing", "gap.ahead_pulling_away")] == []


@pytest.mark.parametrize(
    "cars",
    [
        {AHEAD: {"position": 7}, BEHIND: {"position": 5}},  # another car is ahead now
        {AHEAD: {"pit_stops": 1}},  # the car ahead stopped in between
        {PLAYER: {"pit_stops": 1}},  # the player stopped in between
    ],
)
def test_no_trend_when_the_car_changes_or_someone_stops(cars):
    states = [*laps_with([3.0, 2.7, 2.4], [5.0] * 3), lap_start(5, 2.1, 5.0, cars=cars)]
    assert [e for e in run(*states) if e.type == "gap.ahead_closing"] == []


def test_no_trend_with_a_lap_missing_or_a_safety_car_in_the_window():
    states = laps_with([3.3, 3.0, 2.7, 2.4, 2.1], [5.0] * 5)
    assert said(run(*states[:2], *states[3:])) == []  # lap 4 never seen
    states[1] = lap_start(3, 3.0, 5.0, safety_car=SafetyCarStatus.VIRTUAL)
    assert said(run(*states[1:])) == []


def test_no_trend_that_starts_on_the_grid():
    assert run(*laps_with([3.0, 2.7, 2.4, 2.1], [5.0] * 4, first=1)) == []


def test_a_trend_is_not_repeated_every_lap():
    events = run(*laps_with([3.6, 3.3, 3.0, 2.7, 2.4, 2.1], [5.0] * 6))
    assert [(e.type, e.lap) for e in events] == [("gap.ahead_closing", 5)]


# ----------------------------------------------------------------------- overtakes


def overtake(overtaker: int, overtaken: int, t: float = 10.0) -> GameEvent:
    return GameEvent(
        type=GameEventType.OVERTAKE,
        timestamp=SAMPLE_TIMESTAMP + t,
        car_index=overtaker,
        data={"overtaken_car_index": overtaken},
    )


def on_event(event: GameEvent, state: RaceState | None = None) -> list:
    engine = StrategyEngine(gaps.RULES, gaps.SPECS)
    engine.on_state(state or sample_race_state())
    return engine.on_game_event(event)


def test_overtakes_made_and_lost():
    (made,) = on_event(overtake(PLAYER, AHEAD))
    assert (made.type, dict(made.data)) == ("overtake.made", {"driver": "Russell", "position": 5})
    assert made.timestamp == SAMPLE_TIMESTAMP + 10.0
    assert said(on_event(overtake(BEHIND, PLAYER))) == [
        ("overtake.lost", {"driver": "Antonelli", "position": 7})
    ]


def test_the_position_is_right_also_when_the_state_already_shows_the_swap():
    swapped = lap_start(5, cars={AHEAD: {"position": 6}, PLAYER: {"position": 5}})
    assert said(on_event(overtake(PLAYER, AHEAD), swapped)) == [
        ("overtake.made", {"driver": "Russell", "position": 5})
    ]


@pytest.mark.parametrize(
    ("event", "cars"),
    [
        (overtake(AHEAD, 3), {}),  # not about the player
        (overtake(PLAYER, AHEAD), {AHEAD: {"pit_status": PitStatus.PITTING}}),
        (overtake(BEHIND, PLAYER), {PLAYER: {"pit_status": PitStatus.IN_PIT_AREA}}),
        (overtake(PLAYER, 18), {18: {"current_lap": 11}}),  # lapping a backmarker
        (overtake(PLAYER, 99), {}),  # unknown car
        (overtake(PLAYER, AHEAD), {AHEAD: {"position": None}}),
    ],
)
def test_overtakes_that_are_not_said(event, cars):
    assert on_event(event, lap_start(12, cars=cars)) == []


def test_an_overtake_without_the_other_car_says_nothing():
    event = GameEvent(type=GameEventType.OVERTAKE, timestamp=1.0, car_index=PLAYER, data={})
    assert on_event(event) == []


def test_other_game_events_are_ignored():
    event = GameEvent(type=GameEventType.COLLISION, timestamp=1.0, car_index=PLAYER, data={})
    assert on_event(event) == []


def _pit_then_track(gap_s: float):
    """An engine that saw the player in the pit lane, then back on track ``gap_s`` later."""
    engine = StrategyEngine(gaps.RULES, gaps.SPECS)
    base = lap_start(12, cars={PLAYER: {"pit_status": PitStatus.IN_PIT_AREA}})
    engine.on_state(base)
    after = lap_start(12)
    engine.on_state(replace(after, timestamp=base.timestamp + gap_s))
    return engine, base.timestamp + gap_s


def test_no_overtake_call_just_after_the_pit_lane():
    engine, now = _pit_then_track(5.0)
    event = overtake(BEHIND, PLAYER)
    event = replace(event, timestamp=now)
    assert engine.on_game_event(event) == []


def test_overtakes_are_said_again_once_the_pit_stop_is_over():
    engine, now = _pit_then_track(40.0)
    event = replace(overtake(BEHIND, PLAYER), timestamp=now)
    assert [e.type for e in engine.on_game_event(event)] == ["overtake.lost"]
