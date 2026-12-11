"""The ``muretto`` command.

Areas add their own subcommands by defining ``register_cli(subparsers)`` in their
package ``__init__``. Each subcommand sets ``func`` to a callable taking the parsed
arguments and returning the exit code::

    def register_cli(subparsers):
        parser = subparsers.add_parser("audio", help="List and test audio devices")
        parser.set_defaults(func=run_audio)
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import logging
import platform
import socket
import sys
from collections.abc import Sequence
from pathlib import Path

from muretto import __version__
from muretto.app import CLI_AREAS, RUNTIME_AREAS, App, AppContext, discover_modules, import_area
from muretto.core.bus import EventBus
from muretto.core.catalog import Catalog, CatalogError
from muretto.core.config import Config, ConfigError, load_config, resolve_path
from muretto.core.log import setup_logging
from muretto.idle import EXIT_IDLE, IdleWatchdog

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
# EXIT_IDLE (75, in muretto.idle): run switched itself off after a long time without telemetry.

# Subcommands other areas will provide. Until they do, a placeholder explains it.
PLANNED_COMMANDS = {
    "sim": ("Run a simulated race", "telemetry and simulator area"),
    "replay": ("Replay a recorded session", "telemetry and simulator area"),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="muretto", description="A virtual race engineer for the F1 25 game."
    )
    parser.add_argument("--version", action="version", version=f"muretto {__version__}")
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="path to the configuration file (default: ./config.toml)",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="command")

    run = subparsers.add_parser("run", help="Start the engineer and wait for the game")
    run.set_defaults(func=cmd_run)
    doctor = subparsers.add_parser("doctor", help="Check the environment and configuration")
    doctor.set_defaults(func=cmd_doctor)

    for area in CLI_AREAS:
        register = getattr(import_area(area), "register_cli", None)
        if register is not None:
            register(subparsers)

    for name, (summary, owner) in PLANNED_COMMANDS.items():
        if name not in subparsers.choices:
            placeholder = subparsers.add_parser(name, help=f"{summary} (not available yet)")
            placeholder.set_defaults(func=_not_available(name, owner))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        return EXIT_USAGE
    return args.func(args)


def _not_available(name: str, owner: str):
    def command(_: argparse.Namespace) -> int:
        print(f"'muretto {name}' is not available yet: it arrives with the {owner}.")
        return EXIT_USAGE

    return command


# ------------------------------------------------------------------------------ run


def cmd_run(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
        catalog = Catalog.load()
    except (ConfigError, CatalogError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    setup_logging(config.logging.level, config.logging.directory, config.secrets())
    if config.path is None:
        logger.warning("No %s found: using default settings", resolve_path(args.config))

    from muretto.setup.config import SystemConfig
    from muretto.setup.priority import lower_priority

    if config.section("system", SystemConfig).low_priority and lower_priority():
        logger.info("Process priority lowered so the game comes first")

    ctx = AppContext(config=config, bus=EventBus(), catalog=catalog)
    modules, missing = discover_modules(ctx)
    for area in missing:
        logger.warning("Area '%s' is not available yet: skipped", area)
    if not modules:
        logger.warning("No module is available yet, nothing to run")
        return EXIT_OK

    app = App(ctx, modules)
    app.idle = _idle_watchdog(config, modules, app.request_stop)
    logger.info("muretto %s running. Press Ctrl+C to stop.", __version__)
    try:
        asyncio.run(app.run())
    except KeyboardInterrupt:
        logger.info("Stopped")
    except OSError as exc:
        # A module could not open a port or a device. The module has already logged the
        # details (which port); here the user gets the way out, without a traceback.
        reason = exc.strerror or str(exc)
        if exc.errno == errno.EADDRINUSE:
            print(
                f"Error: a network port is already in use ({reason}). Is another copy of "
                "muretto, or another telemetry app, running? Close it, or change the port "
                "in config.toml.",
                file=sys.stderr,
            )
        else:
            print(f"Error: muretto could not start ({reason}).", file=sys.stderr)
        return EXIT_FAILED
    if app.idle is not None and app.idle.expired:
        return EXIT_IDLE
    return EXIT_OK


def _idle_watchdog(config: Config, modules: dict, on_expire) -> IdleWatchdog | None:
    """The idle shutdown of ``[system] idle_shutdown_min``, if on and telemetry is running."""
    from muretto.setup.config import SystemConfig

    minutes = config.section("system", SystemConfig).idle_shutdown_min
    telemetry = modules.get("telemetry")
    receiver = getattr(telemetry, "receiver", None)
    if minutes <= 0 or receiver is None:
        return None
    logger.info("Muretto switches itself off after %d minutes without telemetry", minutes)
    return IdleWatchdog(minutes, lambda: receiver.stats.last_packet_awake, on_expire)


# --------------------------------------------------------------------------- doctor


class Report:
    """Collects check results and prints them with plain ASCII (Windows consoles)."""

    def __init__(self) -> None:
        self.failed = False

    def ok(self, text: str) -> None:
        print(f"[ OK ] {text}")

    def info(self, text: str) -> None:
        print(f"[INFO] {text}")

    def warn(self, text: str) -> None:
        print(f"[WARN] {text}")

    def fail(self, text: str) -> None:
        self.failed = True
        print(f"[FAIL] {text}")


def cmd_doctor(args: argparse.Namespace) -> int:
    report = Report()
    print(f"muretto {__version__} doctor\n")

    # No version check: the package cannot be installed on a Python older than 3.12.
    report.ok(f"Python {platform.python_version()}")
    report.info(f"System: {platform.system()} {platform.release()} ({platform.machine()})")

    config = _check_config(report, args.config)
    if config is not None:
        _check_udp_port(report, config.telemetry.host, config.telemetry.port)
        _check_log_directory(report, Path(config.logging.directory))
    _check_catalog(report)
    _check_areas(report)
    if config is not None:
        from muretto.setup.doctor import check_setup

        check_setup(report, config)

    print()
    if report.failed:
        print("Some checks failed. Fix the [FAIL] lines above and run doctor again.")
        return EXIT_FAILED
    print("All checks passed.")
    return EXIT_OK


def _check_config(report: Report, explicit: Path | None) -> Config | None:
    try:
        config = load_config(explicit)
    except ConfigError as exc:
        report.fail(f"Configuration: {exc}")
        return None
    if config.path is None:
        report.warn(
            f"Configuration: {resolve_path(explicit)} not found, using defaults "
            "(copy config.example.toml to config.toml to change them)"
        )
    else:
        report.ok(f"Configuration: {config.path}")
    return config


def _check_udp_port(report: Report, host: str, port: int) -> None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.bind((host, port))
    except OSError as exc:
        report.fail(
            f"UDP port {port} on {host} is not available ({exc.strerror or exc}). "
            "Is muretto or another telemetry app already running?"
        )
    else:
        report.ok(f"UDP port {port} on {host} is free")


def _check_log_directory(report: Report, directory: Path) -> None:
    probe = directory / ".doctor-probe"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        report.fail(f"Log folder {directory} is not writable ({exc.strerror or exc})")
    else:
        report.ok(f"Log folder {directory} is writable")


def _check_catalog(report: Report) -> None:
    try:
        catalog = Catalog.load()
    except CatalogError as exc:
        report.fail(f"Phrase catalog: {exc}")
        return
    problems = catalog.check_languages()
    for problem in problems:
        report.fail(f"Phrase catalog: {problem}")
    if not problems:
        counts = ", ".join(f"{lang}: {len(catalog.types(lang))}" for lang in catalog.languages)
        report.ok(f"Phrase catalog is consistent ({counts})")


def _check_areas(report: Report) -> None:
    for area in RUNTIME_AREAS:
        if hasattr(import_area(area), "create_module"):
            report.ok(f"Area '{area}' is available")
        else:
            report.info(f"Area '{area}' is not available yet")


if __name__ == "__main__":
    raise SystemExit(main())
