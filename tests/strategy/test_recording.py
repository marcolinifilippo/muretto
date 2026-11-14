"""The real session at Silverstone (see tests/telemetry/data/README.md) through the rules."""

from muretto.strategy import rules
from muretto.strategy.engine import StrategyEngine
from tests.strategy.timeline import feed, recording_inputs


def test_the_real_session_gives_the_expected_calls():
    engine = StrategyEngine(rules.all_rules(), rules.all_specs())
    said = [(event.lap, event.type, dict(event.data)) for event in feed(engine, recording_inputs())]
    # Practice and qualifying say nothing yet. The race, as Filippo drove it:
    assert said == [
        # second on the grid, softs, clear sky
        (1, "race.start_dry", {"position": 2, "total_laps": 13, "compound": "soft"}),
        (2, "gap.behind_close", {"driver": "PIASTRI", "gap_s": 0.3}),
        (3, "overtake.lost", {"driver": "PIASTRI", "position": 3}),
        (4, "gap.ahead_close", {"driver": "PIASTRI", "gap_s": 0.6}),
        (4, "gap.behind_close", {"driver": "HAMILTON", "gap_s": 0.3}),
        # the game reports a pass on Piastri seconds before the pit stop...
        (5, "overtake.made", {"driver": "PIASTRI", "position": 2}),
        # ...and again on track on fresh mediums, while Piastri has not stopped yet.
        # The twenty moves through the pit stops are not said.
        (7, "overtake.made", {"driver": "PIASTRI", "position": 11}),
    ]
    assert engine.stats.rule_failures == 0
