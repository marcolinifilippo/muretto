"""The time trial ghost: its whole lap is in the telemetry, and is saved and proposed
as a reference. Real data: tests/coach/data/monaco_ghost.murec.gz (Monaco, 1 December
2026, the ghost is car 4, 1:12.662, sectors 19.081, 34.457, 19.123)."""

import dataclasses
import math
import statistics
from pathlib import Path

import pytest

from muretto.cli import main
from muretto.coach import ghost
from muretto.coach.library import LapLibrary
from muretto.core.types import LapTrace
from muretto.telemetry.laps import traces_from_recording

SAMPLE = Path(__file__).parent / "data" / "monaco_ghost.murec.gz"
RIVAL_MS = 72_662


@pytest.fixture(scope="module")
def traces() -> list[LapTrace]:
    return list(traces_from_recording(SAMPLE))


@pytest.fixture(scope="module")
def rival(traces) -> LapTrace:
    [one] = [t for t in traces if ghost.is_ghost(t)]
    return one


def test_the_rival_lap_comes_out_once_whole_and_complete(traces, rival):
    assert [t.context.car_index for t in traces if t.context.car_index != 0] == [4]
    assert rival.complete and not rival.context.is_player
    assert len(rival) == 665  # Monaco, 3323 m, every 5 m
    # Everything the game sends for the ghost car is there at every point.
    for channel in (rival.speed_kph, rival.throttle, rival.brake, rival.steer, rival.gear):
        assert None not in channel
    assert None not in rival.x_m and None not in rival.z_m


def test_the_time_and_the_sectors_are_the_ones_of_the_time_trial_packet(rival):
    context = rival.context
    assert context.lap_time_ms == RIVAL_MS
    assert context.sector_times_ms == (19_081, 34_457, 19_123)
    assert abs(sum(context.sector_times_ms) - RIVAL_MS) <= 1  # the game rounds each sector
    assert context.valid is True and context.pit_lane is False
    assert context.team == "Ferrari"
    # The aids come from the packet: ABS and automatic gears on; the packet only says
    # whether traction control was on, not its level, so the level stays unknown.
    assert context.assists is not None
    assert context.assists.anti_lock_brakes is True
    assert context.assists.automatic_gears is True
    assert context.time_trial_rival is not None
    assert context.time_trial_rival.lap_time_ms == RIVAL_MS


def test_the_time_rebuilt_from_the_samples_matches_the_time_trial_packet(rival):
    # The last grid point is 3 m before the line: the car covers that in about 0.05 s.
    assert rival.time_s[0] == 0.0
    assert abs(rival.time_s[-1] - RIVAL_MS / 1000) < 0.1
    times = [t for t in rival.time_s if t is not None]
    assert times == sorted(times)


def test_the_ghost_line_matches_the_players_line(traces, rival):
    [mine] = [t for t in traces if t.context.is_player and t.context.lap == 1]
    apart = [
        math.hypot(ax - bx, az - bz)
        for ax, bx, az, bz in zip(rival.x_m, mine.x_m, rival.z_m, mine.z_m, strict=True)
    ]
    assert statistics.median(apart) < 2.0
    assert sorted(apart)[int(len(apart) * 0.95)] < 4.0
    # And it is faster: that is why the game shows it.
    assert rival.time_s[-1] < mine.time_s[-1]


def test_the_ghost_lap_is_saved_as_a_lap_file_and_reads_back(tmp_path, rival):
    library = LapLibrary(tmp_path)
    path = library.save(rival)
    assert path.parent.name == "monaco" and "car04" in path.name
    again = library.load(path)
    assert again.context.lap_time_ms == RIVAL_MS and again.context.time_trial_rival is not None
    assert abs(again.time_s[-1] - rival.time_s[-1]) < 0.001


# ------------------------------------------------------------------- proposals


def _saved(library: LapLibrary, rival: LapTrace, lap_ms: int | None = None, lap: int = 2):
    context = dataclasses.replace(
        rival.context, lap=lap, **({"lap_time_ms": lap_ms} if lap_ms else {})
    )
    return library.save(dataclasses.replace(rival, context=context))


def test_a_ghost_faster_than_the_reference_is_proposed_not_swapped_in(tmp_path, rival):
    library = LapLibrary(tmp_path)
    slow = _saved(library, rival, RIVAL_MS + 2_000, lap=7)
    library.set_reference(slow)
    fast = _saved(library, rival)
    told = ghost.propose(library, rival, fast)
    assert told is not None and told.type == "coach.ghost_faster"
    assert told.data == {"driver": "Car 4", "lap_time": "1:12.662", "track": "monaco"}
    assert library.reference("monaco") == slow.resolve()  # nothing changed by itself
    assert library.proposals() == {"monaco": fast.resolve()}
    assert ghost.propose(library, rival, fast) is None  # said once
    assert library.accept("monaco") == fast.resolve()
    assert library.reference("monaco") == fast.resolve() and library.proposals() == {}


def test_a_slower_ghost_or_the_reference_itself_is_not_proposed(tmp_path, rival):
    library = LapLibrary(tmp_path)
    fast = _saved(library, rival, RIVAL_MS - 500, lap=7)
    library.set_reference(fast)
    own = _saved(library, rival)
    assert ghost.propose(library, rival, own) is None
    assert ghost.propose(library, rival, fast) is None
    assert library.proposals() == {}


