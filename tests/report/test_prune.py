from muretto import cli
from muretto.report import library
from tests.report.test_library import make_session

KB = 1024


def sized(root, name, started, size_kb):
    folder = make_session(root, name, started=started, laps=0)
    (folder / "laps.jsonl").write_bytes(b"x" * size_kb * KB)
    return folder


def names(root):
    return [e.name for e in library.list_sessions(root)]


def test_the_oldest_sessions_go_first(tmp_path):
    for index, name in enumerate(("a", "b", "c", "d")):
        sized(tmp_path, name, started=1000 + index, size_kb=10)
    removed = library.prune(tmp_path, 25 * KB)
    assert [e.name for e in removed] == ["a", "b"]
    assert names(tmp_path) == ["d", "c"]


def test_nothing_is_removed_under_the_limit_or_without_one(tmp_path):
    sized(tmp_path, "a", 1, 10)
    sized(tmp_path, "b", 2, 10)
    assert library.prune(tmp_path, 1024 * KB) == []
    assert library.prune(tmp_path, 0) == []
    assert names(tmp_path) == ["b", "a"]


def test_the_newest_session_is_kept_even_if_it_alone_is_too_big(tmp_path):
    sized(tmp_path, "old", 1, 10)
    sized(tmp_path, "new", 2, 50)
    removed = library.prune(tmp_path, 20 * KB)
    assert [e.name for e in removed] == ["old"]
    assert names(tmp_path) == ["new"]


def test_the_session_being_recorded_is_protected(tmp_path):
    sized(tmp_path, "oldest", 1, 10)
    live = sized(tmp_path, "live", 2, 10)
    sized(tmp_path, "newest", 3, 10)
    removed = library.prune(tmp_path, 15 * KB, protect=live)
    assert [e.name for e in removed] == ["oldest"]
    assert set(names(tmp_path)) == {"live", "newest"}


def test_prune_leaves_other_folders_alone(tmp_path):
    sized(tmp_path, "a", 1, 10)
    sized(tmp_path, "b", 2, 10)
    other = tmp_path / "not-a-session"
    other.mkdir()
    (other / "file.txt").write_text("mine", encoding="utf-8")
    library.prune(tmp_path, 5 * KB)
    assert (other / "file.txt").read_text(encoding="utf-8") == "mine"


def test_plan_prune_deletes_nothing(tmp_path):
    sized(tmp_path, "a", 1, 10)
    sized(tmp_path, "b", 2, 10)
    plan = library.plan_prune(library.list_sessions(tmp_path), 12 * KB)
    assert [e.name for e in plan] == ["a"]
    assert names(tmp_path) == ["b", "a"]


def test_prune_command(tmp_path, capsys):
    root = tmp_path / "sessions"
    for index, name in enumerate(("a", "b", "c")):
        sized(root, name, 1000 + index, 600)
    config = tmp_path / "config.toml"
    config.write_text(
        f'[report]\ndirectory = "{root.as_posix()}"\nmax_size_mb = 1\n', encoding="utf-8"
    )
    assert cli.main(["--config", str(config), "prune", "--dry-run"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Would delete a" in out and "Would delete b" in out
    assert names(root) == ["c", "b", "a"]
    assert cli.main(["--config", str(config), "prune"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "Deleted a" in out and "Deleted b" in out
    assert names(root) == ["c"]
    assert cli.main(["--config", str(config), "prune"]) == cli.EXIT_OK
    assert "Nothing to delete" in capsys.readouterr().out


def test_prune_command_without_a_limit(tmp_path, capsys):
    config = tmp_path / "config.toml"
    config.write_text(
        f'[report]\ndirectory = "{tmp_path.as_posix()}"\nmax_size_mb = 0\n', encoding="utf-8"
    )
    assert cli.main(["--config", str(config), "prune"]) == cli.EXIT_OK
    assert "no limit" in capsys.readouterr().out
