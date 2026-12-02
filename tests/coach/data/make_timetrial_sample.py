"""Cut the time trial sample out of the full recording of Monaco (1 December 2026).

    uv run python tests/coach/data/make_timetrial_sample.py recordings/20261201-193705.murec.gz \
        tests/coach/data/monaco_time_trial.murec.gz
    uv run python tests/coach/data/make_timetrial_sample.py recordings/20261201-193705.murec.gz \
        tests/coach/data/monaco_ghost.murec.gz 0 100

An optional start and end (seconds from the first packet) replace the default window.

Two seconds before the first restart of lap 3 to the first seconds of lap 4, with
the packet types muretto reads. Nothing is thinned inside the window.
"""

from __future__ import annotations

import dataclasses
import sys
from pathlib import Path

from muretto.telemetry.packets import HEADER, PacketId, PacketParticipants, Parser, encode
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


def _anonymous(parser: Parser, data: bytes) -> bytes:
    """Participants packets with every name replaced ("Player", "Car 4"...): in a time
    trial the names are online ids of real people, the rival's among them."""
    if data[6] != PacketId.PARTICIPANTS:
        return data
    packet = parser.parse(data)
    assert isinstance(packet, PacketParticipants)
    me = packet.header.player_car_index
    people = tuple(
        dataclasses.replace(p, name="Player" if i == me else f"Car {i}") if p.name else p
        for i, p in enumerate(packet.participants)
    )
    return encode(dataclasses.replace(packet, participants=people))


def cut(source: Path, target: Path, window: tuple[float, float] = WINDOW) -> tuple[int, int]:
    start: float | None = None
    read = 0
    parser = Parser()
    with RecordingWriter(target) as writer:
        for timestamp, data in read_recording(source):
            read += 1
            start = timestamp if start is None else start
            if len(data) < HEADER.size or data[6] not in KEEP:
                continue
            if window[0] <= timestamp - start < window[1]:
                writer.write(timestamp, _anonymous(parser, data))
        return read, writer.packets


if __name__ == "__main__":
    chosen = (float(sys.argv[3]), float(sys.argv[4])) if len(sys.argv) == 5 else WINDOW
    packets_read, packets_kept = cut(Path(sys.argv[1]), Path(sys.argv[2]), chosen)
    print(f"kept {packets_kept} of {packets_read} packets")
