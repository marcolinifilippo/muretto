"""conversation area: talk button, microphone, speech-to-text and language model.

See docs/areas/04-conversazione.md for the brief. Keep this file light: every
start of ``muretto`` imports it, so heavier imports go inside the functions.
"""

from __future__ import annotations

import argparse


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.conversation import command

    command.register(subparsers)
