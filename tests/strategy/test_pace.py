from dataclasses import replace

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    LapRecord,
    PitStatus,
    SafetyCarStatus,
    Stint,
    VisualCompound,
    Wheels,
)
from muretto.strategy.engine import StrategyEngine
from muretto.strategy.rules import pace
from muretto.strategy.rules.pace import lap_time_text

LAP_S = 90.0
SOFT, MEDIUM = VisualCompound.SOFT, VisualCompound.MEDIUM


def lap(n: int, seconds: float, sectors: tuple[float, float, float] | None = None, wear=0.0):
    sectors = sectors or (seconds / 3,) * 3
    return LapRecord(
        lap=n,
        lap_time_ms=round(seconds * 1000),
        sector_times_ms=tuple(round(s * 1000) for s in sectors),
        wear_pct=Wheels(wear, wear, wear, wear),
    )


def run(
    laps: list[LapRecord],
    *,
    stints: tuple[int, ...] = (1,),
    sc_laps: tuple[int, ...] = (),
    pitting: bool = False,
) -> list[tuple[int | None, str, dict]]:
    """Feed the start of every lap from 1 to one after the last record."""
    base = sample_race_state()
    engine = StrategyEngine(pace.RULES, pace.SPECS)
    found = []
    stint_list = tuple(Stint(compound_visual=MEDIUM, start_lap=s) for s in stints)
    for current in range(1, len(laps) + 2):
        history = tuple(r for r in laps if r.lap < current)
        sc = SafetyCarStatus.FULL if current in sc_laps else SafetyCarStatus.NONE
        player = replace(base.player, current_lap=current, stints=stint_list)
        state = replace(
            base,
            timestamp=SAMPLE_TIMESTAMP + current * LAP_S,
            session=replace(base.session, safety_car=sc),
            player=player,
            cars=tuple(player if c.is_player else c for c in base.cars),
            lap_history=history,
        )
        found.extend(engine.on_state(state))
        if pitting and current == len(laps):  # in the pit lane during the last recorded lap
            mid = replace(state, timestamp=state.timestamp + 40, player=replace(
                player, pit_status=PitStatus.PITTING))  # fmt: skip
            found.extend(engine.on_state(mid))
    return [(e.lap, e.type, dict(e.data)) for e in found]


def test_lap_time_text():
    assert lap_time_text(91_844) == "1:31.8"
    assert lap_time_text(59_960) == "1:00.0"
    assert lap_time_text(125_049) == "2:05.0"


def test_a_personal_best():
    said = run([lap(1, 95.5), lap(2, 92.2), lap(3, 92.4), lap(4, 91.8)])
    assert said == [(5, "pace.personal_best", {"lap_time": "1:31.8"})]


def test_a_slower_lap_and_where():
    # Lap 4 loses 1.0 s to lap 2, 0.6 of it in the first sector.
    said = run([lap(1, 95.5), lap(2, 92.0, (29.0, 38.0, 25.0)),
                lap(3, 92.3, (29.1, 38.1, 25.1)), lap(4, 93.0, (29.6, 38.2, 25.2))])  # fmt: skip
    assert said == [(5, "pace.slower", {"loss_s": 1.0, "sector": 1})]


def test_the_wear_explains_part_of_the_loss():
    # 0.8 s slower, but 30 more points of wear explain 0.54 of it.
    said = run([lap(1, 95.5), lap(2, 92.0, wear=10.0), lap(3, 92.8, wear=40.0)])
    assert said == []


def test_reference_is_the_same_set_of_tyres():
    # New tyres from lap 4: lap 6 is compared with lap 5, not with the softs' lap 2.
    laps = [lap(1, 95), lap(2, 90.0), lap(3, 91.5), lap(4, 110.0), lap(5, 91.0), lap(6, 91.2)]
    assert run(laps, stints=(1, 4)) == []


@pytest.mark.parametrize(
    "kw",
    [
        {"sc_laps": (4,)},  # a safety car at the start of the lap
        {"sc_laps": (5,)},  # or at its end
        {"pitting": True},  # in the pit lane during it
        {"stints": (1, 5)},  # the in-lap of a stop
    ],
)
def test_laps_that_say_nothing(kw):
    laps = [lap(1, 95.5), lap(2, 92.0), lap(3, 92.2), lap(4, 94.0)]
    assert run(laps, **kw) == []


def test_the_first_clean_lap_is_no_personal_best():
    assert run([lap(1, 95.5), lap(2, 92.0)]) == []


def test_missing_sectors_or_times_say_nothing():
    no_sectors = LapRecord(lap=4, lap_time_ms=94_000, wear_pct=Wheels(0, 0, 0, 0))
    assert run([lap(1, 95.5), lap(2, 92.0), lap(3, 92.2), no_sectors]) == []
    no_time = LapRecord(lap=4, wear_pct=Wheels(0, 0, 0, 0))
    assert run([lap(1, 95.5), lap(2, 92.0), lap(3, 92.2), no_time]) == []
