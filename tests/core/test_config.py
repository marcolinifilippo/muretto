from dataclasses import dataclass
from pathlib import Path

import pytest

from muretto.core.config import Config, ConfigError, load_config


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_missing_file_gives_defaults(tmp_path):
    config = load_config(tmp_path / "nope.toml")
    assert config.path is None
    assert config.telemetry.port == 20777
    assert config.driver.language == "it"


def test_values_override_defaults(tmp_path):
    config = load_config(write(tmp_path, '[telemetry]\nport = 20999\n[driver]\nname = "Fil"\n'))
    assert config.telemetry.port == 20999
    assert config.telemetry.host == "0.0.0.0"
    assert config.driver.name == "Fil"


def test_environment_variable_selects_the_file(tmp_path, monkeypatch):
    monkeypatch.setenv("MURETTO_CONFIG", str(write(tmp_path, "[telemetry]\nport = 1234\n")))
    assert load_config().telemetry.port == 1234


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('[telemetry]\nport = "abc"\n', "[telemetry] port must be an integer, found 'abc'"),
        ("[telemetry]\nport = true\n", "port must be an integer"),
        ("[telemetry]\nport = 70000\n", "port must be between 1 and 65535, got 70000"),
        ("[telemetry]\nprot = 1\n", "unknown key 'prot'. Valid keys: host, port, publish_hz"),
        ("[telemetry]\npublish_hz = 0\n", "publish_hz must be between 1 and 60, got 0"),
        ("[telemetry]\nptt_action = 13\n", "ptt_action must be between 1 and 12, got 13"),
        ('[logging]\nlevel = "LOUD"\n', "level must be one of"),
        ("telemetry = 3\n", "[telemetry] must be a table"),
        ("[telemetry\n", "not valid TOML"),
    ],
)
def test_errors_name_the_problem(tmp_path, text, expected):
    with pytest.raises(ConfigError) as error:
        load_config(write(tmp_path, text))
    assert expected in str(error.value)
    assert "config.toml" in str(error.value)


@dataclass(frozen=True)
class RadioConfig:
    volume: float = 0.8
    device: str | None = None
    voices: tuple[str, ...] = ()


def test_area_section_with_its_own_dataclass(tmp_path):
    config = load_config(write(tmp_path, '[radio]\nvolume = 1\ndevice = "Headphones"\n'))
    radio = config.section("radio", RadioConfig)
    assert radio.volume == 1
    assert radio.device == "Headphones"


def test_area_section_missing_gives_defaults():
    assert Config(path=None).section("radio", RadioConfig) == RadioConfig()


def test_area_section_is_type_checked(tmp_path):
    config = load_config(write(tmp_path, "[radio]\nvoices = [1, 2]\n"))
    with pytest.raises(ConfigError, match="voices must be a list"):
        config.section("radio", RadioConfig)


def test_secrets_are_collected_and_hidden_from_repr(tmp_path):
    config = load_config(
        write(
            tmp_path,
            '[llm]\nmodel = "small"\n[llm.groq]\napi_key = "gsk-fake-123"\n'
            '[discord]\nbot_token = "tok-fake-456"\n',
        )
    )
    assert config.secrets() == {"gsk-fake-123", "tok-fake-456"}
    assert "gsk-fake-123" not in repr(config)


def test_forward_defaults_to_nothing_and_keeps_the_list(tmp_path):
    assert load_config(tmp_path / "nope.toml").telemetry.forward == []
    text = '[telemetry]\nforward = ["127.0.0.1:20778", "192.168.1.5:20777"]\n'
    assert load_config(write(tmp_path, text)).telemetry.forward == [
        "127.0.0.1:20778",
        "192.168.1.5:20777",
    ]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('"127.0.0.1:20778"', "forward must be a list"),
        ('["20778"]', "must look like host:port"),
        ('["127.0.0.1:"]', "must look like host:port"),
        ('["127.0.0.1:abc"]', "must look like host:port"),
        ('["127.0.0.1:70000"]', "the port must be between 1 and 65535"),
        ('["127.0.0.1:0"]', "the port must be between 1 and 65535"),
        ('["127.0.0.1:20777"]', "is the address muretto listens on"),
        ('["localhost:20777"]', "is the address muretto listens on"),
    ],
)
def test_forward_errors_are_clear(tmp_path, value, expected):
    with pytest.raises(ConfigError) as error:
        load_config(write(tmp_path, f"[telemetry]\nforward = {value}\n"))
    assert expected in str(error.value)


def test_forward_to_another_port_or_machine_is_fine(tmp_path):
    text = '[telemetry]\nforward = ["127.0.0.1:20778", "192.168.1.5:20777", "127.0.0.1:20778"]\n'
    assert len(load_config(write(tmp_path, text)).telemetry.forward) == 3  # kept as written
