"""The history index: one derived JSON file, rebuilt from the laps and the sessions.

A file that has not changed (same size and time) is not read again, a file that is gone
leaves the index, and an index that cannot be read is built from scratch. The laps and
the sessions are only read: the single file written here is the index itself.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from muretto.coach.config import CoachConfig
from muretto.coach.fit import mend
from muretto.coach.lapfile import SUFFIX, read_lap
from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.reference import clean
from muretto.coach.trackmap import stable_map
from muretto.core.config import Config
from muretto.core.types import LapContext
from muretto.progress import extract
from muretto.report import store
from muretto.report.config import ReportConfig
from muretto.report.session import load_session

logger = logging.getLogger(__name__)

FILE = "progress.json"
FORMAT = 1


@dataclass(frozen=True, slots=True)
class Sources:
    laps: Path
    sessions: Path

    @property
    def index(self) -> Path:
        return self.sessions / FILE


def sources_from(config: Config) -> Sources:
    return Sources(
        Path(config.section("coach", CoachConfig).library_directory),
        Path(config.section("report", ReportConfig).directory),
    )


def empty() -> dict[str, Any]:
    return {"format": FORMAT, "tracks": {}, "laps": {}, "sessions": {}}


def load(path: Path) -> dict[str, Any]:
    """The index as saved; empty if there is none or it cannot be used."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["format"] == FORMAT and all(
            isinstance(data[key], dict) for key in ("tracks", "laps", "sessions")
        ):
            return data
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Progress index %s cannot be read, it is built again: %s", path, exc)
    return empty()


def refresh(
    sources: Sources,
    *,
    rebuild: bool = False,
    stop: Callable[[], bool] = lambda: False,
) -> dict[str, Any]:
    """Bring the index up to date with the files and save it. ``stop`` is asked between
    files: a muretto that is closing does not wait for the whole library."""
    old = empty() if rebuild else load(sources.index)
    new = empty()
    changed = rebuild or not sources.index.is_file()
    changed |= _laps(sources, old, new, stop)
    changed |= _sessions(sources, old, new, stop)
    if stop():
        return old
    # With nothing to tell and no index yet, not even the folder is created.
    if changed and (new["laps"] or new["sessions"] or sources.index.is_file()):
        _save(sources.index, new)
    return new


def _signature(*paths: Path) -> list[int]:
    found = []
    for path in paths:
        try:
            stat = path.stat()
        except OSError:
            found += [0, 0]
        else:
            found += [stat.st_mtime_ns, stat.st_size]
    return found


def _laps(
    sources: Sources, old: dict[str, Any], new: dict[str, Any], stop: Callable[[], bool]
) -> bool:
    library = LapLibrary(sources.laps)
    changed = False
    try:
        folders = sorted(p for p in sources.laps.iterdir() if p.is_dir())
    except OSError:
        return bool(old["laps"])
    for folder in folders:
        if stop():
            return changed
        files = {f"{folder.name}/{p.name}": p for p in sorted(folder.glob(f"*{SUFFIX}"))}
        if not files:
            continue
        reference = library.reference(folder.name)
        stamp = [*_signature(folder / "corners.json"), reference.name if reference else ""]
        track = old["tracks"].get(folder.name)
        known = {
            key: old["laps"][key]
            for key, path in files.items()
            if key in old["laps"] and old["laps"][key].get("sig") == _signature(path)
        }
        fresh = [key for key in files if key not in known]
        if track is None or track.get("stamp") != stamp or fresh:
            changed = True
            corners = _corners(library, folder.name, files)
            signature = extract.map_signature(corners) if corners else None
            if track is None or track.get("map") != signature:
                known = {}  # the corners moved: every lap of the track is measured again
            track = {
                "stamp": stamp,
                "map": signature,
                "corners": extract.corner_info(corners) if corners else [],
                "reference": _reference(reference),
            }
            for key, path in files.items():
                if key not in known:
                    if stop():
                        return changed
                    known[key] = _lap(path, folder.name, corners)
        new["tracks"][folder.name] = track
        new["laps"].update(known)
    return changed or set(old["laps"]) != set(new["laps"])


def _corners(library: LapLibrary, track: str, files: dict[str, Path]) -> Any:
    """The stable corner map of the track (read, or made in memory: nothing is saved)."""
    for path in files.values():
        try:
            lap = mend(read_lap(path).trace)
            if track_folder(lap.context) == track and clean(lap):
                return stable_map(library, lap, store=False)
        except Exception:
            logger.debug("No corner map from %s", path, exc_info=True)
    return None


def _reference(path: Path | None) -> dict[str, Any] | None:
    """What the chosen reference of a track was driven with, for the gap to it."""
    if path is None:
        return None
    try:
        context: LapContext = read_lap(path).trace.context
    except Exception:
        logger.warning("Reference lap %s cannot be read", path)
        return None
    record = {
        "time_ms": context.lap_time_ms,
        "compound": extract.compound_of(context.compound_visual),
        "aids": extract.aids_of(context),
    }
    record["wet"] = extract.is_wet(getattr(context.weather, "value", None), record["compound"])
    return record


def _lap(path: Path, track: str, corners: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"sig": _signature(path)}
    try:
        lap = read_lap(path)
        if lap.origin != "recorded" or not lap.trace.context.is_player:
            return entry
        trace = mend(lap.trace)
        record = extract.lap_record(trace, track, lap.saved_at)
        if record is None:
            return entry
        if corners is not None and clean(trace):
            record["passes"] = extract.passes(trace, corners)
        entry["lap"] = record
    except Exception as exc:  # a damaged file must not stop the history of the others
        logger.warning("Lap %s left out of the history: %s", path, exc)
        entry["bad"] = True
    return entry


def _sessions(
    sources: Sources, old: dict[str, Any], new: dict[str, Any], stop: Callable[[], bool]
) -> bool:
    changed = False
    try:
        folders = sorted(p for p in sources.sessions.iterdir() if p.is_dir())
    except OSError:
        return bool(old["sessions"])
    for folder in folders:
        if stop():
            return changed
        meta = folder / store.META_FILE
        if not meta.is_file():
            continue
        signature = _signature(meta, folder / f"{store.LAPS}.jsonl")
        entry = old["sessions"].get(folder.name)
        if entry is None or entry.get("sig") != signature:
            changed = True
            entry = {"sig": signature}
            try:
                record = extract.session_record(load_session(folder))
                if record is not None:
                    entry["session"] = record
            except Exception as exc:
                logger.warning("Session %s left out of the history: %s", folder, exc)
                entry["bad"] = True
        new["sessions"][folder.name] = entry
    return changed or set(old["sessions"]) != set(new["sessions"])


def _save(path: Path, data: dict[str, Any]) -> None:
    temporary = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, path)
    except OSError as exc:
        logger.warning("Progress index %s not saved: %s", path, exc)
        temporary.unlink(missing_ok=True)
