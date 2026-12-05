"""A correction for discord.py 2.7 and DAVE, Discord's end-to-end voice encryption.

Since March 2026 Discord drops voice frames that are not DAVE-encrypted. discord.py 2.7.1
processes the MLS welcome/commit but never tells ``davey`` about the transition, so the session
stays "not ready" and the bot sends plain frames nobody hears (found with the area 8 probe).
``davey`` documents ``prepare_transition`` after a welcome/commit and ``execute_transition`` when
the server says so: this wraps the one discord.py method where both belong.

A second hole, found on 5 December: when the group is created with the bot in it, the server
announces the commit (or welcome) with transition id 0 and sends no prepare/execute message at
all, because transition 0 is the first one and applies at once. discord.py then never tells
``davey``, the session stays "active but not ready" for good and Discord drops every frame.
The wrapper of ``received_binary_message`` below prepares and executes transition 0 itself.

It touches private methods, so it is limited to the version it was checked with (see the pin in
``pyproject.toml``) and removable: a discord.py that signals the session itself needs no patch.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any

logger = logging.getLogger(__name__)

CHECKED_VERSION = (2, 7)
_MARK = "_muretto_dave_fix"
OP_COMMIT = 29  # MLS_ANNOUNCE_COMMIT_TRANSITION
OP_WELCOME = 30  # MLS_WELCOME
OP_NAMES = {25: "external sender", 27: "proposals", OP_COMMIT: "commit", OP_WELCOME: "welcome"}


def describe(connection: Any, members: int | None = None) -> str:
    """One line about the DAVE state of a voice connection, for the log. Never raises."""
    if connection is None:
        return "no voice connection"
    session = getattr(connection, "dave_session", None)
    parts = [f"protocol_version={getattr(connection, 'dave_protocol_version', None)}"]
    if session is None:
        parts.append("session=none")
    else:
        parts += [
            f"status={getattr(getattr(session, 'status', None), 'name', None)}",
            f"epoch={getattr(session, 'epoch', None)}",
            f"ready={getattr(session, 'ready', None)}",
        ]
        with contextlib.suppress(Exception):
            parts.append(f"group_members={len(session.get_user_ids())}")
    parts.append(f"pending={sorted(getattr(connection, 'dave_pending_transitions', {}))}")
    if members is not None:
        parts.append(f"channel_members={members}")
    return " ".join(parts)


def apply_dave_fix() -> bool:
    """Install the correction once. Returns whether it is in place."""
    import discord

    state_class = discord.voice_state.VoiceConnectionState
    original = state_class._execute_transition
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
    state_class._execute_transition = execute_transition  # type: ignore[method-assign]
    _wrap_binary_messages()
    return True


def _wrap_binary_messages() -> None:
    from discord.gateway import DiscordVoiceWebSocket

    original = DiscordVoiceWebSocket.received_binary_message
    if getattr(original, _MARK, False):
        return

    async def received_binary_message(self: Any, msg: bytes) -> None:
        await original(self, msg)
        op = msg[2] if len(msg) > 2 else None
        connection = getattr(self, "_connection", None)
        if op not in OP_NAMES or connection is None:
            return
        transition_id = None
        if op in (OP_COMMIT, OP_WELCOME) and len(msg) >= 5:
            transition_id = int.from_bytes(msg[3:5], "big")
        logger.debug("DAVE %s %s: %s", OP_NAMES[op], transition_id, describe(connection))
        session = getattr(connection, "dave_session", None)
        if transition_id == 0 and session is not None and not session.ready:
            version = connection.dave_protocol_version
            try:
                session.prepare_transition(0, version)
                session.execute_transition(0)
            except Exception:
                logger.warning("DAVE transition 0 failed in davey", exc_info=True)
            else:
                logger.info("DAVE: first transition applied (%s)", describe(connection))

    setattr(received_binary_message, _MARK, True)
    DiscordVoiceWebSocket.received_binary_message = received_binary_message  # type: ignore[method-assign]


def encryption_ready(connection: Any) -> bool:
    """Can frames sent now be heard? True when DAVE is off or its session is ready."""
    if connection is None:
        return True
    if getattr(connection, "dave_protocol_version", 0) == 0:
        return True
    return bool(connection.can_encrypt)
