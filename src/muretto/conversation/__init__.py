"""conversation area: talk button, microphone, speech-to-text and language model.

See docs/areas/04-conversazione.md for the brief. Keep this file light: every
start of ``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module

log = logging.getLogger(__name__)


def create_module(ctx: AppContext) -> Module:
    from muretto.conversation.config import ConversationConfig, LLMConfig, load_providers
    from muretto.conversation.llm import ChainClient
    from muretto.conversation.mic import LocalMic
    from muretto.conversation.module import ConversationModule
    from muretto.conversation.stt import GroqWhisper
    from muretto.conversation.usage import UsageCounter
    from muretto.radio.config import AudioConfig
    from muretto.radio.output import LocalOutput

    conv = ctx.config.section("conversation", ConversationConfig)
    llm_config = ctx.config.section("llm", LLMConfig)
    providers, skipped = load_providers(llm_config, ctx.config)
    for reason in skipped:
        log.warning("Language model provider skipped: %s", reason)
    groq_key = str(llm_config.groq.get("api_key", ""))
    usage = UsageCounter(
        llm_config.usage_file,
        daily_limits={p.name: p.daily_requests for p in providers},
        warn_at_pct=llm_config.warn_at_pct,
    )
    audio = ctx.config.section("audio", AudioConfig)
    return ConversationModule(
        ctx,
        conv,
        mic=LocalMic(conv.input_device),
        stt=GroqWhisper(groq_key, conv.stt_api_model),
        llm=ChainClient(providers, llm_config.timeout_s, usage),
        output=LocalOutput(audio.output_device),
        max_tokens=llm_config.max_tokens,
    )


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.conversation import command

    command.register(subparsers)
