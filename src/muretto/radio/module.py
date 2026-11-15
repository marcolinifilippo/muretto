"""The running part of the radio area: bus -> queue -> voice -> speaker.

One worker task speaks one message at a time. It wakes up when something is
queued, the race state changes or the talk button moves, and at least every
``TICK_S`` so time-based rules (expiry, stale state, a lost button release) apply.
Synthesis and playback block, so they run in threads.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from muretto.core.bus import (
    ENGINEER_EVENT,
    PTT_PRESSED,
    PTT_RELEASED,
    RADIO_MESSAGE,
    RADIO_SPOKEN,
    SESSION_ENDED,
    STATE_UPDATED,
)
from muretto.core.catalog import CatalogError
from muretto.core.interfaces import AudioOutput, TextToSpeech
from muretto.core.types import (
    EngineerEvent,
    MessageSource,
    Priority,
    RaceState,
    RadioMessage,
)

from .config import RadioConfig
from .gate import TalkGate
from .queue import MessageQueue, PushResult, QueuedMessage

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

TICK_S = 0.25


class RadioModule:
    def __init__(
        self,
        ctx: AppContext,
        tts: TextToSpeech,
        output: AudioOutput,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._bus = ctx.bus
        self._catalog = ctx.catalog
        self._lang = ctx.config.driver.language
        self._driver = ctx.config.driver.name
        config = ctx.config.section("radio", RadioConfig)
        self.queue = MessageQueue(config, clock)
        self.gate = TalkGate(config, clock)
        self._tts = tts
        self._output = output
        self._wake = asyncio.Event()
        self._unsubscribe: list[Callable[[], None]] = []
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        handlers = {
            ENGINEER_EVENT: self.on_engineer_event,
            RADIO_MESSAGE: self.on_radio_message,
            STATE_UPDATED: self.on_state,
            PTT_PRESSED: self.on_ptt_pressed,
            PTT_RELEASED: self.on_ptt_released,
            SESSION_ENDED: self.on_session_ended,
        }
        self._unsubscribe = [self._bus.subscribe(t, h) for t, h in handlers.items()]
        self._task = asyncio.create_task(self._run(), name="radio")

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        self._output.stop()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    # --- bus handlers (quick, never block) --------------------------------

    def on_engineer_event(self, event: EngineerEvent) -> None:
        try:
            text = self._catalog.render(event.type, event.data, self._lang)
        except CatalogError as exc:
            logger.warning("Engineer event '%s' not spoken: %s", event.type, exc)
            return
        message = RadioMessage(
            text=text,
            lang=self._lang,
            priority=event.priority,
            valid_for_s=event.valid_for_s,
            source=MessageSource.RULE,
            interrupts=event.priority is Priority.CRITICAL,
        )
        self._push(message, dedupe_key=event.dedupe_key, created_at=event.timestamp)

    def on_radio_message(self, message: RadioMessage) -> None:
        self._push(message)

    def on_state(self, state: RaceState) -> None:
        self.gate.on_state(state)
        self._wake.set()

    def on_ptt_pressed(self, _: None = None) -> None:
        self.gate.on_ptt_pressed()
        if self.queue.current is not None:
            self._output.stop()  # never talk over the driver

    def on_ptt_released(self, _: None = None) -> None:
        self.gate.on_ptt_released()
        self._wake.set()

    def on_session_ended(self, _: object = None) -> None:
        self.queue.clear()

    def _push(self, message: RadioMessage, **kwargs) -> None:
        result = self.queue.push(message, **kwargs)
        logger.debug("Radio %s: %s", result, message.text)
        if result is PushResult.INTERRUPT:
            self._output.stop()
        self._wake.set()

    # --- worker -----------------------------------------------------------

    async def _run(self) -> None:
        while True:
            item = await self._next_speakable()
            try:
                clip = await asyncio.to_thread(
                    self._tts.synthesize, item.message.text, item.message.lang
                )
            except Exception:
                logger.exception("Synthesis failed: %s", item.message.text)
                continue
            if not await self._wait_until_speakable(item):
                continue
            self.queue.start(item)
            try:
                await self._bus.publish(RADIO_SPOKEN, item.message)
                await asyncio.to_thread(self._output.play, clip)
            except Exception:
                logger.exception("Playback failed: %s", item.message.text)
            finally:
                self.queue.finish()

    async def _next_speakable(self) -> QueuedMessage:
        while True:
            priority = self.queue.peek_priority()
            if priority is not None and self.gate.can_speak(priority):
                item = self.queue.pop()
                if item is not None:
                    return item
            await self._sleep()

    async def _wait_until_speakable(self, item: QueuedMessage) -> bool:
        """After synthesis: give way to something more urgent, wait for a quiet
        moment again if needed, and drop the message if it went stale."""
        while True:
            if self.queue.is_expired(item):
                logger.debug("Radio expired before speaking: %s", item.message.text)
                return False
            waiting = self.queue.peek_priority()
            if waiting is not None and waiting < item.message.priority:
                self.queue.put_back(item)
                return False
            if self.gate.can_speak(item.message.priority):
                return True
            await self._sleep()

    async def _sleep(self) -> None:
        self._wake.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), TICK_S)
