"""``muretto audio devices`` and ``muretto audio test``."""

from __future__ import annotations

import argparse
import dataclasses
import sys
import time

from muretto.core.catalog import Catalog, CatalogError
from muretto.core.config import ConfigError, load_config

from .config import AudioConfig, RadioConfig, build_speech
from .output import AudioDeviceError, LocalOutput, list_output_devices
from .piper import installed, voice_named
from .speech import SpeechError, close_speech

EXIT_OK = 0
EXIT_FAILED = 1


def register(subparsers: argparse._SubParsersAction) -> None:
    audio = subparsers.add_parser("audio", help="List and test audio devices")
    commands = audio.add_subparsers(dest="audio_command", metavar="command", required=True)

    devices = commands.add_parser("devices", help="List the audio outputs of this computer")
    devices.set_defaults(func=cmd_devices)

    test = commands.add_parser("test", help="Say a radio check on the configured output")
    test.add_argument("--device", default=None, help="output to use instead of the configured one")
    test.add_argument("--text", default=None, help="sentence to say instead of the radio check")
    test.add_argument(
        "--effect",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="force the radio effect on or off (default: as configured)",
    )
    test.set_defaults(func=cmd_test)


def cmd_devices(_: argparse.Namespace) -> int:
    try:
        devices = list_output_devices()
    except AudioDeviceError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    if not devices:
        print("No audio output found.")
        return EXIT_FAILED
    for device in devices:
        mark = "  (default)" if device.is_default else ""
        print(f"{device.index:3}  {device.name}{mark}")
    print('\nSet one in config.toml, section [audio]: output_device = "<name>"')
    return EXIT_OK


def cmd_test(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
        radio = config.section("radio", RadioConfig)
        if args.effect is not None:
            radio = dataclasses.replace(radio, radio_effect=args.effect)
        audio = config.section("audio", AudioConfig)
        lang = config.driver.language
        text = args.text or Catalog.load().render(
            "system.radio_check", {"driver": config.driver.name}, lang
        )
        system, tts = build_speech(radio, lang)
        output = LocalOutput(audio.output_device if args.device is None else args.device)
        wanted = voice_named(radio.voices.get(lang, ""))
        voice = wanted.name if wanted and installed(wanted) else system.voice_for(lang)
        started = time.perf_counter()
        clip = tts.synthesize(text, lang)
        synth_ms = (time.perf_counter() - started) * 1000
        where = output.device.name if output.device else "system default"
        effect = "on" if radio.radio_effect else "off"
        print(f"Voice: {voice}  Output: {where}  Radio effect: {effect}")
        print(f"Saying: {text}  (synthesis {synth_ms:.0f} ms, {clip.duration_s:.1f} s of audio)")
        output.play(clip)
        close_speech(tts)
    except (ConfigError, CatalogError, SpeechError, AudioDeviceError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK
