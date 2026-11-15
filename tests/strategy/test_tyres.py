from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    LapRecord,
    PitStatus,
    Priority,
    RaceState,
    Stint,
    VisualCompound,
    Wheels,
)
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import tyres

LAP_S = 90.0


def wheels(fl: float, fr: float | None = None, rl: float | None = None, rr: float | None = None):
    """Front left first; the others a little lower unless given."""
    return Wheels(
        front_left=fl,
        front_right=fr if fr is not None else fl * 0.8,
        rear_left=rl if rl is not None else fl * 0.7,
        rear_right=rr if rr is not None else fl * 0.6,
    )


def tyred(
    lap: int,
    wear: float | None,
    history: tuple[float, ...] = (),
    *,
    stint_start: int = 1,
    total: int = 27,
    pit_stops: int = 0,
    t: float | None = None,
    **player_fields,
) -> RaceState:
    """The player starting ``lap`` with the front left at ``wear``; ``history`` is the
    front left wear at the end of the completed laps of the stint, oldest first."""
    state = sample_race_state(total_laps=total)
    records = tuple(
        LapRecord(lap=stint_start + n, wear_pct=wheels(w), compound_visual=VisualCompound.SOFT)
        for n, w in enumerate(history)
    )
    player = replace(
        state.player,
        current_lap=lap,
        wear_pct=player_fields.pop("wear_pct", None if wear is None else wheels(wear)),
        stints=(Stint(compound_visual=VisualCompound.SOFT, start_lap=stint_start),),
        pit_stops=pit_stops,
        **player_fields,
    )
    return replace(
        state,
        timestamp=SAMPLE_TIMESTAMP + (t if t is not None else lap * LAP_S),
        player=player,
        cars=tuple(player if car.is_player else car for car in state.cars),
        lap_history=records,
    )


def run(*states: RaceState) -> list:
    """Each state is a lap start: the engine first sees the lap before it."""
    engine = StrategyEngine(tyres.RULES, tyres.SPECS)
    first = states[0]
    engine.on_state(replace(first, timestamp=first.timestamp - LAP_S, player=replace(
        first.player, current_lap=first.player.current_lap - 1, wear_pct=None)))  # fmt: skip
    found = []
    for state in states:
        found.extend(engine.on_state(state))
    return found


def said(events) -> list[tuple[str, dict]]:
    return [(event.type, dict(event.data)) for event in events]


# --------------------------------------------------------------------- wear


def test_below_the_first_threshold_says_nothing():
    assert run(tyred(5, 39.0)) == []


def test_first_warning_without_a_rate_yet():
    (event,) = run(tyred(3, 41.0, (20.0,)))
    assert (event.type, dict(event.data)) == ("tyre.wear", {"wheel": "front_left", "wear_pct": 41})
    assert event.priority is Priority.LOW
    assert event.dedupe_key == "tyre.wear:0:40"


def test_the_tyres_make_it_to_the_end():
    # 2 points a lap, 5 laps to go from 42: about 52 at the end.
    (event,) = run(tyred(23, 42.0, (30.0, 32.0, 34.0, 36.0, 38.0, 40.0), stint_start=17))
    assert event.type == "tyre.wear_to_finish"
    assert dict(event.data) == {"wheel": "front_left", "wear_pct": 42, "finish_pct": 52}


def test_the_tyres_reach_the_limit_in_some_laps():
    # 3 points a lap from 61 with 20 laps to go: 75 in about 4 laps.
    (event,) = run(tyred(8, 61.0, (40.0, 43.0, 46.0, 49.0, 52.0, 55.0, 58.0)))
    assert event.type == "tyre.wear_limit_in"
    assert dict(event.data) == {"wheel": "front_left", "wear_pct": 61, "limit_pct": 75, "laps": 4}
    assert event.priority is Priority.NORMAL


def test_one_lap_from_the_limit_is_a_plain_warning():
    # The real softs at Silverstone: about 10 points a lap.
    (event,) = run(tyred(6, 64.0, (9.0, 20.0, 31.0, 44.0, 54.0), total=13))
    assert (event.type, event.data["wear_pct"]) == ("tyre.wear", 64)


def test_each_threshold_once_per_stint():
    events = run(
        tyred(3, 41.0, (20.0,)),
        tyred(4, 45.0, (20.0, 41.0)),
        tyred(5, 61.0, (20.0, 41.0, 45.0)),
        # a stop, new tyres, and the same threshold again
        tyred(15, 41.0, (10.0, 20.0, 30.0), stint_start=12, pit_stops=1),
    )
    assert [(e.lap, e.dedupe_key) for e in events] == [
        (3, "tyre.wear:0:40"),
        (5, "tyre.wear:0:60"),  # 12.5 points a lap: the limit is a lap away
        (15, "tyre.wear_limit_in:1:40"),
    ]


