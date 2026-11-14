"""sim area: a simulated race sent as real UDP packets.

See docs/areas/01-telemetria.md for the brief. Keep this file light: every start of
``muretto`` imports it.
"""

from __future__ import annotations

import argparse


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.sim import command

    command.register(subparsers)
