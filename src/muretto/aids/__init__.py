"""aids area: driving aids that can be turned on and off, per kind of session.

See docs/areas/11-aiuti.md. Keep this file light: every start of ``muretto``
imports it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from muretto.app import AppContext, Module


def create_module(ctx: AppContext) -> Module:
    from muretto.aids import tools  # noqa: F401  (offers the battery tools to the model)
    from muretto.aids.module import AidsModule

    return AidsModule(ctx)
