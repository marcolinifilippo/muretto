"""The running part of the dashboard: bus -> latest snapshot -> browsers.

Read-only on purpose: the only routes are GET, and nothing a browser sends changes
the race or the configuration.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import socket
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from muretto.aids.module import landmark_ticks
from muretto.coach import minimap
from muretto.coach import tools as coach_tools
from muretto.core.bus import ENGINEER_EVENT, RADIO_SPOKEN, STATE_UPDATED
from muretto.core.catalog import Catalog
from muretto.dashboard.config import DashboardConfig
from muretto.dashboard.snapshot import DashboardData

if TYPE_CHECKING:
    from aiohttp import web

    from muretto.app import AppContext

logger = logging.getLogger(__name__)


def lan_address() -> str | None:
    """The address of this computer on the local network, or None if it cannot be found.

    A UDP "connect" only picks the outgoing interface: no packet is sent, so it works
    offline on the LAN and needs no internet.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))  # reserved test address (RFC 5737)
            address = probe.getsockname()[0]
    except OSError:
        return None
    return None if address.startswith(("127.", "0.")) else address


STATIC_DIR = Path(__file__).parent / "static"
# A browser that cannot take a message in this time is dropped, so one slow phone
# never holds up the others.
SEND_TIMEOUT_S = 2.0


class DashboardModule:
    def __init__(self, ctx: AppContext, clock: Any = time.time) -> None:
        self._bus = ctx.bus
        self.config = ctx.config.section("dashboard", DashboardConfig)
        self.data = DashboardData()
        self._clock = clock
        self._lang = ctx.config.driver.language
        self._cause_words: dict[str, str] | None = None
        self._unsubscribe: list[Any] = []
        self._clients: set[web.WebSocketResponse] = set()
        self._runner: web.AppRunner | None = None
        self._task: asyncio.Task[None] | None = None
        self.port: int | None = None  # the port really in use (useful when configured as 0)

    # ------------------------------------------------------------------ lifecycle

    async def start(self) -> None:
        if not self.config.enabled:
            logger.info("Dashboard is off (set enabled = true in [dashboard] to use it)")
            return
        from aiohttp import web

        self._unsubscribe = [
            self._bus.subscribe(STATE_UPDATED, lambda s: self.data.on_state(s, self._clock())),
            self._bus.subscribe(RADIO_SPOKEN, lambda m: self.data.on_radio(m, self._clock())),
            self._bus.subscribe(
                ENGINEER_EVENT, lambda e: self.data.on_engineer_event(e, self._clock())
            ),
        ]
        app = web.Application()
        app.add_routes(
            [
                web.get("/", self._index),
                web.get("/ws", self._websocket),
                web.get("/api/state", self._api_state),
                web.get("/api/map", self._api_map),
            ]
        )
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.config.host, self.config.port)
        try:
            await site.start()
        except OSError as exc:
            logger.error(
                "Dashboard cannot listen on %s:%d (%s). Is another program using the port?",
                self.config.host,
                self.config.port,
                exc.strerror or exc,
            )
            await self._runner.cleanup()
            self._runner = None
            raise
        self.port = self._bound_port(site)
        logger.info("Dashboard on this computer: http://localhost:%d", self.port)
        if self.config.host in ("0.0.0.0", "::"):
            address = lan_address()
            if address:
                logger.info("Dashboard on phone or other devices: http://%s:%d", address, self.port)
        self._task = asyncio.create_task(self._broadcast_loop(), name="dashboard-broadcast")

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        for ws in list(self._clients):
            with contextlib.suppress(Exception):
                await ws.close()
        self._clients.clear()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    @staticmethod
    def _bound_port(site: web.TCPSite) -> int:
        server = site._server
        sockets = getattr(server, "sockets", None) or ()
        return sockets[0].getsockname()[1] if sockets else site._port

    # -------------------------------------------------------------------- routes

    def _message(self) -> str:
        return json.dumps(self.data.payload(self._clock()), allow_nan=False)

    async def _index(self, request: web.Request) -> web.StreamResponse:
        from aiohttp import web

        return web.FileResponse(STATIC_DIR / "index.html")

    async def _api_state(self, request: web.Request) -> web.Response:
        from aiohttp import web

        return web.Response(text=self._message(), content_type="application/json")

    def _causes(self) -> dict[str, str]:
        if self._cause_words is None:
            self._cause_words = dict(Catalog.load().terms(self._lang, "cause"))
        return self._cause_words

    def map_data(self, with_layout: bool = True) -> dict[str, Any]:
        """The outline and corners of the track of the session, and what the last lap cost
        in each corner. The page asks for the layout once; at each lap it asks only for the
        losses (``with_layout`` false), because the drawing never changes."""
        state = self.data.state
        session = None if state is None else state.session
        found = minimap.layout(
            coach_tools.latest.library,
            None if session is None else session.track_name,
            None if session is None else session.track_id,
            None if session is None else session.track_length_m,
        )
        comparison = coach_tools.latest.comparison
        if found is not None and comparison is not None:
            name = found.get("track")
            if name is not None and comparison.lap.context.track_name != name:
                comparison = None  # the last lap is from another track
        causes = self._causes()
        return {
            "layout": found if with_layout else None,
            "losses": minimap.losses(comparison, causes),
            "landmarks": landmark_ticks(),
        }

    async def _api_map(self, request: web.Request) -> web.Response:
        from aiohttp import web

        return web.Response(
            text=json.dumps(self.map_data(request.query.get("layout") != "0"), allow_nan=False),
            content_type="application/json",
        )

    async def _websocket(self, request: web.Request) -> web.StreamResponse:
        from aiohttp import web

        ws = web.WebSocketResponse(heartbeat=20.0)
        await ws.prepare(request)
        self._clients.add(ws)
        try:
            await ws.send_str(self._message())  # the newcomer does not wait for the next tick
            async for _ in ws:
                pass  # read-only: whatever the browser sends is ignored
        finally:
            self._clients.discard(ws)
        return ws

    # ----------------------------------------------------------------- broadcast

    async def _broadcast_loop(self) -> None:
        period = 1.0 / self.config.update_hz
        while True:
            await asyncio.sleep(period)
            if self._clients:
                await self._broadcast()

    async def _broadcast(self) -> None:
        text = self._message()
        for ws in list(self._clients):
            try:
                await asyncio.wait_for(ws.send_str(text), SEND_TIMEOUT_S)
            except Exception:
                logger.debug("Dashboard client dropped", exc_info=True)
                self._clients.discard(ws)
                with contextlib.suppress(Exception):
                    await ws.close()
