"""telemetry area: receives the game's UDP packets and maintains RaceState.

See docs/areas/01-telemetria.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.telemetry import record

    record.register(subparsers)
