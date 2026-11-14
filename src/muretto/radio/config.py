"""The ``[radio]`` section of ``config.toml``."""

from __future__ import annotations

from dataclasses import dataclass

from muretto.core.types import Priority

# Verbosity level -> least urgent priority that is still spoken.
VERBOSITY_LEVELS: dict[str, Priority] = {
    "essential": Priority.HIGH,
    "normal": Priority.NORMAL,
    "full": Priority.LOW,
}


@dataclass(frozen=True, slots=True)
class RadioConfig:
    # "essential" (critical and high only), "normal" (adds normal) or "full" (everything).
    verbosity: str = "normal"
    # Seconds during which a message with the same dedupe key is not repeated.
    repeat_window_s: float = 60.0
    # Most messages waiting at once; beyond this the least urgent, oldest one is dropped.
    max_queued: int = 20

    def __post_init__(self) -> None:
        if self.verbosity not in VERBOSITY_LEVELS:
            choices = ", ".join(VERBOSITY_LEVELS)
            raise ValueError(f"verbosity must be one of {choices}, not {self.verbosity!r}")
        if self.repeat_window_s < 0:
            raise ValueError("repeat_window_s must not be negative")
        if self.max_queued < 1:
            raise ValueError("max_queued must be at least 1")

    @property
    def least_urgent_spoken(self) -> Priority:
        return VERBOSITY_LEVELS[self.verbosity]
