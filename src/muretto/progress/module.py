"""The running part of the progress area: it keeps the history index up to date.

The index is refreshed when muretto starts and after a session has ended, always in a
thread, never during a session because of the session itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from muretto.core.bus import SESSION_ENDED
from muretto.core.types import SessionInfo
from muretto.progress import index

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

# The coach and the report write the last lap and the session as it ends: a moment later
# the files are all there.
AFTER_SESSION_S = 10.0

_active: ProgressModule | None = None


def active_module() -> ProgressModule | None:
    return _active


class ProgressModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self.catalog = ctx.catalog
        self.lang = ctx.config.driver.language
        self.sources = index.sources_from(ctx.config)
        self._tasks: set[asyncio.Task[None]] = set()
        self._closing = threading.Event()
        self._lock = threading.Lock()
        self._unsubscribe: list[Callable[[], None]] = []

    async def start(self) -> None:
        global _active
        _active = self
        self._closing.clear()
        self._unsubscribe = [self._bus.subscribe(SESSION_ENDED, self._on_session_ended)]
        self._later(0.0)

    async def stop(self) -> None:
        global _active
        self._closing.set()  # a refresh under way gives up at the next file
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        for task in list(self._tasks):
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if _active is self:
            _active = None

    def _on_session_ended(self, info: SessionInfo | None) -> None:
        self._later(AFTER_SESSION_S)

    def _later(self, delay_s: float) -> None:
        task = asyncio.create_task(self._refresh(delay_s), name="progress-index")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _refresh(self, delay_s: float) -> None:
        await asyncio.sleep(delay_s)
        try:
            await asyncio.to_thread(self.refresh)
        except Exception:
            logger.exception("The history index could not be updated")

    def refresh(self) -> None:
        with self._lock:
            index.refresh(self.sources, stop=self._closing.is_set)
