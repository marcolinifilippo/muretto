"""``muretto record``: save the raw packets of a session to a file."""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from muretto.telemetry.receiver import UdpReceiver
from muretto.telemetry.recording import SUFFIX, RecordingWriter

# Just enough of the packet header to tell the user what is arriving: the format
# (uint16 at offset 0) and the packet id (uint8 at offset 6). Real parsing is elsewhere.
_PACKET_ID_OFFSET = 6
PACKET_NAMES = {
    0: "motion",
    1: "session",
    2: "lap data",
    3: "event",
    4: "participants",
    5: "car setups",
    6: "car telemetry",
    7: "car status",
    8: "final classification",
    9: "lobby info",
    10: "car damage",
    11: "session history",
    12: "tyre sets",
    13: "motion ex",
    14: "time trial",
    15: "lap positions",
}


@dataclass(slots=True)
class RecordSummary:
    path: Path
    packets: int = 0
    duration_s: float = 0.0
    sender: str | None = None
    formats: Counter[int] = field(default_factory=Counter)
    packet_ids: Counter[int] = field(default_factory=Counter)


def default_path(directory: Path | str, now: datetime | None = None) -> Path:
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return Path(directory) / f"{stamp}{SUFFIX}"


async def record(
    host: str,
    port: int,
    path: Path,
    *,
    duration_s: float | None = None,
    report: Callable[[str], None] = print,
    report_every_s: float = 2.0,
    on_listening: Callable[[int], None] | None = None,
    summary: RecordSummary | None = None,
) -> RecordSummary:
    """Record until ``duration_s`` has passed or the task is cancelled (Ctrl+C).

    Pass your own ``summary`` to still have the figures after a cancellation.
    """
    summary = summary if summary is not None else RecordSummary(path=path)
    with RecordingWriter(path) as writer:

        def on_packet(data: bytes, timestamp: float) -> None:
            writer.write(timestamp, data)
            if len(data) > _PACKET_ID_OFFSET:
                summary.formats[int.from_bytes(data[:2], "little")] += 1
                summary.packet_ids[data[_PACKET_ID_OFFSET]] += 1

        receiver = UdpReceiver(host, port, on_packet)
        await receiver.start()
        if on_listening is not None:
            on_listening(receiver.port)
        started = time.monotonic()
        last_count = 0
        try:
            while duration_s is None or time.monotonic() - started < duration_s:
                remaining = (
                    None if duration_s is None else duration_s - (time.monotonic() - started)
                )
                await asyncio.sleep(
                    report_every_s if remaining is None else min(report_every_s, remaining)
                )
                count = receiver.stats.packets
                elapsed = time.monotonic() - started
                if count == 0:
                    report(f"{elapsed:6.0f}s  waiting for packets on UDP port {receiver.port}...")
                else:
                    rate = (count - last_count) / report_every_s
                    report(
                        f"{elapsed:6.0f}s  {count} packets ({rate:.0f}/s) "
                        f"from {receiver.stats.last_sender}"
                    )
                last_count = count
        finally:
            await receiver.stop()
            summary.packets = writer.packets
            summary.duration_s = time.monotonic() - started
            summary.sender = receiver.stats.last_sender
    return summary


def print_summary(summary: RecordSummary) -> None:
    print()
    if summary.packets == 0:
        print("No packets received. Check the game's telemetry settings:")
        print("  UDP Telemetry: On, Broadcast Mode: Off,")
        print("  IP Address: this computer's address (127.0.0.1 if the game runs here),")
        print("  Port: the one shown above, Format: 2025.")
        print("On macOS and Windows the firewall may also ask to allow incoming connections.")
        return
    formats = ", ".join(str(f) for f in sorted(summary.formats))
    print(f"Recorded {summary.packets} packets in {summary.duration_s:.0f}s from {summary.sender}")
    print(f"Packet format: {formats}")
    for packet_id, count in sorted(summary.packet_ids.items()):
        name = PACKET_NAMES.get(packet_id, "unknown")
        print(f"  {packet_id:>3} {name:<22}{count:>8}")
    size_kb = summary.path.stat().st_size / 1024
    print(f"Saved to {summary.path} ({size_kb:.0f} kB)")


def cmd_record(args: argparse.Namespace) -> int:
    from muretto.core.config import ConfigError, load_config

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    telemetry = config.telemetry
    path = args.output or default_path(telemetry.recordings_directory)
    if path.exists():
        print(f"Error: {path} already exists, choose another name", file=sys.stderr)
        return 1

    print(f"Recording UDP {telemetry.host}:{telemetry.port} to {path}")
    print("Press Ctrl+C to stop." if args.duration is None else f"Stops after {args.duration}s.")
    summary = RecordSummary(path=path)

    try:
        asyncio.run(
            record(telemetry.host, telemetry.port, path, duration_s=args.duration, summary=summary)
        )
    except KeyboardInterrupt:
        pass  # the normal way to stop: the file is closed and the summary filled in
    except OSError as exc:
        path.unlink(missing_ok=True)
        print(
            f"Error: cannot listen on UDP port {telemetry.port} ({exc.strerror or exc}). "
            "Is muretto or another telemetry app already running?",
            file=sys.stderr,
        )
        return 1
    print_summary(summary)
    if summary.packets == 0:
        path.unlink(missing_ok=True)
        return 1
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("record", help="Save the game's raw telemetry to a file")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help=f"file to write (default: <recordings_directory>/<date>-<time>{SUFFIX})",
    )
    parser.add_argument("--duration", type=float, default=None, help="stop after this many seconds")
    parser.set_defaults(func=cmd_record)
