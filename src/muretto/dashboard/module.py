"""The running part of the dashboard: bus -> latest snapshot -> browsers."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from muretto.dashboard.config import DashboardConfig

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)


class DashboardModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self.config = ctx.config.section("dashboard", DashboardConfig)

    async def start(self) -> None:
        if not self.config.enabled:
            logger.info("Dashboard is off (set enabled = true in [dashboard] to use it)")
            return

    async def stop(self) -> None:
        return
