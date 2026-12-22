"""What the "Riferimenti e giri" and "Sessioni e report" pages show, as plain data.

No logic of its own about laps or sessions: it reads them through ``coach.library`` and
``report.library``, the same code the ``muretto coach`` and ``muretto sessions`` commands use.
"""

from __future__ import annotations

import datetime
import io
import json
import re
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

from muretto.aids.landmarks import FILE_NAME as LANDMARKS_FILE
from muretto.aids.landmarks import LandmarkError, LandmarkStore
from muretto.coach.lapfile import SUFFIX, LapFileError
from muretto.coach.library import LapEntry, LapLibrary
from muretto.core.catalog import Catalog
from muretto.core.types import SessionType
from muretto.progress import index
from muretto.progress.view import Progress
from muretto.report import library as sessions_library
from muretto.report import store
from muretto.report.render import REPORT_FILE

SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
MAX_IMPORT_FILES = 2000
MAX_LAP_BYTES = 50_000_000  # one lap inside a zip, once unpacked
ANSWER_WINDOW_S = 60.0  # an answer belongs to the question asked at most this long before


class DataError(Exception):
    """Something cannot be done. The message is meant for the user, in Italian."""


# ------------------------------------------------------------------------- laps


def _assists(entry: LapEntry) -> dict[str, Any] | None:
    assists = entry.context.assists
    if assists is None:
        return None
    return {
        "traction_control": assists.traction_control.value if assists.traction_control else None,
        "anti_lock_brakes": assists.anti_lock_brakes,
        "braking_assist": assists.braking_assist.value if assists.braking_assist else None,
        "steering_assist": assists.steering_assist,
        "automatic_gears": assists.automatic_gears,
        "racing_line": assists.racing_line.value if assists.racing_line else None,
    }


def lap_source(entry: LapEntry) -> str:
    """Where a lap comes from: ``ghost``, ``own``, ``imported`` or ``other`` (another car)."""
    context = entry.context
    if entry.origin == "imported":
        return "imported"
    if (
        not context.is_player
        and context.session_type is SessionType.TIME_TRIAL
        and context.time_trial_rival is not None
    ):
        return "ghost"
    return "own" if context.is_player else "other"


def lap_id(entry: LapEntry) -> str:
    return f"{entry.track}/{entry.path.name}"


def lap_json(entry: LapEntry, references: set[Path]) -> dict[str, Any]:
    context = entry.context
    return {
        "id": lap_id(entry),
        "track": entry.track,
        "track_name": context.track_name,
        "driver": context.driver_name or f"auto {context.car_index}",
        "lap": context.lap,
        "time_ms": context.lap_time_ms,
        "session": context.session_type.value if context.session_type else None,
        "compound": context.compound_visual.value if context.compound_visual else None,
        "weather": context.weather.value if context.weather else None,
        "valid": context.valid,
        "pit": context.pit_lane,
        "complete": entry.complete,
        "source": lap_source(entry),
        "assists": _assists(entry),
        "saved_at": entry.saved_at,
        "size_bytes": entry.size_bytes,
        "is_reference": entry.path in references,
    }


def laps_overview(library: LapLibrary) -> dict[str, Any]:
    entries = library.entries()
    references = library.references()
    proposals = library.proposals()
    by_path = {entry.path: entry for entry in entries}
    reference_paths = set(references.values())
    tracks: dict[str, dict[str, Any]] = {}
    for entry in sorted(entries, key=lambda e: (e.track, -e.saved_at)):
        track = tracks.setdefault(
            entry.track,
            {
                "track": entry.track,
                "name": entry.context.track_name or entry.track,
                "reference": None,
                "proposal": None,
                "laps": [],
            },
        )
        track["laps"].append(lap_json(entry, reference_paths))
    for name, path in references.items():
        entry = by_path.get(path)
        if entry is not None and name in tracks:
            tracks[name]["reference"] = lap_json(entry, reference_paths)
    for name, path in proposals.items():
        entry = by_path.get(path)
        if entry is not None and name in tracks:
            tracks[name]["proposal"] = lap_json(entry, reference_paths)
    marked = {
        item["track"]: item for item in LandmarkStore(library.root / LANDMARKS_FILE).overview()
    }
    for name, track in tracks.items():
        track["landmarks"] = marked.get(name)
    return {
        "tracks": sorted(tracks.values(), key=lambda t: t["name"].lower()),
        "total_bytes": sum(e.size_bytes for e in entries),
        "landmarks": sorted(marked.values(), key=lambda item: item["track"]),
    }


def resolve_lap(library: LapLibrary, lap: str) -> Path:
    """A lap from its id (``track/file``). Raises ``DataError``."""
    track, _, name = lap.partition("/")
    if not (SAFE_NAME.fullmatch(track) and SAFE_NAME.fullmatch(name) and name.endswith(SUFFIX)):
        raise DataError("Giro non valido.")
    path = library.root / track / name
    if not path.is_file():
        raise DataError("Questo giro non esiste piu'.")
    return path


