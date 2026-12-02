"""Settings of the ``[panel]`` section of config.toml."""

from __future__ import annotations

import re
from dataclasses import dataclass

LOOPBACK = "127.0.0.1"
PIN_PATTERN = re.compile(r"\d{4,12}")


@dataclass(frozen=True, slots=True)
class PanelConfig:
    port: int = 8780
    # Open the panel in the default browser when "muretto panel" starts.
    open_browser: bool = True
    # Let phones and other computers on the home network open the panel. Only works
    # with a PIN: without one the panel stays on this computer.
    lan_access: bool = False
    # The PIN for the home network, 4 to 12 digits. The name ends in "secret" so the
    # log hides it and the panel never sends it to the browser.
    pin_secret: str = ""

    def __post_init__(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError("port must be between 1 and 65535")
        if self.pin_secret and not PIN_PATTERN.fullmatch(self.pin_secret):
            raise ValueError("pin_secret must be 4 to 12 digits")

    @property
    def lan_active(self) -> bool:
        """Whether the panel listens on the network: only with access on and a PIN set."""
        return self.lan_access and bool(self.pin_secret)

    @property
    def host(self) -> str:
        return "0.0.0.0" if self.lan_active else LOOPBACK
