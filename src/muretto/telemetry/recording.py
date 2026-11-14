"""Recording files: the raw UDP packets of a session, with their arrival time.

Layout (little-endian): the 8-byte magic ``MUREC`` + version, then one record per
packet: arrival time (float64, Unix seconds), payload length (uint16), payload.
A path ending in ``.gz`` is compressed with gzip, which shrinks telemetry a lot.

A recording cut short (crash, power loss) is still readable: the reader stops
quietly at the last complete packet.
"""

from __future__ import annotations

import gzip
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

MAGIC = b"MUREC\x00\x00\x01"  # the last byte is the layout version
SUFFIX = ".murec.gz"

_RECORD_HEADER = struct.Struct("<dH")
MAX_PACKET_SIZE = 0xFFFF


class RecordingError(Exception):
    """The file is not a muretto recording. The message is meant for the user."""


def _open(path: Path, mode: str) -> BinaryIO:
    if path.name.endswith(".gz"):
        return gzip.open(path, mode)  # type: ignore[return-value]
    return path.open(mode)


class RecordingWriter:
    """Appends packets to a new recording file. Use as a context manager."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.packets = 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = _open(self.path, "wb")
        self._file.write(MAGIC)

    def write(self, timestamp: float, data: bytes) -> None:
        if len(data) > MAX_PACKET_SIZE:
            raise ValueError(f"packet of {len(data)} bytes does not fit in a recording")
        self._file.write(_RECORD_HEADER.pack(timestamp, len(data)))
        self._file.write(data)
        self.packets += 1

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> RecordingWriter:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()


def read_recording(path: Path | str) -> Iterator[tuple[float, bytes]]:
    """Yield ``(timestamp, packet)`` in the order the packets arrived."""
    path = Path(path)
    try:
        handle = _open(path, "rb")
    except OSError as exc:
        raise RecordingError(f"{path}: cannot be read: {exc.strerror or exc}") from exc
    with handle:
        try:
            magic = handle.read(len(MAGIC))
        except (OSError, EOFError) as exc:
            raise RecordingError(f"{path}: not a muretto recording") from exc
        if magic[:-1] != MAGIC[:-1]:
            raise RecordingError(f"{path}: not a muretto recording")
        if magic != MAGIC:
            raise RecordingError(
                f"{path}: recording layout version {magic[-1]} is not supported by this muretto"
            )
        while True:
            try:
                header = handle.read(_RECORD_HEADER.size)
                if len(header) < _RECORD_HEADER.size:
                    return
                timestamp, length = _RECORD_HEADER.unpack(header)
                data = handle.read(length)
            except (EOFError, gzip.BadGzipFile):
                return  # the gzip stream was cut short: keep what was complete
            if len(data) < length:
                return
            yield timestamp, data
