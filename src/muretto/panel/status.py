"""How ``muretto run`` tells the panel what it sees.

The panel starts ``run`` with ``MURETTO_PANEL_STATUS`` set to a file path. The module
below, part of ``run``, writes there once a second: when the last race state arrived,
and which session. Without the variable it does nothing, so a plain ``muretto run`` is
unchanged. The UDP port stays with ``run``: the panel never listens on it.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from muretto.core.bus import STATE_UPDATED

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

STATUS_ENV = "MURETTO_PANEL_STATUS"
WRITE_EVERY_S = 1.0


class StatusReporter:
    def __init__(self, ctx: AppContext, path: Path, clock: Any = time.time) -> None:
        self._bus = ctx.bus
        self._path = path
        self._clock = clock
        self._last: dict[str, Any] = {}
        self._unsubscribe: Any = None
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        self._unsubscribe = self._bus.subscribe(STATE_UPDATED, self._on_state)
        self._write()
        self._task = asyncio.create_task(self._loop(), name="panel-status")

    async def stop(self) -> None:
        if self._unsubscribe:
            self._unsubscribe()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def _on_state(self, state: Any) -> None:
        session = getattr(state, "session", None)
        session_type = getattr(session, "session_type", None)
        self._last = {
            "last_state_at": self._clock(),
            "session_type": getattr(session_type, "value", session_type),
            "track": getattr(session, "track_name", None),
        }

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(WRITE_EVERY_S)
            self._write()

    def _write(self) -> None:
        data = {"pid": os.getpid(), "written_at": self._clock(), **self._last, **_outputs()}
        try:
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data), encoding="utf-8")
            tmp.replace(self._path)
        except OSError as exc:
            logger.debug("Panel status file not written: %s", exc)


def _outputs() -> dict[str, Any]:
    """Where the engineer's voice goes (Discord or the computer) and what the beeps are doing."""
    from muretto.aids.module import status as beeps_status
    from muretto.discord.output import active_output
    from muretto.radio.module import status as radio_status

    output = active_output()
    return {
        "discord": output.status() if output is not None else None,
        "beeps": beeps_status(),
        "radio": radio_status(),
    }


def read_status(path: Path) -> dict[str, Any]:
    """The last status ``run`` wrote, or an empty dict (no file, or half written)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}
