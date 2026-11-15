import json

import pytest

from muretto import cli
from muretto.report import commands
from tests.report.sample import sample_session
from tests.report.test_library import make_session


@pytest.fixture
def config_file(tmp_path):
    path = tmp_path / "config.toml"
    sessions = (tmp_path / "sessions").as_posix()
    path.write_text(f'[report]\ndirectory = "{sessions}"\n', encoding="utf-8")
    return path


def run(config_file, *argv):
    return cli.main(["--config", str(config_file), *argv])


def real_session(root, name="20261115-monza-race", partial=False):
    """A session folder with the full sample race written the way the recorder writes it."""
    from muretto.report.store import to_jsonable

    data = sample_session(partial=partial)
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps(to_jsonable(data.meta)), encoding="utf-8")
    for stream, rows in (
        ("laps", data.laps),
        ("game_events", data.game_events),
        ("engineer_events", data.engineer_events),
        ("radio", data.radio),
    ):
        (folder / f"{stream}.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
    return folder


def test_sessions_with_none_recorded(config_file, capsys):
    assert run(config_file, "sessions") == cli.EXIT_OK
    assert "No recorded session" in capsys.readouterr().out


def test_sessions_lists_what_was_recorded(config_file, tmp_path, capsys):
    root = tmp_path / "sessions"
    make_session(root, "20261115-143000-monza-race", started=1_800_000_000.0)
    make_session(root, "20261116-100000-spa-race", started=1_800_100_000.0, status="partial")
    assert run(config_file, "sessions") == cli.EXIT_OK
    out = capsys.readouterr().out
    assert out.index("spa-race") < out.index("monza-race")  # newest first
    assert "partial" in out and "complete" in out
    assert "2 session(s)" in out
    assert out.isascii()


def test_report_of_the_latest_session(config_file, tmp_path, capsys):
    folder = real_session(tmp_path / "sessions")
    assert run(config_file, "report") == cli.EXIT_OK
    assert (folder / "report.html").is_file()
    out = capsys.readouterr().out
    assert "Report written to" in out
    assert "partial" not in out
    page = (folder / "report.html").read_text(encoding="utf-8")
    assert "<h2>Risultato</h2>" in page


def test_report_of_a_partial_session_says_so(config_file, tmp_path, capsys):
    real_session(tmp_path / "sessions", partial=True)
    assert run(config_file, "report") == cli.EXIT_OK
    assert "the report is partial" in capsys.readouterr().out


def test_report_to_a_chosen_file_and_language(config_file, tmp_path):
    real_session(tmp_path / "sessions")
    target = tmp_path / "out.html"
    assert run(config_file, "report", "-o", str(target), "--lang", "en") == cli.EXIT_OK
    assert "<h2>Result</h2>" in target.read_text(encoding="utf-8")


def test_report_of_a_session_that_does_not_exist(config_file, tmp_path, capsys):
    real_session(tmp_path / "sessions")
    assert run(config_file, "report", "nope") == cli.EXIT_FAILED
    assert "muretto sessions" in capsys.readouterr().err


def test_report_with_no_sessions_at_all(config_file, capsys):
    assert run(config_file, "report") == cli.EXIT_FAILED
    assert "No recorded session" in capsys.readouterr().err


def test_report_of_a_folder_from_a_newer_muretto(config_file, tmp_path, capsys):
    folder = make_session(tmp_path / "sessions", "s")
    (folder / "meta.json").write_text('{"format_version": 99}', encoding="utf-8")
    assert run(config_file, "report", "s") == cli.EXIT_FAILED
    assert "Update muretto" in capsys.readouterr().err


def test_report_opens_the_browser_by_default(config_file, tmp_path, opened_urls):
    real_session(tmp_path / "sessions")
    run(config_file, "report")
    assert len(opened_urls) == 1 and opened_urls[0].startswith("file://")


def test_no_open_keeps_the_browser_closed(config_file, tmp_path, opened_urls):
    real_session(tmp_path / "sessions")
    run(config_file, "report", "--no-open")
    assert opened_urls == []


def test_the_config_can_turn_opening_off_and_the_flag_overrides_it(tmp_path, opened_urls):
    real_session(tmp_path / "sessions")
    quiet = tmp_path / "quiet.toml"
    quiet.write_text(
        f'[report]\ndirectory = "{(tmp_path / "sessions").as_posix()}"\nopen_report = false\n',
        encoding="utf-8",
    )
    run(quiet, "report")
    assert opened_urls == []
    run(quiet, "report", "--open")
    assert len(opened_urls) == 1


def test_a_browser_that_fails_does_not_fail_the_command(config_file, tmp_path, monkeypatch):
    real_session(tmp_path / "sessions")

    def broken(url, *args, **kwargs):
        raise RuntimeError("no browser")

    monkeypatch.setattr(commands.webbrowser, "open", broken)
    assert run(config_file, "report") == cli.EXIT_OK


def test_a_bad_config_is_reported(tmp_path, capsys):
    bad = tmp_path / "config.toml"
    bad.write_text("[report]\nmax_size_mb = -5\n", encoding="utf-8")
    assert cli.main(["--config", str(bad), "sessions"]) == cli.EXIT_FAILED
    assert "max_size_mb" in capsys.readouterr().err


def test_report_language_falls_back():
    assert commands.report_language("en") == "en"
    assert commands.report_language("it", "en") == "en"
    assert commands.report_language("fr") == "it"
    assert commands.report_language("fr", "xx") == "it"


def test_sizes_are_readable():
    assert commands.format_size(500) == "500 B"
    assert commands.format_size(2048) == "2.0 KB"
    assert commands.format_size(5 * 1024 * 1024) == "5.0 MB"


def test_export_and_import_between_two_computers(config_file, tmp_path, capsys, monkeypatch):
    real_session(tmp_path / "sessions", "20261115-monza-race")
    monkeypatch.chdir(tmp_path)
    assert run(config_file, "export") == cli.EXIT_OK
    exported = tmp_path / "20261115-monza-race.muretto.zip"
    assert exported.is_file()
    assert "Session saved to" in capsys.readouterr().out

    other = tmp_path / "other.toml"
    other.write_text(f'[report]\ndirectory = "{(tmp_path / "pc2").as_posix()}"\n', encoding="utf-8")
    assert cli.main(["--config", str(other), "import", str(exported)]) == cli.EXIT_OK
    assert "imported as 20261115-monza-race" in capsys.readouterr().out
    assert cli.main(["--config", str(other), "report", "20261115"]) == cli.EXIT_OK
    assert (tmp_path / "pc2" / "20261115-monza-race" / "report.html").is_file()


def test_export_refuses_to_overwrite(config_file, tmp_path, capsys, monkeypatch):
    real_session(tmp_path / "sessions")
    monkeypatch.chdir(tmp_path)
    assert run(config_file, "export") == cli.EXIT_OK
    capsys.readouterr()
    assert run(config_file, "export") == cli.EXIT_FAILED
    assert "already exists" in capsys.readouterr().err


def test_import_of_a_bad_file_fails_cleanly(config_file, tmp_path, capsys):
    junk = tmp_path / "junk.muretto.zip"
    junk.write_text("nope", encoding="utf-8")
    assert run(config_file, "import", str(junk)) == cli.EXIT_FAILED
    assert "not a muretto session file" in capsys.readouterr().err
