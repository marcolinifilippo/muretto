"""The real session at Silverstone (see tests/telemetry/data/README.md) through the rules."""

from muretto.strategy import rules
from muretto.strategy.engine import StrategyEngine
from tests.strategy.timeline import feed, recording_inputs


def test_the_real_session_gives_the_expected_calls():
    engine = StrategyEngine(rules.all_rules(), rules.all_specs())
    said = [(event.lap, event.type, dict(event.data)) for event in feed(engine, recording_inputs())]
    assert said == [
        # The few seconds of practice say nothing. In qualifying, the one timed lap is
        # the fastest when it is set (Norris beat it afterwards). Hulkenberg was 4.9 s
        # ahead as it began, on his own timed lap: no traffic call.
        (2, "session.fastest", {"lap_time": "1:29.905"}),
        # The race, as Filippo drove it:
        # second on the grid, softs, clear sky
        (1, "race.start_dry", {"position": 2, "total_laps": 13, "compound": "soft"}),
        # a guess in the first lap, from the wear so far: the stop on lap 8 (measured later: 7)
        (1, "pit.plan_estimate", {"lap": 8, "compound": "medium"}),
        (2, "gap.behind_close", {"driver": "Piastri", "gap_s": 0.3}),
        # the game's margin was +2.45 laps of fuel
        (2, "fuel.plenty", {"margin_laps": 2.5}),
        (3, "overtake.lost", {"driver": "Piastri", "position": 3}),
        (4, "gap.ahead_close", {"driver": "Piastri", "gap_s": 0.6}),
        (4, "gap.behind_close", {"driver": "Hamilton", "gap_s": 0.3}),
        # the front left, the most loaded tyre here, above 125 C for 9.5% of lap 3
        (4, "tyre.overheating_front", {"wheel": "front_left"}),
        # the first plan, after three laps on the softs: one stop for mediums
        (4, "pit.plan_one_vs", {"lap": 7, "compound": "medium", "alt_stops": 2, "gain_s": 14.8}),
        # a lap later the stop moves to lap 6; Filippo boxed at the end of lap 5
        (5, "pit.window_open", {"lap": 6, "compound": "medium"}),
        # softs wearing 11-13 points a lap: the limit is two laps away (he stopped after one)
        (
            5,
            "tyre.wear_limit_in",
            {"wheel": "front_left", "wear_pct": 44, "limit_pct": 75, "laps": 2},
        ),
        # lap 4 lost 1.0 s to lap 2, beyond what the wear explains (0.4 s), most in sector 1
        (5, "pace.slower", {"loss_s": 1.0, "sector": 1}),
        # (the game then reports a pass on Piastri seconds before the stop: a LOW event,
        # and the lap's LOW places are taken, so the limit keeps it out.)
        # the new set of mediums, one lap in: only a guess again
        (7, "pit.plan_estimate_none", {"finish_pct": 48}),
        # The pass on Piastri on track on fresh mediums, while he has not stopped yet.
        # The twenty moves through the pit stops are not said.
        (7, "overtake.made", {"driver": "Piastri", "position": 11}),
        # the front left again on lap 7, on the mediums (lap 4 fell within the cooldown)
        (8, "tyre.overheating_front", {"wheel": "front_left"}),
        # lap 7, the first full lap on the mediums
        (8, "pace.personal_best", {"lap_time": "1:31.8"}),
    ]
    assert engine.stats.over_budget == 1
    assert engine.stats.rule_failures == 0
