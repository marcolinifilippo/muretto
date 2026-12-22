"""progress area: the driver's history on each track, the errors that come back, and
whether they are getting better.

See docs/areas/14-progressi.md. Keep this file light: every start of ``muretto`` imports
it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.progress import tools  # noqa: F401  (offers the tool to the model)
    from muretto.progress.module import ProgressModule

    return ProgressModule(ctx)


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.progress import command

    command.register(subparsers)
