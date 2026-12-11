import asyncio
import signal
import subprocess
import sys

import pytest

from muretto.app import AppContext
from muretto.core.bus import STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.testing import sample_race_state
from muretto.panel import create_module
from muretto.panel.portowner import (
    owner_name,
    parse_lsof,
    parse_netstat_pid,
    parse_tasklist,
    port_free,
)
from muretto.panel.runner import FAILED, RUNNING, STOPPED, RunManager
from muretto.panel.status import STATUS_ENV, StatusReporter, read_status

WAITS_FOR_STOP = (
    "import sys; print('ready', flush=True); sys.stdin.read(); print('bye', flush=True)"
)


async def test_start_stop_and_output():
    run = RunManager([sys.executable, "-c", WAITS_FOR_STOP], stop_timeout_s=5)
    assert await run.start() and run.state == RUNNING
    assert not await run.start()  # already running
    for _ in range(50):
        if "ready" in run.tail():
            break
        await asyncio.sleep(0.05)
    assert "ready" in run.tail()
    assert await run.stop()
    assert run.state == STOPPED and "bye" in run.tail()
    assert not await run.stop()


async def test_a_run_that_ends_with_an_error_is_failed():
    code = "import sys; print('ERROR something broke', flush=True); sys.exit(3)"
    run = RunManager([sys.executable, "-c", code])
    await run.start()
    for _ in range(100):
        if run.state != RUNNING:
            break
        await asyncio.sleep(0.05)
    assert run.state == FAILED and run.exit_code == 3
    assert any("something broke" in line for line in run.problems())


async def test_a_run_that_ignores_stop_is_killed():
    run = RunManager([sys.executable, "-c", "import time; time.sleep(60)"], stop_timeout_s=0.5)
    await run.start()
    await run.stop()
    assert run.state == STOPPED
    assert any("killed" in line for line in run.tail())


async def test_reload_goes_to_a_running_run_only():
    echo = "import sys\nfor line in sys.stdin: print('got', line.strip(), flush=True)"
    manager = RunManager([sys.executable, "-c", echo])
    assert not await manager.reload()
    await manager.start()
    assert await manager.reload()
    for _ in range(50):
        if any("got reload" in line for line in manager.tail()):
            break
        await asyncio.sleep(0.1)
    assert any("got reload" in line for line in manager.tail())
    await manager.stop()
    assert not await manager.reload()


async def test_restart():
    run = RunManager([sys.executable, "-c", WAITS_FOR_STOP], stop_timeout_s=5)
    await run.start()
    first = run.snapshot()["pid"]
    await run.restart()
    assert run.state == RUNNING and run.snapshot()["pid"] != first
    await run.shutdown()


async def test_launcher_stops_run_cleanly_on_the_stop_line(tmp_path):
    """The real launcher: 'stop' on stdin ends muretto run like Ctrl+C."""
    config = tmp_path / "config.toml"
    config.write_text(
        f'[telemetry]\nhost = "127.0.0.1"\nport = {_free_udp_port()}\n'
        f'[logging]\ndirectory = "{(tmp_path / "logs").as_posix()}"\n',
        encoding="utf-8",
    )
    run = RunManager(
        [sys.executable, "-m", "muretto.panel.launcher", str(config)], stop_timeout_s=15
    )
    await run.start()
    for _ in range(100):
        if any("running. Press Ctrl+C" in line for line in run.tail()):
            break
        await asyncio.sleep(0.1)
    assert any("running. Press Ctrl+C" in line for line in run.tail()), run.tail()
    await run.stop()
    assert run.state == STOPPED and run.exit_code == 0
    assert not any("killed" in line for line in run.tail())


def _free_udp_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# ----------------------------------------------------------------------- status


def _ctx(bus):
    return AppContext(config=Config(path=None), bus=bus, catalog=Catalog.load())


async def test_status_reporter_writes_the_last_state(tmp_path):
    bus = EventBus()
    path = tmp_path / "s.json"
    reporter = StatusReporter(_ctx(bus), path, clock=lambda: 100.0)
    await reporter.start()
    assert "last_state_at" not in read_status(path)
    await bus.publish(STATE_UPDATED, sample_race_state())
    reporter._write()
    data = read_status(path)
    assert data["last_state_at"] == 100.0 and data["session_type"]
    await reporter.stop()


