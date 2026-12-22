"""The panel's web server: pages, JSON API, and the checks that protect them.

Protection, in short:

- the ``Host`` header must be ``localhost`` or an IP address (stops DNS rebinding);
- anything that changes something must carry ``X-Muretto: 1`` (a web page on another site
  cannot add it without the browser asking first) and, if there is an ``Origin``, it must
  be the panel's own;
- from another device the PIN is needed first; from this computer it is not;
- no answer ever carries a key, a token or the PIN (see ``settings.SettingsStore``).
"""

from __future__ import annotations

import asyncio
import dataclasses
import hmac
import ipaddress
import logging
import secrets
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from muretto.core.config import ConfigError, load_config
from muretto.panel.config import PanelConfig
from muretto.panel.portowner import owner_name, port_free
from muretto.panel.runner import RUNNING, RunManager
from muretto.panel.settings import REDACTED, SettingsError, SettingsStore
from muretto.panel.status import read_status

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
PANEL_KEY = web.AppKey("panel", object)
SESSION_COOKIE = "muretto_panel"
SESSION_TTL_S = 12 * 3600
MAX_PIN_TRIES = 5
LOCK_S = 60.0
TELEMETRY_STALE_S = 3.0
DOCTOR_TIMEOUT_S = 60.0
LOOPBACK_ADDRESSES = ("127.0.0.1", "::1")
OPEN_PATHS = ("/", "/api/login")

PREVIEW_PHRASES = {
    "it": "Box questo giro, monta le gialle. Hai due secondi e mezzo su chi ti segue.",
    "en": "Box this lap, fit the mediums. You have two and a half seconds to the car behind.",
}

TEST_PHRASES = {
    "it": "Prova radio. Sono il muretto, mi senti?",
    "en": "Radio check. This is the pit wall, can you hear me?",
}


class Panel:
    """Everything the handlers share. ``clock`` is replaceable in tests."""

    def __init__(
        self,
        config_path: Path,
        runner: RunManager,
        status_path: Path,
        panel_config: PanelConfig,
        clock: Any = time.time,
        audio: Any = None,
        doctor_command: list[str] | None = None,
    ) -> None:
        self.config_path = config_path
        self.runner = runner
        self.status_path = status_path
        self.panel_config = panel_config
        self.clock = clock
        self.audio = audio
        self.doctor_command = doctor_command or [
            sys.executable,
            "-m",
            "muretto",
            "--config",
            str(config_path),
            "doctor",
        ]
        self.store = SettingsStore(config_path)
        self.sessions: dict[str, float] = {}
        self.failures = 0
        self.locked_until = 0.0
        self.downloads: dict[str, asyncio.Task] = {}  # Piper voice -> its download
        self.download_errors: dict[str, str] = {}
        self._owner_cache: tuple[float, str | None] = (0.0, None)

    # ------------------------------------------------------------------ helpers

    def scrub(self, text: str) -> str:
        """Defence in depth: whatever the child printed, no secret leaves the panel."""
        try:
            secrets_ = self.store.secrets() | {self.panel_config.pin_secret}
        except SettingsError:
            secrets_ = {self.panel_config.pin_secret}
        for secret in sorted((s for s in secrets_ if s), key=len, reverse=True):
            text = text.replace(secret, REDACTED)
        return text

    def load(self):
        """The current config, or ``(None, message)`` if the file does not load."""
        try:
            return load_config(self.config_path), None
        except ConfigError as exc:
            return None, self.scrub(str(exc))

    def new_session(self) -> str:
        now = self.clock()
        self.sessions = {t: exp for t, exp in self.sessions.items() if exp > now}
        token = secrets.token_urlsafe(32)
        self.sessions[token] = now + SESSION_TTL_S
        return token

    def valid_session(self, token: str | None) -> bool:
        return bool(token) and self.sessions.get(token, 0.0) > self.clock()  # type: ignore[arg-type]


# ------------------------------------------------------------------- middleware


def host_allowed(host_header: str) -> bool:
    host = urlsplit(f"//{host_header}").hostname or ""
    if host == "localhost":
        return True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


@web.middleware
async def guard(request: web.Request, handler):
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    if not host_allowed(request.host):
        return web.json_response({"error": "host non ammesso"}, status=403)
    if request.method not in ("GET", "HEAD"):
        if request.headers.get("X-Muretto") != "1":
            return web.json_response({"error": "richiesta non ammessa"}, status=403)
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            return web.json_response({"error": "origine non ammessa"}, status=403)
    local = request.remote in LOOPBACK_ADDRESSES
    needs_pin = not local and request.path not in OPEN_PATHS
    if needs_pin and not panel.valid_session(request.cookies.get(SESSION_COOKIE)):
        return web.json_response({"error": "pin"}, status=401)
    return await handler(request)


