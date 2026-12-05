import json
import socket

import aiohttp
import pytest

from muretto.app import AppContext
from muretto.core.bus import RADIO_SPOKEN, STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.testing import sample_race_state
from muretto.core.types import MessageSource, Priority, RadioMessage
from muretto.dashboard.module import DashboardModule


@pytest.fixture
async def running():
    bus = EventBus()
    raw = {"dashboard": {"enabled": True, "host": "127.0.0.1", "port": 1, "update_hz": 20}}
    ctx = AppContext(config=Config(path=None, raw=raw), bus=bus, catalog=Catalog.load())
    # Port 1 is only a valid placeholder: the test replaces it with a free port below.
    ctx.config.raw["dashboard"]["port"] = _free_port()
    module = DashboardModule(ctx)
    await module.start()
    yield bus, module
    await module.stop()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def test_page_is_served(running):
    _, module = running
    async with (
        aiohttp.ClientSession() as http,
        http.get(f"http://127.0.0.1:{module.port}/") as resp,
    ):
        assert resp.status == 200
        assert "Muretto" in await resp.text()


async def test_newcomer_gets_the_latest_state_at_once(running):
    bus, module = running
    await bus.publish(STATE_UPDATED, sample_race_state(current_lap=9))
    async with (
        aiohttp.ClientSession() as http,
        http.ws_connect(f"http://127.0.0.1:{module.port}/ws") as ws,
    ):
        msg = json.loads((await ws.receive(timeout=2)).data)
        assert msg["state"]["player"]["current_lap"] == 9


async def test_updates_keep_coming(running):
    bus, module = running
    async with (
        aiohttp.ClientSession() as http,
        http.ws_connect(f"http://127.0.0.1:{module.port}/ws") as ws,
    ):
        await ws.receive(timeout=2)
        state = sample_race_state(current_lap=3)
        await bus.publish(STATE_UPDATED, state)
        await bus.publish(
            RADIO_SPOKEN,
            RadioMessage(
                text="Box box",
                lang="it",
                priority=Priority.HIGH,
                valid_for_s=5.0,
                source=MessageSource.RULE,
            ),
        )
        for _ in range(10):
            msg = json.loads((await ws.receive(timeout=2)).data)
            if msg["state"] and msg["radio"]:
                break
        assert msg["state"]["player"]["current_lap"] == 3
        assert msg["radio"][0]["text"] == "Box box"


async def test_dashboard_is_read_only(running):
    _, module = running
    async with aiohttp.ClientSession() as http:
        url = f"http://127.0.0.1:{module.port}"
        for path in ("/", "/api/state"):
            async with http.post(url + path, data=b"x") as resp:
                assert resp.status == 405
        async with http.get(url + "/ws") as resp:  # not a websocket upgrade
            assert resp.status == 400


async def test_stop_closes_clients_and_releases_the_port(running):
    _, module = running
    port = module.port
    async with aiohttp.ClientSession() as http:
        ws = await http.ws_connect(f"http://127.0.0.1:{port}/ws")
        await module.stop()
        closed = (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING, aiohttp.WSMsgType.CLOSED)
        kinds = []
        while not kinds or kinds[-1] not in closed:
            kinds.append((await ws.receive(timeout=2)).type)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))  # free again


async def test_port_in_use_raises_a_clear_error():
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        raw = {"dashboard": {"enabled": True, "host": "127.0.0.1", "port": busy.getsockname()[1]}}
        ctx = AppContext(config=Config(path=None, raw=raw), bus=EventBus(), catalog=Catalog.load())
        with pytest.raises(OSError):
            await DashboardModule(ctx).start()


async def test_the_map_data_and_the_cars(running, tmp_path):
    from dataclasses import replace

    from muretto.coach import tools as coach_tools
    from muretto.coach.library import LapLibrary
    from muretto.coach.trackmap import stable_map
    from muretto.core.testing import sample_lap_trace

    bus, module = running
    library = LapLibrary(tmp_path)
    lap = sample_lap_trace()
    library.save(lap)
    stable_map(library, lap, [lap])
    coach_tools.latest.library = library
    try:
        state = sample_race_state()
        session = replace(state.session, track_id=0, track_name="Sample circuit")
        car = replace(state.player, world_x_m=1.0, world_z_m=2.0)
        await bus.publish(STATE_UPDATED, replace(state, session=session, cars=(car,), player=car))
        url = f"http://127.0.0.1:{module.port}"
        async with aiohttp.ClientSession() as http:
            async with http.get(url + "/api/map") as resp:
                assert resp.status == 200
                found = await resp.json()
            assert len(found["layout"]["outline"]) > 2 and found["layout"]["corners"]
            assert found["losses"] == {"lap": None, "corners": {}}
            async with http.post(url + "/api/map", data=b"x") as resp:
                assert resp.status == 405
            async with http.ws_connect(url + "/ws") as ws:
                msg = json.loads((await ws.receive(timeout=2)).data)
        [mine] = msg["state"]["map_cars"]
        assert (mine["x"], mine["z"], mine["role"]) == (1.0, 2.0, "me")
    finally:
        coach_tools.latest.library = None


def test_lan_address_is_never_loopback():
    from muretto.dashboard.module import lan_address

    address = lan_address()
    assert address is None or not address.startswith("127.")
