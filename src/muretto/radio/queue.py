"""The radio message queue: what to say next.

Pure logic with an injected clock, no asyncio and no audio, so every rule can be
tested on its own. The radio module calls it like this:

1. ``push`` every incoming message. A result of ``INTERRUPT`` means the message
   being spoken must be stopped now.
2. When the radio is free and it is a good moment to talk, ``pop`` the next one,
   then ``start`` it.
3. After synthesis, check ``is_expired`` again: synthesis takes about a second and
   a stale message must not be spoken.
4. ``finish`` it when playback ends, whether it completed or was cut off.

Times are Unix seconds, like ``EngineerEvent.timestamp``.
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from muretto.core.types import MessageSource, Priority, RadioMessage

from .config import VERBOSITY_LEVELS, RadioConfig


class PushResult(StrEnum):
    QUEUED = "queued"
    REPLACED = "replaced"  # took the place of a waiting message with the same key
    INTERRUPT = "interrupt"  # queued, and the message being spoken must stop
    DUPLICATE = "duplicate"  # same key spoken too recently
    FILTERED = "filtered"  # below the configured verbosity
    EXPIRED = "expired"  # already stale on arrival


@dataclass(frozen=True, slots=True)
class QueuedMessage:
    message: RadioMessage
    dedupe_key: str
    created_at: float  # when the fact was true; valid_for_s counts from here
    seq: int  # arrival order, to keep FIFO within a priority
    kind: str = ""  # the event type, for the session's counts
    rank: int = 0  # among messages of the same priority, the lower is said first

    @property
    def expires_at(self) -> float:
        return self.created_at + self.message.valid_for_s

    def sort_key(self) -> tuple[int, int]:
        return (int(self.message.priority), self.rank, self.seq)


class MessageQueue:
    def __init__(
        self,
        config: RadioConfig,
        clock: Callable[[], float] = time.time,
        on_drop: Callable[[QueuedMessage, str], None] | None = None,
    ) -> None:
        self._config = config
        self._on_drop = on_drop  # a waiting message left without being said, and why
        self._clock = clock
        # Starts from the config; the radio may change it during the session.
        self.verbosity = config.verbosity
        self._waiting: list[QueuedMessage] = []
        self._current: QueuedMessage | None = None
        self._last_said: dict[str, float] = {}  # dedupe key -> when it started playing
        self._last_text: dict[str, tuple[float, int]] = {}  # sentence -> when, which message
        self._seq = itertools.count()

    @property
    def current(self) -> QueuedMessage | None:
        return self._current

    def __len__(self) -> int:
        return len(self._waiting)

    def push(
        self,
        message: RadioMessage,
        *,
        dedupe_key: str | None = None,
        created_at: float | None = None,
        kind: str = "",
        rank: int = 0,
        limit: Priority | None = None,
    ) -> PushResult:
        """Add a message. Without a ``dedupe_key`` the text itself is the key."""
        now = self._clock()
        key = dedupe_key if dedupe_key is not None else message.text
        item = QueuedMessage(
            message=message,
            dedupe_key=key,
            created_at=now if created_at is None else created_at,
            seq=next(self._seq),
            kind=kind,
            rank=rank,
        )
        least = VERBOSITY_LEVELS[self.verbosity] if limit is None else limit
        if message.priority > least:
            return PushResult.FILTERED
        if self.is_expired(item, now):
            return PushResult.EXPIRED
        if self._said_recently(key, now) or self._text_said_recently(item, now):
            return PushResult.DUPLICATE

        result = PushResult.QUEUED
        for index, waiting in enumerate(self._waiting):
            if waiting.dedupe_key == key:
                # Fresher numbers win, but the newer message keeps its own priority.
                del self._waiting[index]
                self._dropped(waiting, "replaced")
                result = PushResult.REPLACED
                break
        self._waiting.append(item)
        self._trim()

        if message.interrupts and self._current is not None:
            return PushResult.INTERRUPT
        return result

    def pop(self) -> QueuedMessage | None:
        """Remove and return the most urgent message still valid, or ``None``."""
        now = self._clock()
        for item in [item for item in self._waiting if self.is_expired(item, now)]:
            self._waiting.remove(item)
            self._dropped(item, "expired")
        while self._waiting:
            best = min(self._waiting, key=QueuedMessage.sort_key)
            self._waiting.remove(best)
            if not self._text_said_recently(best, now):
                return best
            self._dropped(best, "duplicate")
        return None

    def peek_priority(self) -> Priority | None:
        """Priority of the most urgent valid message waiting, or ``None``."""
        now = self._clock()
        valid = [item for item in self._waiting if not self.is_expired(item, now)]
        return min(valid, key=QueuedMessage.sort_key).message.priority if valid else None

    def put_back(self, item: QueuedMessage) -> None:
        """Return a popped message to the queue with its original place in line,
        for example when something more urgent arrived while it was synthesized."""
        if not any(waiting.dedupe_key == item.dedupe_key for waiting in self._waiting):
            self._waiting.append(item)
            self._trim()

    def start(self, item: QueuedMessage) -> None:
        """Mark ``item`` as being spoken from now."""
        self._current = item
        now = self._clock()
        self._last_said[item.dedupe_key] = now
        self._last_text[item.message.text] = (now, item.seq)

    def finish(self) -> QueuedMessage | None:
        """Playback ended or was cut off. An interrupted message is not resumed."""
        done, self._current = self._current, None
        return done

    def is_expired(self, item: QueuedMessage, now: float | None = None) -> bool:
        return (self._clock() if now is None else now) >= item.expires_at

    def clear(self) -> None:
        """Drop everything waiting, for example when a session ends."""
        waiting, self._waiting = self._waiting, []
        for item in waiting:
            self._dropped(item, "expired" if self.is_expired(item) else "cleared")

    def _dropped(self, item: QueuedMessage, reason: str) -> None:
        if self._on_drop is not None:
            self._on_drop(item, reason)

    def _said_recently(self, key: str, now: float) -> bool:
        said = self._last_said.get(key)
        return said is not None and now - said < self._config.repeat_window_s

    def _text_said_recently(self, item: QueuedMessage, now: float) -> bool:
        """The same sentence, from the rules, under another key. Not the message itself
        coming back after a beep cut it, nor what the driver asked for."""
        if item.message.source is not MessageSource.RULE:
            return False
        said = self._last_text.get(item.message.text)
        return (
            said is not None
            and said[1] != item.seq
            and now - said[0] < self._config.repeat_window_s
        )

    def _trim(self) -> None:
        while len(self._waiting) > self._config.max_queued:
            # Least urgent first, then oldest among those.
            victim = max(
                self._waiting,
                key=lambda item: (int(item.message.priority), item.rank, -item.seq),
            )
            self._waiting.remove(victim)
            self._dropped(victim, "trimmed")
