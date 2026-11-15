from pathlib import Path

import pytest

from muretto.core.config import ConfigError, load_config
from muretto.report.config import ReportConfig


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_when_section_is_missing(tmp_path):
    config = load_config(tmp_path / "nope.toml")
    assert config.section("report", ReportConfig) == ReportConfig()


def test_values_override_defaults(tmp_path):
    config = load_config(write(tmp_path, '[report]\ndirectory = "mine"\nmax_size_mb = 0\n'))
    report = config.section("report", ReportConfig)
    assert report.directory == "mine"
    assert report.max_size_mb == 0
    assert report.auto_report is True


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[report]\nmax_size_mb = -1\n", "max_size_mb must be 0 or more"),
        ('[report]\ndirectory = " "\n', "directory must not be empty"),
        ("[report]\ndirectry = 1\n", "unknown key 'directry'"),
    ],
)
def test_invalid_values_are_reported(tmp_path, text, expected):
    config = load_config(write(tmp_path, text))
    with pytest.raises(ConfigError, match=expected):
        config.section("report", ReportConfig)


def test_example_config_documents_every_key():
    text = (Path(__file__).parents[2] / "config.example.toml").read_text(encoding="utf-8")
    for key in ("directory", "auto_report", "open_report", "max_size_mb"):
        assert f"\n{key} = " in text.split("[report]", 1)[1]
