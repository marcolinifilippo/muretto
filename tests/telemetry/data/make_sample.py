"""Thin a full recording down to a file small enough for the repository.

    uv run python tests/telemetry/data/make_sample.py recordings/<file> <output>

Every event, participants and final classification packet is kept. The packets the
game repeats many times per second are kept once per time slot, the same slots for
every type so that a snapshot stays consistent. Arrival times are not changed.
"""

from __future__ import annotations

import sys
from pathlib import Path

from muretto.telemetry.packets import HEADER, PacketId
from muretto.telemetry.recording import RecordingWriter, read_recording

KEEP_ALL = {PacketId.EVENT, PacketId.PARTICIPANTS, PacketId.FINAL_CLASSIFICATION}
# Seconds between two kept packets of the same type.
SLOT_S = {
    PacketId.SESSION: 1.0,
    PacketId.LAP_DATA: 1.0,
    PacketId.CAR_TELEMETRY: 1.0,
    PacketId.CAR_STATUS: 1.0,
    PacketId.CAR_DAMAGE: 1.0,
    PacketId.SESSION_HISTORY: 10.0,  # per car
}
OTHER_SLOT_S = 60.0  # packets muretto does not read: a few are enough


def thin(source: Path, target: Path) -> tuple[int, int]:
    seen: set[tuple] = set()
    read = 0
    with RecordingWriter(target) as writer:
        for timestamp, data in read_recording(source):
            read += 1
            if len(data) < HEADER.size:
                continue
            header = HEADER.unpack(data)
            packet_id = header.packet_id
            if packet_id not in KEEP_ALL:
                slot = int(timestamp / SLOT_S.get(packet_id, OTHER_SLOT_S))
                car = data[HEADER.size] if packet_id == PacketId.SESSION_HISTORY else None
                key = (header.session_uid, packet_id, car, slot)
                if key in seen:
                    continue
                seen.add(key)
            writer.write(timestamp, data)
        return read, writer.packets


if __name__ == "__main__":
    packets_read, packets_kept = thin(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"kept {packets_kept} of {packets_read} packets")
