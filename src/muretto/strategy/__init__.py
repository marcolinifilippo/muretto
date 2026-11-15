"""strategy area: deterministic rules that turn RaceState into EngineerEvent.

See docs/areas/02-strategia.md for the brief. Keep this file light: every start
of ``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.strategy.module import StrategyModule

    return StrategyModule(ctx)
