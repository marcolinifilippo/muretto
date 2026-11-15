import json
import math

from muretto.core.types import Priority, VisualCompound, Wheels
from muretto.report import store
from muretto.report.store import SessionWriter, slug, to_jsonable


def test_to_jsonable_keeps_missing_values_and_names_enums():
    assert to_jsonable(None) is None
    assert to_jsonable(VisualCompound.SOFT) == "soft"
    assert to_jsonable(Priority.CRITICAL) == "CRITICAL"
    assert to_jsonable(True) is True


def test_to_jsonable_handles_dataclasses_and_collections():
    wheels = Wheels(1.0, 2.0, 3.0, 4.0)
    assert to_jsonable({"w": wheels, "t": (1, 2)}) == {
        "w": {"front_left": 1.0, "front_right": 2.0, "rear_left": 3.0, "rear_right": 4.0},
        "t": [1, 2],
    }


def test_to_jsonable_never_writes_invalid_json():
    assert to_jsonable(math.nan) is None
    assert to_jsonable(math.inf) is None
    assert isinstance(to_jsonable(object()), str)


def test_slug_is_safe_for_folder_names():
    assert slug("Monza") == "monza"
    assert slug("São Paulo / Interlagos") == "sao-paulo-interlagos"
    assert slug(None) == "unknown"
    assert slug("///") == "unknown"


def test_create_picks_a_free_folder_name(tmp_path):
    first = SessionWriter.create(tmp_path / "sessions", "run")
    second = SessionWriter.create(tmp_path / "sessions", "run")
    assert first.directory.name == "run"
    assert second.directory.name == "run-2"
    first.close()
    second.close()


def test_append_writes_one_json_object_per_line(tmp_path):
    writer = SessionWriter.create(tmp_path, "s")
    writer.append(store.LAPS, {"lap": 1, "tyre": VisualCompound.HARD, "time": None})
    writer.append(store.LAPS, {"lap": 2})
    # Readable while still open: a crash must not lose flushed lines.
    lines = (writer.directory / "laps.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [
        {"lap": 1, "tyre": "hard", "time": None},
        {"lap": 2},
    ]
    writer.close()


def test_every_stream_file_exists_from_the_start(tmp_path):
    writer = SessionWriter.create(tmp_path, "s")
    writer.close()
    for stream in store.STREAMS:
        assert (writer.directory / f"{stream}.jsonl").is_file()


def test_write_meta_replaces_the_file_whole(tmp_path):
    writer = SessionWriter.create(tmp_path, "s")
    writer.write_meta({"status": "partial"})
    writer.write_meta({"status": "complete"})
    writer.close()
    assert json.loads((writer.directory / "meta.json").read_text(encoding="utf-8")) == {
        "status": "complete"
    }
    assert not (writer.directory / "meta.json.tmp").exists()
