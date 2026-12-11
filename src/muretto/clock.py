"""A clock that keeps counting while the computer sleeps.

``time.monotonic()`` stops during sleep on macOS (and is not guaranteed to count it on
Windows), so after a night asleep it says no time has passed. The idle shutdown needs the
opposite: the time since the last packet must include the sleep. The wall clock counts
it but jumps when the user or the network changes the time, so each system gets its own
monotonic clock that includes sleep. Only the difference between two readings means
anything.
"""

from __future__ import annotations

import sys
import time


def _windows_clock():
    import ctypes

    get_tick = ctypes.windll.kernel32.GetTickCount64
    get_tick.restype = ctypes.c_uint64
    # Milliseconds since boot, sleep and hibernation included. Resolution ~15 ms.
    return lambda: get_tick() / 1000.0


def _pick_clock():
    if sys.platform == "darwin":
        return lambda: time.clock_gettime(time.CLOCK_MONOTONIC)  # counts sleep on macOS
    if sys.platform == "win32":
        try:
            return _windows_clock()
        except (AttributeError, OSError):
            return time.time
    boottime = getattr(time, "CLOCK_BOOTTIME", None)
    if boottime is not None:  # Linux: not a supported system, but the same idea
        return lambda: time.clock_gettime(boottime)
    return time.monotonic


awake_clock = _pick_clock()
"""Seconds from an arbitrary start, never going back, counting the time asleep."""
