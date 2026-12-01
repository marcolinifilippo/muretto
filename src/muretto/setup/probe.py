"""Check that the game's telemetry reaches this computer."""

from __future__ import annotations

import errno
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass

from muretto.telemetry.packets import PACKET_FORMAT_2025


@dataclass(frozen=True, slots=True)
class ProbeResult:
    packets: int = 0
    recognised: int = 0  # packets in the F1 25 format
    sender: str | None = None
    port_busy: bool = False

    @property
    def ok(self) -> bool:
        return self.recognised > 0


def probe_telemetry(
    host: str,
    port: int,
    seconds: float,
    enough: int = 5,
    on_tick: Callable[[float], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> ProbeResult:
    """Listen on the telemetry port until ``enough`` packets arrive or ``seconds`` pass."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((host, port))
    except OSError as exc:
        sock.close()
        if exc.errno in (errno.EADDRINUSE, getattr(errno, "WSAEADDRINUSE", errno.EADDRINUSE)):
            return ProbeResult(port_busy=True)
        raise
    packets = recognised = 0
    sender: str | None = None
    with sock:
        sock.settimeout(0.5)
        deadline = clock() + seconds
        while clock() < deadline and recognised < enough:
            try:
                data, addr = sock.recvfrom(4096)
            except TimeoutError:
                if on_tick:
                    on_tick(deadline - clock())
                continue
            except ConnectionResetError:  # Windows: ICMP "port unreachable", harmless
                continue
            packets += 1
            sender = addr[0]
            if len(data) >= 2 and int.from_bytes(data[:2], "little") == PACKET_FORMAT_2025:
                recognised += 1
    return ProbeResult(packets, recognised, sender)
