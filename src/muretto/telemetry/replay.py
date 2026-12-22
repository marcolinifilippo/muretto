"""``muretto replay``: send a recorded session again, as if the game were running.

The packets go out over UDP with the pauses they were recorded with, so
``muretto run`` in another terminal cannot tell the difference from the console.
"""

from __future__ import annotations

import argparse
import socket
import sys
import time
from collections.abc import Callable, Iterable
from pathlib import Path

from muretto.telemetry.recording import RecordingError, read_recording

MAX_SPEED = 100.0


def replay(
    packets: Iterable[tuple[float, bytes]],
    send: Callable[[bytes], object],
    *,
    speed: float = 1.0,
    start_s: float = 0.0,
    report: Callable[[str], None] | None = None,
    report_every_s: float = 5.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Send ``(timestamp, packet)`` pairs at ``speed`` times the recorded pace.

    ``start_s`` skips that many seconds of the recording. Returns the packets sent.
    """
    if not 0 < speed <= MAX_SPEED:
        raise ValueError(f"speed must be more than 0 and at most {MAX_SPEED:g}, got {speed:g}")
    first: float | None = None
    began = clock()
    next_report = report_every_s
    sent = 0
    for timestamp, data in packets:
        if first is None:
            first = timestamp
        position = timestamp - first  # seconds into the recording
        if position < start_s:
            continue
        wait = (position - start_s) / speed - (clock() - began)
        if wait > 0.001:
            sleep(wait)
        send(data)
        sent += 1
        if report is not None and position - start_s >= next_report:
            report(f"{_minutes(position)}  {sent} packets sent")
            next_report += report_every_s
    return sent


def _minutes(seconds: float) -> str:
    return f"{int(seconds // 60):3d}:{int(seconds % 60):02d}"


def cmd_replay(args: argparse.Namespace) -> int:
    from muretto.core.config import ConfigError, load_config

    if args.check:
        return _check(args)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    port = args.port or config.telemetry.port
    if not 0 < args.speed <= MAX_SPEED:
        print(f"Error: --speed must be more than 0 and at most {MAX_SPEED:g}", file=sys.stderr)
        return 1

    print(f"Replaying {args.file} to UDP {args.host}:{port} at {args.speed:g}x")
    print("Start 'muretto run' in another terminal to receive it. Press Ctrl+C to stop.")
    sent = 0
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            target = (args.host, port)

            def send(data: bytes) -> None:
                nonlocal sent
                sock.sendto(data, target)
                sent += 1

            replay(
                read_recording(args.file),
                send,
                speed=args.speed,
                start_s=args.start,
                report=print,
                report_every_s=5.0 * args.speed,
            )
    except RecordingError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"Error: cannot send to {args.host}:{port} ({exc.strerror or exc})", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(f"\nStopped after {sent} packets.")
        return 0
    if sent == 0:
        print("Nothing to send: the recording is empty or --start is past its end.")
        return 1
    print(f"Done: {sent} packets sent.")
    return 0


def _check(args: argparse.Namespace) -> int:
    """The recording through every module on a simulated clock (``muretto.sim.check``)."""
    import json
    import logging

    from muretto.sim import check

    logging.getLogger().setLevel(logging.INFO)
    try:
        result = check.check(read_recording(args.file), laps=args.laps)
    except RecordingError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(check.summary(result))
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)
        name = args.file.name.split(".")[0]
        (args.out / f"{name}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        (args.out / f"{name}.txt").write_text(check.texts(result), encoding="utf-8")
    return 1 if result["errors"] else 0


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("replay", help="Send a recorded session again over UDP")
    parser.add_argument("file", type=Path, help="a file saved by 'muretto record'")
    parser.add_argument(
        "--speed", type=float, default=1.0, help="2 is twice as fast, 0.5 half (default: 1)"
    )
    parser.add_argument(
        "--start", type=float, default=0.0, metavar="SECONDS", help="skip the first seconds"
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="where muretto run is listening (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=None, help="UDP port (default: the one in the configuration)"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="do not send: run every module on the recording with a simulated clock, without "
        "network, microphone or speaker, and report what the engineer would have said",
    )
    parser.add_argument("--out", type=Path, default=None, help="with --check: folder for results")
    parser.add_argument(
        "--laps", type=Path, default=None, help="with --check: lap library to copy and start from"
    )
    parser.set_defaults(func=cmd_replay)