def test_with_no_reference_the_ghost_is_proposed(tmp_path, rival):
    library = LapLibrary(tmp_path)
    assert ghost.propose(library, rival, _saved(library, rival)) is not None


def test_a_declined_ghost_lap_is_not_proposed_again(tmp_path, rival):
    library = LapLibrary(tmp_path)
    path = _saved(library, rival)
    assert ghost.propose(library, rival, path) is not None
    assert library.decline("monaco") and library.proposals() == {}
    assert ghost.propose(library, rival, path) is None
    assert not library.decline("monaco")


def test_a_lap_of_the_player_or_an_incomplete_ghost_is_not_proposed(tmp_path, traces, rival):
    library = LapLibrary(tmp_path)
    mine = next(t for t in traces if t.context.is_player)
    assert ghost.propose(library, mine, library.save(mine)) is None
    partial = dataclasses.replace(rival, time_s=(*rival.time_s[:100], *([None] * 565)))
    assert ghost.propose(library, partial, _saved(library, rival)) is None


def test_a_proposal_is_not_removed_when_the_library_is_full(tmp_path, rival):
    library = LapLibrary(tmp_path, max_mb=0.0001)
    path = _saved(library, rival)
    library.propose(path)
    library.enforce_limit()
    assert path.is_file()


# -------------------------------------------------------------------- commands


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.toml").write_text('[coach]\nlibrary_directory = "laps"\n')

    def command(*argv):
        code = main(["--config", "config.toml", *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return command


def test_reference_set_ghost_takes_the_ghost_lap_of_a_recording(run):
    code, out, _ = run("coach", "reference", "set", "--ghost", str(SAMPLE))
    assert code == 0 and out.startswith("Reference for monaco: ") and "car04" in out
    assert "car04" in run("coach", "reference", "show")[1]


def test_reference_set_needs_a_lap_or_a_ghost_and_a_recording_with_one(run, tmp_path):
    assert run("coach", "reference", "set")[0] == 1
    code, _, err = run("coach", "reference", "set", "x", "--ghost", str(SAMPLE))
    assert code == 1 and "not both" in err
    silverstone = Path(__file__).parent / "data" / "silverstone_laps.murec.gz"
    code, _, err = run("coach", "reference", "set", "--ghost", str(silverstone))
    assert code == 1 and "no complete ghost lap" in err


def test_accept_and_decline_answer_a_proposal(run, tmp_path, rival):
    library = LapLibrary(tmp_path / "laps")
    path = _saved(library, rival)
    library.propose(path)
    code, out, _ = run("coach", "reference", "show")
    assert code == 0 and "proposed" in out and "reference accept monaco" in out
    assert run("coach", "reference", "accept", "nope")[0] == 1
    code, out, _ = run("coach", "reference", "accept")
    assert code == 0 and f"Reference for monaco: {path.name}" in out
    assert run("coach", "reference", "decline")[0] == 1  # nothing waits now
    library.propose(_saved(library, rival, lap=9))
    code, out, _ = run("coach", "reference", "decline", "monaco")
    assert code == 0 and "reference stays" in out


def _with_hole(rival: LapTrace, points: int) -> LapTrace:
    """The ghost lap with ``points`` grid points in a row without data (lost packets)."""
    start = 300
    changes = {}
    for name in ("time_s", "speed_kph"):
        column = list(getattr(rival, name))
        column[start : start + points] = [None] * points
        changes[name] = tuple(column)
    return dataclasses.replace(rival, **changes)


def test_a_ghost_lap_with_a_long_hole_is_not_kept_and_the_log_says_why(rival, tmp_path, caplog):
    from muretto.coach.module import LapKeeper

    keeper = LapKeeper(LapLibrary(tmp_path), "fastest")
    with caplog.at_level("INFO", logger="muretto.coach"):
        assert keeper.keep(_with_hole(rival, 43)) is None
    [line] = [r.getMessage() for r in caplog.records if "Ghost lap" in r.getMessage()]
    assert "not saved" in line and "1:12.662" in line
    assert "m in a row are missing" in line


def test_a_ghost_lap_with_a_short_hole_is_kept_and_nothing_is_logged(rival, tmp_path, caplog):
    from muretto.coach.module import LapKeeper

    keeper = LapKeeper(LapLibrary(tmp_path), "fastest")
    with caplog.at_level("INFO", logger="muretto.coach"):
        assert keeper.keep(_with_hole(rival, 3)) is not None
    assert not [r for r in caplog.records if "Ghost lap" in r.getMessage()]


def test_a_ghost_lap_that_is_not_faster_says_so_in_the_log(rival, tmp_path, caplog):
    library = LapLibrary(tmp_path)
    path = library.save(rival)
    slower = dataclasses.replace(
        rival, context=dataclasses.replace(rival.context, lap_time_ms=RIVAL_MS + 500, lap=3)
    )
    other = library.save(slower)
    library.set_reference(path)
    with caplog.at_level("INFO", logger="muretto.coach"):
        assert ghost.propose(library, slower, other) is None
    assert any("not faster than the reference" in r.getMessage() for r in caplog.records)
