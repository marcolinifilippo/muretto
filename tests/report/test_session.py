import json
from dataclasses import replace
from pathlib import Path

import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.report import store
from muretto.report.recorder import STATUS_COMPLETE, SessionRecorder
from muretto.report.session import SessionData, SessionError, load_session
from muretto.report.store import SessionWriter


def write_session(root: Path, meta: dict | None = None) -> Path:
    folder = root / "s"
    folder.mkdir()
    body = {"format_version": store.FORMAT_VERSION, "status": "complete", **(meta or {})}
    (folder / "meta.json").write_text(json.dumps(body), encoding="utf-8")
    return folder


def test_a_recorded_session_reads_back(tmp_path):
    writer = SessionWriter.create(tmp_path, "run")
    state = sample_race_state(current_lap=4)
    recorder = SessionRecorder(writer, state.session, SAMPLE_TIMESTAMP, "Fil")
    recorder.on_state(state)
    recorder.on_state(replace(sample_race_state(current_lap=5), timestamp=SAMPLE_TIMESTAMP + 85))
    recorder.finish(STATUS_COMPLETE, SAMPLE_TIMESTAMP + 90)

    data = load_session(writer.directory)
    assert not data.partial
    assert data.session["track_name"] == "Monza"
    assert data.player_index == 5
    assert data.driver_name(5) == "Hamilton"
    assert len(data.laps) == 20
    assert [row["lap"] for row in data.player_laps] == [4]


def test_a_cut_off_last_line_is_ignored(tmp_path):
    folder = write_session(tmp_path)
    (folder / "laps.jsonl").write_text(
        '{"car": 1, "lap": 1}\n{"car": 1, "lap": 2}\n{"car": 1, "la', encoding="utf-8"
    )
    data = load_session(folder)
    assert [row["lap"] for row in data.laps] == [1, 2]
    assert data.skipped_lines == 1


def test_missing_stream_files_count_as_empty(tmp_path):
    data = load_session(write_session(tmp_path))
    assert data.laps == () and data.radio == () and data.game_events == ()


def test_a_session_without_meta_is_refused(tmp_path):
    with pytest.raises(SessionError, match=r"meta\.json is missing"):
        load_session(tmp_path)


def test_a_broken_meta_is_refused(tmp_path):
    folder = write_session(tmp_path)
    (folder / "meta.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(SessionError, match="cannot be read"):
        load_session(folder)


def test_a_newer_format_is_refused_with_advice(tmp_path):
    folder = write_session(tmp_path, {"format_version": store.FORMAT_VERSION + 1})
    with pytest.raises(SessionError, match="Update muretto"):
        load_session(folder)


def test_partial_unless_the_game_ended_the_session(tmp_path):
    assert load_session(write_session(tmp_path, {"status": "partial"})).partial


def test_player_index_falls_back_to_the_standings():
    data = SessionData(
        path=Path("x"),
        meta={"standings": [{"index": 3, "is_player": False}, {"index": 7, "is_player": True}]},
    )
    assert data.player_index == 7


def test_driver_name_falls_back_to_the_laps():
    data = SessionData(path=Path("x"), meta={}, laps=({"car": 2, "lap": 1, "driver": "Alonso"},))
    assert data.driver_name(2) == "Alonso"
    assert data.driver_name(9) is None
    assert data.driver_name(None) is None
