"""Cut the time trial sample out of the full recording of Monaco (1 December 2026).

    uv run python tests/coach/data/make_timetrial_sample.py recordings/20261201-193705.murec.gz \
        tests/coach/data/monaco_time_trial.murec.gz

Two seconds before the first restart of lap 3 to the first seconds of lap 4, with
the packet types muretto reads. Nothing is thinned inside the window.
"""

from __future__ import annotations

import sys
from pathlib import Path

from muretto.telemetry.packets import HEADER, PacketId
from muretto.telemetry.recording import RecordingWriter, read_recording

WINDOW = (396.0, 531.0)  # seconds from the first packet of the file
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
    PacketId.TIME_TRIAL,
}


def cut(source: Path, target: Path) -> tuple[int, int]:
    start: float | None = None
    read = 0
    with RecordingWriter(target) as writer:
        for timestamp, data in read_recording(source):
            read += 1
            start = timestamp if start is None else start
            if len(data) < HEADER.size or data[6] not in KEEP:
                continue
            if WINDOW[0] <= timestamp - start < WINDOW[1]:
                writer.write(timestamp, data)
        return read, writer.packets


if __name__ == "__main__":
    packets_read, packets_kept = cut(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"kept {packets_kept} of {packets_read} packets")
