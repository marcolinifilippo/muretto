"""The simulated race with a fixed seed gives the reference timeline of events."""

import pytest

from muretto.core.types import Priority
from muretto.strategy import rules
from muretto.strategy.engine import Rule, StrategyEngine
from muretto.strategy.events import EventSpec
from tests.strategy.timeline import LAPS, SimRun, load_reference

LAP = EventSpec(type="test.lap", priority=Priority.NORMAL, valid_for_s=10, cooldown_s=0)


@pytest.fixture(scope="module")
def run() -> SimRun:
    return SimRun()


def test_the_timeline_matches_the_reference(run):
    assert run.timeline() == load_reference(), (
        "The engineer events of the simulated race changed. If the change is wanted, "
        "run 'uv run python -m tests.strategy.timeline' and check the diff."
    )


def test_the_whole_race_reaches_the_engine(run):
    assert run.states > LAPS * 90 * 2  # about 100 s a lap, 2 states a second
    assert run.engine.stats.rule_failures == 0


def test_the_engine_sees_every_lap_once():
    probe = Rule(name="lap", on_state=lambda ctx: [LAP.make(ctx.state)] if ctx.new_lap else [])
    engine = StrategyEngine((*rules.all_rules(), probe), (*rules.all_specs(), LAP))
    laps = [event.lap for event in SimRun(engine=engine).events if event.type == "test.lap"]
    assert laps == list(range(2, LAPS + 1))
