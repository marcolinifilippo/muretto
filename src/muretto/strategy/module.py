"""The running part of the strategy area: bus -> rule engine -> bus."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from muretto.core.bus import (
    ENGINEER_EVENT,
    GAME_EVENT,
    SESSION_STARTED,
    STATE_UPDATED,
    Unsubscribe,
)
from muretto.core.names import apply_names
from muretto.core.types import EngineerEvent, GameEvent, RaceState, SessionInfo
from muretto.strategy import rules
from muretto.strategy.config import StrategyConfig
from muretto.strategy.engine import StrategyEngine

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)


class StrategyModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self._driver = ctx.config.driver
        config = ctx.config.section("strategy", StrategyConfig)
        self.engine = StrategyEngine(rules.all_rules(), rules.all_specs(), config)
        self._unsubscribe: list[Unsubscribe] = []

    async def start(self) -> None:
        # The rules are quick, so they run right inside the handlers.
        self._unsubscribe = [
            self._bus.subscribe(STATE_UPDATED, self._on_state),
            self._bus.subscribe(GAME_EVENT, self._on_game_event),
            self._bus.subscribe(SESSION_STARTED, self._on_session_started),
        ]

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        logger.info("Strategy stopped: %s", self.engine.stats)

    async def _on_state(self, state: RaceState) -> None:
        await self._publish(self.engine.on_state(apply_names(state, self._driver)))

    async def _on_game_event(self, event: GameEvent) -> None:
        await self._publish(self.engine.on_game_event(event))

    def _on_session_started(self, _info: SessionInfo) -> None:
        self.engine.reset()

    async def _publish(self, events: list[EngineerEvent]) -> None:
        for event in events:
            logger.info("Engineer: %s [%s] %s", event.type, event.priority.name, dict(event.data))
            await self._bus.publish(ENGINEER_EVENT, event)
