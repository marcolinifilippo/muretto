import gzip
import json
from dataclasses import replace

import pytest

from muretto.coach.lapfile import LapFileError, read_lap, write_lap
from muretto.core.testing import sample_lap_trace
from muretto.core.types import CarSetup, TimeTrialLap, Wheels


def test_a_lap_comes_back_as_it_was_written(tmp_path):
    trace = replace(
        sample_lap_trace(),
        context=replace(
            sample_lap_trace().context,
            setup=CarSetup(front_wing=23, tyre_pressure_psi=Wheels(24.2, 24.2, 21.3, 21.3)),
            tyre_wear_start_pct=Wheels(3.0, 2.0, 2.0, 2.0),
            tyre_wear_end_pct=Wheels(9.0, 5.0, 5.0, 4.0),
            sector_times_ms=(31_431, 45_621, 28_777),
            time_trial_rival=TimeTrialLap(105_337, (31_190, 45_279, 28_866), team="Williams"),
        ),
    )
    path = tmp_path / "lap.mulap"
    write_lap(path, trace, saved_at=1_800_000_000.5)
    lap = read_lap(path)
    assert lap.origin == "recorded" and lap.saved_at == 1_800_000_000.5
    back = lap.trace
    assert back.context == trace.context
    assert back.distance_m == trace.distance_m
    assert back.gear == trace.gear and back.ers_mode == trace.ers_mode
    assert back.drs_open == trace.drs_open
    # Rounded to the decimals of the format: 3 for time, 1 for speed, 2 for position.
    for name, tolerance in (("time_s", 0.00051), ("speed_kph", 0.051), ("x_m", 0.0051)):
        assert getattr(back, name) == pytest.approx(getattr(trace, name), abs=tolerance)
    assert back.wheel_slip_angle_deg[110] == trace.wheel_slip_angle_deg[110]
    assert back.wheel_lat_force_n == trace.wheel_lat_force_n
    assert back.ers_deployed_mj == pytest.approx(trace.ers_deployed_mj, abs=0.00005)
    assert back.ers_harvested_mj[-1] == pytest.approx(0.4)


def test_missing_values_and_channels_stay_missing(tmp_path):
    trace = sample_lap_trace()
    holed = replace(
        trace,
        time_s=(None, *trace.time_s[1:]),
        tyre_surface_temp_c=(None, *trace.tyre_surface_temp_c[1:]),
        wheel_slip_ratio=None,
    )
    path = tmp_path / "lap.mulap"
    write_lap(path, holed, saved_at=0.0)
    back = read_lap(path).trace
    assert back.time_s[0] is None and not back.complete
    assert back.tyre_surface_temp_c[0] is None
    assert back.wheel_slip_ratio is None


def test_a_lap_saved_before_the_tyre_wear_was_kept_reads_as_unknown(tmp_path):
    path = tmp_path / "lap.mulap"
    write_lap(path, sample_lap_trace(), saved_at=0.0)
    document = json.loads(gzip.decompress(path.read_bytes()))
    for key in ("tyre_wear_start_pct", "tyre_wear_end_pct"):
        del document["context"][key]
    for channel in ("wheel_lat_force_n", "ers_deployed_mj", "ers_harvested_mj"):
        del document["channels"][channel]
    path.write_bytes(gzip.compress(json.dumps(document).encode()))
    context = read_lap(path).trace.context
    assert context.tyre_wear_start_pct is None and context.tyre_wear_end_pct is None
    back = read_lap(path).trace
    assert back.wheel_lat_force_n is None and back.ers_deployed_mj is None


def test_the_file_is_documented_json(tmp_path):
    path = tmp_path / "lap.mulap"
    write_lap(path, sample_lap_trace(), origin="imported", saved_at=0.0)
    document = json.loads(gzip.decompress(path.read_bytes()))
    assert (document["format"], document["version"], document["origin"]) == (
        "muretto-lap",
        1,
        "imported",
    )
    assert document["points"] == 201
    assert document["context"]["session_type"] == "time_trial"
    assert document["channels"]["tyre_surface_temp_c"][0] == [95.0, 95.0, 92.0, 92.0]
    assert not list(tmp_path.glob("*.tmp"))  # written atomically


def write_document(path, **changes):
    write_lap(path, sample_lap_trace(), saved_at=0.0)
    document = json.loads(gzip.decompress(path.read_bytes()))
    document.update(changes)
    path.write_bytes(gzip.compress(json.dumps(document).encode()))


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "not a lap file"),
        (b"not gzip at all", "not a lap file"),
        (gzip.compress(b"[1, 2]"), "not a lap file"),
        (gzip.compress(b'{"format": "something-else"}'), "not a lap file"),
    ],
)
def test_other_files_are_refused(tmp_path, content, message):
    path = tmp_path / "x.mulap"
    path.write_bytes(content)
    with pytest.raises(LapFileError, match=message):
        read_lap(path)


def test_a_newer_version_is_refused(tmp_path):
    path = tmp_path / "x.mulap"
    write_document(path, version=2)
    with pytest.raises(LapFileError, match="version 2"):
        read_lap(path)


def test_a_damaged_lap_is_refused(tmp_path):
    path = tmp_path / "x.mulap"
    write_document(path, points=7)  # channels no longer match the grid
    with pytest.raises(LapFileError, match="damaged"):
        read_lap(path)
    write_document(path, channels={})
    with pytest.raises(LapFileError, match="time_s is missing"):
        read_lap(path)


def test_unknown_context_keys_are_ignored(tmp_path):
    path = tmp_path / "x.mulap"
    write_lap(path, sample_lap_trace(), saved_at=0.0)
    document = json.loads(gzip.decompress(path.read_bytes()))
    document["context"]["from_a_newer_muretto"] = 1
    path.write_bytes(gzip.compress(json.dumps(document).encode()))
    assert read_lap(path).trace.context == sample_lap_trace().context


def test_a_lap_without_a_trajectory(tmp_path):
    # Laps from other tools may have no x, y, z: the coach compares the rest.
    path = tmp_path / "lap.mulap"
    write_lap(path, sample_lap_trace(), origin="imported", saved_at=0.0)
    document = json.loads(gzip.decompress(path.read_bytes()))
    for name in ("x_m", "y_m", "z_m"):
        document["channels"][name] = None
    path.write_bytes(gzip.compress(json.dumps(document).encode()))
    back = read_lap(path).trace
    assert set(back.x_m) == {None} and len(back.z_m) == len(back)
    assert back.complete


def test_a_reference_without_a_trajectory_says_nothing_about_the_line(tmp_path):
    from muretto.coach.compare import LINE, compare
    from muretto.coach.corners import corner_map

    reference = sample_lap_trace()
    blank = tuple(None for _ in reference.distance_m)
    reference = replace(reference, x_m=blank, y_m=blank, z_m=blank)
    lap = replace(sample_lap_trace(lap=4), x_m=tuple(x + 9 for x in sample_lap_trace().x_m))
    [corner] = compare(lap, reference, corner_map([reference])).corners
    assert corner.line_offset_m is None and LINE not in corner.causes
