"""The running part of the telemetry area: socket -> parser -> state -> bus.

Next to the state, every packet also goes to the lap trace builder, which publishes
one ``LapTrace`` on ``lap.completed`` each time a car crosses the line.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING, Any

from muretto.core.bus import (
    GAME_EVENT,
    LAP_COMPLETED,
    PTT_PRESSED,
    PTT_RELEASED,
    SESSION_ENDED,
    SESSION_STARTED,
    STATE_UPDATED,
)
from muretto.core.config import parse_destinations
from muretto.core.types import GameEventType, LapTrace, RaceState, SessionInfo, SessionType
from muretto.telemetry import monitor
from muretto.telemetry.events import EventTranslator
from muretto.telemetry.laps import LapTraceBuilder
from muretto.telemetry.packets import Packet, PacketEvent, PacketSession, Parser
from muretto.telemetry.receiver import UdpReceiver
from muretto.telemetry.recording import RecordingWriter
from muretto.telemetry.state import StateBuilder

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

# How often the state is summed up in one line of the log.
STATUS_LINE_EVERY_S = 5.0


class TelemetryModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self._config = ctx.config.telemetry
        self.parser = Parser()
        self.builder = StateBuilder()
        self.events = EventTranslator()
        self.laps = LapTraceBuilder()
        self._lap_failures = 0
        self.receiver = UdpReceiver(
            self._config.host,
            self._config.port,
            self._on_packet,
            parse_destinations(self._config.forward),
        )
        self._dirty = False
        self._tasks: list[asyncio.Task[None]] = []
        # Events are published as they come, not at the pace of the state.
        self._pending: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        # The session announced with session.started and not yet closed.
        self._open_uid: int | None = None
        self._open_info: SessionInfo | None = None
        self._announced_uid: int | None = None
        self._last_state: RaceState | None = None
        # The raw packets, also saved to a file when [telemetry] save_recording is on.
        self.recording: RecordingWriter | None = None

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
        if self._config.save_recording:
            self._open_recording()
        self._tasks = [
            asyncio.create_task(self._publish_loop(), name="telemetry-publish"),
            asyncio.create_task(self._event_loop(), name="telemetry-events"),
        ]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._tasks = []
        await self.receiver.stop()
        self._close_recording()
        logger.info(
            "Telemetry stopped: %d packets received, %s",
            self.receiver.stats.packets,
            self.parser.stats,
        )

    def _open_recording(self) -> None:
        from muretto.telemetry.record import default_path

        path = default_path(self._config.recordings_directory)
        try:
            self.recording = RecordingWriter(path)
        except OSError as exc:
            logger.error("Recording not saved: cannot write %s (%s)", path, exc.strerror or exc)
            return
        logger.info("Saving the raw packets to %s", path)

    def _close_recording(self) -> None:
        if self.recording is None:
            return
        recording, self.recording = self.recording, None
        try:
            recording.close()
        except OSError as exc:
            logger.error("Recording %s not closed cleanly (%s)", recording.path, exc)
            return
        logger.info("Recording saved: %d packets in %s", recording.packets, recording.path)

    def _record(self, data: bytes, timestamp: float) -> None:
        if self.recording is None:
            return
        try:
            self.recording.write(timestamp, data)
        except (OSError, ValueError) as exc:
            # A full disk must not stop the race: stop recording, say so once.
            logger.error("Recording stopped after %d packets: %s", self.recording.packets, exc)
            self._close_recording()

    def _on_packet(self, data: bytes, timestamp: float) -> None:
        self._record(data, timestamp)
        packet = self.parser.parse(data)
        if packet is None:
            return
        self._feed_laps(packet)
        if isinstance(packet, PacketEvent):
            self._on_event(packet, timestamp)
            return
        if not self.builder.feed(packet, timestamp):
            return
        self._dirty = True
        uid = self.builder.session_uid
        if uid != self._announced_uid:
            self._close_session(timestamp)  # the previous one, if it never said goodbye
            if isinstance(packet, PacketSession):
                self._announced_uid = self._open_uid = uid
                self._open_info = self.builder.session_info()
                self._pending.put_nowait((SESSION_STARTED, self._open_info))
        elif uid == self._open_uid and isinstance(packet, PacketSession):
            self._open_info = self.builder.session_info()

    def _feed_laps(self, packet: Packet) -> None:
        try:
            traces = self.laps.feed(packet)
        except Exception:
            # A bug in the lap traces must not stop the race state and the engineer.
            self._lap_failures += 1
            if self._lap_failures == 1:
                logger.exception("Cannot build the lap traces (further failures not logged)")
            return
        for trace in traces:
            self._pending.put_nowait((LAP_COMPLETED, trace))

    def _on_event(self, packet: PacketEvent, timestamp: float) -> None:
        uid = packet.header.session_uid
        # Buttons work everywhere, also in the menus (uid 0). Anything else from no
        # session, or from one that was left, is dropped.
        if packet.code != "BUTN" and (uid == 0 or self.builder.has_left(uid)):
            return
        if packet.code == "SSTA" and uid == self._announced_uid:
            restarted = self._open_uid is None or self.builder.session_time_s > 1.0
            if restarted:
                # The same session begins again: forget it and announce it anew.
                self._close_session(timestamp)
                self.builder.restart()
                self._announced_uid = None
        for event in self.events.translate(packet, timestamp):
            if event.type is GameEventType.OVERTAKE and not self._racing():
                continue  # in qualifying the game calls every change in the times an overtake
            self._pending.put_nowait((GAME_EVENT, event))
        if packet.code == "SEND" and uid == self._open_uid:
            self._close_session(timestamp)

    def _racing(self) -> bool:
        info = self.builder.session_info()
        return info is not None and info.session_type is SessionType.RACE

    def _close_session(self, timestamp: float) -> None:
        """Publish session.ended once, and let go of any button still held."""
        if self._open_uid is None:
            return
        self._open_uid = None
        for event in self.events.release_all(timestamp):
            self._pending.put_nowait((GAME_EVENT, event))
        self._pending.put_nowait((SESSION_ENDED, self._open_info))

    async def _event_loop(self) -> None:
        while True:
            topic, payload = await self._pending.get()
            self._log(topic, payload)
            await self._bus.publish(topic, payload)
            if (
                topic == GAME_EVENT
                and payload.type is GameEventType.UDP_ACTION
                and payload.data["action"] == self._config.ptt_action
            ):
                await self._bus.publish(PTT_PRESSED if payload.data["pressed"] else PTT_RELEASED)

    def _log(self, topic: str, payload: Any) -> None:
        if topic == GAME_EVENT:
            line = monitor.describe_event(payload, self._last_state)
            if line:
                logger.info("Event: %s", line)
        elif topic == SESSION_STARTED:
            logger.info("Session started: %s", monitor.describe_session(payload))
        elif topic == SESSION_ENDED:
            logger.info("Session ended")
        elif topic == LAP_COMPLETED:
            _log_lap(payload)

    async def _publish_loop(self) -> None:
        interval = 1.0 / self._config.publish_hz
        failures = 0
        loop = asyncio.get_running_loop()
        next_line = 0.0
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
                self._last_state = state
                if loop.time() >= next_line:
                    next_line = loop.time() + STATUS_LINE_EVERY_S
                    logger.info("%s", monitor.describe_state(state))
                await self._bus.publish(STATE_UPDATED, state)


def _log_lap(trace: LapTrace) -> None:
    context = trace.context
    known = sum(value is not None for value in trace.time_s)
    level = logging.INFO if context.is_player else logging.DEBUG
    logger.log(
        level,
        "Lap trace: %s lap %d, %s, %d of %d points%s",
        context.driver_name or f"car {context.car_index}",
        context.lap,
        f"{context.lap_time_ms / 1000:.3f} s" if context.lap_time_ms else "no time",
        known,
        len(trace),
        "" if context.valid is not False else ", invalid",
    )
