"""dashboard area: a read-only live web page about the race.

See docs/areas/05-dashboard.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.dashboard.module import DashboardModule

    return DashboardModule(ctx)
