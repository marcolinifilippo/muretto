"""radio area: decides what the engineer says and when, and says it.

See docs/areas/03-radio.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.radio.config import AudioConfig, RadioConfig
    from muretto.radio.module import RadioModule
    from muretto.radio.output import LocalOutput
    from muretto.radio.speech import CachedSpeech, system_voice

    radio = ctx.config.section("radio", RadioConfig)
    audio = ctx.config.section("audio", AudioConfig)
    voice = system_voice(radio.voices)
    voice.voice_for(ctx.config.driver.language)  # fail now, not at the first call
    tts = CachedSpeech(voice, radio.cached_phrases)
    return RadioModule(ctx, tts=tts, output=LocalOutput(audio.output_device))


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.radio import command

    command.register(subparsers)
