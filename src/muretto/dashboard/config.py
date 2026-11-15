"""Settings of the ``[dashboard]`` section of config.toml."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class DashboardConfig:
    # The dashboard is opt-in: it opens a port on the network.
    enabled: bool = False
    # "0.0.0.0" lets phones and other computers on the same network connect.
    # Use "127.0.0.1" to keep the page on this computer only.
    host: str = "0.0.0.0"
    port: int = 8765
    # How many times per second the page receives a new state (1 to 20).
    update_hz: float = 4.0

    def __post_init__(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if not 1 <= self.update_hz <= 20:
            raise ValueError("update_hz must be between 1 and 20")
