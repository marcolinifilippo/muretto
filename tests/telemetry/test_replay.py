import socket

import pytest

from muretto import cli
from muretto.telemetry.recording import RecordingWriter
from muretto.telemetry.replay import replay

PACKETS = [(100.0, b"a"), (100.5, b"b"), (102.0, b"c"), (102.0, b"d"), (110.0, b"e")]


class FakeTime:
    """A clock that only moves when somebody sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def run(speed=1.0, start_s=0.0, packets=PACKETS):
    fake = FakeTime()
    sent: list[tuple[float, bytes]] = []
    count = replay(
        packets,
        lambda data: sent.append((fake.now, data)),
        speed=speed,
        start_s=start_s,
        clock=fake.clock,
        sleep=fake.sleep,
    )
    assert count == len(sent)
    return sent, fake


def test_packets_keep_their_recorded_pauses():
    sent, _ = run()
    assert sent == [(0.0, b"a"), (0.5, b"b"), (2.0, b"c"), (2.0, b"d"), (10.0, b"e")]


@pytest.mark.parametrize(("speed", "total"), [(2.0, 5.0), (0.5, 20.0), (10.0, 1.0)])
def test_speed_scales_the_pauses(speed, total):
    sent, fake = run(speed=speed)
    assert [data for _, data in sent] == [b"a", b"b", b"c", b"d", b"e"]
    assert fake.now == pytest.approx(total)


def test_start_skips_ahead_without_waiting():
    sent, _ = run(start_s=2.0)
    assert sent == [(0.0, b"c"), (0.0, b"d"), (8.0, b"e")]
    assert run(start_s=60.0)[0] == []


def test_a_slow_sender_catches_up_instead_of_drifting():
    fake = FakeTime()
    sent = []

    def slow_send(data: bytes) -> None:
        sent.append(fake.now)
        fake.now += 0.4  # sending takes far too long

    replay(PACKETS, slow_send, clock=fake.clock, sleep=fake.sleep)
    assert sent[2] == pytest.approx(2.0)  # still on the recorded time, not 0.4 late
    assert sent[4] == pytest.approx(10.0)


def test_progress_is_reported():
    lines: list[str] = []
    fake = FakeTime()
    packets = [(float(second), b"x") for second in range(0, 130, 10)]
    replay(
        packets,
        lambda _: None,
        report=lines.append,
        report_every_s=60.0,
        clock=fake.clock,
        sleep=fake.sleep,
    )
    assert lines == ["  1:00  7 packets sent", "  2:00  13 packets sent"]


@pytest.mark.parametrize("speed", [0, -1, 1000])
def test_bad_speed(speed):
    with pytest.raises(ValueError, match="speed must be"):
        replay(PACKETS, lambda _: None, speed=speed)


# ------------------------------------------------------------------ the command


@pytest.fixture
def listener():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(2)
        yield sock


def test_replay_command_sends_the_file_over_udp(tmp_path, listener, capsys):
    path = tmp_path / "race.murec.gz"
    with RecordingWriter(path) as writer:
        for number in range(5):
            writer.write(50.0 + number * 0.01, bytes([number]) * 10)
    port = listener.getsockname()[1]
    code = cli.main(["replay", str(path), "--port", str(port), "--speed", "50"])
    assert code == cli.EXIT_OK
    assert [listener.recv(100) for _ in range(5)] == [bytes([n]) * 10 for n in range(5)]
    assert "Done: 5 packets sent." in capsys.readouterr().out


def test_replay_command_errors(tmp_path, capsys):
    assert cli.main(["replay", str(tmp_path / "missing.murec")]) == cli.EXIT_FAILED
    assert "cannot be read" in capsys.readouterr().err
    notes = tmp_path / "notes.txt"
    notes.write_text("not a recording at all")
    assert cli.main(["replay", str(notes)]) == cli.EXIT_FAILED
    assert "not a muretto recording" in capsys.readouterr().err
    assert cli.main(["replay", str(notes), "--speed", "0"]) == cli.EXIT_FAILED
    assert "--speed must be" in capsys.readouterr().err
    empty = tmp_path / "empty.murec"
    RecordingWriter(empty).close()
    assert cli.main(["replay", str(empty)]) == cli.EXIT_FAILED
    assert "Nothing to send" in capsys.readouterr().out
