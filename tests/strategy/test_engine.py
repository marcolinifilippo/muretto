import logging

from muretto.core.types import GameEvent, GameEventType, Priority, SessionType
from muretto.strategy.config import StrategyConfig
from muretto.strategy.engine import ALL_SESSIONS, Rule, RuleContext, StrategyEngine
from muretto.strategy.events import ONCE, EventSpec
from tests.strategy.helpers import race_state


def spec(name: str, priority: Priority, cooldown_s: float = 30.0) -> EventSpec:
    return EventSpec(
        type=f"test.{name}", priority=priority, valid_for_s=10.0, cooldown_s=cooldown_s
    )


CRIT = spec("critical", Priority.CRITICAL)
HIGH = spec("high", Priority.HIGH)
NORM = spec("normal", Priority.NORMAL)
LOW = spec("low", Priority.LOW)
ONCE_ONLY = spec("once", Priority.NORMAL, cooldown_s=ONCE)
SPECS = (CRIT, HIGH, NORM, LOW, ONCE_ONLY)


def always(*specs: EventSpec, name: str = "always", **rule_fields) -> Rule:
    """A rule that reports every given spec on every state."""
    return Rule(name=name, on_state=lambda ctx: [s.make(ctx.state) for s in specs], **rule_fields)


def engine(*rules: Rule, **config) -> StrategyEngine:
    return StrategyEngine(rules, SPECS, StrategyConfig(**config))


def types(events) -> list[str]:
    return [event.type for event in events]


def test_same_dedupe_key_is_not_repeated_within_the_cooldown():
    e = engine(always(NORM))
    assert types(e.on_state(race_state(t=0))) == ["test.normal"]
    assert e.on_state(race_state(t=29.9)) == []
    assert types(e.on_state(race_state(t=30.0))) == ["test.normal"]
    assert e.stats.repeated == 1


def test_different_keys_of_the_same_type_are_independent():
    rule = Rule(
        name="cars",
        on_state=lambda ctx: [NORM.make(ctx.state, key="car1"), NORM.make(ctx.state, key="car2")],
    )
    e = engine(rule)
    assert [ev.dedupe_key for ev in e.on_state(race_state())] == [
        "test.normal:car1",
        "test.normal:car2",
    ]
    assert e.on_state(race_state(t=1)) == []


def test_a_once_event_is_said_once_per_session():
    e = engine(always(ONCE_ONLY))
    assert types(e.on_state(race_state(t=0))) == ["test.once"]
    assert e.on_state(race_state(t=10_000)) == []
    # A new session starts from scratch.
    assert types(e.on_state(race_state(t=10_001, session_uid=99))) == ["test.once"]


def test_lap_limit_keeps_the_most_urgent_and_never_stops_critical():
    rule = Rule(
        name="burst",
        on_state=lambda ctx: [
            s.make(ctx.state, key=str(n)) for n, s in enumerate((LOW, NORM, NORM, HIGH, CRIT))
        ],
    )
    e = engine(rule, max_events_per_lap=2, low_priority_reserve=1)
    out = e.on_state(race_state(lap=5))
    assert types(out) == ["test.critical", "test.high", "test.normal"]
    assert e.stats.over_budget == 2
    # The lap is full: only CRITICAL gets through until the next lap.
    full = e.on_state(race_state(t=100, lap=5))
    assert types(full) == ["test.critical"]
    next_lap = e.on_state(race_state(t=200, lap=6))
    assert types(next_lap) == ["test.critical", "test.high", "test.normal"]


def test_low_events_wait_for_a_free_reserve():
    rule = Rule(
        name="talk",
        on_state=lambda ctx: [LOW.make(ctx.state, key=str(ctx.state.timestamp))],
    )
    e = engine(rule, always(NORM, name="normal"), max_events_per_lap=4, low_priority_reserve=2)
    # Lap 3: NORMAL and LOW (2 of 4 used), then NORMAL again after its cooldown
    # (3 used, 1 free): LOW no longer fits in the reserve.
    assert types(e.on_state(race_state(t=0, lap=3))) == ["test.normal", "test.low"]
    assert types(e.on_state(race_state(t=30, lap=3))) == ["test.normal"]
    assert e.on_state(race_state(t=40, lap=3)) == []


def test_zero_events_per_lap_means_critical_only():
    e = engine(always(CRIT, HIGH, NORM, LOW), max_events_per_lap=0, low_priority_reserve=0)
    assert types(e.on_state(race_state())) == ["test.critical"]


def test_dropped_events_do_not_start_their_cooldown():
    e = engine(always(HIGH, name="high"), always(NORM, name="normal"), max_events_per_lap=1,
               low_priority_reserve=0)  # fmt: skip
    assert types(e.on_state(race_state(t=0, lap=1))) == ["test.high"]
    # Next lap the NORMAL event, held back before, is said at once.
    assert types(e.on_state(race_state(t=5, lap=2))) == ["test.normal"]


