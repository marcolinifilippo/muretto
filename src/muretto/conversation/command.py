"""``muretto mic devices`` and ``muretto mic test``."""

from __future__ import annotations

import argparse
import sys
import time

from muretto.core.config import ConfigError, load_config

from .config import ConversationConfig
from .mic import LocalMic, MicError, list_input_devices

EXIT_OK = 0
EXIT_FAILED = 1


def register(subparsers: argparse._SubParsersAction) -> None:
    mic = subparsers.add_parser("mic", help="List and test microphones")
    commands = mic.add_subparsers(dest="mic_command", metavar="command", required=True)

    devices = commands.add_parser("devices", help="List the microphones of this computer")
    devices.set_defaults(func=cmd_devices)

    test = commands.add_parser("test", help="Record a few seconds and play them back")
    test.add_argument(
        "--device", default=None, help="microphone to use instead of the configured one"
    )
    test.add_argument("--seconds", type=float, default=4.0, help="how long to record (default 4)")
    test.set_defaults(func=cmd_test)


def cmd_devices(_: argparse.Namespace) -> int:
    try:
        devices = list_input_devices()
    except MicError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if not devices:
        print("No microphone found.")
        return EXIT_FAILED
    for device in devices:
        mark = "  (default)" if device.is_default else ""
        print(f"{device.index:3}  {device.name}{mark}")
    print('\nSet one in config.toml, section [conversation]: input_device = "<name>"')
    return EXIT_OK


def level_dbfs(pcm: bytes) -> float | None:
    """Peak level in dBFS, ``None`` for silence or no audio."""
    import math
    import struct

    count = len(pcm) // 2
    if not count:
        return None
    peak = max(abs(v) for v in struct.unpack(f"<{count}h", pcm[: count * 2]))
    return 20 * math.log10(peak / 32768) if peak else None


def cmd_test(args: argparse.Namespace) -> int:
    from muretto.radio.config import AudioConfig
    from muretto.radio.output import AudioDeviceError, LocalOutput

    try:
        config = load_config(args.config)
        conv = config.section("conversation", ConversationConfig)
        audio = config.section("audio", AudioConfig)
        mic = LocalMic(conv.input_device if args.device is None else args.device)
        output = LocalOutput(audio.output_device)
        print(f"Microphone: {mic.device_name}. Speak now for {args.seconds:.0f} seconds...")
        mic.start()
        time.sleep(args.seconds)
        clip = mic.stop()
        peak = level_dbfs(clip.pcm)
        shown = "silence" if peak is None else f"{peak:.0f} dBFS"
        print(f"Recorded {clip.duration_s:.1f} s, peak {shown}. Playing it back...")
        if peak is not None and peak < -30:
            print("Very quiet: move closer or pick another microphone.")
        output.play(clip)
    except (ConfigError, MicError, AudioDeviceError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK
