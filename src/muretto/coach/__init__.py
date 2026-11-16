"""coach area: tells the driver, with measured data, where time and tyres go.

See docs/areas/09-coach.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.coach.module import CoachModule

    return CoachModule(ctx)


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.coach import commands

    commands.register(subparsers)
