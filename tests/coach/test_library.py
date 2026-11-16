import os
from dataclasses import replace

import pytest

from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary, lap_name, track_folder
from muretto.core.testing import sample_lap_trace


def lap(number=3, car=2, session=1234, track="Sample circuit"):
    trace = sample_lap_trace(lap=number)
    context = replace(trace.context, car_index=car, session_uid=session, track_name=track)
    return replace(trace, context=context)


def test_names_are_the_same_on_every_system():
    context = lap().context
    assert track_folder(context) == "sample-circuit"
    assert track_folder(replace(context, track_name="Spa-Francorchamps")) == "spa-francorchamps"
    assert track_folder(replace(context, track_name=None, track_id=7)) == "track-7"
    assert track_folder(replace(context, track_name=None, track_id=None)) == "unknown-track"
    assert lap_name(context) == "00000000000004d2-car02-lap03.mulap"
    assert lap_name(replace(context, session_uid=None), imported=True).startswith("imported-no")


def test_save_list_and_load(tmp_path):
    library = LapLibrary(tmp_path)
    path = library.save(lap())
    assert path == tmp_path / "sample-circuit" / lap_name(lap().context)
    [entry] = library.entries()
    assert entry.track == "sample-circuit" and entry.origin == "recorded" and entry.complete
    assert library.load(entry.path).context == lap().context
    assert library.entries("other-track") == []


def test_the_same_lap_saved_again_replaces_it(tmp_path):
    library = LapLibrary(tmp_path)
    library.save(lap())
    library.save(lap())
    assert len(library.entries()) == 1


def test_damaged_files_are_skipped_in_the_list(tmp_path):
    library = LapLibrary(tmp_path)
    library.save(lap())
    (tmp_path / "sample-circuit" / "broken.mulap").write_bytes(b"junk")
    assert len(library.entries()) == 1


def test_export_then_import_elsewhere(tmp_path):
    mine = LapLibrary(tmp_path / "mine")
    path = mine.save(lap())
    shared = mine.export(path, tmp_path)
    assert shared.read_bytes() == path.read_bytes()

    friend = LapLibrary(tmp_path / "friend")
    imported = friend.import_lap(shared)
    assert imported.name.startswith("imported-")
    [entry] = friend.entries()
    assert entry.origin == "imported" and entry.context == lap().context


def test_import_refuses_what_is_not_a_lap(tmp_path):
    bogus = tmp_path / "bogus.mulap"
    bogus.write_text("hello")
    library = LapLibrary(tmp_path / "laps")
    with pytest.raises(LapFileError):
        library.import_lap(bogus)
    assert library.entries() == []


def test_reference_per_track(tmp_path):
    library = LapLibrary(tmp_path)
    first = library.save(lap(1))
    second = library.save(lap(2))
    assert library.reference("sample-circuit") is None
    assert library.set_reference(first) == "sample-circuit"
    assert library.reference("sample-circuit") == first.resolve()
    library.set_reference(second)
    assert library.reference("sample-circuit") == second.resolve()
    text = (tmp_path / "references.json").read_text()
    assert "sample-circuit/" in text and "\\" not in text  # forward slashes everywhere
    assert library.clear_reference("sample-circuit") is True
    assert library.reference("sample-circuit") is None


def test_a_reference_whose_file_is_gone_is_forgotten(tmp_path):
    library = LapLibrary(tmp_path)
    path = library.save(lap())
    library.set_reference(path)
    path.unlink()
    assert library.references() == {}


def test_the_oldest_laps_go_first_and_the_reference_stays(tmp_path):
    library = LapLibrary(tmp_path)
    paths = [library.save(lap(n)) for n in range(1, 6)]
    for age, path in enumerate(reversed(paths)):
        os.utime(path, (1_000_000 - age * 100, 1_000_000 - age * 100))  # lap 1 is oldest
    library.set_reference(paths[0])
    keep = sum(paths[n].stat().st_size for n in (0, 3, 4))
    library.max_bytes = keep
    removed = library.enforce_limit()
    assert [p.name for p in removed] == [paths[1].name, paths[2].name]
    assert paths[0].exists() and library.size_bytes() == keep


def test_a_reference_cannot_be_deleted(tmp_path):
    library = LapLibrary(tmp_path)
    path = library.save(lap())
    library.set_reference(path)
    assert library.delete(path) is False and path.exists()
    library.clear_reference("sample-circuit")
    assert library.delete(path) is True and not path.exists()


def test_paths_relative_to_the_library_are_accepted(tmp_path):
    library = LapLibrary(tmp_path)
    path = library.save(lap())
    relative = path.relative_to(tmp_path.resolve())
    assert library.load(relative).context.lap == 3
