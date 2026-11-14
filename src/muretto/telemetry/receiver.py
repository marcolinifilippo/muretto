"""UDP receiver: hands every datagram from the game to a callback.

It listens on the configured address; ``0.0.0.0`` accepts both a console on the
local network and a game on this same computer sending to ``127.0.0.1``.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# Called with (packet, arrival time in Unix seconds). Runs on the event loop: keep it quick.
PacketHandler = Callable[[bytes, float], None]


@dataclass(slots=True)
class ReceiverStats:
    packets: int = 0
    bytes: int = 0
    handler_errors: int = 0
    last_sender: str | None = None  # IP address of the last packet's sender
    last_packet_at: float | None = None  # Unix seconds


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self, handler: PacketHandler, stats: ReceiverStats) -> None:
        self._handler = handler
        self._stats = stats

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        now = time.time()
        stats = self._stats
        stats.packets += 1
        stats.bytes += len(data)
        stats.last_sender = addr[0]
        stats.last_packet_at = now
        try:
            self._handler(data, now)
        except Exception:
            # One bad packet must never stop the stream. Log the first, count the rest.
            stats.handler_errors += 1
            if stats.handler_errors == 1:
                logger.exception("Packet handler failed (further failures are only counted)")

    def error_received(self, exc: Exception) -> None:
        # Windows reports ICMP "port unreachable" here after we send nothing: harmless.
        logger.debug("UDP socket error ignored: %s", exc)


class UdpReceiver:
    def __init__(self, host: str, port: int, handler: PacketHandler) -> None:
        self.host = host
        self.port = port  # after start() this is the real port, also when 0 was asked
        self.stats = ReceiverStats()
        self._handler = handler
        self._transport: asyncio.DatagramTransport | None = None

    async def start(self) -> None:
        """Bind the socket. Raises ``OSError`` if the port is taken."""
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: _Protocol(self._handler, self.stats), local_addr=(self.host, self.port)
        )
        self.port = self._transport.get_extra_info("sockname")[1]
        logger.info("Listening for telemetry on UDP %s:%d", self.host, self.port)

    async def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None
            # The socket is really closed on the next loop turn: wait for it, so the
            # port is free as soon as stop() returns.
            await asyncio.sleep(0)
