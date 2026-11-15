"""The folder of recorded sessions: list them, find one, measure them."""

from __future__ import annotations

import json
import logging
import shutil
from dataclasses import dataclass
from pathlib import Path

from muretto.report import store
from muretto.report.render import REPORT_FILE

logger = logging.getLogger(__name__)

STATUS_UNREADABLE = "unreadable"


class LibraryError(Exception):
    """A session could not be found. The message is meant for the user."""


@dataclass(frozen=True, slots=True)
class SessionEntry:
    path: Path
    name: str
    started_at: float  # from meta.json; the folder's modification time if that is unreadable
    track: str | None
    session_type: str | None
    status: str  # "complete", "partial" or "unreadable"
    laps: int  # lines in laps.jsonl: one per car per lap
    size_bytes: int
    has_report: bool


def directory_size(path: Path) -> int:
    """Total size of the files under ``path`` in bytes. Files that vanish are not counted."""
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def _count_lines(path: Path) -> int:
    try:
        with path.open("rb") as handle:
            return sum(1 for _ in handle)
    except OSError:
        return 0


def read_entry(folder: Path) -> SessionEntry | None:
    """Describe one folder, or ``None`` if it is not a session at all."""
    meta_path = folder / store.META_FILE
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("not an object")
    except (OSError, ValueError):
        meta = None
    try:
        modified = folder.stat().st_mtime
    except OSError:
        modified = 0.0
    started = meta.get("started_at") if meta else None
    session = (meta.get("session") if meta else None) or {}
    return SessionEntry(
        path=folder,
        name=folder.name,
        started_at=float(started) if isinstance(started, (int, float)) else modified,
        track=session.get("track_name"),
        session_type=session.get("session_type"),
        status=str(meta.get("status", "partial")) if meta else STATUS_UNREADABLE,
        laps=_count_lines(folder / f"{store.LAPS}.jsonl"),
        size_bytes=directory_size(folder),
        has_report=(folder / REPORT_FILE).is_file(),
    )


def list_sessions(root: Path) -> list[SessionEntry]:
    """Every recorded session under ``root``, the newest first."""
    if not root.is_dir():
        return []
    entries = []
    for folder in root.iterdir():
        if folder.is_dir():
            entry = read_entry(folder)
            if entry is not None:
                entries.append(entry)
    return sorted(entries, key=lambda entry: (entry.started_at, entry.name), reverse=True)


def resolve_session(root: Path, reference: str | None) -> Path:
    """Find a session from what the user typed.

    Nothing or ``last`` means the newest. Otherwise a path to a session folder, the name
    of a folder in ``root``, or the beginning of such a name when only one matches.
    """
    if reference is None or reference == "last":
        entries = list_sessions(root)
        if not entries:
            raise LibraryError(f"No recorded session found in {root}")
        return entries[0].path
    direct = Path(reference)
    if (direct / store.META_FILE).is_file():
        return direct
    named = root / reference
    if (named / store.META_FILE).is_file():
        return named
    matches = [entry for entry in list_sessions(root) if entry.name.startswith(reference)]
    if len(matches) == 1:
        return matches[0].path
    if matches:
        names = ", ".join(entry.name for entry in matches[:5])
        raise LibraryError(
            f"'{reference}' matches {len(matches)} sessions ({names}...): be more specific"
        )
    raise LibraryError(f"No session '{reference}' in {root}. Run 'muretto sessions' to see them")


def plan_prune(
    entries: list[SessionEntry], limit_bytes: int, protect: Path | None = None
) -> list[SessionEntry]:
    """The sessions to delete so the rest fits in ``limit_bytes``: the oldest first.

    ``entries`` is newest first, as ``list_sessions`` gives it. The newest session is
    always kept, even when it alone is over the limit, and so is ``protect`` (the one
    being recorded right now). A limit of 0 means no limit.
    """
    if limit_bytes <= 0 or not entries:
        return []
    protected = protect.resolve() if protect is not None else None
    total = sum(entry.size_bytes for entry in entries)
    doomed: list[SessionEntry] = []
    for entry in reversed(entries[1:]):  # oldest first, never the newest
        if total <= limit_bytes:
            break
        if protected is not None and entry.path.resolve() == protected:
            continue
        doomed.append(entry)
        total -= entry.size_bytes
    return doomed


def prune(root: Path, limit_bytes: int, protect: Path | None = None) -> list[SessionEntry]:
    """Delete the oldest sessions until ``root`` fits in ``limit_bytes``. Returns those removed."""
    removed = []
    for entry in plan_prune(list_sessions(root), limit_bytes, protect):
        try:
            shutil.rmtree(entry.path)
        except OSError:
            logger.exception("Could not remove the old session %s", entry.path)
            continue
        logger.info("Removed the old session %s to stay under the size limit", entry.name)
        removed.append(entry)
    return removed