async def test_module_is_idle_without_the_variable(monkeypatch, tmp_path):
    monkeypatch.delenv(STATUS_ENV, raising=False)
    module = create_module(_ctx(EventBus()))
    await module.start()
    await module.stop()
    monkeypatch.setenv(STATUS_ENV, str(tmp_path / "x.json"))
    assert isinstance(create_module(_ctx(EventBus())), StatusReporter)


def test_read_status_tolerates_a_missing_or_broken_file(tmp_path):
    assert read_status(tmp_path / "none.json") == {}
    (tmp_path / "bad.json").write_text("{half")
    assert read_status(tmp_path / "bad.json") == {}


# -------------------------------------------------------------------- port owner


def test_parsers():
    assert parse_lsof("p4242\ncGameTelemetry\n") == "GameTelemetry"
    assert parse_lsof("") is None
    net = "  UDP    0.0.0.0:20777          *:*                                    4242\n"
    assert parse_netstat_pid(net, 20777) == 4242
    assert parse_netstat_pid(net, 5) is None
    assert parse_tasklist('"SimHub.exe","4242","Console","1","50,000 K"\n') == "SimHub.exe"


def test_owner_name_asks_the_right_tool_per_system():
    calls = []

    def fake(command):
        calls.append(command[0])
        if command[0] == "lsof":
            return "p1\ncSimHub\n"
        if command[0] == "netstat":
            return "  UDP    0.0.0.0:20777   *:*    77\n"
        return '"Other.exe","77","Console","1","1 K"\n'

    assert owner_name(20777, "darwin", fake) == "SimHub"
    assert owner_name(20777, "win32", fake) == "Other.exe"
    assert calls == ["lsof", "netstat", "tasklist"]


def test_port_free_detects_a_taken_port():
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as holder:
        holder.bind(("127.0.0.1", 0))
        assert not port_free("127.0.0.1", holder.getsockname()[1])


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal disposition")
def test_launcher_stops_even_if_it_inherits_an_ignored_sigint(tmp_path):
    """A panel started in the background of a shell passes SIGINT=ignored to its child."""
    config = tmp_path / "config.toml"
    config.write_text(
        f'[telemetry]\nhost = "127.0.0.1"\nport = {_free_udp_port()}\n'
        f'[logging]\ndirectory = "{(tmp_path / "logs").as_posix()}"\n',
        encoding="utf-8",
    )
    child = subprocess.Popen(
        [sys.executable, "-m", "muretto.panel.launcher", str(config)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_IGN),
    )
    try:
        for line in child.stdout:
            if "running. Press Ctrl+C" in line:
                break
        child.stdin.write("stop\n")
        child.stdin.flush()
        assert child.wait(timeout=15) == 0
    finally:
        child.kill()


async def test_calibrate_goes_to_a_running_run_only():
    echo = "import sys\nfor line in sys.stdin: print('got', line.strip(), flush=True)"
    manager = RunManager([sys.executable, "-c", echo])
    assert not await manager.calibrate(True)
    await manager.start()
    assert await manager.calibrate(True)
    assert await manager.calibrate(False)
    for _ in range(50):
        lines = manager.tail()
        if "got calibrate on" in lines and "got calibrate off" in lines:
            break
        await asyncio.sleep(0.1)
    assert "got calibrate on" in manager.tail() and "got calibrate off" in manager.tail()
    await manager.stop()


async def test_landmarks_marking_goes_to_a_running_run_only():
    echo = "import sys\nfor line in sys.stdin: print('got', line.strip(), flush=True)"
    manager = RunManager([sys.executable, "-c", echo])
    assert not await manager.landmarks(True)
    await manager.start()
    assert await manager.landmarks(True)
    assert await manager.landmarks(False)
    for _ in range(50):
        lines = manager.tail()
        if "got landmarks on" in lines and "got landmarks off" in lines:
            break
        await asyncio.sleep(0.1)
    assert "got landmarks on" in manager.tail() and "got landmarks off" in manager.tail()
    await manager.stop()