def test_joining_late_gives_only_the_highest_threshold():
    (event,) = run(tyred(10, 72.0))
    assert (event.lap, event.priority) == (10, Priority.HIGH)
    assert event.dedupe_key.endswith(":70")


def test_the_worst_wheel_is_named():
    (event,) = run(tyred(5, 30.0, wear_pct=wheels(30.0, 35.0, 52.0, 20.0)))
    assert dict(event.data) == {"wheel": "rear_left", "wear_pct": 52}


@pytest.mark.parametrize(
    "state",
    [
        tyred(5, None),
        tyred(5, 65.0, pit_status=PitStatus.PITTING),
    ],
)
def test_no_wear_warning_without_data_or_in_the_pits(state):
    assert run(state) == []


def test_only_at_the_line():
    engine = StrategyEngine(tyres.RULES, tyres.SPECS)
    engine.on_state(tyred(5, 30.0))
    assert engine.on_state(tyred(5, 45.0, t=5 * LAP_S + 30)) == []


def test_wear_rate():
    laps = [LapRecord(lap=n, wear_pct=wheels(w)) for n, w in enumerate((10.0, 12.0, 11.5, 15.0))]
    assert tyres.wear_rate(laps) == pytest.approx(2.75)  # (2 + 3.5) / 2, the drop is ignored
    assert tyres.wear_rate(laps[:2]) is None


# -------------------------------------------------------------------- limit


def test_at_the_limit_box():
    events = run(tyred(10, 76.0), tyred(11, 80.0))
    limit = [e for e in events if e.type == "tyre.at_limit"]
    assert said(limit) == [("tyre.at_limit", {"wear_pct": 76})]
    assert limit[0].priority is Priority.CRITICAL


def test_at_the_limit_near_the_end_bring_it_home():
    assert [e for e in run(tyred(25, 78.0)) if e.type == "tyre.at_limit"] == []  # 3 to go


# --------------------------------------------------------------- overheating


def surface(fl: float = 100.0, rr: float = 100.0) -> Wheels:
    return Wheels(front_left=fl, front_right=100.0, rear_left=100.0, rear_right=rr)


def lap_of(lap: int, temps: list[Wheels], **fields) -> list[RaceState]:
    """One state per temperature sample during ``lap``, then the start of the next lap."""
    states = [
        tyred(lap, 10.0, t=lap * LAP_S + n * 0.5, surface_temp_c=temp, **fields)
        for n, temp in enumerate(temps)
    ]
    return [*states, tyred(lap + 1, 10.0, t=(lap + 1) * LAP_S, surface_temp_c=surface())]


def overheat_run(states: list[RaceState]) -> list:
    engine = StrategyEngine(tyres.RULES, tyres.SPECS)
    found = []
    for state in states:
        found.extend(engine.on_state(state))
    return [e for e in found if e.type.startswith("tyre.overheating")]


def test_a_front_tyre_too_hot_for_part_of_the_lap():
    temps = [surface(fl=130.0)] * 10 + [surface()] * 90  # 10 percent
    (event,) = overheat_run(lap_of(3, temps))
    assert (event.type, dict(event.data)) == ("tyre.overheating_front", {"wheel": "front_left"})
    assert event.lap == 4


def test_a_rear_tyre_too_hot():
    temps = [surface(rr=126.0)] * 9 + [surface()] * 91
    assert said(overheat_run(lap_of(3, temps))) == [
        ("tyre.overheating_rear", {"wheel": "rear_right"})
    ]


@pytest.mark.parametrize(
    ("lap", "temps", "fields"),
    [
        (3, [surface(fl=130.0)] * 5 + [surface()] * 95, {}),  # only 5 percent
        (1, [surface(fl=130.0)] * 50 + [surface()] * 50, {}),  # the first lap
        (3, [surface(fl=130.0)] * 10, {}),  # too few states to judge
        (3, [surface(fl=130.0)] * 50 + [surface()] * 50, {"pit_status": PitStatus.PITTING}),
    ],
)
def test_no_overheating(lap, temps, fields):
    assert overheat_run(lap_of(lap, temps, **fields)) == []


def test_no_overheating_without_temperatures():
    states = [tyred(3, 10.0, t=3 * LAP_S + n) for n in range(100)] + [tyred(4, 10.0)]
    assert overheat_run(states) == []