# --------------------------------------------------------------------- handlers


async def index(request: web.Request) -> web.StreamResponse:
    return web.FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})


async def login(request: web.Request) -> web.Response:
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    now = panel.clock()
    if now < panel.locked_until:
        wait = int(panel.locked_until - now) + 1
        return web.json_response(
            {"error": f"troppi tentativi, riprova tra {wait} secondi"}, status=429
        )
    try:
        body = await request.json()
    except ValueError:
        body = {}
    pin = str(body.get("pin", "")) if isinstance(body, dict) else ""
    expected = panel.panel_config.pin_secret
    if not expected or not hmac.compare_digest(pin.encode(), expected.encode()):
        panel.failures += 1
        if panel.failures >= MAX_PIN_TRIES:
            panel.failures = 0
            panel.locked_until = now + LOCK_S
        return web.json_response({"error": "PIN sbagliato"}, status=401)
    panel.failures = 0
    response = web.json_response({"ok": True})
    response.set_cookie(
        SESSION_COOKIE, panel.new_session(), httponly=True, samesite="Strict", max_age=SESSION_TTL_S
    )
    return response


async def status(request: web.Request) -> web.Response:
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    run = panel.runner.snapshot()
    config, config_error = panel.load()
    telemetry: dict[str, Any] = {
        "receiving": False,
        "last_packet_age_s": None,
        "session_type": None,
        "track": None,
        "port": config.telemetry.port if config else 20777,
        "port_free": None,
        "port_owner": None,
    }
    info = read_status(panel.status_path)
    if run["state"] == RUNNING and info.get("pid") == run["pid"]:
        last = info.get("last_state_at")
        if isinstance(last, int | float):
            age = max(0.0, panel.clock() - last)
            telemetry["last_packet_age_s"] = round(age, 1)
            telemetry["receiving"] = age <= TELEMETRY_STALE_S
        telemetry["session_type"] = info.get("session_type")
        telemetry["track"] = info.get("track")
    voice: dict[str, Any] = {"discord": None, "beeps": None, "radio": None}
    if run["state"] == RUNNING and info.get("pid") == run["pid"]:
        voice = {name: info.get(name) for name in voice}
    if run["state"] != RUNNING and config is not None:
        loop = asyncio.get_running_loop()
        free = await loop.run_in_executor(
            None, port_free, config.telemetry.host, config.telemetry.port
        )
        telemetry["port_free"] = free
        if not free:
            telemetry["port_owner"] = await _owner(panel, loop, config.telemetry.port)
    return web.json_response(
        {
            "run": run,
            "telemetry": telemetry,
            "voice": voice,
            "problems": [panel.scrub(line) for line in panel.runner.problems()],
            "log": [panel.scrub(line) for line in panel.runner.tail()],
            "config": {"path": str(panel.config_path), "error": config_error},
            "now": panel.clock(),
        }
    )


async def _owner(panel: Panel, loop: asyncio.AbstractEventLoop, port: int) -> str | None:
    at, name = panel._owner_cache
    if panel.clock() - at < 5.0:
        return name
    name = await loop.run_in_executor(None, owner_name, port)
    panel._owner_cache = (panel.clock(), name)
    return name


async def run_action(request: web.Request) -> web.Response:
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    action = request.match_info["action"]
    if action == "start":
        _, error = panel.load()
        if error:
            return web.json_response({"error": f"config.toml non valido: {error}"}, status=400)
        done = await panel.runner.start()
    elif action == "stop":
        done = await panel.runner.stop()
    elif action == "restart":
        await panel.runner.restart()
        done = True
    else:
        return web.json_response({"error": "azione sconosciuta"}, status=404)
    return web.json_response({"ok": True, "done": done, "run": panel.runner.snapshot()})


async def aids_calibrate(request: web.Request) -> web.Response:
    """Start or end the braking beep calibration in the running ``muretto run``."""
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return web.json_response({"error": "manca on (true o false)"}, status=400)
    done = await panel.runner.calibrate(body["on"])
    return web.json_response({"ok": True, "done": done})


async def aids_landmarks(request: web.Request) -> web.Response:
    """Start or end marking the braking boards in the running ``muretto run``."""
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
        return web.json_response({"error": "manca on (true o false)"}, status=400)
    return web.json_response({"ok": True, "done": await panel.runner.landmarks(body["on"])})


async def aids_test(request: web.Request) -> web.Response:
    """Play a countdown of three beeps now in the running ``muretto run``."""
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    return web.json_response({"ok": True, "done": await panel.runner.test_beeps()})


async def discord_retry(request: web.Request) -> web.Response:
    """Try Discord again in the running ``muretto run``."""
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    return web.json_response({"ok": True, "done": await panel.runner.retry_discord()})


