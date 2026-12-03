"""The running part of the aids area: keeps the policy up to date."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from muretto.core.bus import STATE_UPDATED
from muretto.core.config import ConfigError, load_config
from muretto.core.types import RaceState

from .config import AidsConfig
from .policy import AidsPolicy

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

_active: AidsPolicy | None = None
_reload: Callable[[], None] | None = None


def active_policy() -> AidsPolicy:
    """The policy of the running app. Without one (tests, other commands) everything passes."""
    global _active
    if _active is None:
        _active = AidsPolicy()
    return _active


def request_reload() -> bool:
    """Ask the running app to read ``[aids]`` again. Safe to call from any thread."""
    reload = _reload
    if reload is None:
        return False
    reload()
    return True


class AidsModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self._path = ctx.config.path
        self.policy = AidsPolicy(ctx.config.section("aids", AidsConfig))
        self._loop: asyncio.AbstractEventLoop | None = None
        self._unsubscribe: Callable[[], None] | None = None

    async def start(self) -> None:
        global _active, _reload
        self._loop = asyncio.get_running_loop()
        _active = self.policy
        _reload = self._threadsafe_reload
        self._unsubscribe = self._bus.subscribe(STATE_UPDATED, self._on_state)

    async def stop(self) -> None:
        global _active, _reload
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if _active is self.policy:
            _active = None
        _reload = None

    def _on_state(self, state: RaceState) -> None:
        self.policy.session_type = state.session.session_type

    def _threadsafe_reload(self) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self.reload)

    def reload(self) -> None:
        """Read ``[aids]`` again. A file that does not load leaves the settings as they are."""
        if self._path is None:
            return
        try:
            self.policy.config = load_config(self._path).section("aids", AidsConfig)
        except ConfigError as exc:
            logger.warning("Aids not reloaded, the old settings stay: %s", exc)
            return
        logger.info("Aids settings reloaded")
