"""The rule engine: race states and game events in, engineer events out.

The engine knows nothing about the bus, so it can be driven by a test, a
recording or the simulator. A rule is a function that looks at the latest state
(plus what the engine remembers of the race) and returns the events it finds. The
engine then applies the same filters to every rule:

- the same dedupe key is not repeated within the cooldown of its ``EventSpec``;
- at most ``max_events_per_lap`` non-critical events per lap of the player, most
  urgent first, and LOW ones only while ``low_priority_reserve`` slots are free;
- CRITICAL events always pass the lap limit.

Times are the timestamps of the states and events, never the wall clock, so the
same input always gives the same output.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from muretto.core.types import (
    CarState,
    EngineerEvent,
    GameEvent,
    GameEventType,
    PitStatus,
    Priority,
    RaceState,
    SessionType,
)
from muretto.strategy.config import StrategyConfig
from muretto.strategy.events import EventSpec, index_specs

logger = logging.getLogger(__name__)

RACE_SESSIONS = frozenset({SessionType.RACE, SessionType.SPRINT})
KEPT_LAPS = 3  # completed laps kept in RuleContext.player_laps
ALL_SESSIONS = frozenset(SessionType)


@dataclass(frozen=True, slots=True)
class RuleContext:
    """What a rule may look at. Nothing in here may be modified."""

    state: RaceState  # the latest state
    previous: RaceState | None  # the state before it, None at the start of a session
    new_lap: bool  # the player started a new lap with ``state``
    # The first state seen in each lap of the player, by lap number. After a
    # flashback the laps that were undone are forgotten.
    lap_starts: Mapping[int, RaceState]
    # When each kind of game event was first seen in the session.
    seen: Mapping[GameEventType, float]
    # The player as seen in every state of the last few completed laps, by lap
    # number: for what needs the whole lap, not just the line (temperatures).
    player_laps: Mapping[int, tuple[CarState, ...]]
    # Timestamp of the last state in which the player was in the pit lane, if any.
    last_in_pits: float | None = None


StateRule = Callable[[RuleContext], Iterable[EngineerEvent]]
EventRule = Callable[[GameEvent, RuleContext], Iterable[EngineerEvent]]


@dataclass(frozen=True, slots=True, kw_only=True)
class Rule:
    name: str
    on_state: StateRule | None = None
    on_event: EventRule | None = None
    sessions: frozenset[SessionType] = RACE_SESSIONS  # where the rule is active


@dataclass(slots=True)
class EngineStats:
    emitted: int = 0
    repeated: int = 0  # dropped: same dedupe key within the cooldown
    over_budget: int = 0  # dropped: no room left in the lap
    rule_failures: int = 0  # a rule raised; its events for that call are lost


class _Memory:
    def __init__(self) -> None:
        self.current: RaceState | None = None
        self.previous: RaceState | None = None
        self.new_lap = False
        self.lap_starts: dict[int, RaceState] = {}
        self.seen: dict[GameEventType, float] = {}
        self.player_laps: dict[int, tuple[CarState, ...]] = {}
        self._this_lap: list[CarState] = []
        self.last_in_pits: float | None = None

    def update(self, state: RaceState) -> None:
        self.previous, self.current = self.current, state
        lap = state.player.current_lap
        before = self.previous.player.current_lap if self.previous is not None else None
        self.new_lap = lap is not None and before is not None and lap > before
        if self.new_lap:
            assert before is not None
            self.player_laps[before] = tuple(self._this_lap)
            for old in [n for n in self.player_laps if n < before - KEPT_LAPS + 1]:
                del self.player_laps[old]
            self._this_lap = []
        if lap is not None and before is not None and lap < before:  # a flashback
            self._this_lap = []
            for undone in [n for n in self.player_laps if n >= lap]:
                del self.player_laps[undone]
        self._this_lap.append(state.player)
        if state.player.pit_status not in (None, PitStatus.NONE):
            self.last_in_pits = state.timestamp
        if lap is None:
            return
        for undone in [n for n in self.lap_starts if n > lap]:
            del self.lap_starts[undone]
        self.lap_starts.setdefault(lap, state)

    def context(self) -> RuleContext:
        assert self.current is not None
        return RuleContext(
            state=self.current,
            previous=self.previous,
            new_lap=self.new_lap,
            lap_starts=MappingProxyType(self.lap_starts),
            seen=MappingProxyType(self.seen),
            player_laps=MappingProxyType(self.player_laps),
            last_in_pits=self.last_in_pits,
        )


class StrategyEngine:
    def __init__(
        self,
        rules: Iterable[Rule],
        specs: Iterable[EventSpec],
        config: StrategyConfig | None = None,
    ) -> None:
        self._rules = tuple(rules)
        self._specs = index_specs(tuple(specs))
        self.config = config or StrategyConfig()
        self.stats = EngineStats()
        self._failed: set[str] = set()  # rules whose failure was already logged
        self.reset()

    def reset(self) -> None:
        """Forget the session: memory, cooldowns and lap counts."""
        self._memory = _Memory()
        self._said: dict[str, float] = {}  # dedupe key -> timestamp it was last emitted
        self._per_lap: dict[int | None, int] = {}  # non-critical events emitted per lap

    def on_state(self, state: RaceState) -> list[EngineerEvent]:
        current = self._memory.current
        if current is not None and current.session.session_uid != state.session.session_uid:
            self.reset()
        self._memory.update(state)
        ctx = self._memory.context()
        found: list[EngineerEvent] = []
        for rule in self._active(state):
            if rule.on_state is not None:
                found.extend(self._run(rule, lambda r=rule: r.on_state(ctx)))
        return self._filter(found)

    def on_game_event(self, event: GameEvent) -> list[EngineerEvent]:
        """Without a state yet there is nothing to relate the event to: it is ignored."""
        self._memory.seen.setdefault(event.type, event.timestamp)
        if self._memory.current is None:
            return []
        ctx = self._memory.context()
        found: list[EngineerEvent] = []
        for rule in self._active(ctx.state):
            if rule.on_event is not None:
                found.extend(self._run(rule, lambda r=rule: r.on_event(event, ctx)))
        return self._filter(found)

    def _active(self, state: RaceState) -> Iterable[Rule]:
        session = state.session.session_type
        return (rule for rule in self._rules if session in rule.sessions)

    def _run(self, rule: Rule, call: Callable[[], Iterable[EngineerEvent]]) -> list[EngineerEvent]:
        # A bug in one rule must not silence the others for the rest of the race.
        try:
            return list(call())
        except Exception:
            self.stats.rule_failures += 1
            if rule.name not in self._failed:
                self._failed.add(rule.name)
                logger.exception("Rule '%s' failed (further failures not logged)", rule.name)
            return []

    def _filter(self, found: list[EngineerEvent]) -> list[EngineerEvent]:
        emitted: list[EngineerEvent] = []
        limit = self.config.max_events_per_lap
        reserve = self.config.low_priority_reserve
        for event in sorted(found, key=lambda e: e.priority):  # stable: rule order kept
            spec = self._specs.get(event.type)
            if spec is None:
                logger.error("Event type '%s' has no EventSpec: dropped", event.type)
                continue
            last = self._said.get(event.dedupe_key)
            if last is not None and event.timestamp - last < spec.cooldown_s:
                self.stats.repeated += 1
                continue
            if event.priority is not Priority.CRITICAL:
                used = self._per_lap.get(event.lap, 0)
                free = limit - used
                if free <= 0 or (event.priority is Priority.LOW and free < reserve):
                    self.stats.over_budget += 1
                    logger.debug("Over the lap limit: %s dropped", event.type)
                    continue
                self._per_lap[event.lap] = used + 1
            self._said[event.dedupe_key] = event.timestamp
            self.stats.emitted += 1
            emitted.append(event)
        return emitted
