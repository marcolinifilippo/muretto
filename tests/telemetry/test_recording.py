import gzip

import pytest

from muretto.telemetry.recording import (
    MAGIC,
    RecordingError,
    RecordingWriter,
    read_recording,
)

PACKETS = [(1000.0, b"first"), (1000.05, b""), (1000.1, bytes(range(256)) * 5)]


def write(path, packets=PACKETS):
    with RecordingWriter(path) as writer:
        for timestamp, data in packets:
            writer.write(timestamp, data)
    return path


@pytest.mark.parametrize("name", ["race.murec", "race.murec.gz"])
def test_round_trip(tmp_path, name):
    path = write(tmp_path / name)
    assert list(read_recording(path)) == PACKETS


def test_gz_suffix_compresses(tmp_path):
    path = write(tmp_path / "race.murec.gz")
    assert gzip.decompress(path.read_bytes()).startswith(MAGIC)


def test_writer_creates_the_folder_and_counts(tmp_path):
    with RecordingWriter(tmp_path / "new" / "race.murec") as writer:
        writer.write(1.0, b"x")
        assert writer.packets == 1


def test_oversized_packet_is_rejected(tmp_path):
    with RecordingWriter(tmp_path / "race.murec") as writer, pytest.raises(ValueError):
        writer.write(1.0, bytes(70000))


@pytest.mark.parametrize("cut", [1, 6, 12])
def test_truncated_file_keeps_complete_packets(tmp_path, cut):
    path = write(tmp_path / "race.murec", [(1.0, b"aaaa"), (2.0, b"bbbb")])
    path.write_bytes(path.read_bytes()[:-cut])
    assert list(read_recording(path)) == [(1.0, b"aaaa")]


def test_truncated_gzip_keeps_complete_packets(tmp_path):
    packets = [(float(i), bytes([i % 256]) * 900) for i in range(200)]
    path = write(tmp_path / "race.murec.gz", packets)
    path.write_bytes(path.read_bytes()[:-20])
    read = list(read_recording(path))
    assert read == packets[: len(read)]


def test_not_a_recording(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hello, this is not a recording")
    with pytest.raises(RecordingError, match="not a muretto recording"):
        list(read_recording(path))


def test_newer_layout_version_is_refused(tmp_path):
    path = tmp_path / "race.murec"
    path.write_bytes(MAGIC[:-1] + b"\x09")
    with pytest.raises(RecordingError, match="version 9"):
        list(read_recording(path))


def test_missing_file(tmp_path):
    with pytest.raises(RecordingError, match="cannot be read"):
        list(read_recording(tmp_path / "nope.murec"))
