"""Application startup: wires together the modules that exist.

How an area plugs in (both hooks are optional and live in ``muretto/<area>/__init__.py``):

- ``create_module(ctx: AppContext) -> Module`` returns the running part of the area.
  ``muretto run`` starts every module found and warns about the areas without one.
- ``register_cli(subparsers) -> None`` adds the area's own subcommands, see ``cli.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import logging
from dataclasses import dataclass
from types import ModuleType
from typing import TYPE_CHECKING, Protocol

from muretto.core.bus import EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config

if TYPE_CHECKING:
    from muretto.idle import IdleWatchdog

logger = logging.getLogger(__name__)

# Areas with a runtime module, in start order: producers of state first. The coach
# comes before the conversation, which offers the coach's tools to the model; the engineer
# too, and it comes before the report so its debrief is in the report of the session.
RUNTIME_AREAS = (
    "telemetry",
    "strategy",
    "aids",
    "radio",
    "coach",
    "engineer",
    "progress",
    "conversation",
    "dashboard",
    "report",
    "panel",
)
# Areas that may add subcommands.
CLI_AREAS = (*RUNTIME_AREAS, "sim", "setup")


@dataclass(frozen=True, slots=True)
class AppContext:
    """What every module receives at creation."""

    config: Config
    bus: EventBus
    catalog: Catalog


class Module(Protocol):
    async def start(self) -> None:
        """Subscribe to the bus and start background tasks. Must return quickly."""
        ...

    async def stop(self) -> None:
        """Cancel background tasks and release devices and sockets."""
        ...


def import_area(area: str, package: str = "muretto") -> ModuleType | None:
    """Import ``<package>.<area>``. A broken or missing area is logged, never fatal."""
    try:
        return importlib.import_module(f"{package}.{area}")
    except ImportError as exc:
        logger.warning("Area '%s' cannot be imported (%s): skipped", area, exc)
        return None


def discover_modules(
    ctx: AppContext, areas: tuple[str, ...] = RUNTIME_AREAS, package: str = "muretto"
) -> tuple[dict[str, Module], list[str]]:
    """Create the module of every area that has one. Returns (modules, missing areas)."""
    modules: dict[str, Module] = {}
    missing: list[str] = []
    for area in areas:
        imported = import_area(area, package)
        factory = getattr(imported, "create_module", None)
        if factory is None:
            missing.append(area)
            continue
        try:
            modules[area] = factory(ctx)
        except Exception:
            logger.exception("Area '%s' failed to start: skipped", area)
            missing.append(area)
    return modules, missing


class App:
    def __init__(
        self, ctx: AppContext, modules: dict[str, Module], idle: IdleWatchdog | None = None
    ) -> None:
        self.ctx = ctx
        self.modules = modules
        self.idle = idle  # optional: switches the app off after a long time without telemetry
        self._stop = asyncio.Event()

    def request_stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        """Start the modules, wait for ``request_stop`` or cancellation, stop them."""
        started: list[tuple[str, Module]] = []
        watcher: asyncio.Task[None] | None = None
        try:
            for name, module in self.modules.items():
                await module.start()
                started.append((name, module))
                logger.info("Module '%s' started", name)
            if self.idle is not None and self.idle.enabled:
                watcher = asyncio.create_task(self.idle.run(), name="idle-watchdog")
            await self._stop.wait()
        finally:
            if watcher is not None:
                watcher.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watcher
            for name, module in reversed(started):
                try:
                    await module.stop()
                except Exception:
                    logger.exception("Module '%s' failed to stop cleanly", name)
