from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import PitStatus, Priority, RaceState, ResultStatus
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import penalties

LAP_S = 90.0
CLEAN = {
    "penalties_s": 0,
    "warnings": 0,
    "unserved_drive_through": 0,
    "unserved_stop_go": 0,
    "front_left_wing_damage_pct": 0.0,
    "front_right_wing_damage_pct": 0.0,
    "rear_wing_damage_pct": 0.0,
    "floor_damage_pct": 0.0,
    "engine_damage_pct": 10.0,
    "gearbox_damage_pct": 10.0,
    "pit_stops": 0,
}


def car(t: float, lap: int = 12, total: int = 27, **fields) -> RaceState:
    state = sample_race_state(total_laps=total)
    player = replace(state.player, current_lap=lap, **(CLEAN | fields))
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + t,
        player=player,
        cars=tuple(player if c.is_player else c for c in state.cars),
    )


def run(*states: RaceState) -> list[tuple[str, dict, Priority]]:
    engine = StrategyEngine(penalties.RULES, penalties.SPECS)
    found = []
    for state in states:
        found.extend(engine.on_state(state))
    return [(e.type, dict(e.data), e.priority) for e in found]


# ----------------------------------------------------------------------- penalties


def test_a_time_penalty():
    assert run(car(0), car(1, penalties_s=5), car(2, penalties_s=5), car(500, penalties_s=10)) == [
        ("penalty.time", {"seconds": 5, "total_s": 5}, Priority.HIGH),
        ("penalty.time", {"seconds": 5, "total_s": 10}, Priority.HIGH),
    ]


def test_a_served_penalty_is_not_news():
    assert run(car(0, penalties_s=5), car(1, penalties_s=0)) == []


def test_warnings_from_the_second():
    said = run(car(0), car(1, warnings=1), car(100, warnings=2), car(200, warnings=3))
    assert [(kind, data) for kind, data, _ in said] == [
        ("penalty.warnings", {"count": 2}),
        ("penalty.warnings", {"count": 3}),
    ]


def test_warnings_in_a_burst_are_said_once():
    said = run(car(0, warnings=1), car(1, warnings=2), car(2, warnings=3), car(3, warnings=4))
    assert [data for _, data, _ in said] == [{"count": 2}]


def test_drive_through_and_stop_go_with_reminders():
    said = run(
        car(0, lap=10),
        car(10, lap=10, unserved_drive_through=1),
        car(LAP_S, lap=11, unserved_drive_through=1),  # within the 150 s
        car(2 * LAP_S, lap=12, unserved_drive_through=1),
        car(2 * LAP_S + 10, lap=12, unserved_drive_through=0, unserved_stop_go=1),
        car(3 * LAP_S, lap=13, unserved_stop_go=1),
    )
    assert [kind for kind, _, _ in said] == [
        "penalty.drive_through",
        "penalty.drive_through_due",
        "penalty.stop_go",
        "penalty.stop_go_due",
    ]


def test_no_reminder_in_the_pit_lane():
    said = run(
        car(0, lap=10, unserved_drive_through=1),
        car(LAP_S, lap=11, unserved_drive_through=1, pit_status=PitStatus.PITTING),
    )
    assert said == []


def test_missing_counters_say_nothing():
    nothing = {key: None for key in CLEAN}
    assert run(car(0, **nothing), car(1, **(nothing | {"penalties_s": 5}))) == []
    assert run(car(0), car(1, **nothing)) == []


def test_nothing_after_retiring():
    assert run(car(0), car(1, penalties_s=5, result_status=ResultStatus.RETIRED)) == []


# -------------------------------------------------------------------------- damage


def test_front_wing_damage_then_a_box_call():
    said = run(
        car(0),
        car(1, front_left_wing_damage_pct=30.0),
        car(2, front_left_wing_damage_pct=35.0),
        car(3, front_left_wing_damage_pct=35.0, front_right_wing_damage_pct=55.0),
    )
    assert said == [
        ("damage.wing", {"wing": "front", "damage_pct": 30}, Priority.NORMAL),
        ("damage.wing_box", {"wing": "front", "damage_pct": 55}, Priority.HIGH),
    ]


def test_heavy_wing_damage_near_the_end_is_no_box_call():
    said = run(car(0, lap=25), car(1, lap=25, rear_wing_damage_pct=60.0))
    assert said == [("damage.wing", {"wing": "rear", "damage_pct": 60}, Priority.HIGH)]


def test_a_new_wing_resets_the_thresholds():
    said = run(
        car(0),
        car(1, front_left_wing_damage_pct=30.0),
        car(200, front_left_wing_damage_pct=0.0, pit_stops=1),
        car(300, front_left_wing_damage_pct=28.0, pit_stops=1),
    )
    assert [data for _, data, _ in said] == [
        {"wing": "front", "damage_pct": 30},
        {"wing": "front", "damage_pct": 28},
    ]


def test_floor_engine_and_gearbox():
    said = run(
        car(0),
        car(1, floor_damage_pct=26.0, engine_damage_pct=72.0, gearbox_damage_pct=90.0),
    )
    assert said == [  # most urgent first
        ("damage.gearbox", {"damage_pct": 90}, Priority.HIGH),  # only the highest threshold
        ("damage.floor", {"damage_pct": 26}, Priority.NORMAL),
        ("damage.engine", {"damage_pct": 72}, Priority.NORMAL),
    ]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({"engine_damage_pct": 72.0}, {"engine_damage_pct": 74.0}),  # already above at the start
        ({"floor_damage_pct": None}, {"floor_damage_pct": 40.0}),  # unknown before
        ({}, {"front_left_wing_damage_pct": 20.0}),  # below the threshold
    ],
)
def test_no_damage_call(before, after):
    assert run(car(0, **before), car(1, **after)) == []
