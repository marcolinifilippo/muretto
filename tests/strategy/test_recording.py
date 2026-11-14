"""The real session at Silverstone (see tests/telemetry/data/README.md) through the rules."""

from muretto.strategy import rules
from muretto.strategy.engine import StrategyEngine
from tests.strategy.timeline import feed, recording_inputs


def test_the_real_session_gives_the_expected_calls():
    engine = StrategyEngine(rules.all_rules(), rules.all_specs())
    said = [(event.type, dict(event.data)) for event in feed(engine, recording_inputs())]
    # Practice and qualifying say nothing yet; the race starts from second on
    # softs, clear sky. The recording stops on lap 8 of 13, before any countdown.
    assert said == [("race.start_dry", {"position": 2, "total_laps": 13, "compound": "soft"})]
    assert engine.stats.rule_failures == 0
