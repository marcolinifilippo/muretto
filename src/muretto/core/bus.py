"""In-process publish/subscribe bus on asyncio.

Handlers run one after another, in subscription order, inside ``publish``. They
must be quick: anything slow (synthesis, transcription, network) belongs in
``asyncio.to_thread`` or in a task owned by the subscriber. A handler that raises
is logged and does not stop the others.
"""

from __future__ import annotations

import inspect
import logging
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)

# Topics, see docs/CONTRACTS.md section 8.
STATE_UPDATED = "state.updated"  # RaceState
GAME_EVENT = "game.event"  # GameEvent
ENGINEER_EVENT = "engineer.event"  # EngineerEvent
RADIO_MESSAGE = "radio.message"  # RadioMessage to enqueue
RADIO_SPOKEN = "radio.spoken"  # RadioMessage actually spoken
RADIO_CONTROL = "radio.control"  # str: repeat, mute, unmute, less, more
PTT_PRESSED = "ptt.pressed"  # None
PTT_RELEASED = "ptt.released"  # None
SESSION_STARTED = "session.started"  # SessionInfo
SESSION_ENDED = "session.ended"  # SessionInfo
LAP_COMPLETED = "lap.completed"  # LapTrace, one per car per lap
COACH_SUMMARY = "coach.summary"  # CoachSummary, after each lap of the player

Handler = Callable[[Any], Awaitable[None] | None]
Unsubscribe = Callable[[], None]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = {}

    def subscribe(self, topic: str, handler: Handler) -> Unsubscribe:
        """Register a sync or async handler. Returns a function that removes it."""
        self._handlers.setdefault(topic, []).append(handler)

        def unsubscribe() -> None:
            handlers = self._handlers.get(topic, [])
            if handler in handlers:
                handlers.remove(handler)

        return unsubscribe

    async def publish(self, topic: str, payload: Any = None) -> None:
        # Copy the list so handlers may subscribe or unsubscribe while we iterate.
        for handler in list(self._handlers.get(topic, ())):
            try:
                result = handler(payload)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                logger.exception("Handler %r failed on topic %s", handler, topic)
