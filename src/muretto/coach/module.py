"""The running part of the coach: keeps the laps published on ``lap.completed``.

Every lap of the player is saved. For the other cars ``save_other_cars`` decides:
by default only each car's best clean lap of the session (complete, valid, no pit
lane), which is what a reference needs, so a race of twenty cars does not fill the
disk. Writing happens in a worker thread, never inside a bus handler.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from muretto.coach.config import CoachConfig
from muretto.coach.library import LapLibrary
from muretto.core.bus import LAP_COMPLETED
from muretto.core.types import LapTrace

if TYPE_CHECKING:
    from collections.abc import Callable

    from muretto.app import AppContext

logger = logging.getLogger(__name__)


def clean(trace: LapTrace) -> bool:
    """A lap fit to be a reference: seen whole, valid, no pit lane."""
    context = trace.context
    return (
        trace.complete
        and context.valid is True
        and context.pit_lane is False
        and context.lap_time_ms is not None
    )


class CoachModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self.config = ctx.config.section("coach", CoachConfig)
        self.library = LapLibrary(
            Path(self.config.library_directory), max_mb=self.config.max_library_mb
        )
        self._queue: asyncio.Queue[LapTrace] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self._unsubscribe: Callable[[], None] | None = None
        # (session, car) -> (lap time, file) of the best lap kept for another car.
        self._best: dict[tuple[int | None, int], tuple[int, Path]] = {}
        self.saved = 0

    async def start(self) -> None:
        self._unsubscribe = self._bus.subscribe(LAP_COMPLETED, self._queue.put_nowait)
        self._task = asyncio.create_task(self._worker(), name="coach-library")

    async def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._task is not None:
            # Laps already received are still written before stopping.
            while not self._queue.empty():
                await asyncio.to_thread(self.keep, self._queue.get_nowait())
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _worker(self) -> None:
        while True:
            trace = await self._queue.get()
            await asyncio.to_thread(self.keep, trace)

    def keep(self, trace: LapTrace) -> Path | None:
        """Save the lap if the policy wants it. Never raises: the race goes on."""
        try:
            return self._keep(trace)
        except OSError as exc:
            logger.error("Cannot save lap %d of car %d: %s", trace.context.lap,
                         trace.context.car_index, exc)  # fmt: skip
            return None

    def _keep(self, trace: LapTrace) -> Path | None:
        context = trace.context
        if not context.is_player:
            policy = self.config.save_other_cars
            if policy == "none":
                return None
            if policy == "best":
                if not clean(trace):
                    return None
                key = (context.session_uid, context.car_index)
                best = self._best.get(key)
                assert context.lap_time_ms is not None  # checked by clean()
                if best is not None and best[0] <= context.lap_time_ms:
                    return None
                path = self._save(trace)
                if best is not None and best[1] != path:
                    self.library.delete(best[1])
                self._best[key] = (context.lap_time_ms, path)
                return path
        return self._save(trace)

    def _save(self, trace: LapTrace) -> Path:
        path = self.library.save(trace)
        self.saved += 1
        for removed in self.library.enforce_limit():
            logger.info("Lap library over its limit: removed %s", removed.name)
        return path
