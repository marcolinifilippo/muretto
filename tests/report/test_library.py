import json
import os

import pytest

from muretto.report import library


def make_session(root, name, started=1_800_000_000.0, track="Monza", status="complete", laps=3):
    folder = root / name
    folder.mkdir(parents=True)
    meta = {
        "format_version": 1,
        "status": status,
        "started_at": started,
        "session": {"track_name": track, "session_type": "race"},
    }
    (folder / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (folder / "laps.jsonl").write_text('{"lap": 1}\n' * laps, encoding="utf-8")
    return folder


def test_sessions_are_listed_newest_first(tmp_path):
    make_session(tmp_path, "old", started=1_000.0)
    make_session(tmp_path, "new", started=3_000.0)
    make_session(tmp_path, "mid", started=2_000.0, status="partial")
    entries = library.list_sessions(tmp_path)
    assert [e.name for e in entries] == ["new", "mid", "old"]
    assert entries[1].status == "partial"
    assert entries[0].track == "Monza"
    assert entries[0].laps == 3
    assert entries[0].size_bytes > 0
    assert not entries[0].has_report


def test_a_report_file_is_noticed(tmp_path):
    folder = make_session(tmp_path, "s")
    (folder / "report.html").write_text("<html>", encoding="utf-8")
    assert library.list_sessions(tmp_path)[0].has_report


def test_folders_that_are_not_sessions_are_ignored(tmp_path):
    make_session(tmp_path, "s")
    (tmp_path / "random").mkdir()
    (tmp_path / "file.txt").write_text("x", encoding="utf-8")
    assert [e.name for e in library.list_sessions(tmp_path)] == ["s"]


def test_a_missing_folder_has_no_sessions(tmp_path):
    assert library.list_sessions(tmp_path / "nope") == []


def test_a_broken_meta_is_listed_as_unreadable(tmp_path):
    folder = make_session(tmp_path, "s")
    (folder / "meta.json").write_text("{broken", encoding="utf-8")
    os.utime(folder, (1_500.0, 1_500.0))
    (entry,) = library.list_sessions(tmp_path)
    assert entry.status == library.STATUS_UNREADABLE
    assert entry.started_at == 1_500.0


def test_resolve_by_default_and_by_last(tmp_path):
    make_session(tmp_path, "old", started=1_000.0)
    newest = make_session(tmp_path, "new", started=2_000.0)
    assert library.resolve_session(tmp_path, None) == newest
    assert library.resolve_session(tmp_path, "last") == newest


def test_resolve_by_name_prefix_or_path(tmp_path):
    first = make_session(tmp_path, "20261115-monza-race")
    make_session(tmp_path, "20261116-spa-race")
    assert library.resolve_session(tmp_path, "20261115-monza-race") == first
    assert library.resolve_session(tmp_path, "20261115") == first
    assert library.resolve_session(tmp_path / "elsewhere", str(first)) == first


def test_resolve_refuses_an_ambiguous_prefix(tmp_path):
    make_session(tmp_path, "20261115-a")
    make_session(tmp_path, "20261115-b")
    with pytest.raises(library.LibraryError, match="matches 2 sessions"):
        library.resolve_session(tmp_path, "20261115")


def test_resolve_explains_what_to_do_when_nothing_matches(tmp_path):
    make_session(tmp_path, "s")
    with pytest.raises(library.LibraryError, match="muretto sessions"):
        library.resolve_session(tmp_path, "zzz")
    with pytest.raises(library.LibraryError, match="No recorded session"):
        library.resolve_session(tmp_path / "empty", None)
