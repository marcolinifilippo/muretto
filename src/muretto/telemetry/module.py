"""The running part of the telemetry area: socket -> parser -> state -> bus."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

from muretto.core.bus import STATE_UPDATED
from muretto.telemetry.packets import Parser
from muretto.telemetry.receiver import UdpReceiver
from muretto.telemetry.state import StateBuilder

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)


class TelemetryModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self._config = ctx.config.telemetry
        self.parser = Parser()
        self.builder = StateBuilder()
        self.receiver = UdpReceiver(self._config.host, self._config.port, self._on_packet)
        self._dirty = False
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        try:
            await self.receiver.start()
        except OSError as exc:
            logger.error(
                "Cannot listen on UDP port %d (%s). Is muretto or another telemetry app "
                "already running?",
                self._config.port,
                exc.strerror or exc,
            )
            raise
        self._task = asyncio.create_task(self._publish_loop(), name="telemetry-publish")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        await self.receiver.stop()
        logger.info(
            "Telemetry stopped: %d packets received, %s",
            self.receiver.stats.packets,
            self.parser.stats,
        )

    def _on_packet(self, data: bytes, timestamp: float) -> None:
        packet = self.parser.parse(data)
        if packet is not None:
            self.builder.feed(packet, timestamp)
            self._dirty = True

    async def _publish_loop(self) -> None:
        interval = 1.0 / self._config.publish_hz
        failures = 0
        while True:
            await asyncio.sleep(interval)
            if not self._dirty:
                continue  # nothing new from the game (paused, menus, game closed)
            self._dirty = False
            try:
                state = self.builder.snapshot()
            except Exception:
                # A bug here must not silence the engineer for the rest of the race.
                failures += 1
                if failures == 1:
                    logger.exception("Cannot build the race state (further failures not logged)")
                continue
            if state is not None:
                await self._bus.publish(STATE_UPDATED, state)
