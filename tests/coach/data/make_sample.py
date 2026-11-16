"""Cut the coach's test sample out of a full recording.

    uv run python tests/coach/data/make_sample.py recordings/20261114-192801.murec.gz \
        tests/coach/data/silverstone_laps.murec.gz

Unlike the telemetry sample, nothing is thinned inside a window: the coach needs
every motion and lap packet, at the game's own rate, to build a lap trace. Instead
only a few windows of the session are kept, and only the packet types muretto
reads. Bytes and arrival times are the game's own.
"""

from __future__ import annotations

import sys
from pathlib import Path

from muretto.telemetry.packets import HEADER, PacketId
from muretto.telemetry.recording import RecordingWriter, read_recording

# Seconds from the first packet of the file, see README.md for what is in each one.
WINDOWS = (
    (60.0, 160.5),  # qualifying: three complete flying laps (Leclerc, Tsunoda, Hulkenberg)
    (380.0, 392.0),  # race: no packet for 3.9 s around the line of lap 3, then a burst
)
KEEP = {
    PacketId.MOTION,
    PacketId.SESSION,
    PacketId.LAP_DATA,
    PacketId.EVENT,
    PacketId.PARTICIPANTS,
    PacketId.CAR_SETUPS,
    PacketId.CAR_TELEMETRY,
    PacketId.CAR_STATUS,
    PacketId.CAR_DAMAGE,
    PacketId.MOTION_EX,
}


def cut(source: Path, target: Path) -> tuple[int, int]:
    start: float | None = None
    read = 0
    with RecordingWriter(target) as writer:
        for timestamp, data in read_recording(source):
            read += 1
            start = timestamp if start is None else start
            offset = timestamp - start
            if len(data) < HEADER.size or data[6] not in KEEP:
                continue
            if any(begin <= offset < end for begin, end in WINDOWS):
                writer.write(timestamp, data)
        return read, writer.packets


if __name__ == "__main__":
    packets_read, packets_kept = cut(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"kept {packets_kept} of {packets_read} packets")
