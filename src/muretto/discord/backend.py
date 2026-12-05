"""The real Discord client, on top of ``discord.py``. The only file that imports it.

Not covered by the automated tests (they need Discord): ``python -m muretto.discord.probe``
exercises it by hand. The logic around it is in ``output.py`` and is tested with a fake.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes.util
import io
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from muretto.discord.config import DiscordConfig
from muretto.discord.dave import apply_dave_fix, describe, encryption_ready
from muretto.discord.output import DiscordFatal, DiscordUnavailable

logger = logging.getLogger(__name__)

OPUS_HINT = {
    "darwin": "install it with: brew install opus",
    "win32": "put opus.dll next to the program or on the PATH",
}


def load_opus() -> None:
    """Make sure libopus is loaded. Raises ``DiscordFatal`` with what to do if it is missing."""
    import sys

    import discord

    if discord.opus.is_loaded():
        return
    candidates = [
        ctypes.util.find_library("opus"),
        "/opt/homebrew/lib/libopus.dylib",
        "/usr/local/lib/libopus.dylib",
        "opus.dll",
        "libopus-0.dll",
    ]
    for name in candidates:
        if not name:
            continue
        try:
            discord.opus.load_opus(name)
        except OSError:
            continue
        logger.debug("libopus loaded from %s", name)
        return
    hint = OPUS_HINT.get(sys.platform, "install the libopus package of your system")
    raise DiscordFatal(f"the Opus library (libopus) was not found: {hint}")


class DiscordPyVoice:
    def __init__(self, client: Any) -> None:
        self._vc = client

    @property
    def channel_id(self) -> int:
        return self._vc.channel.id

    def is_connected(self) -> bool:
        return bool(self._vc.is_connected())

    def is_ready(self) -> bool:
        return self.is_connected() and encryption_ready(getattr(self._vc, "_connection", None))

    def diagnostics(self) -> str:
        """The DAVE state and the people in the channel, for the log."""
        channel = getattr(self._vc, "channel", None)
        members = len(getattr(channel, "members", []) or []) or None
        return describe(getattr(self._vc, "_connection", None), members)

    @property
    def rtt_s(self) -> float | None:
        """Average round trip of the voice connection, None until it has measured one."""
        value = getattr(self._vc, "average_latency", None)
        if isinstance(value, int | float) and 0 < value < 10:
            return float(value)
        return None

    async def play(self, pcm: bytes) -> None:
        import discord

        done = asyncio.Event()
        loop = asyncio.get_running_loop()
        source = discord.PCMAudio(io.BytesIO(pcm))
        if self._vc.is_playing():
            self._vc.stop()
        self._vc.play(source, after=lambda _error: loop.call_soon_threadsafe(done.set))
        await done.wait()

    def cut(self) -> None:
        if self._vc.is_playing():
            self._vc.stop()

    async def move_to(self, channel_id: int) -> None:
        channel = self._vc.guild.get_channel(channel_id)
        if channel is None:
            raise DiscordUnavailable("the new voice channel is not visible to the bot")
        await self._vc.move_to(channel)

    async def disconnect(self) -> None:
        await self._vc.disconnect(force=True)


class DiscordPyBackend:
    def __init__(self, config: DiscordConfig) -> None:
        self._config = config
        self._client: Any = None
        self._task: asyncio.Task[None] | None = None
        self._callback: Callable[[int | None], Awaitable[None]] | None = None

    async def start(self, on_user_channel: Callable[[int | None], Awaitable[None]]) -> None:
        try:
            import discord
        except ImportError as exc:
            raise DiscordFatal(
                "the Discord output needs the 'discord' extra (uv sync --extra discord)"
            ) from exc
        load_opus()
        apply_dave_fix()

        config = self._config
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True  # neither is a privileged intent: no portal switch needed
        client = discord.Client(intents=intents)
        self._client = client
        self._callback = on_user_channel
        ready = asyncio.Event()

        @client.event
        async def on_ready() -> None:
            ready.set()
            await self._report_user_channel()  # also after a gateway reconnect

        @client.event
        async def on_voice_state_update(member: Any, _before: Any, after: Any) -> None:
            if member.id == config.user_id and member.guild.id == config.guild_id:
                channel = after.channel
                await on_user_channel(channel.id if channel is not None else None)

        self._task = asyncio.create_task(client.start(config.token), name="discord-gateway")
        waiter = asyncio.create_task(ready.wait())
        try:
            await asyncio.wait(
                {self._task, waiter}, timeout=30, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            waiter.cancel()
        if self._task.done():
            error = self._task.exception()
            if isinstance(error, discord.LoginFailure):
                raise DiscordFatal("Discord refused the token: check [discord] token") from error
            raise ConnectionError(str(error) if error else "the gateway closed") from error
        if not ready.is_set():
            raise TimeoutError("Discord did not answer in 30 s")
        if client.get_guild(config.guild_id) is None:
            raise DiscordFatal(
                f"the bot is not in the server {config.guild_id}: invite it, or fix guild_id"
            )

    async def _report_user_channel(self) -> None:
        guild = self._client.get_guild(self._config.guild_id)
        if guild is None or self._callback is None:
            return
        found = next(
            (c.id for c in guild.voice_channels if self._config.user_id in c.voice_states), None
        )
        await self._callback(found)

    def alive(self) -> bool:
        return self._task is not None and not self._task.done()

    async def join(self, channel_id: int) -> DiscordPyVoice:
        channel = self._client.get_channel(channel_id)
        if channel is None:
            raise DiscordUnavailable("the bot cannot see your voice channel (View Channels?)")
        stale = channel.guild.voice_client
        if stale is not None:
            with contextlib.suppress(Exception):
                await stale.disconnect(force=True)
        return DiscordPyVoice(await channel.connect(timeout=30, reconnect=True))

    async def close(self) -> None:
        if self._client is not None:
            with contextlib.suppress(Exception):
                await self._client.close()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
