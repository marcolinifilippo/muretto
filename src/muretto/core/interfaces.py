"""Pluggable interfaces. Each implementation is picked from the configuration.

The methods are synchronous on purpose: implementations may block (synthesis,
transcription, network), so callers run them outside the event loop with
``asyncio.to_thread``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class AudioClip:
    """Raw audio: signed 16-bit little-endian PCM, interleaved when multi-channel."""

    pcm: bytes
    sample_rate_hz: int
    channels: int = 1

    @property
    def duration_s(self) -> float:
        bytes_per_second = self.sample_rate_hz * self.channels * 2
        return len(self.pcm) / bytes_per_second if bytes_per_second else 0.0


@runtime_checkable
class TextToSpeech(Protocol):
    def synthesize(self, text: str, lang: str) -> AudioClip: ...


@runtime_checkable
class AudioOutput(Protocol):
    def play(self, audio: AudioClip) -> None:
        """Play the clip and return when it has finished or ``stop`` was called."""
        ...

    def stop(self) -> None:
        """Cut off the clip being played, or the one about to start.

        Safe to call from another thread. A request that arrives before ``play``
        has begun is kept: the next ``play`` consumes it and returns without
        sound. A clip that ends on its own drops any request left over.
        """
        ...


@runtime_checkable
class MicInput(Protocol):
    def start(self) -> None:
        """Start recording."""
        ...

    def stop(self) -> AudioClip:
        """Stop recording and return what was captured."""
        ...


@runtime_checkable
class SpeechToText(Protocol):
    def transcribe(self, audio: AudioClip, lang: str) -> str: ...


@runtime_checkable
class LLMClient(Protocol):
    def complete(self, messages: Sequence[Mapping[str, str]], max_tokens: int) -> str:
        """``messages`` use the OpenAI chat shape: ``{"role": ..., "content": ...}``."""
        ...
