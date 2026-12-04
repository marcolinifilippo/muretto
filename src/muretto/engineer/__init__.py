"""engineer area: the race engineer's talks (briefing, debrief) and its qualifying and
undercut calls.

See docs/areas/12-ingegnere.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.engineer import tools  # noqa: F401  (offers the engineer's tools to the model)
    from muretto.engineer.module import EngineerModule

    return EngineerModule(ctx)
