"""discord area: optional audio output through a Discord bot (area 8).

See docs/areas/08-discord.md for the brief and docs/guida-discord.md for the setup.
Keep this file light: it is imported at every start of ``muretto``, so ``discord.py`` is
only imported inside the functions that need it.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.core.config import Config
    from muretto.core.interfaces import AudioOutput

logger = logging.getLogger(__name__)


def build_output(config: Config, fallback: AudioOutput) -> AudioOutput:
    """The Discord output if it can be set up, otherwise ``fallback`` and a clear error.

    A setup problem must not take the radio down with it: the engineer keeps talking on the
    local output while the log says what to fix.
    """
    from muretto.core.config import ConfigError
    from muretto.discord.config import DiscordConfig

    try:
        settings = config.section("discord", DiscordConfig)
    except ConfigError as exc:
        logger.error("Discord output not used: %s. Speaking on the local output", exc)
        return fallback
    missing = settings.missing()
    if missing:
        logger.error(
            "Discord output not used: [discord] %s not set in config.toml. "
            "Speaking on the local output",
            ", ".join(missing),
        )
        return fallback
    try:
        import discord  # noqa: F401
    except ImportError:
        logger.error(
            "Discord output not used: the 'discord' extra is not installed "
            "(uv sync --extra discord). Speaking on the local output"
        )
        return fallback
    from muretto.discord.backend import DiscordPyBackend, load_opus
    from muretto.discord.output import DiscordFatal, DiscordOutput

    try:
        load_opus()
    except DiscordFatal as exc:
        logger.error("Discord output not used: %s. Speaking on the local output", exc)
        return fallback
    return DiscordOutput(lambda: DiscordPyBackend(settings), fallback)
