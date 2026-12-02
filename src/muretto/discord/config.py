"""The ``[discord]`` section of ``config.toml``."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DiscordConfig:
    """Only read when ``[audio] output = "discord"``.

    The bot joins the voice channel where ``user_id`` is, follows that user from channel to
    channel and leaves when the user does. The token is a secret: it lives in ``config.toml``
    only and is never logged.
    """

    # Bot token (Discord developer portal > your application > Bot).
    token: str = ""
    # Server (guild) the bot was invited to. Developer Mode > right click on the server icon.
    guild_id: int = 0
    # Your own Discord user ID. Developer Mode > right click on your name.
    user_id: int = 0

    def missing(self) -> list[str]:
        """Names of the keys that must be set to use the Discord output."""
        wanted = (("token", self.token), ("guild_id", self.guild_id), ("user_id", self.user_id))
        return [name for name, value in wanted if not value]
