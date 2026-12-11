"""UDP receiver: hands every datagram from the game to a callback.

It listens on the configured address; ``0.0.0.0`` accepts both a console on the
local network and a game on this same computer sending to ``127.0.0.1``.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass

from muretto.clock import awake_clock

logger = logging.getLogger(__name__)

# Called with (packet, arrival time in Unix seconds). Runs on the event loop: keep it quick.
PacketHandler = Callable[[bytes, float], None]


@dataclass(slots=True)
class ReceiverStats:
    packets: int = 0
    bytes: int = 0
    handler_errors: int = 0
    forwarded: int = 0  # packets sent on, summed over the destinations
    forward_errors: int = 0  # packets that could not be sent on, summed over the destinations
    last_sender: str | None = None  # IP address of the last packet's sender
    last_packet_at: float | None = None  # Unix seconds
    # Same moment on the clock that counts sleep too (muretto.clock): for the idle shutdown.
    last_packet_awake: float | None = None


class Forwarder:
    """Sends every packet on, as it is, to other programs' addresses.

    One unbound UDP socket of its own, never the one muretto listens on: whatever happens to a
    destination (nobody there, an ICMP "port unreachable", a full buffer) stays here. A send
    that cannot go is counted and dropped, and said once per destination: it never raises and
    never waits. Names are resolved when it starts, not per packet.
    """

    MAX_BUFFERED = 256 * 1024  # bytes waiting in the socket before we drop instead of queueing

    def __init__(self, destinations: list[tuple[str, int]], stats: ReceiverStats) -> None:
        self._wanted = destinations
        self._stats = stats
        self._targets: list[tuple[str, int]] = []
        self._transport: asyncio.DatagramTransport | None = None
        self._told: set[tuple[str, int]] = set()

    @property
    def targets(self) -> list[tuple[str, int]]:
        """The resolved addresses packets are sent to."""
        return list(self._targets)

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        for host, port in self._wanted:
            try:
                infos = await loop.getaddrinfo(
                    host, port, family=socket.AF_INET, type=socket.SOCK_DGRAM
                )
            except OSError as exc:
                logger.warning("Not forwarding to %s:%d: cannot resolve it (%s)", host, port, exc)
                continue
            address = infos[0][4][:2]
            if address not in self._targets:
                self._targets.append(address)
        if not self._targets:
            return
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: _SendProtocol(self._failed),
            local_addr=("0.0.0.0", 0),  # Windows needs a bound socket, any free port
            family=socket.AF_INET,
        )
        logger.info(
            "Forwarding every packet to %s",
            ", ".join(f"{host}:{port}" for host, port in self._targets),
        )

    def send(self, data: bytes) -> None:
        transport = self._transport
        if transport is None:
            return
        if transport.get_write_buffer_size() > self.MAX_BUFFERED:
            self._stats.forward_errors += len(self._targets)
            return
        for target in self._targets:
            try:
                transport.sendto(data, target)
            except Exception as exc:  # never let a destination reach the receiving path
                self._failed(target, exc)
            else:
                self._stats.forwarded += 1

    def _failed(self, target: tuple[str, int] | None, exc: Exception) -> None:
        self._stats.forward_errors += 1
        key = target or ("?", 0)
        if key not in self._told:
            self._told.add(key)
            where = f"{key[0]}:{key[1]}" if target else "a destination"
            logger.warning(
                "Cannot forward to %s (%s). Further failures are only counted", where, exc
            )

    def stop(self) -> None:
        if self._transport is not None:
            self._transport.close()
            self._transport = None


class _SendProtocol(asyncio.DatagramProtocol):
    def __init__(self, failed: Callable[[tuple[str, int] | None, Exception], None]) -> None:
        self._failed = failed

    def error_received(self, exc: Exception) -> None:
        # ICMP "port unreachable" when the other program is not running: expected, harmless.
        self._failed(None, exc)


class _Protocol(asyncio.DatagramProtocol):
    def __init__(
        self, handler: PacketHandler, stats: ReceiverStats, forwarder: Forwarder | None
    ) -> None:
        self._handler = handler
        self._stats = stats
        self._forwarder = forwarder

    def datagram_received(self, data: bytes, addr: tuple) -> None:
        now = time.time()
        stats = self._stats
        stats.packets += 1
        stats.bytes += len(data)
        stats.last_sender = addr[0]
        stats.last_packet_at = now
        stats.last_packet_awake = awake_clock()
        if self._forwarder is not None:
            self._forwarder.send(data)  # first of all: the other program must not wait for us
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
    def __init__(
        self,
        host: str,
        port: int,
        handler: PacketHandler,
        forward: list[tuple[str, int]] | None = None,
    ) -> None:
        self.host = host
        self.port = port  # after start() this is the real port, also when 0 was asked
        self.stats = ReceiverStats()
        self._handler = handler
        self._transport: asyncio.DatagramTransport | None = None
        self._forwarder = Forwarder(forward, self.stats) if forward else None

    async def start(self) -> None:
        """Bind the socket. Raises ``OSError`` if the port is taken."""
        loop = asyncio.get_running_loop()
        if self._forwarder is not None:
            await self._forwarder.start()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: _Protocol(self._handler, self.stats, self._forwarder),
            local_addr=(self.host, self.port),
        )
        self.port = self._transport.get_extra_info("sockname")[1]
        logger.info("Listening for telemetry on UDP %s:%d", self.host, self.port)

    async def stop(self) -> None:
        if self._forwarder is not None:
            self._forwarder.stop()
        if self._transport is not None:
            self._transport.close()
            self._transport = None
            # The socket is really closed on the next loop turn: wait for it, so the
            # port is free as soon as stop() returns.
            await asyncio.sleep(0)
