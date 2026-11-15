import json
import sys
import zipfile

import pytest

from muretto.report import archive, store
from tests.report.test_library import make_session


def build_zip(path, files: dict[str, bytes]):
    with zipfile.ZipFile(path, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return path


META = json.dumps({"format_version": 1, "status": "complete"}).encode()


def test_a_session_survives_export_and_import(tmp_path):
    source = make_session(tmp_path / "here", "20261115-monza-race", laps=5)
    (source / "report.html").write_text("<html>", encoding="utf-8")
    (source / "radio.jsonl").write_text('{"text": "Box"}\n', encoding="utf-8")
    exported = archive.export_session(source, tmp_path / "out.muretto.zip")

    folder = archive.import_session(exported, tmp_path / "there")
    assert folder.name == "20261115-monza-race"
    assert (folder / "meta.json").read_bytes() == (source / "meta.json").read_bytes()
    assert (folder / "laps.jsonl").read_bytes() == (source / "laps.jsonl").read_bytes()
    assert (folder / "radio.jsonl").read_text(encoding="utf-8") == '{"text": "Box"}\n'
    assert not (folder / "report.html").exists()  # rebuilt on the other side


def test_the_zip_holds_one_folder_with_only_the_session_files(tmp_path):
    source = make_session(tmp_path, "run")
    (source / "report.html").write_text("<html>", encoding="utf-8")
    (source / "notes.txt").write_text("private", encoding="utf-8")
    exported = archive.export_session(source, tmp_path / "x.zip")
    names = set(zipfile.ZipFile(exported).namelist())
    assert names == {"run/meta.json", "run/laps.jsonl"}


def test_export_never_overwrites(tmp_path):
    source = make_session(tmp_path, "run")
    target = tmp_path / "x.zip"
    target.write_text("keep me", encoding="utf-8")
    with pytest.raises(archive.ArchiveError, match="already exists"):
        archive.export_session(source, target)
    assert target.read_text(encoding="utf-8") == "keep me"


def test_export_of_something_that_is_not_a_session(tmp_path):
    (tmp_path / "nope").mkdir()
    with pytest.raises(archive.ArchiveError, match="not a recorded session"):
        archive.export_session(tmp_path / "nope", tmp_path / "x.zip")


def test_export_to_an_unwritable_place_leaves_nothing_behind(tmp_path):
    source = make_session(tmp_path, "run")
    with pytest.raises(archive.ArchiveError, match="Cannot write"):
        archive.export_session(source, tmp_path / "missing-folder" / "x.zip")


def test_importing_the_same_session_twice_keeps_both(tmp_path):
    source = make_session(tmp_path / "a", "run")
    exported = archive.export_session(source, tmp_path / "x.zip")
    first = archive.import_session(exported, tmp_path / "b")
    second = archive.import_session(exported, tmp_path / "b")
    assert (first.name, second.name) == ("run", "run-2")


@pytest.mark.parametrize(
    "name",
    [
        "../evil/meta.json",
        "/abs/meta.json",
        "run/../../meta.json",
        pytest.param(
            "run\\meta.json",
            marks=pytest.mark.skipif(
                sys.platform == "win32",
                reason="zipfile writes a backslash as a slash on Windows: the file cannot be made",
            ),
        ),
        "meta.json",
    ],
)
def test_paths_that_escape_are_refused(tmp_path, name):
    bad = build_zip(tmp_path / "bad.zip", {name: META})
    with pytest.raises(archive.ArchiveError, match="unexpected path"):
        archive.import_session(bad, tmp_path / "root")
    assert not (tmp_path / "root").exists() or not any((tmp_path / "root").iterdir())
    assert not (tmp_path / "evil").exists()


def test_two_sessions_in_one_file_are_refused(tmp_path):
    bad = build_zip(tmp_path / "bad.zip", {"a/meta.json": META, "b/meta.json": META})
    with pytest.raises(archive.ArchiveError, match="more than one session"):
        archive.import_session(bad, tmp_path / "root")


def test_a_file_that_is_not_a_zip_is_refused(tmp_path):
    junk = tmp_path / "junk.zip"
    junk.write_text("not a zip", encoding="utf-8")
    with pytest.raises(archive.ArchiveError, match="not a muretto session file"):
        archive.import_session(junk, tmp_path / "root")
    with pytest.raises(archive.ArchiveError, match="not a muretto session file"):
        archive.import_session(tmp_path / "missing.zip", tmp_path / "root")


def test_a_zip_without_meta_is_refused(tmp_path):
    bad = build_zip(tmp_path / "bad.zip", {"run/laps.jsonl": b"{}\n"})
    with pytest.raises(archive.ArchiveError, match=r"meta\.json is missing"):
        archive.import_session(bad, tmp_path / "root")
    with pytest.raises(archive.ArchiveError, match=r"meta\.json is missing"):
        archive.import_session(build_zip(tmp_path / "empty.zip", {}), tmp_path / "root")


def test_a_newer_format_is_refused_with_advice(tmp_path):
    newer = json.dumps({"format_version": store.FORMAT_VERSION + 1}).encode()
    bad = build_zip(tmp_path / "bad.zip", {"run/meta.json": newer})
    with pytest.raises(archive.ArchiveError, match="Update muretto"):
        archive.import_session(bad, tmp_path / "root")


def test_a_broken_meta_is_refused(tmp_path):
    bad = build_zip(tmp_path / "bad.zip", {"run/meta.json": b"{nope"})
    with pytest.raises(archive.ArchiveError, match="no readable"):
        archive.import_session(bad, tmp_path / "root")


def test_a_zip_that_would_unpack_to_too_much_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(archive, "MAX_UNPACKED_BYTES", 100)
    big = build_zip(tmp_path / "big.zip", {"run/meta.json": META, "run/laps.jsonl": b"x" * 500})
    with pytest.raises(archive.ArchiveError, match="far larger"):
        archive.import_session(big, tmp_path / "root")
    assert not list((tmp_path / "root").glob("*"))  # nothing half-imported


def test_unknown_files_in_the_zip_are_not_imported(tmp_path):
    zipped = build_zip(
        tmp_path / "x.zip",
        {"run/meta.json": META, "run/evil.sh": b"rm -rf /", "run/report.html": b"<html>"},
    )
    folder = archive.import_session(zipped, tmp_path / "root")
    assert sorted(p.name for p in folder.iterdir()) == ["meta.json"]


def test_a_hostile_session_name_becomes_a_safe_folder(tmp_path):
    zipped = build_zip(tmp_path / "x.zip", {"we ird:name*/meta.json": META})
    folder = archive.import_session(zipped, tmp_path / "root")
    assert folder.parent == tmp_path / "root"
    assert folder.name == "we-ird-name"
