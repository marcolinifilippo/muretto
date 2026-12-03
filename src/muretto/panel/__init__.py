"""panel area: the management page opened with ``muretto panel``.

See docs/areas/10-pannello.md for the brief. Keep this file light: every start of
``muretto`` imports it, so heavier imports go inside the functions.

Two hooks:

- ``register_cli``: the ``muretto panel`` command (the server that starts and stops run);
- ``create_module``: inside ``muretto run``, a tiny reporter that tells the panel when
  telemetry arrives. Without the panel it does nothing.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


class _Idle:
    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None


def create_module(ctx: AppContext) -> Module:
    from muretto.panel.status import STATUS_ENV, StatusReporter

    path = os.environ.get(STATUS_ENV)
    if not path:
        return _Idle()
    return StatusReporter(ctx, Path(path))


def register_cli(subparsers: argparse._SubParsersAction) -> None:
    from muretto.panel import command

    command.register(subparsers)
