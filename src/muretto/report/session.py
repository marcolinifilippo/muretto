"""Reads a recorded session back from disk (the format is described in ``store.py``).

The reader is forgiving about what a crash leaves behind: a last line that was cut off
is ignored, a missing stream file counts as empty. It is strict about the things it
cannot work around: no ``meta.json``, or a format newer than this program knows.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from muretto.report import store

logger = logging.getLogger(__name__)

Row = dict[str, Any]


class SessionError(Exception):
    """The folder is not a readable session. The message is meant for the user."""


@dataclass(frozen=True, slots=True)
class SessionData:
    path: Path
    meta: Row
    laps: tuple[Row, ...] = ()
    game_events: tuple[Row, ...] = ()
    engineer_events: tuple[Row, ...] = ()
    radio: tuple[Row, ...] = ()
    skipped_lines: int = field(default=0, compare=False)  # lines that could not be read

    @property
    def partial(self) -> bool:
        """True when the game never said the session ended (crash, muretto stopped)."""
        return self.meta.get("status") != "complete"

    @property
    def session(self) -> Row:
        return self.meta.get("session") or {}

    @property
    def player(self) -> Row:
        return self.meta.get("player") or {}

    @property
    def player_index(self) -> int | None:
        index = self.player.get("index")
        if index is not None:
            return index
        for standing in self.meta.get("standings") or ():
            if standing.get("is_player"):
                return standing.get("index")
        return None

    def driver_name(self, car_index: int | None) -> str | None:
        """The name of a car, from the classification or else from its laps."""
        if car_index is None:
            return None
        for standing in self.meta.get("standings") or ():
            if standing.get("index") == car_index and standing.get("driver_name"):
                return standing["driver_name"]
        for row in self.laps:
            if row.get("car") == car_index and row.get("driver"):
                return row["driver"]
        return None

    def laps_of(self, car_index: int | None) -> tuple[Row, ...]:
        """Completed laps of one car, in lap order."""
        if car_index is None:
            return ()
        rows = (row for row in self.laps if row.get("car") == car_index and "lap" in row)
        return tuple(sorted(rows, key=lambda row: row["lap"]))

    @property
    def player_laps(self) -> tuple[Row, ...]:
        return self.laps_of(self.player_index)


def load_session(path: Path | str) -> SessionData:
    folder = Path(path)
    meta_path = folder / store.META_FILE
    if not meta_path.is_file():
        raise SessionError(f"{folder} is not a recorded session: {store.META_FILE} is missing")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SessionError(f"{meta_path} cannot be read: {exc}") from exc
    if not isinstance(meta, dict):
        raise SessionError(f"{meta_path} is not a session description")
    version = meta.get("format_version")
    if not isinstance(version, int) or version > store.FORMAT_VERSION:
        raise SessionError(
            f"{folder} uses session format {version!r}; this muretto reads up to "
            f"{store.FORMAT_VERSION}. Update muretto to open it."
        )
    skipped = 0
    streams: dict[str, tuple[Row, ...]] = {}
    for stream in store.STREAMS:
        rows, bad = _read_lines(folder / f"{stream}.jsonl")
        streams[stream] = rows
        skipped += bad
    if skipped:
        logger.warning("%s: %d unreadable line(s) skipped", folder, skipped)
    return SessionData(
        path=folder,
        meta=meta,
        laps=streams[store.LAPS],
        game_events=streams[store.GAME_EVENTS],
        engineer_events=streams[store.ENGINEER_EVENTS],
        radio=streams[store.RADIO],
        skipped_lines=skipped,
    )


def _read_lines(path: Path) -> tuple[tuple[Row, ...], int]:
    """The objects of a ``.jsonl`` file, and how many lines had to be skipped."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return (), 0
    except OSError as exc:
        raise SessionError(f"{path} cannot be read: {exc}") from exc
    rows: list[Row] = []
    skipped = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            skipped += 1  # normally the last line, cut off by a crash
            continue
        if isinstance(row, dict):
            rows.append(row)
        else:
            skipped += 1
    return tuple(rows), skipped
