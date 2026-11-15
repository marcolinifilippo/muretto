"""The running part of the report area: records every session it sees on the bus."""

from __future__ import annotations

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
from muretto.report import store
from muretto.report.config import ReportConfig
from muretto.report.recorder import STATUS_COMPLETE, STATUS_PARTIAL, SessionRecorder
from muretto.report.store import SessionWriter

logger = logging.getLogger(__name__)


class ReportModule:
    def __init__(self, ctx: AppContext, clock: Callable[[], float] = time.time) -> None:
        self._bus = ctx.bus
        self._driver_name = ctx.config.driver.name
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

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        # Stopped in the middle of a session: what was recorded stays, marked partial.
        self._close(STATUS_PARTIAL, None)

    # -- bus handlers. They are quick: a few small appends to local files.

    def _on_session_started(self, info: SessionInfo | None) -> None:
        self._close(STATUS_PARTIAL, None)  # the previous one never said goodbye
        started_at = self._clock()
        try:
            writer = SessionWriter.create(self.root, _folder_name(info, started_at))
            self._recorder = SessionRecorder(writer, info, started_at, self._driver_name)
        except OSError:
            logger.exception("Cannot start recording a session in %s", self.root)
            return
        logger.info("Recording session in %s", self._recorder.directory)

    def _on_session_ended(self, info: SessionInfo | None) -> None:
        self._close(STATUS_COMPLETE, self._clock(), info)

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

    def _close(self, status: str, ended_at: float | None, info: SessionInfo | None = None) -> None:
        recorder, self._recorder = self._recorder, None
        if recorder is None:
            return
        try:
            recorder.finish(status, ended_at, info)
        except OSError:
            logger.exception("Could not finish the recording in %s", recorder.directory)
        else:
            logger.info("Session recorded in %s (%s)", recorder.directory, status)


def _folder_name(info: SessionInfo | None, started_at: float) -> str:
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(started_at))
    track = store.slug(info.track_name if info else None)
    kind = info.session_type.value if info else "unknown"
    return f"{stamp}-{track}-{kind}"
