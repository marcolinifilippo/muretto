"""setup area: first-run wizard, Windows tuning and install helpers.

See docs/areas/07-windows-e-guide.md. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.setup import command

    command.register(subparsers)
