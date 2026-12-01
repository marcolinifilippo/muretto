"""The ``[system]`` section of ``config.toml``."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SystemConfig:
    # On Windows, run muretto with a lower priority than the game so it never
    # takes processor time from it. Ignored on other systems.
    low_priority: bool = True
