"""Talk button: when to start and stop listening.

The game only sends button state when it changes, so a lost release packet
would leave the button "held" forever. Every recording therefore has a hard
limit (``max_listen_s``), checked by ``tick`` from the module's timer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum


class StopReason(Enum):
    RELEASED = "released"  # hold mode: button let go
    PRESSED_AGAIN = "pressed_again"  # toggle mode: second press
    TIMEOUT = "timeout"  # max_listen_s reached
    CANCELLED = "cancelled"  # session ended or module stopping


@dataclass(frozen=True, slots=True)
class Recording:
    """A finished listening window. ``too_short`` ones should be dropped."""

    started_at: float
    stopped_at: float
    reason: StopReason
    too_short: bool

    @property
    def duration_s(self) -> float:
        return self.stopped_at - self.started_at


class PushToTalk:
    """State machine fed with button presses and releases plus a clock.

    ``on_start`` is called when listening begins, ``on_stop`` with the
    ``Recording`` when it ends. Both run synchronously: keep them quick.
    """

    def __init__(
        self,
        mode: str,
        max_listen_s: float,
        min_listen_s: float,
        on_start: Callable[[], None],
        on_stop: Callable[[Recording], None],
    ) -> None:
        if mode not in ("hold", "toggle"):
            raise ValueError(f"unknown mode {mode!r}")
        self._mode = mode
        self._max = max_listen_s
        self._min = min_listen_s
        self._on_start = on_start
        self._on_stop = on_stop
        self._started_at: float | None = None
        # Hold mode: after a timeout the button is probably still down (or its
        # release was lost). Ignore the next release instead of treating it as new.
        self._ignore_release = False

    @property
    def listening(self) -> bool:
        return self._started_at is not None

    def press(self, now: float) -> None:
        if self._mode == "toggle" and self.listening:
            self._stop(now, StopReason.PRESSED_AGAIN)
            return
        if self.listening:
            return  # a repeated press while holding: nothing changes
        self._ignore_release = False
        self._started_at = now
        self._on_start()

    def release(self, now: float) -> None:
        if self._mode == "toggle":
            return
        if self._ignore_release:
            self._ignore_release = False
            return
        if self.listening:
            self._stop(now, StopReason.RELEASED)

    def tick(self, now: float) -> None:
        if self._started_at is not None and now - self._started_at >= self._max:
            self._stop(self._started_at + self._max, StopReason.TIMEOUT)
            if self._mode == "hold":
                self._ignore_release = True

    def cancel(self, now: float) -> None:
        self._ignore_release = False
        if self.listening:
            self._stop(now, StopReason.CANCELLED)

    def _stop(self, now: float, reason: StopReason) -> None:
        started = self._started_at
        assert started is not None
        self._started_at = None
        duration = now - started
        too_short = reason is StopReason.CANCELLED or duration < self._min
        self._on_stop(Recording(started, now, reason, too_short))
