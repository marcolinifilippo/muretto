import logging
import socket

import pytest

from muretto import cli


@pytest.fixture
def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def config_file(tmp_path, free_port):
    """A config that keeps doctor away from the real port and the real logs folder."""
    path = tmp_path / "config.toml"
    logs = (tmp_path / "logs").as_posix()
    path.write_text(
        f'[telemetry]\nhost = "127.0.0.1"\nport = {free_port}\n[logging]\ndirectory = "{logs}"\n',
        encoding="utf-8",
    )
    return path


@pytest.fixture
def restore_logging():
    root = logging.getLogger()
    before, level = list(root.handlers), root.level
    yield
    for handler in [h for h in root.handlers if h not in before]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


def test_no_command_prints_help(capsys):
    assert cli.main([]) == cli.EXIT_USAGE
    assert "doctor" in capsys.readouterr().out


def test_doctor_passes_with_a_valid_config(config_file, capsys):
    assert cli.main(["--config", str(config_file), "doctor"]) == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "[ OK ] Configuration" in out
    assert "[ OK ] UDP port" in out
    assert "[ OK ] Phrase catalog" in out
    assert "All checks passed." in out


def test_doctor_warns_without_a_config_file(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MURETTO_CONFIG", raising=False)
    monkeypatch.setattr(cli, "_check_udp_port", lambda *_: None)
    assert cli.main(["doctor"]) == cli.EXIT_OK
    assert "[WARN] Configuration" in capsys.readouterr().out


def test_doctor_fails_on_a_broken_config(tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text('[telemetry]\nport = "abc"\n', encoding="utf-8")
    assert cli.main(["--config", str(path), "doctor"]) == cli.EXIT_FAILED
    assert "[FAIL] Configuration" in capsys.readouterr().out


def test_doctor_fails_when_the_udp_port_is_taken(config_file, free_port, capsys):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as busy:
        busy.bind(("127.0.0.1", free_port))
        assert cli.main(["--config", str(config_file), "doctor"]) == cli.EXIT_FAILED
    assert f"[FAIL] UDP port {free_port}" in capsys.readouterr().out


def test_planned_commands_explain_themselves(capsys, monkeypatch):
    # A made-up command, so the test does not depend on which areas have landed.
    monkeypatch.setattr(cli, "PLANNED_COMMANDS", {"later": ("Do it later", "some area")})
    assert cli.main(["later"]) == cli.EXIT_USAGE
    assert "not available yet: it arrives with the some area" in capsys.readouterr().out


def test_run_without_modules_exits_cleanly(config_file, restore_logging, caplog, monkeypatch):
    # Pretend no area has a module yet, whatever the real areas provide by now.
    monkeypatch.setattr(cli, "discover_modules", lambda ctx: ({}, ["telemetry"]))
    with caplog.at_level(logging.WARNING):
        assert cli.main(["--config", str(config_file), "run"]) == cli.EXIT_OK
    assert "Area 'telemetry' is not available yet" in caplog.text
    assert "nothing to run" in caplog.text


def test_run_with_the_udp_port_taken_says_so_and_exits_with_1(
    config_file, free_port, restore_logging, capsys, monkeypatch
):
    from muretto.telemetry import create_module

    # Only the telemetry module, so the test does not open the other areas' devices.
    monkeypatch.setattr(
        cli, "discover_modules", lambda ctx: ({"telemetry": create_module(ctx)}, [])
    )
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as busy:
        busy.bind(("127.0.0.1", free_port))
        assert cli.main(["--config", str(config_file), "run"]) == cli.EXIT_FAILED
    output = capsys.readouterr()
    assert "already in use" in output.err
    assert "another telemetry app" in output.err
    assert "Traceback" not in output.err + output.out


def test_run_with_another_os_error_still_has_no_traceback(
    config_file, restore_logging, capsys, monkeypatch
):
    class Broken:
        async def start(self):
            raise OSError(5, "Input/output error")

        async def stop(self):
            pass

    monkeypatch.setattr(cli, "discover_modules", lambda ctx: ({"radio": Broken()}, []))
    assert cli.main(["--config", str(config_file), "run"]) == cli.EXIT_FAILED
    assert "could not start (Input/output error)" in capsys.readouterr().err


def test_run_reports_a_broken_config(tmp_path, capsys):
    path = tmp_path / "config.toml"
    path.write_text("[telemetry]\nport = 0\n", encoding="utf-8")
    assert cli.main(["--config", str(path), "run"]) == cli.EXIT_FAILED
    assert "port must be between" in capsys.readouterr().err


def test_the_version_printed_is_the_one_of_the_project():
    import tomllib
    from pathlib import Path

    import muretto

    project = Path(__file__).parent.parent / "pyproject.toml"
    declared = tomllib.loads(project.read_text(encoding="utf-8"))["project"]["version"]
    assert muretto.__version__ == declared == "1.1.0"


def test_the_windows_scripts_install_the_extras_the_panel_and_the_radio_need():
    from pathlib import Path

    root = Path(__file__).parent.parent
    common = (root / "windows" / "common.ps1").read_text(encoding="utf-8")
    launcher = (root / "Avvia Muretto.cmd").read_text(encoding="utf-8")
    for extra in ("radio", "conversation", "dashboard", "panel"):
        assert f"'--extra', '{extra}'" in common
        assert f"--extra {extra}" in launcher
    assert "discord" not in common and "discord" not in launcher  # a Mac-only extra
