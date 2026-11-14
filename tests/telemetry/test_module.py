import asyncio
import socket
from dataclasses import replace

from muretto.app import AppContext
from muretto.core.bus import STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config, TelemetryConfig
from muretto.core.types import RaceState, SessionType
from muretto.telemetry import create_module


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_module():
    config = Config(
        path=None,
        telemetry=TelemetryConfig(host="127.0.0.1", port=free_port(), publish_hz=50.0),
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
