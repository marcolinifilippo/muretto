"""The ``[system]`` section of ``config.toml``."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SystemConfig:
    # On Windows, run muretto with a lower priority than the game so it never
    # takes processor time from it. Ignored on other systems.
    low_priority: bool = True
    # Switch muretto off after this many minutes without any telemetry packet. 0: never.
    idle_shutdown_min: int = 60

    def __post_init__(self) -> None:
        if self.idle_shutdown_min < 0:
            raise ValueError(
                f"idle_shutdown_min must be 0 (never) or more, got {self.idle_shutdown_min}"
            )
