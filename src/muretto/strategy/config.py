"""The ``[strategy]`` section of ``config.toml``."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StrategyConfig:
    # Most non-critical events (HIGH, NORMAL, LOW) said in one lap of the player.
    # CRITICAL events are never held back.
    max_events_per_lap: int = 4
    # A LOW event goes out only if at least this many of the lap's slots are still
    # free, so the small talk never takes the place of something that matters.
    low_priority_reserve: int = 2

    def __post_init__(self) -> None:
        if self.max_events_per_lap < 0:
            raise ValueError(f"max_events_per_lap must be 0 or more, got {self.max_events_per_lap}")
        if not 0 <= self.low_priority_reserve <= self.max_events_per_lap:
            raise ValueError(
                "low_priority_reserve must be between 0 and max_events_per_lap, "
                f"got {self.low_priority_reserve}"
            )
