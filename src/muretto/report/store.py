"""On-disk format of a recorded session, and the writer for it.

A session is a folder inside ``[report] directory``, named
``<date>-<time>-<track>-<type>`` (for example ``20261115-143000-monza-race``):

``meta.json``
    One JSON object, rewritten in place (new file, then rename) at the start, every
    few seconds and at the end. Keys: ``format_version``, ``status`` (``partial`` until
    the game says the session ended, then ``complete``), ``started_at`` and ``ended_at``
    (Unix seconds, ``ended_at`` is absent while partial), ``driver_name``, ``session``
    (a ``SessionInfo``), ``player`` (``index``, ``driver_name``, ``team``) and
    ``standings`` (one object per car, as of the last checkpoint: position, grid
    position, result status, best lap, pit stops, penalties and stints).
``laps.jsonl``
    One line per completed lap of every car: ``car``, ``driver``, ``lap``,
    ``lap_time_ms``, ``sector_times_ms`` (three values when complete, fewer when a
    sector was missed), ``position``, ``gap_to_leader_ms``, ``compound_visual``,
    ``compound_actual``, ``tyre_age_laps``, ``wear_pct`` (one value per wheel),
    ``fuel_kg``, ``pit_stops``, ``penalties_s``, ``pit`` (the car was in the pit lane
    during the lap), ``safety_car`` (``full``, ``virtual`` or ``none`` as seen during
    the lap) and ``timestamp``. A value that was not known is ``null``.
``game_events.jsonl``
    ``timestamp``, ``type``, ``car_index``, ``data``: the ``GameEvent`` as it came,
    except the button presses (``udp_action``), which tell nothing about the race.
``engineer_events.jsonl``
    The ``EngineerEvent`` as it came. ``priority`` is the name (``CRITICAL``, ...).
``radio.jsonl``
    The messages actually spoken: ``timestamp`` (when they were spoken), ``text``,
    ``lang``, ``priority``, ``source``, ``valid_for_s``, ``interrupts``.

Every ``.jsonl`` line is a complete JSON object, flushed as it is written, so a
session cut short by a crash is readable up to its last line: a reader ignores a final
line that does not parse. Files are UTF-8 with ``\\n`` line ends on every system.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import unicodedata
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from enum import Enum, IntEnum
from pathlib import Path
from typing import Any, TextIO

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1
META_FILE = "meta.json"
LAPS = "laps"
GAME_EVENTS = "game_events"
ENGINEER_EVENTS = "engineer_events"
RADIO = "radio"
STREAMS = (LAPS, GAME_EVENTS, ENGINEER_EVENTS, RADIO)


def to_jsonable(value: Any) -> Any:
    """Turn core types into plain JSON values. Missing stays ``None``, enums become text."""
    if value is None or (isinstance(value, (bool, int, str)) and not isinstance(value, Enum)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, IntEnum):
        return value.name  # Priority: CRITICAL, HIGH, ...
    if isinstance(value, Enum):
        return to_jsonable(value.value)
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [to_jsonable(item) for item in value]
    return str(value)  # never let an odd value in an event stop the recording


def slug(text: str | None) -> str:
    """A short name that is safe in a folder name on every system."""
    if not text:
        return "unknown"
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    cleaned = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return cleaned[:40] or "unknown"


class SessionWriter:
    """Appends records to the files of one new session folder."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._files: dict[str, TextIO] = {
            stream: (directory / f"{stream}.jsonl").open("a", encoding="utf-8", newline="\n")
            for stream in STREAMS
        }

    @classmethod
    def create(cls, root: Path, name: str) -> SessionWriter:
        """Make a new folder ``root/name``; a taken name gets ``-2``, ``-3``, ..."""
        root.mkdir(parents=True, exist_ok=True)
        attempt = 1
        while True:
            suffix = "" if attempt == 1 else f"-{attempt}"
            try:
                (root / f"{name}{suffix}").mkdir()
            except FileExistsError:
                attempt += 1
                continue
            return cls(root / f"{name}{suffix}")

    def append(self, stream: str, record: Any) -> None:
        handle = self._files[stream]
        handle.write(json.dumps(to_jsonable(record), ensure_ascii=False, separators=(",", ":")))
        handle.write("\n")
        handle.flush()

    def write_meta(self, meta: Mapping[str, Any]) -> None:
        """Replace ``meta.json`` without ever leaving it half written."""
        target = self.directory / META_FILE
        temporary = self.directory / f"{META_FILE}.tmp"
        text = json.dumps(to_jsonable(meta), ensure_ascii=False, indent=2)
        temporary.write_text(text + "\n", encoding="utf-8", newline="\n")
        os.replace(temporary, target)

    def close(self) -> None:
        for handle in self._files.values():
            try:
                handle.close()
            except OSError:
                logger.exception("Could not close a session file in %s", self.directory)
        self._files.clear()