async def doctor(request: web.Request) -> web.Response:
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    proc = await asyncio.create_subprocess_exec(
        *panel.doctor_command,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.DEVNULL,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), DOCTOR_TIMEOUT_S)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        return web.json_response({"error": "il controllo non risponde"}, status=504)
    lines = panel.scrub(out.decode("utf-8", errors="replace")).splitlines()
    return web.json_response(
        {"ok": proc.returncode == 0, "lines": lines, "running": panel.runner.state == RUNNING}
    )


async def get_settings(request: web.Request) -> web.Response:
    from muretto.panel.schema import schema_json

    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    try:
        values = panel.store.values()
        error = None
    except SettingsError as exc:
        values, error = {}, panel.scrub(str(exc))
    return web.json_response(
        {
            "schema": schema_json(panel.store.schema),
            "values": values,
            "error": error,
            "file_exists": panel.config_path.is_file(),
        }
    )


async def put_settings(request: web.Request) -> web.Response:
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    try:
        body = await request.json()
    except ValueError:
        return web.json_response({"error": "richiesta non valida"}, status=400)
    if not isinstance(body, dict):
        return web.json_response({"error": "richiesta non valida"}, status=400)
    section = body.get("panel")
    if isinstance(section, dict) and section.get("lan_access") is True:
        # Never expose the panel without a PIN: one set already, or sent with this change.
        sent = section.get("pin_secret")
        if not panel.panel_config.pin_secret and not (isinstance(sent, str) and sent):
            return web.json_response(
                {"error": "Per l'accesso dalla rete serve un PIN: impostalo prima."}, status=400
            )
    try:
        result = panel.store.save(body, running=panel.runner.state == RUNNING)
    except SettingsError as exc:
        return web.json_response({"error": panel.scrub(str(exc))}, status=400)
    restart_run = result.restart_run
    reloaded = False
    for wanted, tell in (
        (result.reload_run, panel.runner.reload),
        (result.reload_voice, panel.runner.reload_voice),
    ):
        if wanted:
            reloaded = await tell()
            restart_run = restart_run or not reloaded  # one that cannot be told is restarted
    return web.json_response(
        {
            "ok": True,
            "changed": result.changed,
            "reloaded": reloaded,
            "restart_run": restart_run,
            "restart_panel": result.restart_panel,
            "backup": result.backup,
        }
    )


async def audio_devices(request: web.Request) -> web.Response:
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    loop = asyncio.get_running_loop()
    tools = panel.audio or _real_audio()
    out: dict[str, Any] = {"outputs": [], "inputs": [], "error": None}
    for key in ("outputs", "inputs"):
        try:
            devices = await loop.run_in_executor(None, getattr(tools, key))
            out[key] = [{"name": d.name, "default": d.is_default} for d in devices]
        except Exception as exc:  # PortAudio missing, no sound system...
            out["error"] = f"Non riesco a leggere i dispositivi audio: {exc}"
    return web.json_response(out)


async def audio_test(request: web.Request) -> web.Response:
    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    try:
        body = await request.json()
    except ValueError:
        body = {}
    config, _ = panel.load()
    device = body.get("device") if isinstance(body, dict) else None
    language = config.driver.language if config else "it"
    if not isinstance(device, str):
        device = config.section("audio", _audio_config()).output_device if config else ""
    tools = panel.audio or _real_audio()
    loop = asyncio.get_running_loop()
    preview = isinstance(body, dict) and ("voice" in body or "rate" in body)
    try:
        if preview:
            # A voice or speed being tried, maybe not saved yet.
            lang = body.get("lang") if body.get("lang") in PREVIEW_PHRASES else language
            radio = config.section("radio", _radio_config()) if config else _radio_config()()
            changes: dict[str, Any] = {}
            if isinstance(body.get("voice"), str):
                changes[f"voice_{lang}"] = body["voice"]
            if isinstance(body.get("rate"), int | float):
                changes["voice_rate"] = float(body["rate"])
            radio = dataclasses.replace(radio, **changes)
            await loop.run_in_executor(
                None, tools.preview, device, PREVIEW_PHRASES[lang], lang, radio
            )
        else:
            phrase = TEST_PHRASES.get(language, TEST_PHRASES["it"])
            await loop.run_in_executor(None, tools.speak, device, phrase, language)
    except Exception as exc:  # voices and devices fail in many ways
        return web.json_response({"error": f"La prova non e' riuscita: {exc}"}, status=500)
    return web.json_response({"ok": True})


