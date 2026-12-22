"""Routes for laps, sessions, token usage and the live page. Plain wrappers around
``panel.data``, which in turn uses the same libraries as the ``muretto`` commands."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from aiohttp import ClientSession, ClientTimeout, WSMsgType, web

from muretto.coach.config import CoachConfig
from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary
from muretto.dashboard.config import DashboardConfig
from muretto.dashboard.module import STATIC_DIR as DASHBOARD_STATIC
from muretto.panel import data
from muretto.progress.index import sources_from
from muretto.report.config import ReportConfig

if TYPE_CHECKING:
    from muretto.panel.server import Panel

MAX_UPLOAD = 300_000_000
REPORT_HEADERS = {
    # The report is a page of its own: it may run its scripts, but cannot reach the panel.
    "Content-Security-Policy": "sandbox allow-scripts",
    "Cache-Control": "no-store",
}


def _panel(request: web.Request) -> Panel:
    from muretto.panel.server import PANEL_KEY

    return request.app[PANEL_KEY]  # type: ignore[no-any-return]


def _config(panel: Panel):
    config, error = panel.load()
    if config is None:
        raise data.DataError(f"config.toml non e' valido: {error}")
    return config


def _library(panel: Panel) -> LapLibrary:
    coach = _config(panel).section("coach", CoachConfig)
    return LapLibrary(Path(coach.library_directory), max_mb=coach.max_library_mb)


def _sessions_root(panel: Panel) -> Path:
    return Path(_config(panel).section("report", ReportConfig).directory)


async def _body(request: web.Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _json_errors(
    handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
) -> Callable[[web.Request], Awaitable[web.StreamResponse]]:
    async def wrapped(request: web.Request) -> web.StreamResponse:
        try:
            return await handler(request)
        except data.DataError as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except LapFileError as exc:
            return web.json_response({"error": f"File del giro non valido: {exc}"}, status=400)
        except LookupError as exc:
            return web.json_response({"error": str(exc)}, status=404)

    return wrapped


async def _blocking[T](function: Callable[..., T], *args: Any) -> T:
    return await asyncio.get_running_loop().run_in_executor(None, function, *args)


# ------------------------------------------------------------------------- laps


@_json_errors
async def laps(request: web.Request) -> web.Response:
    library = _library(_panel(request))
    return web.json_response(await _blocking(data.laps_overview, library))


@_json_errors
async def set_reference(request: web.Request) -> web.Response:
    library = _library(_panel(request))
    path = data.resolve_lap(library, str((await _body(request)).get("lap", "")))
    track = await _blocking(library.set_reference, path)
    return web.json_response({"ok": True, "track": track})


@_json_errors
async def clear_reference(request: web.Request) -> web.Response:
    library = _library(_panel(request))
    track = str((await _body(request)).get("track", ""))
    if not library.clear_reference(track):
        raise data.DataError("Questa pista non ha un riferimento.")
    return web.json_response({"ok": True})


@_json_errors
async def answer_proposal(request: web.Request) -> web.Response:
    library = _library(_panel(request))
    body = await _body(request)
    track, action = str(body.get("track", "")), body.get("action")
    if action == "accept":
        if await _blocking(library.accept, track) is None:
            raise data.DataError("Non c'e' nessuna proposta per questa pista.")
    elif action == "decline":
        if not library.decline(track):
            raise data.DataError("Non c'e' nessuna proposta per questa pista.")
    else:
        raise data.DataError("Azione sconosciuta.")
    return web.json_response({"ok": True})


@_json_errors
async def delete_lap(request: web.Request) -> web.Response:
    library = _library(_panel(request))
    path = data.resolve_lap(library, str((await _body(request)).get("lap", "")))
    if not library.delete(path):
        raise data.DataError("E' il giro di riferimento: toglilo prima come riferimento.")
    return web.json_response({"ok": True})


@_json_errors
async def export_laps(request: web.Request) -> web.StreamResponse:
    library = _library(_panel(request))
    lap = request.query.get("lap")
    if lap:
        path = data.resolve_lap(library, lap)
        content = await _blocking(path.read_bytes)
        name, kind = path.name, "application/octet-stream"
    else:
        track = request.query.get("track") or None
        content = await _blocking(data.export_zip, library, track)
        name, kind = f"muretto-giri-{track or 'tutti'}.zip", "application/zip"
    return web.Response(
        body=content,
        content_type=kind,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@_json_errors
async def import_laps(request: web.Request) -> web.Response:
    library = _library(_panel(request))
    content = await request.read()
    if not content:
        raise data.DataError("Il file e' vuoto.")
    return web.json_response(await _blocking(data.import_laps, library, content))


# --------------------------------------------------------------------- sessions


@_json_errors
async def sessions(request: web.Request) -> web.Response:
    panel = _panel(request)
    config = _config(panel)
    root = _sessions_root(panel)
    llm = config.raw.get("llm", {}) if isinstance(config.raw.get("llm"), dict) else {}
    providers = {
        name: table
        for name, table in llm.items()
        if isinstance(table, dict) and name in ("groq", "gemini", "ollama")
    }
    usage_file = Path(str(llm.get("usage_file", "sessions/llm_usage.json")))
    return web.json_response(
        {
            "sessions": await _blocking(data.sessions_overview, root),
            "usage": await _blocking(data.usage_overview, usage_file, providers),
        }
    )


@_json_errors
async def conversation(request: web.Request) -> web.Response:
    panel = _panel(request)
    config = _config(panel)
    root = _sessions_root(panel)
    log_dir = Path(config.logging.directory)

    def build() -> list[dict[str, Any]]:
        return data.conversation(root, request.match_info["name"], data.asked_questions(log_dir))

    return web.json_response({"rows": await _blocking(build)})


@_json_errors
async def make_report(request: web.Request) -> web.Response:
    panel = _panel(request)
    config = _config(panel)
    language = config.driver.language if config.driver.language in ("it", "en") else "it"
    await _blocking(data.make_report, _sessions_root(panel), request.match_info["name"], language)
    return web.json_response({"ok": True})


@_json_errors
async def report(request: web.Request) -> web.StreamResponse:
    path = data.report_file(_sessions_root(_panel(request)), request.match_info["name"])
    return web.FileResponse(path, headers=REPORT_HEADERS)


# --------------------------------------------------------------------- progress


@_json_errors
async def progress(request: web.Request) -> web.Response:
    config = _config(_panel(request))
    language = config.driver.language if config.driver.language in ("it", "en") else "it"
    track = request.query.get("track")
    found = await _blocking(data.progress_overview, sources_from(config), track, language)
    return web.json_response(found)


# -------------------------------------------------------------------- live page


def _dashboard_port(panel: Panel) -> int | None:
    config, _ = panel.load()
    if config is None:
        return None
    dashboard = config.section("dashboard", DashboardConfig)
    return dashboard.port if dashboard.enabled else None


async def live(request: web.Request) -> web.StreamResponse:
    """The dashboard page of area 5, served through the panel so the PIN covers it too."""
    return web.FileResponse(DASHBOARD_STATIC / "index.html", headers={"Cache-Control": "no-store"})


async def live_state(request: web.Request) -> web.Response:
    port = _dashboard_port(_panel(request))
    if port is None:
        return web.json_response({"error": "dashboard spenta"}, status=503)
    try:
        async with (
            ClientSession(timeout=ClientTimeout(total=3)) as http,
            http.get(f"http://127.0.0.1:{port}/api/state") as upstream,
        ):
            return web.Response(
                body=await upstream.read(), content_type="application/json", status=upstream.status
            )
    except OSError:
        return web.json_response({"error": "dashboard non raggiungibile"}, status=502)


async def live_socket(request: web.Request) -> web.StreamResponse:
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        return web.json_response({"error": "origine non ammessa"}, status=403)
    port = _dashboard_port(_panel(request))
    if port is None:
        return web.json_response({"error": "dashboard spenta"}, status=503)
    browser = web.WebSocketResponse(heartbeat=20.0)
    await browser.prepare(request)
    try:
        async with (
            ClientSession() as http,
            http.ws_connect(f"http://127.0.0.1:{port}/ws") as upstream,
        ):

            async def down() -> None:
                async for message in upstream:
                    if message.type is WSMsgType.TEXT:
                        await browser.send_str(message.data)

            async def up() -> None:
                async for _ in browser:
                    pass  # the dashboard is read-only: whatever the browser sends is dropped

            tasks = [asyncio.create_task(down()), asyncio.create_task(up())]
            _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
    except OSError:
        pass
    await browser.close()
    return browser


def add_routes(app: web.Application) -> None:
    app._client_max_size = MAX_UPLOAD  # laps come in zips of tens of megabytes
    app.add_routes(
        [
            web.get("/api/laps", laps),
            web.post("/api/laps/reference", set_reference),
            web.post("/api/laps/reference/clear", clear_reference),
            web.post("/api/laps/proposal", answer_proposal),
            web.post("/api/laps/delete", delete_lap),
            web.get("/api/laps/export", export_laps),
            web.post("/api/laps/import", import_laps),
            web.get("/api/progress", progress),
            web.get("/api/sessions", sessions),
            web.get("/api/sessions/{name}/conversation", conversation),
            web.post("/api/sessions/{name}/report", make_report),
            web.get("/report/{name}", report),
            web.get("/live", live),
            web.get("/ws", live_socket),
            web.get("/api/state", live_state),
        ]
    )
