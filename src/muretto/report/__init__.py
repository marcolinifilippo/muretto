"""report area: records each session and writes the end-of-session report.

See docs/areas/06-report.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.report.module import ReportModule

    return ReportModule(ctx)


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.report import commands

    commands.register(subparsers)
