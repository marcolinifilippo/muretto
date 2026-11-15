"""The running part of the report area: records every session it sees on the bus."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path

from muretto.app import AppContext
from muretto.core.bus import (
    ENGINEER_EVENT,
    GAME_EVENT,
    RADIO_SPOKEN,
    SESSION_ENDED,
    SESSION_STARTED,
    STATE_UPDATED,
)
from muretto.core.types import EngineerEvent, GameEvent, RaceState, RadioMessage, SessionInfo
from muretto.report import library, store
from muretto.report.commands import open_in_browser, report_language
from muretto.report.config import ReportConfig
from muretto.report.recorder import STATUS_COMPLETE, STATUS_PARTIAL, SessionRecorder
from muretto.report.render import write_report
from muretto.report.session import load_session
from muretto.report.store import SessionWriter

logger = logging.getLogger(__name__)


class ReportModule:
    def __init__(self, ctx: AppContext, clock: Callable[[], float] = time.time) -> None:
        self._bus = ctx.bus
        self._driver_name = ctx.config.driver.name
        self._language = ctx.config.driver.language
        self.config = ctx.config.section("report", ReportConfig)
        self.root = Path(self.config.directory)
        self._clock = clock
        self._recorder: SessionRecorder | None = None
        self._unsubscribe: list[Callable[[], None]] = []

    @property
    def recorder(self) -> SessionRecorder | None:
        return self._recorder

    async def start(self) -> None:
        subscriptions = (
            (SESSION_STARTED, self._on_session_started),
            (SESSION_ENDED, self._on_session_ended),
            (STATE_UPDATED, self._on_state),
            (GAME_EVENT, self._on_game_event),
            (ENGINEER_EVENT, self._on_engineer_event),
            (RADIO_SPOKEN, self._on_radio_spoken),
        )
        self._unsubscribe = [
            self._bus.subscribe(topic, handler) for topic, handler in subscriptions
        ]
        self._prune()  # recordings of earlier runs may already be over the limit

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        # Stopped in the middle of a session: what was recorded stays, marked partial.
        self._write_report(self._close(STATUS_PARTIAL, None))

    # -- bus handlers. They are quick: a few small appends to local files.

    def _on_session_started(self, info: SessionInfo | None) -> None:
        self._write_report(self._close(STATUS_PARTIAL, None))  # the previous one never said goodbye
        started_at = self._clock()
        try:
            writer = SessionWriter.create(self.root, _folder_name(info, started_at))
            self._recorder = SessionRecorder(writer, info, started_at, self._driver_name)
        except OSError:
            logger.exception("Cannot start recording a session in %s", self.root)
            return
        logger.info("Recording session in %s", self._recorder.directory)

    async def _on_session_ended(self, info: SessionInfo | None) -> None:
        folder = self._close(STATUS_COMPLETE, self._clock(), info)
        if folder is not None:
            # Off the main loop: building the page is quick, but it is not the bus's business.
            await asyncio.to_thread(self._write_report, folder)

    def _on_state(self, state: RaceState) -> None:
        self._guarded(lambda recorder: recorder.on_state(state))

    def _on_game_event(self, event: GameEvent) -> None:
        self._guarded(lambda recorder: recorder.on_game_event(event))

    def _on_engineer_event(self, event: EngineerEvent) -> None:
        self._guarded(lambda recorder: recorder.on_engineer_event(event))

    def _on_radio_spoken(self, message: RadioMessage) -> None:
        now = self._clock()
        self._guarded(lambda recorder: recorder.on_radio_spoken(message, now))

    # -- helpers

    def _guarded(self, action: Callable[[SessionRecorder], None]) -> None:
        """Run ``action`` on the open recording. A full disk stops it, not the program."""
        recorder = self._recorder
        if recorder is None:
            return
        try:
            action(recorder)
        except OSError:
            logger.exception(
                "Writing to %s failed: this session is no longer recorded", recorder.directory
            )
            self._recorder = None
            recorder.writer.close()

    def _close(
        self, status: str, ended_at: float | None, info: SessionInfo | None = None
    ) -> Path | None:
        """Finish the open recording. Returns its folder, or ``None`` if there was none."""
        recorder, self._recorder = self._recorder, None
        if recorder is None:
            return None
        try:
            recorder.finish(status, ended_at, info)
        except OSError:
            logger.exception("Could not finish the recording in %s", recorder.directory)
            return None
        logger.info("Session recorded in %s (%s)", recorder.directory, status)
        return recorder.directory

    def _prune(self) -> None:
        """Keep the recordings under the size limit. Never touches the session being recorded."""
        limit = self.config.max_size_mb * 1024 * 1024
        protect = self._recorder.directory if self._recorder else None
        try:
            library.prune(self.root, limit, protect)
        except Exception:
            logger.exception("Could not clean up the old sessions in %s", self.root)

    def _write_report(self, folder: Path | None) -> None:
        """Write ``report.html`` for a finished recording. Never raises: a report is a bonus."""
        if folder is None:
            return
        self._prune()
        if not self.config.auto_report:
            return
        try:
            data = load_session(folder)
            if not data.laps:
                logger.info("No lap was recorded in %s: no report written", folder)
                return
            path = write_report(data, None, report_language(self._language))
            logger.info("Report written to %s", path)
            if self.config.open_report:
                open_in_browser(path)
        except Exception:
            logger.exception("Could not write the report of %s", folder)


def _folder_name(info: SessionInfo | None, started_at: float) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(started_at))
    track = store.slug(info.track_name if info else None)
    kind = info.session_type.value if info else "unknown"
    return f"{stamp}-{track}-{kind}"
