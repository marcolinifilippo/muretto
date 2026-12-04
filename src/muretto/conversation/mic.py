"""Microphone input through ``sounddevice`` (PortAudio).

Records 16 kHz mono, the rate Whisper works at, so no resampling is needed.
The device is chosen by name like the radio output: an exact name wins,
otherwise a unique case-insensitive part of a name is enough.
"""

from __future__ import annotations

import contextlib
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


def _within(seconds: float, action: Any, what: str) -> None:
    """Run a PortAudio call in a helper thread and give up waiting after ``seconds``.

    On macOS, PortAudio can wait forever inside CoreAudio when a stream stops
    (seen on 15/11/2026 with PortAudio 19.7 and macOS 27). A stuck helper thread
    is left behind (it is a daemon) instead of freezing the whole program.
    """
    errors: list[BaseException] = []

    def run() -> None:
        try:
            action()
        except BaseException as exc:  # handed back to the caller
            errors.append(exc)

    helper = threading.Thread(target=run, name=f"mic-{what}", daemon=True)
    helper.start()
    helper.join(seconds)
    if helper.is_alive():
        raise MicError(f"the microphone did not {what} within {seconds:.0f} s")
    if errors:
        raise errors[0]


class LocalMic:
    """``MicInput`` on a device of this computer.

    The stream is opened once (``open``, or the first ``start``) and stays open
    until ``close``: opening and stopping a PortAudio input stream for every
    question can hang on macOS. ``start`` and ``stop`` only decide which audio is
    kept, so they never block; audio outside them is thrown away at once.
    While the stream is open the system shows the microphone as in use.
    """

    def __init__(self, device_name: str = "", sd: Any = None, timeout_s: float = 3.0) -> None:
        self._sd = sd or _load_sounddevice()
        found = find_input_device(device_name, list_input_devices(self._sd))
        self._device = found.index if found else None
        self.device_name = found.name if found else "system default"
        self._timeout = timeout_s
        self._lock = threading.Lock()
        self._chunks: list[bytes] = []
        self._size = 0
        self._recording = False
        self._stream: Any = None
        self._open_lock = threading.Lock()

    def _callback(self, indata: Any, frames: int, time: Any, status: Any) -> None:
        if not self._recording:
            return
        data = bytes(indata)
        with self._lock:
            if not self._recording or self._size + len(data) > MAX_BYTES:
                return
            self._chunks.append(data)
            self._size += len(data)

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    def open(self) -> None:
        """Open the stream if needed. May block up to ``timeout_s``; call it off the loop."""
        with self._open_lock:
            if self._stream is not None:
                return
            box: list[Any] = []
            gave_up = threading.Event()

            def make() -> None:
                stream = self._sd.RawInputStream(
                    samplerate=SAMPLE_RATE_HZ,
                    channels=1,
                    dtype="int16",
                    device=self._device,
                    callback=self._callback,
                )
                stream.start()
                if gave_up.is_set():
                    # Too late: nobody waits for this stream, and a second try may have
                    # opened its own. Two streams would feed the same recording twice.
                    with contextlib.suppress(Exception):
                        stream.stop()
                        stream.close()
                    return
                box.append(stream)

            try:
                _within(self._timeout, make, "open")
            except MicError:
                gave_up.set()
                if box:  # it finished just as the wait ran out: keep it
                    self._stream = box[0]
                    return
                raise
            except Exception as exc:  # PortAudio raises its own error types
                raise MicError(f"cannot open microphone {self.device_name!r}: {exc}") from exc
            self._stream = box[0]

    def start(self) -> None:
        """Start keeping audio. Opens the stream first if it is not open yet."""
        if self._stream is None:
            self.open()
        with self._lock:
            self._chunks = []
            self._size = 0
            self._recording = True

    def stop(self) -> AudioClip:
        """Stop keeping audio and return what was kept. Never touches PortAudio."""
        with self._lock:
            self._recording = False
            pcm = b"".join(self._chunks)
            self._chunks = []
            self._size = 0
        return AudioClip(pcm, SAMPLE_RATE_HZ)

    def close(self) -> None:
        """Close the stream, giving up after ``timeout_s`` if CoreAudio hangs."""
        with self._open_lock:
            stream, self._stream = self._stream, None
        self._recording = False
        if stream is None:
            return

        def shut() -> None:
            try:
                stream.stop()
            finally:
                stream.close()

        _within(self._timeout, shut, "close")
