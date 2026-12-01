"""Lower the priority of this process so the game always comes first (Windows)."""

from __future__ import annotations

import sys
from typing import Any

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000


def lower_priority(platform: str = sys.platform, kernel32: Any = None) -> bool:
    """Set "below normal" priority on Windows. Returns whether it was applied.

    Does nothing (and returns False) on other systems or if Windows refuses.
    """
    if platform != "win32":
        return False
    try:
        if kernel32 is None:
            import ctypes

            kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetCurrentProcess()
        return bool(kernel32.SetPriorityClass(handle, BELOW_NORMAL_PRIORITY_CLASS))
    except (OSError, AttributeError):
        return False
