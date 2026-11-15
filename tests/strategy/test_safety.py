from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    GameEvent,
    GameEventType,
    PitStatus,
    Priority,
    RaceState,
    SafetyCarStatus,
    Stint,
    VisualCompound,
    Wheels,
)
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import safety

FULL, VIRTUAL, NONE = SafetyCarStatus.FULL, SafetyCarStatus.VIRTUAL, SafetyCarStatus.NONE
MEDIUM, HARD, INTER = VisualCompound.MEDIUM, VisualCompound.HARD, VisualCompound.INTERMEDIATE


def race(
    t: float = 0.0,
    sc: SafetyCarStatus = NONE,
    *,
    lap: int = 12,
    wear: float = 30.0,
    stints: tuple[tuple[VisualCompound, int], ...] = ((MEDIUM, 1),),
    **player_fields,
) -> RaceState:
    """Lap ``lap`` of 27, the player on one set of mediums with ``wear`` at the worst."""
    state = sample_race_state()
    player = replace(
        state.player,
        current_lap=lap,
        wear_pct=Wheels(wear, wear - 2, wear - 4, wear - 3),
        stints=tuple(Stint(compound_visual=c, start_lap=s) for c, s in stints),
        **player_fields,
    )
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + t,
        session=replace(state.session, safety_car=sc),
        player=player,
        cars=tuple(player if car.is_player else car for car in state.cars),
    )


def sc_event(status, phase, t: float = 1.0) -> GameEvent:
    return GameEvent(
        type=GameEventType.SAFETY_CAR,
        timestamp=SAMPLE_TIMESTAMP + t,
        data={"status": status, "phase": phase},
    )


def run(first: RaceState, *steps: RaceState | GameEvent) -> list[tuple[str, Priority]]:
    engine = StrategyEngine(safety.RULES, safety.SPECS)
    engine.on_state(first)
    found = []
    for step in steps:
        if isinstance(step, GameEvent):
            found.extend(engine.on_game_event(step))
        else:
            found.extend(engine.on_state(step))
    return [(event.type, event.priority) for event in found]


def test_safety_car_deployed_with_a_box_call():
    assert run(race(), sc_event(FULL, "deployed")) == [
        ("sc.deployed", Priority.CRITICAL),
        ("sc.box", Priority.HIGH),
    ]


def test_the_state_change_is_a_backup_and_is_not_said_twice():
    said = run(race(), race(t=1, sc=FULL), sc_event(FULL, "deployed", t=2))
    assert said == [("sc.deployed", Priority.CRITICAL), ("sc.box", Priority.HIGH)]


def test_ending_and_green_flag():
    said = run(
        race(sc=FULL),
        sc_event(FULL, "returning", t=100),
        sc_event(FULL, "returned", t=180),
        sc_event(FULL, "resume_race", t=180),
        race(t=181),
    )
    assert said == [("sc.ending", Priority.HIGH), ("sc.green", Priority.HIGH)]


def test_virtual_safety_car():
    said = run(race(), sc_event(VIRTUAL, "deployed"), sc_event(VIRTUAL, "returning", t=60))
    assert said == [
        ("vsc.deployed", Priority.CRITICAL),
        ("vsc.box", Priority.HIGH),  # the required stop is still due
        ("vsc.ending", Priority.HIGH),
    ]


def test_under_vsc_moderately_worn_tyres_after_the_stop_are_not_worth_it():
    stopped = ((MEDIUM, 1), (HARD, 6))
    assert run(race(stints=stopped), sc_event(VIRTUAL, "deployed")) == [
        ("vsc.deployed", Priority.CRITICAL)
    ]
    # Behind the full safety car the same tyres are worth changing.
    assert ("sc.box", Priority.HIGH) in run(race(stints=stopped), sc_event(FULL, "deployed"))


@pytest.mark.parametrize(
    "event",
    [
        sc_event(NONE, "resume_race"),  # what the game sends at the start of sessions
        sc_event(SafetyCarStatus.FORMATION, "deployed"),
        sc_event(None, "deployed"),
    ],
)
def test_not_a_safety_car(event):
    assert run(race(), event) == []


def test_red_flag():
    red = GameEvent(type=GameEventType.RED_FLAG, timestamp=SAMPLE_TIMESTAMP + 1)
    assert run(race(), red) == [("race.red_flag", Priority.CRITICAL)]


@pytest.mark.parametrize(
    "state",
    [
        race(lap=26),  # two laps to go
        race(stints=((MEDIUM, 1), (HARD, 11))),  # stopped at the end of the last lap
        race(pit_status=PitStatus.PITTING),
        race(wear=10.0, stints=((MEDIUM, 1), (HARD, 6))),  # fresh enough, stop made
        race(wear=10.0, stints=((INTER, 1),)),  # wet race: no stop required
        race(wear=10.0, stints=()),  # stints unknown
    ],
)
def test_no_box_call(state):
    assert run(state, sc_event(FULL, "deployed")) == [("sc.deployed", Priority.CRITICAL)]


def test_stop_pending():
    assert safety.stop_pending(race())
    assert not safety.stop_pending(race(stints=((MEDIUM, 1), (HARD, 8))))
    assert not safety.stop_pending(race(stints=((INTER, 1),)))
    assert not safety.stop_pending(race(stints=()))
    # Two sets of the same compound: the rule wants two different compounds.
    assert safety.stop_pending(race(stints=((MEDIUM, 1), (MEDIUM, 9))))
