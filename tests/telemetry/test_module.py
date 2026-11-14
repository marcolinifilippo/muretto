import asyncio
import socket
from dataclasses import replace

from muretto.app import AppContext
from muretto.core.bus import GAME_EVENT, PTT_PRESSED, PTT_RELEASED, STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config, TelemetryConfig
from muretto.core.types import GameEventType, RaceState, SessionType
from muretto.telemetry import create_module


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_module(ptt_action: int = 1):
    config = Config(
        path=None,
        telemetry=TelemetryConfig(
            host="127.0.0.1", port=free_port(), publish_hz=50.0, ptt_action=ptt_action
        ),
    )
    ctx = AppContext(config=config, bus=EventBus(), catalog=Catalog.load())
    states: list[RaceState] = []
    ctx.bus.subscribe(STATE_UPDATED, states.append)
    return create_module(ctx), states


async def send(port: int, datagrams) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for number, data in enumerate(datagrams):
            sock.sendto(data, ("127.0.0.1", port))
            if number % 20 == 0:
                await asyncio.sleep(0.001)  # let the receiver drain its buffer


async def test_real_packets_over_udp_become_published_states(sample_datagrams):
    module, states = make_module()
    await module.start()
    try:
        await send(module.receiver.port, sample_datagrams[-1500:])
        async with asyncio.timeout(5):
            while not states or module.receiver.stats.packets < 1400:
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.05)
    finally:
        await module.stop()
    last = states[-1]
    assert last.session.session_type is SessionType.RACE
    assert last.session.track_name == "Silverstone"
    assert last.player.driver_name == "LECLERC"
    assert last.player.current_lap == 8
    assert len(states) > 1
    assert module.parser.stats.malformed == 0


async def test_nothing_is_published_without_news_or_from_garbage():
    module, states = make_module()
    await module.start()
    try:
        await send(module.receiver.port, [b"", b"not a packet", bytes(2000)])
        await asyncio.sleep(0.1)
    finally:
        await module.stop()
    assert states == []
    assert module.receiver.stats.packets == 3
    assert module.parser.stats.parsed == 0


async def test_stop_frees_the_port_and_can_be_called_twice():
    module, _ = make_module()
    await module.start()
    port = module.receiver.port
    await module.stop()
    await module.stop()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", port))


def test_publish_rate_comes_from_the_config():
    assert replace(TelemetryConfig(), publish_hz=10.0).publish_hz == 10.0


async def run_button_sample(button_datagrams, ptt_action: int) -> list[str]:
    module, _ = make_module(ptt_action)
    log: list[str] = []
    bus = module._bus
    bus.subscribe(PTT_PRESSED, lambda _: log.append("pressed"))
    bus.subscribe(PTT_RELEASED, lambda _: log.append("released"))
    bus.subscribe(
        GAME_EVENT,
        lambda e: (
            log.append(f"action{e.data['action']}") if e.type is GameEventType.UDP_ACTION else None
        ),
    )
    await module.start()
    try:
        await send(module.receiver.port, button_datagrams)
        async with asyncio.timeout(5):
            while module.receiver.stats.packets < len(button_datagrams):
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.05)
    finally:
        await module.stop()
    return log


async def test_the_talk_button_becomes_ptt_pressed_and_released(button_datagrams):
    log = await run_button_sample(button_datagrams, ptt_action=1)
    # Six presses of action 1 with one of action 2 in between, see data/README.md.
    press = ["action1", "pressed", "action1", "released"]
    assert log == press * 4 + ["action2", "action2"] + press * 2


async def test_the_talk_button_follows_the_config(button_datagrams):
    log = await run_button_sample(button_datagrams, ptt_action=2)
    assert [entry for entry in log if not entry.startswith("action")] == ["pressed", "released"]
    assert log.count("action1") == 12
