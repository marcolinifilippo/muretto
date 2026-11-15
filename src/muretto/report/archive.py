"""Export a session as one file and import it on another computer.

The file is a zip with one folder named like the session, holding ``meta.json`` and the
``.jsonl`` streams (see ``store.py``). The report is left out: it is rebuilt on the other
side, in the reader's own language. The zip is plain, so any tool can open it; the format
version lives in ``meta.json``, as for a session on disk.

An imported file is not trusted: only the known file names are read, a name with a path
in it is refused, and the size is checked before anything is written.
"""

from __future__ import annotations

import json
import os
import shutil
import zipfile
from pathlib import Path, PurePosixPath

from muretto.report import store

SUFFIX = ".muretto.zip"
MAX_UNPACKED_BYTES = 2 * 1024**3  # a long race is a few megabytes: this is far beyond real use
MAX_META_BYTES = 10 * 1024 * 1024
_ALLOWED = (store.META_FILE, *(f"{stream}.jsonl" for stream in store.STREAMS))


class ArchiveError(Exception):
    """The file cannot be exported or imported. The message is meant for the user."""


def default_export_name(folder: Path) -> str:
    return f"{folder.name}{SUFFIX}"


def export_session(folder: Path, target: Path) -> Path:
    """Write the session in ``folder`` to the zip ``target``. Never overwrites a file."""
    if not (folder / store.META_FILE).is_file():
        raise ArchiveError(f"{folder} is not a recorded session")
    if target.exists():
        raise ArchiveError(f"{target} already exists: choose another name with -o")
    temporary = target.with_name(target.name + ".part")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in _ALLOWED:
                source = folder / name
                if source.is_file():
                    archive.write(source, f"{folder.name}/{name}")
        os.replace(temporary, target)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise ArchiveError(f"Cannot write {target}: {exc.strerror or exc}") from exc
    return target


def import_session(archive_path: Path, root: Path) -> Path:
    """Unpack an exported session into ``root`` and return its new folder."""
    try:
        archive = zipfile.ZipFile(archive_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ArchiveError(f"{archive_path} is not a muretto session file ({exc})") from exc
    with archive:
        members = _members(archive, archive_path)
        name = next(iter(members)).split("/")[0]
        try:
            meta = json.loads(archive.read(f"{name}/{store.META_FILE}").decode("utf-8"))
        except (KeyError, ValueError) as exc:
            raise ArchiveError(f"{archive_path} has no readable {store.META_FILE}") from exc
        version = meta.get("format_version") if isinstance(meta, dict) else None
        if not isinstance(version, int) or version > store.FORMAT_VERSION:
            raise ArchiveError(
                f"{archive_path} uses session format {version!r}; this muretto reads up to "
                f"{store.FORMAT_VERSION}. Update muretto to import it."
            )
        folder = _new_folder(root, _safe_name(name))
        try:
            _unpack(archive, members, folder, archive_path)
        except OSError as exc:
            shutil.rmtree(folder, ignore_errors=True)
            raise ArchiveError(f"Cannot write into {folder}: {exc.strerror or exc}") from exc
        except ArchiveError:
            shutil.rmtree(folder, ignore_errors=True)  # never leave half a session behind
            raise
    return folder


def _unpack(
    archive: zipfile.ZipFile, members: dict[str, zipfile.ZipInfo], folder: Path, path: Path
) -> None:
    written = 0
    for member in members.values():
        filename = PurePosixPath(member.filename).name
        with archive.open(member) as source, (folder / filename).open("wb") as out:
            while chunk := source.read(1024 * 1024):
                written += len(chunk)
                if written > MAX_UNPACKED_BYTES:  # the sizes in the header can lie
                    raise ArchiveError(f"{path} is far larger than any session: refused")
                out.write(chunk)


def _members(archive: zipfile.ZipFile, path: Path) -> dict[str, zipfile.ZipInfo]:
    """The files to extract, checked. Raises if anything looks wrong."""
    found: dict[str, zipfile.ZipInfo] = {}
    top: str | None = None
    total = 0
    for info in archive.infolist():
        if info.is_dir():
            continue
        # The name as written in the file: on Windows ``filename`` already turns a
        # backslash into a slash, which would let ``run\\meta.json`` through.
        name = info.orig_filename
        parts = PurePosixPath(name).parts
        if "\\" in name or name.startswith("/") or ".." in parts or len(parts) != 2:
            raise ArchiveError(f"{path} contains an unexpected path ({name!r}): refused")
        if top is None:
            top = parts[0]
        elif parts[0] != top:
            raise ArchiveError(f"{path} holds more than one session: refused")
        if parts[1] not in _ALLOWED:
            continue  # a report or anything else is not imported
        if parts[1] in found:
            raise ArchiveError(f"{path} lists {name!r} twice: refused")
        total += info.file_size
        if total > MAX_UNPACKED_BYTES or (
            parts[1] == store.META_FILE and info.file_size > MAX_META_BYTES
        ):
            raise ArchiveError(f"{path} is far larger than any session: refused")
        found[f"{top}/{parts[1]}"] = info
    if f"{top}/{store.META_FILE}" not in found:
        raise ArchiveError(f"{path} is not a muretto session file: {store.META_FILE} is missing")
    return found


def _safe_name(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "-_." else "-" for c in name).strip(".-")
    return cleaned or "imported"


def _new_folder(root: Path, name: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    attempt = 1
    while True:
        suffix = "" if attempt == 1 else f"-{attempt}"
        folder = root / f"{name}{suffix}"
        try:
            folder.mkdir()
        except FileExistsError:
            attempt += 1
            continue
        return folder
