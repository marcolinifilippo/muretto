import asyncio
import logging
import sys

import pytest

from muretto import idle
from muretto.app import App, AppContext
from muretto.clock import awake_clock
from muretto.core.bus import EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config, ConfigError, load_config
from muretto.idle import IdleWatchdog
from muretto.panel.runner import STOPPED, RunManager
from muretto.setup.config import SystemConfig
from muretto.telemetry.receiver import UdpReceiver

MIN = 60.0


class Fake:
    """A clock and a source of packets that the test moves by hand."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.last: float | None = None
        self.notes: list[tuple[str, str]] = []
        self.expired = 0

    def clock(self) -> float:
        return self.now

    def packet(self) -> None:
        self.last = self.now

    def watchdog(self, minutes: int = 60) -> IdleWatchdog:
        return IdleWatchdog(
            minutes,
            lambda: self.last,
            self._expire,
            clock=self.clock,
            notifier=lambda title, text: self.notes.append((title, text)),
        )

    def _expire(self) -> None:
        self.expired += 1


def test_nothing_happens_before_the_limit():
    fake = Fake()
    dog = fake.watchdog()
    dog.check()
    fake.now += 54 * MIN
    dog.check()
    assert fake.expired == 0 and not fake.notes


def test_warning_at_55_minutes_and_shutdown_at_60(caplog):
    fake = Fake()
    dog = fake.watchdog()
    dog.check()  # the count starts here, no packet ever came
    fake.now += 55 * MIN
    with caplog.at_level(logging.WARNING):
        dog.check()
        dog.check()  # the warning is given once
    assert len(fake.notes) == 1 and "5 minuti" in fake.notes[0][1]
    assert fake.expired == 0
    fake.now += 5 * MIN
    with caplog.at_level(logging.WARNING):
        dog.check()
        dog.check()  # and the shutdown is asked once
    assert fake.expired == 1 and dog.expired
    assert "Nessuna telemetria da 60 minuti: muretto si spegne" in caplog.text


def test_every_packet_resets_the_count():
    fake = Fake()
    dog = fake.watchdog()
    dog.check()
    fake.now += 50 * MIN
    fake.packet()
    fake.now += 50 * MIN  # 100 minutes from the start, 50 from the packet
    dog.check()
    assert fake.expired == 0 and not fake.notes
    fake.now += 5 * MIN
    dog.check()
    assert len(fake.notes) == 1
    fake.packet()  # the game talks again: the warning is armed anew
    fake.now += 56 * MIN
    dog.check()
    assert len(fake.notes) == 2 and fake.expired == 0
    fake.now += 5 * MIN
    dog.check()
    assert fake.expired == 1


def test_waking_after_a_long_sleep_stops_at_once():
    fake = Fake()
    dog = fake.watchdog()
    dog.check()
    fake.packet()
    fake.now += 5 * MIN
    dog.check()
    fake.now += 8 * 3600  # the computer slept all night: one jump of the clock
    dog.check()
    assert fake.expired == 1 and not fake.notes  # no "5 minutes left": it is already late


def test_zero_means_never():
    fake = Fake()
    dog = fake.watchdog(0)
    assert not dog.enabled
    dog.check()
    fake.now += 1000 * 3600
    dog.check()
    assert fake.expired == 0 and not fake.notes


def test_a_short_limit_warns_at_half():
    fake = Fake()
    dog = fake.watchdog(2)
    dog.check()
    fake.now += 59
    dog.check()
    assert not fake.notes
    fake.now += 2
    dog.check()
    assert len(fake.notes) == 1
    fake.now += 60
    dog.check()
    assert fake.expired == 1


def test_a_broken_notifier_does_not_stop_the_count():
    fake = Fake()

    def broken(title: str, text: str) -> None:
        raise OSError("no notification centre")

    dog = IdleWatchdog(60, lambda: fake.last, fake._expire, clock=fake.clock, notifier=broken)
    dog.check()
    fake.now += 56 * MIN
    dog.check()
    fake.now += 5 * MIN
    dog.check()
    assert fake.expired == 1


class QuietModule:
    def __init__(self) -> None:
        self.log: list[str] = []

    async def start(self) -> None:
        self.log.append("start")

    async def stop(self) -> None:
        self.log.append("stop")


async def test_the_app_stops_its_modules_when_the_watchdog_expires():
    fake = Fake()
    ctx = AppContext(config=Config(path=None), bus=EventBus(), catalog=Catalog({}))
    module = QuietModule()
    dog = IdleWatchdog(
        1, lambda: fake.last, lambda: None, clock=fake.clock, notifier=lambda *_: None
    )
    dog._check_every_s = 0.01
    app = App(ctx, {"quiet": module}, dog)
    dog.on_expire = app.request_stop
    task = asyncio.create_task(app.run())
    await asyncio.sleep(0.05)
    assert not task.done()
    fake.now += 61
    await asyncio.wait_for(task, 2)
    assert module.log == ["start", "stop"] and dog.expired


async def test_every_packet_from_the_socket_is_noted_on_the_awake_clock():
    receiver = UdpReceiver("127.0.0.1", 0, lambda data, now: None)
    await receiver.start()
    try:
        assert receiver.stats.last_packet_awake is None
        before = awake_clock()
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            asyncio.DatagramProtocol, remote_addr=("127.0.0.1", receiver.port)
        )
        transport.sendto(b"x")  # not a telemetry packet, but it is a packet: it counts
        transport.close()
        for _ in range(100):
            if receiver.stats.last_packet_awake is not None:
                break
            await asyncio.sleep(0.02)
        assert receiver.stats.last_packet_awake is not None
        assert before <= receiver.stats.last_packet_awake <= awake_clock()
    finally:
        await receiver.stop()


def test_the_awake_clock_goes_forward():
    first = awake_clock()
    second = awake_clock()
    assert isinstance(first, float) and second >= first


def test_config_default_and_range(tmp_path):
    assert SystemConfig().idle_shutdown_min == 60
    assert SystemConfig(idle_shutdown_min=0).idle_shutdown_min == 0
    with pytest.raises(ValueError):
        SystemConfig(idle_shutdown_min=-1)
    path = tmp_path / "config.toml"
    path.write_text("[system]\nidle_shutdown_min = 2\n", encoding="utf-8")
    assert load_config(path).section("system", SystemConfig).idle_shutdown_min == 2
    path.write_text("[system]\nidle_shutdown_min = -5\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(path).section("system", SystemConfig)


def test_notification_commands(monkeypatch):
    calls = []
    monkeypatch.setattr(idle, "_spawn", lambda command, env=None: calls.append((command, env)))
    monkeypatch.setattr(idle, "_set_console_title", lambda text: calls.append(("title", text)))
    idle.notify("Muretto", "ciao", platform="darwin")
    command, env = calls[0]
    assert command[0] == "osascript" and command[-2:] == ["ciao", "Muretto"] and env is None
    calls.clear()
    idle.notify("Muretto", "ciao", platform="win32")
    assert calls[0] == ("title", "ciao")
    command, env = calls[1]
    assert command[0] == "powershell" and env == {
        "MURETTO_NOTE_TITLE": "Muretto",
        "MURETTO_NOTE_TEXT": "ciao",
    }
    calls.clear()
    idle.notify("Muretto", "ciao", platform="linux")
    assert calls == []


async def test_the_panel_hears_that_run_switched_itself_off():
    heard = []
    code = (
        "import sys; print('INFO Nessuna telemetria da 60 minuti: muretto si spegne', "
        f"flush=True); sys.exit({idle.EXIT_IDLE})"
    )
    run = RunManager([sys.executable, "-c", code], on_idle_shutdown=lambda: heard.append(True))
    await run.start()
    for _ in range(100):
        if heard:
            break
        await asyncio.sleep(0.05)
    assert heard == [True]
    assert run.state == STOPPED and run.exit_code == idle.EXIT_IDLE
    assert run.idle_reason == "Nessuna telemetria da 60 minuti: muretto si spegne"


async def test_a_run_stopped_by_the_panel_does_not_close_it():
    heard = []
    code = f"import sys; sys.stdin.read(); sys.exit({idle.EXIT_IDLE})"
    run = RunManager(
        [sys.executable, "-c", code], stop_timeout_s=5, on_idle_shutdown=lambda: heard.append(1)
    )
    await run.start()
    await run.stop()
    assert run.state == STOPPED and heard == []


def test_spans_are_written_in_plain_italian():
    assert idle._span(30) == "30 secondi"
    assert idle._span(60) == "60 secondi"
    assert idle._span(120) == "2 minuti"
    assert idle._span(3600) == "60 minuti"
    assert idle._span(100) == "2 minuti"
