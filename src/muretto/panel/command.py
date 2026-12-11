"""The ``muretto panel`` command."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import errno
import logging
import os
import sys
import tempfile
import webbrowser
from pathlib import Path

from muretto.core.config import ConfigError, load_config, resolve_path
from muretto.core.log import setup_logging
from muretto.idle import EXIT_IDLE
from muretto.panel.config import PanelConfig

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_FAILED = 1


def register(subparsers: argparse._SubParsersAction) -> None:
    panel = subparsers.add_parser("panel", help="Open the management page (start, stop, settings)")
    panel.add_argument(
        "--no-browser", action="store_true", help="do not open the page in the browser"
    )
    panel.add_argument(
        "--start", action="store_true", help="also start muretto run as soon as the panel is up"
    )
    panel.set_defaults(func=cmd_panel)


def cmd_panel(args: argparse.Namespace) -> int:
    try:
        import aiohttp  # noqa: F401
        import tomlkit  # noqa: F401
    except ImportError:
        print(
            "Error: the panel needs an extra package. Run: uv sync --extra panel",
            file=sys.stderr,
        )
        return EXIT_FAILED
    config_path = resolve_path(args.config).resolve()
    # A broken config.toml must not keep the panel from opening: it is where you fix it.
    try:
        config = load_config(config_path)
        panel_config = config.section("panel", PanelConfig)
        secrets = config.secrets()
        level, directory = config.logging.level, config.logging.directory
    except ConfigError as exc:
        print(f"Warning: {exc}", file=sys.stderr)
        panel_config, secrets, level, directory = PanelConfig(), frozenset(), "INFO", "logs"
    setup_logging(level, directory, secrets)
    try:
        idle_reason = asyncio.run(serve(config_path, panel_config, args.no_browser, args.start))
        if idle_reason:
            print(f"Muretto si e' spento da solo. {idle_reason}. Il pannello si chiude con lui.")
            return EXIT_IDLE
    except KeyboardInterrupt:
        logger.info("Panel closed")
    except OSError as exc:
        if exc.errno == errno.EADDRINUSE:
            print(
                f"Error: port {panel_config.port} is already in use. Is the panel already "
                "open? Close it, or change [panel] port in config.toml.",
                file=sys.stderr,
            )
        else:
            print(f"Error: the panel could not start ({exc.strerror or exc}).", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


async def serve(
    config_path: Path, panel_config: PanelConfig, no_browser: bool, start_run: bool
) -> str | None:
    """Serve the panel until Ctrl+C. Returns why ``run`` switched itself off, if it did."""
    from aiohttp import web

    from muretto.dashboard.module import lan_address
    from muretto.panel.runner import RunManager, run_command
    from muretto.panel.server import Panel, create_app
    from muretto.panel.status import STATUS_ENV

    status_path = Path(tempfile.gettempdir()) / f"muretto-panel-status-{os.getpid()}.json"
    closed = asyncio.Event()  # set when muretto run switches itself off: nothing must stay on
    runner = RunManager(
        run_command(str(config_path)),
        env={STATUS_ENV: str(status_path)},
        on_idle_shutdown=closed.set,
    )
    panel = Panel(config_path, runner, status_path, panel_config)
    runner_app = web.AppRunner(create_app(panel), access_log=None)
    await runner_app.setup()
    try:
        await web.TCPSite(runner_app, panel_config.host, panel_config.port).start()
    except OSError:
        await runner_app.cleanup()
        raise
    url = f"http://localhost:{panel_config.port}"
    logger.info("Panel on this computer: %s", url)
    print(f"Muretto panel: {url}  (Ctrl+C to close)")
    if panel_config.lan_active:
        address = lan_address()
        if address:
            logger.info(
                "Panel on the home network (PIN needed): http://%s:%d", address, panel_config.port
            )
    elif panel_config.lan_access:
        logger.warning(
            "[panel] lan_access is on but pin_secret is empty: panel stays on this computer"
        )
    if panel_config.open_browser and not no_browser:
        with contextlib.suppress(Exception):
            webbrowser.open(url)
    if start_run:
        await runner.start()
    try:
        await closed.wait()
    finally:
        await runner.shutdown()
        await runner_app.cleanup()
        status_path.unlink(missing_ok=True)
    return runner.idle_reason
