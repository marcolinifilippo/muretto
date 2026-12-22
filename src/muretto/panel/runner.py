"""Starts, stops and watches ``muretto run`` as a child process."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import sys
import time
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from muretto.idle import EXIT_IDLE

logger = logging.getLogger(__name__)

STOP_TIMEOUT_S = 10.0
KEEP_LINES = 500
_IDLE_LINE = re.compile(r"Nessuna telemetria da [^:]+: muretto si spegne")
_PROBLEM = re.compile(r"\b(WARNING|ERROR|CRITICAL)\b|^Error:|Traceback \(most recent")

STOPPED = "stopped"
RUNNING = "running"
STOPPING = "stopping"
FAILED = "failed"  # ended by itself with an error


def run_command(config_path: str) -> list[str]:
    return [sys.executable, "-m", "muretto.panel.launcher", config_path]


class RunManager:
    def __init__(
        self,
        command: Sequence[str],
        env: Mapping[str, str] | None = None,
        clock: Callable[[], float] = time.time,
        stop_timeout_s: float = STOP_TIMEOUT_S,
        on_idle_shutdown: Callable[[], None] | None = None,
    ) -> None:
        self._command = list(command)
        self._env = dict(env or {})
        self._clock = clock
        self._stop_timeout_s = stop_timeout_s
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._asked_to_stop = False
        # Called when ``run`` switched itself off for lack of telemetry: the panel closes too.
        self.on_idle_shutdown = on_idle_shutdown
        self.idle_reason: str | None = None
        self.state = STOPPED
        self.started_at: float | None = None
        self.exit_code: int | None = None
        self.lines: deque[tuple[float, str]] = deque(maxlen=KEEP_LINES)

    # ------------------------------------------------------------------ control

    async def start(self) -> bool:
        """Start ``run``. False if it was already running."""
        async with self._lock:
            if self.state in (RUNNING, STOPPING):
                return False
            env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1", **self._env}
            kwargs: dict[str, Any] = {}
            if sys.platform == "win32":
                import subprocess

                kwargs["creationflags"] = (
                    subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
                )
            self._proc = await asyncio.create_subprocess_exec(
                *self._command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=env,
                **kwargs,
            )
            self._asked_to_stop = False
            self.idle_reason = None
            self.exit_code = None
            self.lines.clear()  # the errors of an earlier run are not this run's
            self.started_at = self._clock()
            self.state = RUNNING
            self._note(f"[panel] muretto run started (pid {self._proc.pid})")
            self._reader = asyncio.create_task(self._read(self._proc), name="panel-run-reader")
            return True

    async def stop(self) -> bool:
        """Ask ``run`` to stop, kill it if it does not. False if it was not running."""
        async with self._lock:
            proc = self._proc
            if proc is None or self.state not in (RUNNING, STOPPING):
                return False
            self._asked_to_stop = True
            self.state = STOPPING
            with contextlib.suppress(OSError, RuntimeError):
                if proc.stdin is not None:
                    proc.stdin.write(b"stop\n")
                    await proc.stdin.drain()
                    proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), self._stop_timeout_s)
            except TimeoutError:
                self._note("[panel] muretto run did not stop in time: killed")
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
            if self._reader is not None:
                await self._reader
            return True

    async def reload(self) -> bool:
        """Tell a running ``run`` to read the aids settings again. False if not running."""
        return await self._tell(b"reload\n")

    async def reload_voice(self) -> bool:
        """Tell a running ``run`` to change voice as the config says now."""
        return await self._tell(b"voice reload\n")

    async def calibrate(self, on: bool) -> bool:
        """Tell a running ``run`` to start or end the beep calibration. False if not running."""
        return await self._tell(b"calibrate on\n" if on else b"calibrate off\n")

    async def landmarks(self, on: bool) -> bool:
        """Tell a running ``run`` to start or end marking the braking boards."""
        return await self._tell(b"landmarks on\n" if on else b"landmarks off\n")

    async def test_beeps(self) -> bool:
        """Play a countdown of three beeps now. False if ``run`` is not running."""
        return await self._tell(b"beep test\n")

    async def retry_discord(self) -> bool:
        """Try Discord again. False if ``run`` is not running."""
        return await self._tell(b"discord retry\n")

    async def _tell(self, line: bytes) -> bool:
        proc = self._proc
        if proc is None or self.state != RUNNING or proc.stdin is None:
            return False
        try:
            proc.stdin.write(line)
            await proc.stdin.drain()
        except (OSError, RuntimeError):
            return False
        return True

    async def restart(self) -> None:
        await self.stop()
        await self.start()

    async def shutdown(self) -> None:
        """Called when the panel itself closes: never leave ``run`` behind."""
        await self.stop()

    # ------------------------------------------------------------------- output

    def tail(self, count: int = 40) -> list[str]:
        return [text for _, text in list(self.lines)[-count:]]

    def problems(self, count: int = 10) -> list[str]:
        found = [text for _, text in self.lines if _PROBLEM.search(text)]
        return found[-count:]

    def snapshot(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "started_at": self.started_at if self.state in (RUNNING, STOPPING) else None,
            "exit_code": self.exit_code,
            "pid": self._proc.pid if self._proc and self.state in (RUNNING, STOPPING) else None,
        }

    def _note(self, text: str) -> None:
        self.lines.append((self._clock(), text))

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        assert proc.stdout is not None
        try:
            async for raw in proc.stdout:
                self._note(raw.decode("utf-8", errors="replace").rstrip())
        finally:
            code = await proc.wait()
            self.exit_code = code
            if code == EXIT_IDLE and not self._asked_to_stop:
                self.state = STOPPED
                found = next(
                    (m.group(0) for _, t in self.lines if (m := _IDLE_LINE.search(t))), None
                )
                self.idle_reason = found or "Nessuna telemetria per troppo tempo: muretto si spegne"
                self._note(f"[panel] muretto run switched itself off: {self.idle_reason}")
                if self.on_idle_shutdown is not None:
                    self.on_idle_shutdown()
            elif self._asked_to_stop or code == 0:
                self.state = STOPPED
            else:
                self.state = FAILED
                self._note(f"[panel] muretto run ended with code {code}")