def export_zip(library: LapLibrary, track: str | None = None) -> bytes:
    """Every lap (of one track, or all) in a zip, to give to a friend."""
    if track is not None and not SAFE_NAME.fullmatch(track):
        raise DataError("Pista non valida.")
    entries = library.entries(track)
    boards = _landmarks_text(library, track)
    if not entries and boards is None:
        raise DataError("Non ci sono giri da esportare.")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry in entries:
            archive.write(entry.path, f"{entry.track}/{entry.path.name}")
        if boards is not None:
            archive.writestr(LANDMARKS_FILE, boards)
    return buffer.getvalue()


def _landmarks_text(library: LapLibrary, track: str | None) -> str | None:
    """The braking boards the driver marked (of one track, or all) as a file, or None."""
    from muretto.aids.landmarks import dump

    found = LandmarkStore(library.root / LANDMARKS_FILE).read()
    if track is not None:
        found = {name: boards for name, boards in found.items() if name == track}
    return dump(found) if found else None


def _import_landmarks(library: LapLibrary, text: str, summary: dict[str, int]) -> bool:
    try:
        result = LandmarkStore(library.root / LANDMARKS_FILE).merge(text)
    except LandmarkError:
        return False
    summary["added"] += result["added"]
    summary["kept"] += result["kept"]
    return True


def import_laps(library: LapLibrary, content: bytes) -> dict[str, Any]:
    """Take in a ``.mulap``, a zip of them, or braking boards (``landmarks.json``, alone or
    in the zip). Each lap is checked before it is kept; boards never replace your own."""
    imported: list[str] = []
    failed: list[str] = []
    boards = {"added": 0, "kept": 0}
    found_boards = False
    if content.lstrip()[:1] == b"{":
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            raise DataError("Il file non e' valido.") from None
        if not _import_landmarks(library, text, boards):
            raise DataError("Non e' un file di cartelli di Muretto.")
        return {"imported": [], "failed": [], "landmarks": boards}
    with tempfile.TemporaryDirectory(prefix="muretto-import-") as folder:
        work = Path(folder)
        if zipfile.is_zipfile(io.BytesIO(content)):
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                for info in archive.infolist():
                    if info.filename == LANDMARKS_FILE and info.file_size <= 1_000_000:
                        text = archive.read(info).decode("utf-8", "replace")
                        found_boards = _import_landmarks(library, text, boards) or found_boards
                infos = [i for i in archive.infolist() if i.filename.endswith(SUFFIX)]
                if len(infos) > MAX_IMPORT_FILES:
                    raise DataError("Lo zip contiene troppi giri.")
                for index, info in enumerate(infos):
                    label = Path(info.filename).name
                    if info.file_size > MAX_LAP_BYTES:
                        failed.append(label)
                        continue
                    # The name inside the zip is never used as a path: no zip-slip.
                    target = work / f"lap{index}{SUFFIX}"
                    target.write_bytes(archive.read(info))
                    _import_one(library, target, label, imported, failed)
        else:
            target = work / f"lap{SUFFIX}"
            target.write_bytes(content)
            _import_one(library, target, "giro", imported, failed)
    if not imported and not failed and not found_boards:
        raise DataError("Nel file non ci sono giri di Muretto.")
    result: dict[str, Any] = {"imported": imported, "failed": failed}
    if found_boards:
        result["landmarks"] = boards
    return result


def _import_one(
    library: LapLibrary, source: Path, label: str, imported: list[str], failed: list[str]
) -> None:
    try:
        path = library.import_lap(source)
    except (LapFileError, ValueError, OSError):
        failed.append(label)
    else:
        imported.append(f"{path.parent.name}/{path.name}")


# --------------------------------------------------------------------- progress


def progress_overview(sources: index.Sources, track: str | None, language: str) -> dict[str, Any]:
    """The "Progressi" page: the tracks, the one asked for (the last driven if none) and
    the habits on every track. The index is brought up to date first (only new files)."""
    progress = Progress(index.refresh(sources))
    tracks = progress.tracks()
    if track not in {row["track"] for row in tracks}:
        track = tracks[0]["track"] if tracks else None
    return {
        "tracks": tracks,
        "track": progress.track(track) if track else None,
        "habits": progress.habits(),
        "fix": Catalog.load().terms(language, "fix"),
    }


# --------------------------------------------------------------------- sessions


def sessions_overview(root: Path) -> list[dict[str, Any]]:
    return [
        {
            "name": entry.name,
            "started_at": entry.started_at,
            "track": entry.track,
            "session_type": entry.session_type,
            "status": entry.status,
            "laps": entry.laps,
            "size_bytes": entry.size_bytes,
            "has_report": entry.has_report,
        }
        for entry in sessions_library.list_sessions(root)
    ]