async def voices(request: web.Request) -> web.Response:
    """The voices of one language, and the optional Piper voices that can be downloaded."""
    from muretto.radio import piper

    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    lang = request.query.get("lang", "it")
    if lang not in PREVIEW_PHRASES:
        return web.json_response({"error": "lingua sconosciuta"}, status=400)
    config, _ = panel.load()
    wanted = ""
    if config:
        wanted = config.section("radio", _radio_config()).voices.get(lang, "")
    tools = panel.audio or _real_audio()
    loop = asyncio.get_running_loop()
    out: dict[str, Any] = {"voices": [], "default": None, "missing": None, "error": None}
    try:
        out.update(await loop.run_in_executor(None, tools.voices, lang, wanted))
    except Exception as exc:  # PowerShell, say: they fail in many ways
        out["error"] = f"Non riesco a leggere le voci: {exc}"
    neural = []
    for voice in piper.VOICES:
        if voice.lang != lang:
            continue
        seconds = piper.synthesis_seconds(voice) if piper.installed(voice) else None
        task = panel.downloads.get(voice.name)
        neural.append(
            {
                "name": voice.name,
                "installed": piper.installed(voice),
                "size_mb": piper.download_size_mb(voice),
                "license": voice.license,
                "seconds": seconds,
                "slow": seconds is not None and seconds > piper.SLOW_ABOVE_S,
                "downloading": task is not None and not task.done(),
                "error": panel.download_errors.get(voice.name),
            }
        )
    out["neural"] = neural
    return web.json_response(out)


async def voice_download(request: web.Request) -> web.Response:
    """Start downloading a Piper voice. Only ever on this request."""
    from muretto.radio import piper

    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    try:
        body = await request.json()
    except ValueError:
        body = None
    voice = piper.voice_named(str(body.get("voice", ""))) if isinstance(body, dict) else None
    if voice is None:
        return web.json_response({"error": "voce sconosciuta"}, status=400)
    if any(not task.done() for task in panel.downloads.values()):
        return web.json_response({"error": "c'e' gia' uno scaricamento in corso"}, status=409)
    panel.download_errors.pop(voice.name, None)
    panel.downloads[voice.name] = asyncio.create_task(_download(panel, voice))
    return web.json_response({"ok": True})


async def _download(panel: Panel, voice) -> None:
    from muretto.radio import piper

    try:
        await asyncio.to_thread(piper.install, voice)
    except Exception as exc:  # network, disk, uv: all end up in the panel
        logger.warning("Download of %s failed: %s", voice.name, exc)
        panel.download_errors[voice.name] = panel.scrub(str(exc))
        return
    config, _ = panel.load()
    if config and voice.name in config.section("radio", _radio_config()).voices.values():
        await panel.runner.reload_voice()


async def lan_info(request: web.Request) -> web.Response:
    from muretto.dashboard.module import lan_address

    panel: Panel = request.app[PANEL_KEY]  # type: ignore[assignment]
    cfg = panel.panel_config
    info: dict[str, Any] = {
        "active": cfg.lan_active,
        "pin_set": bool(cfg.pin_secret),
        "url": None,
        "qr": None,
    }
    if cfg.lan_active:
        address = lan_address()
        if address:
            url = f"http://{address}:{cfg.port}"
            info["url"] = url
            info["qr"] = _qr(url)
    return web.json_response(info)


def _qr(url: str) -> str | None:
    try:
        import segno
    except ImportError:
        return None
    return segno.make(url, error="m").svg_data_uri(scale=6, dark="#e8e8e8", light="#16181c")


def _real_audio():
    from muretto.setup.devices import RealAudio

    return RealAudio()


def _radio_config():
    from muretto.radio.config import RadioConfig

    return RadioConfig


def _audio_config():
    from muretto.radio.config import AudioConfig

    return AudioConfig


def create_app(panel: Panel) -> web.Application:
    app = web.Application(middlewares=[guard])
    app[PANEL_KEY] = panel
    app.add_routes(
        [
            web.get("/", index),
            web.post("/api/login", login),
            web.get("/api/status", status),
            web.post("/api/run/{action}", run_action),
            web.post("/api/doctor", doctor),
            web.post("/api/aids/calibrate", aids_calibrate),
            web.post("/api/aids/landmarks", aids_landmarks),
            web.post("/api/aids/test", aids_test),
            web.post("/api/discord/retry", discord_retry),
            web.get("/api/settings", get_settings),
            web.put("/api/settings", put_settings),
            web.get("/api/audio/devices", audio_devices),
            web.post("/api/audio/test", audio_test),
            web.get("/api/voices", voices),
            web.post("/api/voices/download", voice_download),
            web.get("/api/lan", lan_info),
        ]
    )
    from muretto.panel import routes_data

    routes_data.add_routes(app)
    return app


__all__ = ["Panel", "create_app", "host_allowed"]
