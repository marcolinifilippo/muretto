"""Microphone input through ``sounddevice`` (PortAudio).

Records 16 kHz mono, the rate Whisper works at, so no resampling is needed.
The device is chosen by name like the radio output: an exact name wins,
otherwise a unique case-insensitive part of a name is enough.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from muretto.core.interfaces import AudioClip

SAMPLE_RATE_HZ = 16000
# Hard cap on what is kept in memory, whatever the caller does: 60 s of audio.
MAX_BYTES = SAMPLE_RATE_HZ * 2 * 60


class MicError(Exception):
    """The configured microphone does not exist, is ambiguous, or cannot be opened."""


@dataclass(frozen=True, slots=True)
class InputDevice:
    index: int
    name: str
    channels: int
    is_default: bool


def _load_sounddevice() -> Any:
    try:
        import sounddevice
    except (ImportError, OSError) as exc:  # OSError: PortAudio library missing
        raise MicError(
            f"the microphone needs the 'conversation' extra (uv sync --extra conversation): {exc}"
        ) from exc
    return sounddevice


def list_input_devices(sd: Any = None) -> list[InputDevice]:
    sd = sd or _load_sounddevice()
    default_in = sd.default.device[0]
    return [
        InputDevice(index, info["name"], info["max_input_channels"], index == default_in)
        for index, info in enumerate(sd.query_devices())
        if info["max_input_channels"] > 0
    ]


def find_input_device(name: str, devices: list[InputDevice]) -> InputDevice | None:
    """``None`` for an empty name, meaning the system default."""
    if not name:
        return None
    wanted = name.casefold()
    exact = [d for d in devices if d.name.casefold() == wanted]
    if exact:
        return exact[0]
    partial = [d for d in devices if wanted in d.name.casefold()]
    if len(partial) == 1:
        return partial[0]
    names = ", ".join(repr(d.name) for d in devices)
    if not partial:
        raise MicError(f"no microphone called {name!r}; available: {names}")
    matches = ", ".join(repr(d.name) for d in partial)
    raise MicError(f"{name!r} matches several microphones ({matches}): be more precise")


class LocalMic:
    """``MicInput`` on a device of this computer.

    The stream opens at ``start`` and closes at ``stop``: the microphone is not
    held open between questions, so the system's "mic in use" light means
    the engineer is really listening.
    """

    def __init__(self, device_name: str = "", sd: Any = None) -> None:
        self._sd = sd or _load_sounddevice()
        found = find_input_device(device_name, list_input_devices(self._sd))
        self._device = found.index if found else None
        self.device_name = found.name if found else "system default"
        self._lock = threading.Lock()
        self._chunks: list[bytes] = []
        self._size = 0
        self._stream: Any = None

    def _callback(self, indata: Any, frames: int, time: Any, status: Any) -> None:
        data = bytes(indata)
        with self._lock:
            if self._size + len(data) > MAX_BYTES:
                return
            self._chunks.append(data)
            self._size += len(data)

    def start(self) -> None:
        if self._stream is not None:
            return
        with self._lock:
            self._chunks = []
            self._size = 0
        try:
            stream = self._sd.RawInputStream(
                samplerate=SAMPLE_RATE_HZ,
                channels=1,
                dtype="int16",
                device=self._device,
                callback=self._callback,
            )
            stream.start()
        except Exception as exc:  # PortAudio raises its own error types
            raise MicError(f"cannot open microphone {self.device_name!r}: {exc}") from exc
        self._stream = stream

    def stop(self) -> AudioClip:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()
        with self._lock:
            pcm = b"".join(self._chunks)
            self._chunks = []
            self._size = 0
        return AudioClip(pcm, SAMPLE_RATE_HZ)
