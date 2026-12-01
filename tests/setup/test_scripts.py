"""The Windows scripts cannot run here: check what can be checked on any system."""

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = [*ROOT.glob("*.cmd"), *(ROOT / "windows").glob("*.ps1")]


def test_the_expected_scripts_exist():
    names = {path.name for path in SCRIPTS}
    assert {
        "Installa Muretto.cmd",
        "Avvia Muretto.cmd",
        "Aggiorna Muretto.cmd",
        "Configura Muretto.cmd",
        "install.ps1",
        "update.ps1",
        "common.ps1",
    } <= names


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_scripts_are_plain_ascii(path):
    # Windows PowerShell 5.1 and cmd read files without a BOM with the ANSI code page.
    path.read_bytes().decode("ascii")


def test_update_never_touches_the_users_data():
    text = (ROOT / "windows" / "update.ps1").read_text(encoding="ascii")
    for protected in ("config.toml", "laps", "sessions", "recordings", "logs"):
        assert f"'{protected}'" in text


def test_every_script_has_a_gitattributes_rule():
    rules = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "*.cmd text eol=crlf" in rules and "*.ps1 text eol=crlf" in rules
