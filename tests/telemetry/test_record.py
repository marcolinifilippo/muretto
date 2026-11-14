import asyncio
import socket
from datetime import datetime

from muretto import cli
from muretto.telemetry.record import RecordSummary, default_path, record
from muretto.telemetry.recording import read_recording


def fake_packet(packet_id: int, packet_format: int = 2025) -> bytes:
    return packet_format.to_bytes(2, "little") + bytes(4) + bytes([packet_id]) + bytes(22)


def test_default_path_uses_date_and_time(tmp_path):
    path = default_path(tmp_path, datetime(2026, 11, 14, 21, 5, 9))
    assert path == tmp_path / "20261114-210509.murec.gz"


async def test_record_writes_what_arrives(tmp_path):
    path = tmp_path / "race.murec.gz"
    packets = [fake_packet(1), fake_packet(2), fake_packet(2)]
    lines: list[str] = []

    def send(port: int) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            for packet in packets:
                sock.sendto(packet, ("127.0.0.1", port))

    summary = await record(
        "127.0.0.1",
        0,
        path,
        duration_s=0.3,
        report=lines.append,
        report_every_s=0.1,
        on_listening=send,
    )
    assert [data for _, data in read_recording(path)] == packets
    assert summary.packets == 3
    assert summary.sender == "127.0.0.1"
    assert summary.formats == {2025: 3}
    assert summary.packet_ids == {1: 1, 2: 2}
    assert any("3 packets" in line for line in lines)


async def test_cancelling_keeps_the_file_and_the_summary(tmp_path):
    path = tmp_path / "race.murec"
    summary = RecordSummary(path=path)
    listening = asyncio.Event()

    def send(port: int) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(fake_packet(6), ("127.0.0.1", port))
        listening.set()

    task = asyncio.create_task(
        record("127.0.0.1", 0, path, report=lambda _: None, on_listening=send, summary=summary)
    )
    await listening.wait()
    await asyncio.sleep(0.1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert summary.packets == 1
    assert len(list(read_recording(path))) == 1


def test_record_command_without_packets_fails_and_leaves_no_file(tmp_path, capsys):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config = tmp_path / "config.toml"
    config.write_text(f'[telemetry]\nhost = "127.0.0.1"\nport = {port}\n', encoding="utf-8")
    output = tmp_path / "race.murec.gz"
    code = cli.main(["--config", str(config), "record", "-o", str(output), "--duration", "0.2"])
    assert code == cli.EXIT_FAILED
    assert not output.exists()
    assert "No packets received" in capsys.readouterr().out


def test_record_command_reports_a_busy_port(tmp_path, capsys):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        config = tmp_path / "config.toml"
        config.write_text(f'[telemetry]\nhost = "127.0.0.1"\nport = {port}\n', encoding="utf-8")
        output = tmp_path / "race.murec.gz"
        code = cli.main(["--config", str(config), "record", "-o", str(output), "--duration", "1"])
    assert code == cli.EXIT_FAILED
    assert not output.exists()
    assert "cannot listen on UDP port" in capsys.readouterr().err
