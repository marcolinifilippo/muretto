"""Local audio output through ``sounddevice`` (PortAudio).

The device is chosen by name from the configuration: an exact name wins, otherwise
a unique case-insensitive part of a name is enough ("AirPods", "External").
``play`` writes in short blocks so ``stop`` from another thread cuts it off
within about 50 ms. A ``stop`` that arrives before ``play`` starts cancels that
clip: the request is kept until the next ``play`` consumes it.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

from muretto.core.interfaces import AudioClip

BLOCK_S = 0.05


class AudioDeviceError(Exception):
    """The configured device does not exist, is ambiguous, or cannot be opened."""


@dataclass(frozen=True, slots=True)
class OutputDevice:
    index: int
    name: str
    channels: int
    is_default: bool


def _load_sounddevice() -> Any:
    try:
        import sounddevice
    except (ImportError, OSError) as exc:  # OSError: PortAudio library missing
        raise AudioDeviceError(
            f"audio output needs the 'radio' extra (uv sync --extra radio): {exc}"
        ) from exc
    return sounddevice


def list_output_devices(sd: Any = None) -> list[OutputDevice]:
    sd = sd or _load_sounddevice()
    default_out = sd.default.device[1]
    return [
        OutputDevice(
            index=index,
            name=info["name"],
            channels=info["max_output_channels"],
            is_default=index == default_out,
        )
        for index, info in enumerate(sd.query_devices())
        if info["max_output_channels"] > 0
    ]


def find_output_device(name: str, devices: list[OutputDevice]) -> OutputDevice | None:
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
        raise AudioDeviceError(f"no audio output called {name!r}; available: {names}")
    matches = ", ".join(repr(d.name) for d in partial)
    raise AudioDeviceError(f"{name!r} matches several outputs ({matches}): be more precise")


class LocalOutput:
    """``AudioOutput`` on a device of this computer."""

    def __init__(self, device_name: str = "", sd: Any = None) -> None:
        self._sd = sd or _load_sounddevice()
        found = find_output_device(device_name, list_output_devices(self._sd))
        self.device = found  # None: system default
        self._stop = threading.Event()

    def play(self, audio: AudioClip) -> None:
        # A stop() that came before this call is for this clip: honour it. Clearing
        # the flag here would lose a stop sent between "message announced" and
        # "clip started", and the radio would talk over the driver.
        if self._stop.is_set():
            self._stop.clear()
            return
        try:
            self._play(audio)
        finally:
            self._stop.clear()  # a request left over must not hit the next clip

    def _play(self, audio: AudioClip) -> None:
        frame_bytes = 2 * audio.channels
        block = max(frame_bytes, int(audio.sample_rate_hz * BLOCK_S) * frame_bytes)
        try:
            stream = self._sd.RawOutputStream(
                samplerate=audio.sample_rate_hz,
                channels=audio.channels,
                dtype="int16",
                device=None if self.device is None else self.device.index,
            )
        except Exception as exc:  # PortAudioError and friends
            raise AudioDeviceError(f"cannot open the audio output: {exc}") from exc
        with stream:
            for start in range(0, len(audio.pcm), block):
                if self._stop.is_set():
                    stream.abort()
                    return
                stream.write(audio.pcm[start : start + block])

    def stop(self) -> None:
        self._stop.set()
