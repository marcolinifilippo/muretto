"""The lap library: saved laps on disk, one ``.mulap`` file each, a folder per track.

    laps/
      silverstone/
        6b9c3f0d1e2a4b55-car19-lap01.mulap      recorded here
        imported-6b9c3f0d1e2a4b55-car03-lap01.mulap
      references.json                            track folder -> chosen reference
      proposals.json                             a faster lap waiting for a yes, and the declined

A recorded lap is named after its session, car and lap: the same lap saved again
(after a flashback) replaces the earlier file. When the folder grows past its limit
the oldest laps go first; a reference lap is never removed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from muretto.coach.fit import mend
from muretto.coach.lapfile import SUFFIX, LapFile, LapFileError, read_lap, write_lap
from muretto.core.types import LapContext, LapTrace

REFERENCES = "references.json"
PROPOSALS = "proposals.json"
_IMPORTED = "imported-"


@dataclass(frozen=True, slots=True)
class LapEntry:
    path: Path
    context: LapContext
    origin: str
    saved_at: float
    size_bytes: int
    complete: bool

    @property
    def track(self) -> str:
        return self.path.parent.name


def track_folder(context: LapContext) -> str:
    """A folder name for the track that is the same on every system."""
    if context.track_name:
        slug = re.sub(r"[^a-z0-9]+", "-", context.track_name.lower()).strip("-")
        if slug:
            return slug
    if context.track_id is not None:
        return f"track-{context.track_id}"
    return "unknown-track"


def lap_name(context: LapContext, *, imported: bool = False) -> str:
    session = f"{context.session_uid:016x}" if context.session_uid is not None else "nosession"
    prefix = _IMPORTED if imported else ""
    return f"{prefix}{session}-car{context.car_index:02d}-lap{context.lap:02d}{SUFFIX}"


class LapLibrary:
    def __init__(self, root: Path | str, *, max_mb: float = 0) -> None:
        self.root = Path(root)
        self.max_bytes = int(max_mb * 1_000_000)

    # ---------------------------------------------------------------- laps

    def path_for(self, context: LapContext, *, imported: bool = False) -> Path:
        return self.root / track_folder(context) / lap_name(context, imported=imported)

    def save(self, trace: LapTrace) -> Path:
        path = self.path_for(trace.context)
        write_lap(path, trace, origin="recorded", saved_at=time.time())
        return path

    def load(self, path: Path | str) -> LapTrace:
        return mend(read_lap(self._inside(path)).trace)

    def delete(self, path: Path | str) -> bool:
        """Remove a lap, unless it is a reference. Returns True if it was removed."""
        target = self._inside(path)
        if target in self.references().values():
            return False
        target.unlink(missing_ok=True)
        return True

    def entries(self, track: str | None = None) -> list[LapEntry]:
        """Every readable lap, oldest first. Files that cannot be read are skipped."""
        return [entry for entry, _ in self.laps(track)]

    def laps(self, track: str | None = None) -> list[tuple[LapEntry, LapTrace]]:
        """Every readable lap with its trace, oldest first."""
        found: list[tuple[LapEntry, LapTrace]] = []
        for path in self._files(track):
            try:
                lap: LapFile = read_lap(path)
                size = path.stat().st_size
            except (LapFileError, OSError):
                continue
            entry = LapEntry(
                path=path,
                context=lap.trace.context,
                origin=lap.origin,
                saved_at=lap.saved_at,
                size_bytes=size,
                complete=lap.trace.complete,
            )
            found.append((entry, mend(lap.trace)))
        found.sort(key=lambda item: (item[0].saved_at, item[0].path.name))
        return found

    def find(self, spec: Path | str) -> Path:
        """A lap from what the user typed: a path, or the start of a file name.

        Raises LookupError when nothing matches, or more than one lap does.
        """
        direct = self._inside(spec)
        if direct.is_file():
            return direct
        name = Path(spec).name
        matches = [path for path in self._files(None) if path.name.startswith(name)]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise LookupError(f"no lap matches {str(spec)!r}")
        raise LookupError(f"{len(matches)} laps match {str(spec)!r}: give more of the name")

    # ------------------------------------------------------- import and export

    def export(self, path: Path | str, target: Path | str) -> Path:
        """Copy a lap out of the library, to give it to someone else."""
        source = self._inside(path)
        read_lap(source)  # refuse to hand out a damaged file
        destination = Path(target)
        if destination.is_dir():
            destination = destination / source.name
        if destination.suffix != SUFFIX:
            destination = destination.with_name(destination.name + SUFFIX)
        shutil.copyfile(source, destination)
        return destination

    def import_lap(self, source: Path | str) -> Path:
        """Take in a lap file from someone else. It is checked before it is kept."""
        lap = read_lap(Path(source))
        path = self.path_for(lap.trace.context, imported=True)
        write_lap(path, lap.trace, origin="imported", saved_at=time.time())
        self.enforce_limit()
        return path

    # ------------------------------------------------------------- references

    def references(self) -> dict[str, Path]:
        """Track folder -> reference lap. Entries whose file is gone are left out."""
        try:
            raw = json.loads((self.root / REFERENCES).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        found: dict[str, Path] = {}
        for track, relative in raw.items():
            if not isinstance(relative, str):
                continue
            path = (self.root / Path(relative)).resolve()
            if path.is_file():
                found[track] = path
        return found

    def reference(self, track: str) -> Path | None:
        return self.references().get(track)

    def set_reference(self, path: Path | str) -> str:
        """Make a lap the reference of its track. Returns the track folder."""
        target = self._inside(path)
        read_lap(target)
        references = self.references()
        references[target.parent.name] = target
        self._write_references(references)
        return target.parent.name

    def clear_reference(self, track: str) -> bool:
        references = self.references()
        if references.pop(track, None) is None:
            return False
        self._write_references(references)
        return True

    # -------------------------------------------------------------- proposals

    def proposals(self) -> dict[str, Path]:
        """Track folder -> a lap proposed as its reference, waiting for the driver's yes."""
        return {
            track: path
            for track, relative in self._read_proposals()[0].items()
            if (path := (self.root / Path(relative)).resolve()).is_file()
        }

    def was_declined(self, path: Path | str) -> bool:
        return self._relative(self._inside(path)) in self._read_proposals()[1]

    def propose(self, path: Path | str) -> str:
        """Put a lap forward as the reference of its track; nothing changes until
        ``accept``. A newer proposal replaces the one waiting. Returns the track folder."""
        target = self._inside(path)
        read_lap(target)
        pending, declined = self._read_proposals()
        pending[target.parent.name] = self._relative(target)
        self._write_proposals(pending, declined)
        return target.parent.name

    def accept(self, track: str) -> Path | None:
        """Make the lap proposed for a track its reference. None if nothing waits."""
        path = self.proposals().get(track)
        if path is None:
            return None
        self.set_reference(path)
        pending, declined = self._read_proposals()
        pending.pop(track, None)
        self._write_proposals(pending, declined)
        return path

    def decline(self, track: str) -> bool:
        """Drop the proposal for a track; the same lap is not proposed again."""
        pending, declined = self._read_proposals()
        relative = pending.pop(track, None)
        if relative is None:
            return False
        self._write_proposals(pending, [*declined, relative])
        return True

    # ----------------------------------------------------------------- space

    def size_bytes(self) -> int:
        return sum(path.stat().st_size for path in self._files(None))

    def enforce_limit(self) -> list[Path]:
        """Remove the oldest laps until the library fits its limit."""
        if self.max_bytes <= 0:
            return []
        protected = set(self.references().values()) | set(self.proposals().values())
        files = sorted(self._files(None), key=lambda path: (path.stat().st_mtime, path.name))
        total = sum(path.stat().st_size for path in files)
        removed: list[Path] = []
        for path in files:
            if total <= self.max_bytes:
                break
            if path.resolve() in protected:
                continue
            total -= path.stat().st_size
            path.unlink(missing_ok=True)
            removed.append(path)
        return removed

    # ----------------------------------------------------------------- inside

    def _files(self, track: str | None) -> Iterator[Path]:
        if not self.root.is_dir():
            return iter(())
        folders = [self.root / track] if track else [p for p in self.root.iterdir() if p.is_dir()]
        return (
            path.resolve()
            for folder in folders
            if folder.is_dir()
            for path in folder.iterdir()
            if path.suffix == SUFFIX and path.is_file()
        )

    def _inside(self, path: Path | str) -> Path:
        """A path given by the user, relative to the library or absolute."""
        candidate = Path(path)
        if not candidate.is_absolute() and not candidate.exists():
            candidate = self.root / candidate
        return candidate.resolve()

    def _write_references(self, references: dict[str, Path]) -> None:
        root = self.root.resolve()
        data = {
            track: path.relative_to(root).as_posix()  # forward slashes on every system
            for track, path in sorted(references.items())
        }
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / REFERENCES
        temporary = target.with_name(target.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)

    def _relative(self, path: Path) -> str:
        return path.relative_to(self.root.resolve()).as_posix()

    def _read_proposals(self) -> tuple[dict[str, str], list[str]]:
        try:
            raw = json.loads((self.root / PROPOSALS).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}, []
        if not isinstance(raw, dict):
            return {}, []
        pending = raw.get("pending")
        declined = raw.get("declined")
        return (
            {k: v for k, v in pending.items() if isinstance(v, str)}
            if isinstance(pending, dict)
            else {},
            [v for v in declined if isinstance(v, str)] if isinstance(declined, list) else [],
        )

    def _write_proposals(self, pending: dict[str, str], declined: list[str]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / PROPOSALS
        temporary = target.with_name(target.name + ".tmp")
        data = {"pending": dict(sorted(pending.items())), "declined": sorted(set(declined))}
        temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, target)