def session_folder(root: Path, name: str) -> Path:
    if not SAFE_NAME.fullmatch(name):
        raise DataError("Sessione non valida.")
    folder = root / name
    if not (folder / store.META_FILE).is_file():
        raise DataError("Questa sessione non esiste.")
    return folder


def report_file(root: Path, name: str) -> Path:
    path = session_folder(root, name) / REPORT_FILE
    if not path.is_file():
        raise DataError("Questa sessione non ha ancora un report.")
    return path


def make_report(root: Path, name: str, language: str) -> Path:
    from muretto.report.render import write_report
    from muretto.report.session import SessionError, load_session

    folder = session_folder(root, name)
    try:
        return write_report(load_session(folder), None, language)
    except SessionError as exc:
        raise DataError(f"Non riesco a leggere la sessione: {exc}") from exc


_ASKED = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ .*?muretto\.conversation\S*: Driver asked: (.*)$"
)


def _log_time(text: str) -> float | None:
    try:
        return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M:%S").timestamp()
    except ValueError:
        return None


def asked_questions(log_dir: Path) -> list[tuple[float, str]]:
    """The questions the driver asked, from the log files (newest rotation last)."""
    files = sorted(log_dir.glob("muretto.log*"), key=lambda p: p.suffix, reverse=True)
    found: list[tuple[float, str]] = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            match = _ASKED.match(line)
            if match and (when := _log_time(match.group(1))) is not None:
                found.append((when, match.group(2).strip()))
    return sorted(set(found))


def conversation(root: Path, name: str, questions: list[tuple[float, str]]) -> list[dict[str, Any]]:
    """The questions of a session and the answers the engineer gave.

    Answers are the radio messages the language model produced (``source`` ``llm``);
    questions come from the log. Each answer is matched with the last question before it.
    """
    folder = session_folder(root, name)
    start, end = _window(folder)
    answers = [
        record
        for record in _read_jsonl(folder / f"{store.RADIO}.jsonl")
        if record.get("source") == "llm" and isinstance(record.get("timestamp"), int | float)
    ]
    asked = [(when, text) for when, text in questions if start <= when <= end]
    rows: list[dict[str, Any]] = []
    used: set[int] = set()
    for record in answers:
        stamp = record["timestamp"]
        index = None
        for i, (when, _) in enumerate(asked):
            if i not in used and when <= stamp and stamp - when <= ANSWER_WINDOW_S:
                index = i
        if index is not None:
            used.add(index)
        rows.append(
            {
                "at": stamp,
                "question": asked[index][1] if index is not None else None,
                "answer": record.get("text"),
            }
        )
    rows += [
        {"at": when, "question": text, "answer": None}
        for i, (when, text) in enumerate(asked)
        if i not in used
    ]
    return sorted(rows, key=lambda row: row["at"])


def _window(folder: Path) -> tuple[float, float]:
    try:
        meta = json.loads((folder / store.META_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    start = meta.get("started_at") if isinstance(meta, dict) else None
    end = meta.get("ended_at") if isinstance(meta, dict) else None
    start = float(start) if isinstance(start, int | float) else 0.0
    if isinstance(end, int | float):
        return start, float(end) + 5
    try:
        return start, max(time.time(), folder.stat().st_mtime) + 5
    except OSError:
        return start, time.time() + 5


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    rows.append(record)
    except OSError:
        pass
    return rows


# ------------------------------------------------------------------ token usage


def usage_overview(
    usage_file: Path, providers: dict[str, dict[str, Any]], today: datetime.date | None = None
) -> dict[str, Any]:
    """Today's requests and tokens per provider against the limits.

    ``providers`` maps a provider to its ``[llm.<name>]`` table: ``daily_requests`` is the
    limit written in the config; Groq also reports its own in the answers, kept in the file.
    """
    today = today or datetime.date.today()
    try:
        data = json.loads(usage_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    day = (
        data.get("providers", {})
        if isinstance(data, dict) and data.get("date") == today.isoformat()
        else {}
    )
    rows = []
    for name in sorted(set(day) | set(providers)):
        entry = day.get(name, {}) if isinstance(day.get(name), dict) else {}
        configured = providers.get(name, {}).get("daily_requests")
        reported = entry.get("reported_limit")
        limit = configured if isinstance(configured, int) and configured > 0 else reported
        requests = int(entry.get("requests", 0))
        remaining = entry.get("reported_remaining")
        if isinstance(limit, int) and limit and isinstance(remaining, int) and reported == limit:
            requests = max(requests, limit - remaining)
        rows.append(
            {
                "provider": name,
                "requests": requests,
                "tokens": int(entry.get("tokens", 0)),
                "limit": limit if isinstance(limit, int) and limit > 0 else None,
                "pct": round(100 * requests / limit, 1)
                if isinstance(limit, int) and limit > 0
                else None,
            }
        )
    return {"date": today.isoformat(), "providers": rows}
