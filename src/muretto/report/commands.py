"""The ``muretto sessions`` and ``muretto report`` commands. Output is plain ASCII."""

from __future__ import annotations

import argparse
import logging
import sys
import webbrowser
from datetime import datetime
from pathlib import Path

from muretto.core.config import ConfigError, load_config
from muretto.report import library
from muretto.report.config import ReportConfig
from muretto.report.render import write_report
from muretto.report.session import SessionError, load_session
from muretto.report.texts import LANGUAGES

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_FAILED = 1


def register(subparsers: argparse._SubParsersAction) -> None:
    sessions = subparsers.add_parser("sessions", help="List the recorded sessions")
    sessions.set_defaults(func=cmd_sessions)

    report = subparsers.add_parser("report", help="Write the report of a recorded session")
    report.add_argument(
        "session",
        nargs="?",
        default=None,
        help="folder name, the start of one, or a path (default: the latest session)",
    )
    report.add_argument("-o", "--output", type=Path, default=None, help="file to write")
    report.add_argument("--lang", choices=LANGUAGES, default=None, help="language of the report")
    report.add_argument(
        "--open", dest="open_report", action="store_true", help="open it in the browser"
    )
    report.set_defaults(func=cmd_report)


def _settings(args: argparse.Namespace):
    config = load_config(args.config)
    return config, config.section("report", ReportConfig)


def cmd_sessions(args: argparse.Namespace) -> int:
    try:
        _, settings = _settings(args)
    except ConfigError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    root = Path(settings.directory)
    entries = library.list_sessions(root)
    if not entries:
        print(f"No recorded session in {root}. Sessions are saved while 'muretto run' is active.")
        return EXIT_OK
    print(format_table(entries))
    total = sum(entry.size_bytes for entry in entries)
    print(f"\n{len(entries)} session(s), {format_size(total)} in {root}")
    return EXIT_OK


def cmd_report(args: argparse.Namespace) -> int:
    try:
        config, settings = _settings(args)
        folder = library.resolve_session(Path(settings.directory), args.session)
        data = load_session(folder)
    except (ConfigError, library.LibraryError, SessionError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED
    path = write_report(data, args.output, report_language(config.driver.language, args.lang))
    print(f"Report written to {path}")
    if data.partial:
        print("The session did not finish: the report is partial.")
    if args.open_report or settings.open_report:
        open_in_browser(path)
    return EXIT_OK


def report_language(configured: str, requested: str | None = None) -> str:
    """The language asked for on the command line, else the driver's, else Italian."""
    for choice in (requested, configured):
        if choice in LANGUAGES:
            return choice
    return "it"


def open_in_browser(path: Path) -> None:
    try:
        webbrowser.open(path.resolve().as_uri())
    except Exception:  # a missing browser must never lose the report
        logger.exception("Could not open %s in a browser", path)


def format_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def format_table(entries: list[library.SessionEntry]) -> str:
    header = ("Session", "Started", "Type", "Rows", "Status", "Size", "Report")
    rows = [
        (
            entry.name,
            datetime.fromtimestamp(entry.started_at).strftime("%Y-%m-%d %H:%M"),
            entry.session_type or "-",
            str(entry.laps),
            entry.status,
            format_size(entry.size_bytes),
            "yes" if entry.has_report else "no",
        )
        for entry in entries
    ]
    widths = [max(len(row[i]) for row in (header, *rows)) for i in range(len(header))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip()
        for row in (header, *rows)
    ]
    return "\n".join(lines)