def test_rules_only_run_in_their_sessions():
    race_only = always(NORM, name="race")
    everywhere = always(HIGH, name="any", sessions=ALL_SESSIONS)
    e = engine(race_only, everywhere)
    quali = race_state(session_type=SessionType.QUALIFYING)
    assert types(e.on_state(quali)) == ["test.high"]


def test_game_events_reach_the_rules_with_the_latest_state():
    seen: list[tuple[GameEventType, int | None]] = []

    def on_event(event: GameEvent, ctx: RuleContext):
        seen.append((event.type, ctx.state.player.current_lap))
        return [CRIT.make(ctx.state, timestamp=event.timestamp)]

    e = engine(Rule(name="sc", on_event=on_event))
    event = GameEvent(type=GameEventType.SAFETY_CAR, timestamp=1.0, data={})
    assert e.on_game_event(event) == []  # no state yet: nothing to relate it to
    e.on_state(race_state(lap=8))
    out = e.on_game_event(event)
    assert seen == [(GameEventType.SAFETY_CAR, 8)]
    assert out[0].timestamp == 1.0


def test_memory_tracks_laps_and_forgets_them_after_a_flashback():
    contexts: list[RuleContext] = []
    e = engine(Rule(name="spy", on_state=lambda ctx: contexts.append(ctx) or []))
    for t, lap in ((0, 1), (1, 1), (2, 2), (3, 3), (4, 2), (5, 3)):
        e.on_state(race_state(t=t, lap=lap))
    assert [c.new_lap for c in contexts] == [False, False, True, True, False, True]
    assert contexts[0].previous is None
    assert contexts[1].previous is contexts[0].state
    # Lap 3 first seen at t=3, undone by the flashback at t=4, seen again at t=5.
    final = contexts[-1].lap_starts
    assert sorted(final) == [1, 2, 3]
    assert final[1].timestamp == contexts[0].state.timestamp
    assert final[3].timestamp == contexts[5].state.timestamp


def test_a_missing_lap_does_not_break_the_memory():
    contexts: list[RuleContext] = []
    e = engine(Rule(name="spy", on_state=lambda ctx: contexts.append(ctx) or []))
    e.on_state(race_state(lap=None))
    e.on_state(race_state(t=1, lap=4))
    assert [c.new_lap for c in contexts] == [False, False]
    assert list(contexts[-1].lap_starts) == [4]


def test_a_failing_rule_is_logged_once_and_does_not_stop_the_others(caplog):
    def broken(ctx: RuleContext):
        raise RuntimeError("bug")

    e = engine(Rule(name="broken", on_state=broken), always(CRIT, name="fine"))
    with caplog.at_level(logging.ERROR):
        for t in range(3):
            assert types(e.on_state(race_state(t=t * 100))) == ["test.critical"]
    assert e.stats.rule_failures == 3
    assert sum("Rule 'broken' failed" in r.message for r in caplog.records) == 1


def test_an_event_without_spec_is_dropped(caplog):
    alien = EventSpec(type="test.alien", priority=Priority.CRITICAL, valid_for_s=1, cooldown_s=0)
    e = engine(always(alien))
    with caplog.at_level(logging.ERROR):
        assert e.on_state(race_state()) == []
    assert "test.alien" in caplog.text


def test_reset_forgets_cooldowns_and_lap_counts():
    e = engine(always(NORM), max_events_per_lap=1, low_priority_reserve=0)
    e.on_state(race_state())
    e.reset()
    assert types(e.on_state(race_state(t=1))) == ["test.normal"]


def test_the_context_remembers_when_each_game_event_was_first_seen():
    contexts: list[RuleContext] = []
    e = engine(Rule(name="spy", on_state=lambda ctx: contexts.append(ctx) or []))
    e.on_game_event(GameEvent(type=GameEventType.SESSION_STARTED, timestamp=1.0))
    e.on_state(race_state())
    for t in (5.0, 9.0):
        e.on_game_event(GameEvent(type=GameEventType.LIGHTS_OUT, timestamp=t))
    e.on_state(race_state(t=10))
    assert dict(contexts[-1].seen) == {
        GameEventType.SESSION_STARTED: 1.0,
        GameEventType.LIGHTS_OUT: 5.0,
    }
    e.reset()
    e.on_state(race_state(t=11))
    assert dict(contexts[-1].seen) == {}


def test_the_player_of_the_last_laps_is_kept():
    contexts: list[RuleContext] = []
    e = engine(Rule(name="spy", on_state=lambda ctx: contexts.append(ctx) or []))
    t = 0
    for lap in (1, 2, 3, 4, 5):
        for _ in range(3):
            e.on_state(race_state(t=t, lap=lap))
            t += 1
    laps = contexts[-1].player_laps
    assert sorted(laps) == [2, 3, 4]  # the last three completed
    assert [car.current_lap for car in laps[4]] == [4, 4, 4]
    # A flashback to lap 3 forgets laps 3 and 4 and the lap in progress.
    e.on_state(race_state(t=t, lap=3))
    e.on_state(race_state(t=t + 1, lap=4))
    assert sorted(contexts[-1].player_laps) == [2, 3]
    assert len(contexts[-1].player_laps[3]) == 1
