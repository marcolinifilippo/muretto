import os
from pathlib import Path

import pytest

from muretto.cli import main

SAMPLE = Path(__file__).parent / "data" / "silverstone_laps.murec.gz"


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    """Run 'muretto ...' with a library in a relative folder, as by default."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "config.toml").write_text('[coach]\nlibrary_directory = "laps"\n')

    def command(*argv):
        code = main(["--config", "config.toml", *argv])
        out = capsys.readouterr()
        return code, out.out, out.err

    return command


def test_extract_keeps_the_player_and_the_best_of_the_others(run):
    code, out, _ = run("coach", "extract", str(SAMPLE))
    assert code == 0
    assert "LECLERC lap 1 1:29.905" in out
    assert "7 laps in the recording, 3 kept in laps" in out
    names = sorted(p.name for p in Path("laps/silverstone").iterdir())
    assert [n.split("-", 1)[1] for n in names] == [
        "car03-lap01.mulap",
        "car18-lap01.mulap",
        "car19-lap01.mulap",
    ]


def test_extract_all_keeps_the_partial_laps_too(run):
    code, out, _ = run("coach", "extract", str(SAMPLE), "--other-cars", "all")
    assert code == 0 and "7 kept" in out


def test_extract_of_a_missing_or_wrong_file_fails_cleanly(run, tmp_path):
    assert run("coach", "extract", "nope.murec.gz")[0] == 1
    (tmp_path / "bad.murec.gz").write_bytes(b"junk")
    code, _, err = run("coach", "extract", "bad.murec.gz")
    assert code == 1 and "not a muretto recording" in err


def test_laps_lists_by_track_and_marks_the_reference(run):
    assert "No saved laps" in run("coach", "laps")[1]
    run("coach", "extract", str(SAMPLE))
    name = next(p.name for p in Path("laps/silverstone").iterdir() if "car03" in p.name)
    code, out, _ = run("coach", "reference", "set", name)
    assert code == 0 and out.strip() == f"Reference for silverstone: {name}"
    code, out, _ = run("coach", "laps")
    lines = out.splitlines()
    assert lines[0] == "silverstone:"
    assert any(line.startswith(" R 1:32.087  TSUNODA") for line in lines)
    assert lines[-1].startswith("3 laps, ")
    assert run("coach", "reference")[1].strip() == f"silverstone: {name}"
    assert run("coach", "reference", "show", "spa")[1].startswith("No reference")
    assert run("coach", "reference", "clear", "silverstone")[0] == 0
    assert run("coach", "reference", "clear", "silverstone")[0] == 1


def test_a_lap_name_must_be_unambiguous(run):
    run("coach", "extract", str(SAMPLE))
    session = next(Path("laps/silverstone").iterdir()).name.split("-")[0]
    code, _, err = run("coach", "reference", "set", session)
    assert code == 1 and "3 laps match" in err
    code, _, err = run("coach", "export", "nothing")
    assert code == 1 and "no lap matches" in err


def test_export_and_import_between_two_libraries(run, tmp_path):
    run("coach", "extract", str(SAMPLE))
    player = next(p.name for p in Path("laps/silverstone").iterdir() if "car19" in p.name)
    os.mkdir("share")
    code, out, _ = run("coach", "export", player, "-o", "share")
    assert code == 0 and (tmp_path / "share" / player).is_file()

    Path("config.toml").write_text('[coach]\nlibrary_directory = "friend"\n')
    code, out, _ = run("coach", "import", f"share/{player}")
    assert code == 0
    assert out.startswith("Imported LECLERC lap 1 1:29.905 as silverstone/imported-")
    assert run("coach", "laps")[1].count("[imported]") == 1


def test_import_refuses_other_files(run):
    Path("x.mulap").write_text("hello")
    code, _, err = run("coach", "import", "x.mulap")
    assert code == 1 and "not a lap file" in err


def test_coach_alone_prints_its_commands(run, capsys):
    code = main(["coach"])
    assert code == 2
    assert "extract" in capsys.readouterr().out


def test_review_a_recording_against_a_saved_lap(run):
    run("coach", "extract", str(SAMPLE))
    tsunoda = next(p.name for p in Path("laps/silverstone").iterdir() if "car03" in p.name)
    code, out, _ = run("coach", "review", str(SAMPLE))
    assert code == 0
    assert out.splitlines()[0].startswith("Silverstone: turns 3, 4, 6, 7")
    assert "qualifying lap  1 1:29.905  (nothing to compare with)" in out
    # Against Tsunoda's lap: the faster player gains everywhere, no loss listed.
    code, out, _ = run("coach", "review", str(SAMPLE), "--with", tsunoda)
    assert code == 0 and "vs the reference (TSUNODA lap 1 1:32.087) -2.182 s" in out


def test_compare_two_saved_laps_corner_by_corner(run):
    run("coach", "extract", str(SAMPLE))
    names = {p.name.split("-")[1]: p.name for p in Path("laps/silverstone").iterdir()}
    code, out, _ = run("coach", "compare", names["car03"], "--with", names["car19"])
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == (
        "TSUNODA lap 1 1:32.087  vs the reference (LECLERC lap 1 1:29.905) +2.182 s; "
        "differs in assists, car, wings"  # an AI car against the player's
    )
    turns = [line for line in lines[1:] if line.strip().startswith("turn")]
    assert len(turns) == len(lines) - 1 >= 8
    total = sum(float(line.split()[2]) for line in turns)
    assert abs(total - 2.182) < 0.01


def test_compare_with_ideal_needs_two_laps(run):
    run("coach", "extract", str(SAMPLE))
    leclerc = next(p.name for p in Path("laps/silverstone").iterdir() if "car19" in p.name)
    code, _, err = run("coach", "compare", leclerc, "--with", "ideal")
    assert code == 1 and "nothing to compare" in err


def test_tyres_of_a_recording(run):
    code, out, _ = run("coach", "tyres", str(SAMPLE))
    assert code == 0
    assert "qualifying lap  1 1:29.905 soft (0 laps old)" in out
    assert "    wear  +6 +3 +3 +2 points" in out
    assert "    work  1887 1159 1133 791" in out
    assert "turn 9      FL 373 kJ (20%), sliding 70 m, up to 154 C" in out
    assert "turn 16-17  RR spins 10 m (slip +0.24)" in out
    out.encode("ascii")  # the terminal on Windows may not take anything else


def test_tyres_without_the_file(run):
    code, _, err = run("coach", "tyres", "nothing.murec.gz")
    assert code == 1 and "no such file" in err


def test_energy_of_a_recording(run):
    code, out, _ = run("coach", "energy", str(SAMPLE))
    assert code == 0
    assert "qualifying lap  1 1:29.905" in out
    assert "    spent 4.00 MJ, recovered 4.71 MJ, battery 94% -> 31%" in out
    assert "    the 4 MJ allowance ran out at 57" in out
    out.encode("ascii")
