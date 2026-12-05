import json
import logging
from dataclasses import replace

from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.trackmap import FILE, FORMAT, map_path, read_map, stable_map
from muretto.core.testing import sample_lap_trace


def lap(number=3, car=2, *, player=True, **kwargs):
    trace = sample_lap_trace(lap=number, **kwargs)
    context = replace(trace.context, car_index=car, is_player=player, session_uid=77)
    return replace(trace, context=context)


def labels(corners):
    return [(c.label, c.apex_m, c.entry_m) for c in corners.corners]


def test_the_first_lap_makes_the_map_and_it_is_saved(tmp_path, caplog):
    library = LapLibrary(tmp_path)
    first = lap(1)
    with caplog.at_level(logging.INFO, logger="muretto.coach.trackmap"):
        corners = stable_map(library, first)
    assert len(corners.corners) == 1
    stored = read_map(map_path(library, track_folder(first.context)))
    assert stored is not None and stored.source.kind == "best"
    assert stored.corners == corners
    assert [r.getMessage() for r in caplog.records if "Corner map" in r.getMessage()] == [
        "Corner map of sample-circuit: built from best lap 1 of car 2 (no map yet), 1 corners"
    ]


def test_the_map_is_the_same_whatever_laps_are_at_hand(tmp_path):
    library = LapLibrary(tmp_path)
    best = lap(1, min_speed_kph=140.0)
    corners = stable_map(library, best, [best])
    other = lap(2, brake_at_m=300.0)
    ghost = lap(3, car=7, player=False, brake_at_m=500.0)
    assert stable_map(library, other, [other, ghost]) == corners
    assert stable_map(library, ghost, [ghost]) == corners
    assert stable_map(library, lap(4), []) == corners


def test_a_faster_lap_does_not_change_the_map_or_say_anything(tmp_path, caplog):
    library = LapLibrary(tmp_path)
    slow = lap(1, min_speed_kph=100.0)
    first = stable_map(library, slow, [slow])
    quicker = lap(2, min_speed_kph=200.0)
    with caplog.at_level(logging.INFO, logger="muretto.coach.trackmap"):
        assert stable_map(library, quicker, [slow, quicker]) == first
    assert not [r for r in caplog.records if "Corner map" in r.getMessage()]
    assert first.corners[0].min_speed_kph == 100.0


def test_the_map_is_built_from_the_best_lap_of_the_library(tmp_path):
    library = LapLibrary(tmp_path)
    slow, quick = lap(1, min_speed_kph=100.0), lap(2, min_speed_kph=200.0)
    library.save(slow)
    library.save(quick)
    corners = stable_map(library, slow, [slow])
    assert corners.corners[0].min_speed_kph == 200.0
    stored = read_map(map_path(library, "sample-circuit"))
    assert stored.source.kind == "best" and stored.source.lap_number == 2


def test_a_new_reference_rebuilds_the_map_once(tmp_path, caplog):
    library = LapLibrary(tmp_path)
    mine = lap(1, min_speed_kph=100.0)
    library.save(mine)
    before = stable_map(library, mine, [mine])
    ghost = lap(5, car=7, player=False, min_speed_kph=180.0)
    library.set_reference(library.save(ghost))
    with caplog.at_level(logging.INFO, logger="muretto.coach.trackmap"):
        after = stable_map(library, mine, [mine])
        again = stable_map(library, mine, [mine])
    assert after != before and after.corners[0].min_speed_kph == 180.0
    assert again == after
    told = [r.getMessage() for r in caplog.records if "Corner map" in r.getMessage()]
    assert len(told) == 1 and "reference lap 5 of car 7 (reference set)" in told[0]
    stored = read_map(map_path(library, "sample-circuit"))
    assert stored.source.kind == "reference"


def test_changing_the_reference_rebuilds_and_clearing_it_does_not(tmp_path, caplog):
    library = LapLibrary(tmp_path)
    one = library.save(lap(5, car=7, player=False, min_speed_kph=180.0))
    two = library.save(lap(6, car=8, player=False, min_speed_kph=160.0))
    library.set_reference(one)
    first = stable_map(library, lap(1), [])
    library.set_reference(two)
    with caplog.at_level(logging.INFO, logger="muretto.coach.trackmap"):
        second = stable_map(library, lap(1), [])
    assert first.corners[0].min_speed_kph == 180.0 and second.corners[0].min_speed_kph == 160.0
    assert any("reference changed" in r.getMessage() for r in caplog.records)
    library.clear_reference("sample-circuit")
    assert stable_map(library, lap(1, min_speed_kph=50.0), []) == second


def test_the_map_outlives_the_lap_it_came_from(tmp_path):
    library = LapLibrary(tmp_path)
    path = library.save(lap(5, car=7, player=False, min_speed_kph=180.0))
    library.set_reference(path)
    first = stable_map(library, lap(1), [])
    library.clear_reference("sample-circuit")
    path.unlink()
    assert stable_map(library, lap(1), []) == first


def test_a_damaged_or_old_file_is_made_again(tmp_path):
    library = LapLibrary(tmp_path)
    first = lap(1)
    good = stable_map(library, first, [first])
    path = map_path(library, "sample-circuit")
    path.write_text("{not json", encoding="utf-8")
    assert read_map(path) is None
    assert stable_map(library, first, [first]) == good
    data = json.loads(path.read_text(encoding="utf-8"))
    data["format"] = FORMAT + 1
    path.write_text(json.dumps(data), encoding="utf-8")
    assert read_map(path) is None
    assert stable_map(library, first, [first]) == good
    assert read_map(path) is not None


def test_another_track_length_is_another_layout(tmp_path):
    library = LapLibrary(tmp_path)
    short = lap(1)
    stable_map(library, short, [short])
    long_lap = sample_lap_trace(length_m=1500.0, lap=2)
    long_lap = replace(long_lap, context=replace(long_lap.context, session_uid=77))
    corners = stable_map(library, long_lap, [long_lap])
    assert corners.track_length_m == 1500.0


def test_nothing_is_written_when_only_looking(tmp_path):
    library = LapLibrary(tmp_path)
    first = lap(1)
    corners = stable_map(library, first, [first], store=False)
    assert len(corners.corners) == 1
    assert not (tmp_path / "sample-circuit" / FILE).exists()


def test_no_clean_lap_gives_the_corners_of_the_lap_and_saves_nothing(tmp_path):
    library = LapLibrary(tmp_path)
    invalid = lap(1)
    invalid = replace(invalid, context=replace(invalid.context, valid=False))
    corners = stable_map(library, invalid, [invalid])
    assert len(corners.corners) == 1
    assert not (tmp_path / "sample-circuit" / FILE).exists()
