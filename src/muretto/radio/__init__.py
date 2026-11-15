"""radio area: decides what the engineer says and when, and says it.

See docs/areas/03-radio.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.radio import command

    command.register(subparsers)
