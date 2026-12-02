"""A correction for discord.py 2.7 and DAVE, Discord's end-to-end voice encryption.

Since March 2026 Discord drops voice frames that are not DAVE-encrypted. discord.py 2.7.1
processes the MLS welcome/commit but never tells ``davey`` about the transition, so the session
stays "not ready" and the bot sends plain frames nobody hears (found with the area 8 probe).
``davey`` documents ``prepare_transition`` after a welcome/commit and ``execute_transition`` when
the server says so: this wraps the one discord.py method where both belong.

It touches a private method, so it is limited to the version it was checked with (see the pin in
``pyproject.toml``) and removable: a discord.py that signals the session itself needs no patch.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

CHECKED_VERSION = (2, 7)
_MARK = "_muretto_dave_fix"


def apply_dave_fix() -> bool:
    """Install the correction once. Returns whether it is in place."""
    import discord
    from discord.voice_state import VoiceConnectionState

    original = VoiceConnectionState._execute_transition
    if getattr(original, _MARK, False):
        return True
    if tuple(discord.version_info[:2]) != CHECKED_VERSION:
        logger.warning(
            "discord.py %s was not checked with the DAVE correction: not applying it. "
            "If the bot is silent, install discord.py 2.7 (uv sync --extra discord)",
            discord.__version__,
        )
        return False

    async def execute_transition(self: Any, transition_id: int) -> None:
        version = self.dave_pending_transitions.get(transition_id)
        session = self.dave_session
        if session is not None and version is not None:
            try:
                session.prepare_transition(transition_id, version)
                session.execute_transition(transition_id)
            except Exception:
                logger.warning("DAVE transition %d failed in davey", transition_id, exc_info=True)
        await original(self, transition_id)

    setattr(execute_transition, _MARK, True)
    VoiceConnectionState._execute_transition = execute_transition  # type: ignore[method-assign]
    return True


def encryption_ready(connection: Any) -> bool:
    """Can frames sent now be heard? True when DAVE is off or its session is ready."""
    if connection is None:
        return True
    if getattr(connection, "dave_protocol_version", 0) == 0:
        return True
    return bool(connection.can_encrypt)
