import tomllib

import pytest

from muretto.panel.config import PanelConfig
from muretto.panel.schema import build_schema, is_secret
from muretto.panel.settings import SettingsError, SettingsStore, validate_file

SECRET = "gsk_VERY_SECRET_VALUE_123"

CONFIG = f"""# my own comment, keep it
[driver]
# how the engineer calls me
name = "Fil"

[llm.groq]
model = "some/model"
api_key = "{SECRET}"
"""


@pytest.fixture
def store(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(CONFIG, encoding="utf-8")
    return SettingsStore(path)


def test_schema_comes_from_the_example_file():
    sections = {s.name: s for s in build_schema()}
    radio = {f.key: f for f in sections["radio"].fields}
    assert radio["verbosity"].kind == "choice"
    assert "how much the engineer talks" in radio["verbosity"].help.lower()
    assert radio["repeat_window_s"].kind == "float"
    assert radio["max_queued"].kind == "int"
    assert radio["radio_effect"].kind == "bool"
    assert {f.key: f.kind for f in sections["llm.groq"].fields}["api_key"] == "secret"
    assert {f.key: f.kind for f in sections["conversation"].fields}["input_device"] == "device"
    assert {f.key: f.kind for f in sections["llm"].fields}["chain"] == "list"
    assert [s.name for s in build_schema()][:2] == ["driver", "telemetry"]


def test_every_key_of_the_example_is_known_to_the_loaders():
    """If a section's dataclass and the example drift apart, saving would fail: catch it."""
    from muretto.panel.schema import example_path

    validate_file(example_path())


def test_secrets_are_masked_in_values(store):
    values = store.values()
    assert values["llm.groq"]["api_key"] == {"set": True}
    assert SECRET not in repr(values)
    assert values["driver"]["name"] == "Fil"
    assert values["radio"]["verbosity"] == "normal"  # default from the example


def test_save_keeps_comments_and_writes_only_what_changed(store):
    result = store.save({"driver": {"name": "Fil", "language": "en"}})
    assert result.changed == ["driver.language"]
    text = store.path.read_text(encoding="utf-8")
    assert "# my own comment, keep it" in text
    assert "# how the engineer calls me" in text
    assert tomllib.loads(text)["driver"] == {"name": "Fil", "language": "en"}
    assert (store.path.parent / "config.toml.bak").read_text(encoding="utf-8") == CONFIG


def test_a_bad_value_is_not_written(store):
    with pytest.raises(SettingsError, match="publish_hz"):
        store.save({"telemetry": {"publish_hz": 500}})
    assert store.path.read_text(encoding="utf-8") == CONFIG
    assert not (store.path.parent / "config.toml.bak").exists()
    assert [p.name for p in store.path.parent.iterdir()] == ["config.toml"]  # no leftovers


def test_wrong_types_and_unknown_fields_are_refused(store):
    with pytest.raises(SettingsError):
        store.save({"telemetry": {"port": "abc"}})
    with pytest.raises(SettingsError):
        store.save({"radio": {"verbosity": "shouting"}})
    with pytest.raises(SettingsError, match="sconosciuto"):
        store.save({"radio": {"nope": 1}})


def test_a_secret_is_replaced_kept_or_cleared(store):
    assert store.save({"llm.groq": {"api_key": None}}).changed == []
    assert store.save({"llm.groq": {"api_key": ""}}).changed == []  # empty box: leave it
    store.save({"llm.groq": {"api_key": "gsk_NEW"}})
    assert tomllib.loads(store.path.read_text("utf-8"))["llm"]["groq"]["api_key"] == "gsk_NEW"
    store.save({"llm.groq": {"api_key": {"clear": True}}})
    assert tomllib.loads(store.path.read_text("utf-8"))["llm"]["groq"]["api_key"] == ""


def test_errors_never_repeat_a_secret(store):
    # A bad value in the same save as a secret: the message must not carry the secret.
    store.save({"llm.groq": {"api_key": "gsk_ONLY_ONCE_999"}})
    with pytest.raises(SettingsError) as info:
        store.save({"llm": {"chain": ["groq", "groq"]}})
    assert "gsk_ONLY_ONCE_999" not in str(info.value)
    assert str(store.path) not in str(info.value)


def test_a_missing_file_starts_from_the_example(tmp_path):
    store = SettingsStore(tmp_path / "config.toml")
    assert store.values()["telemetry"]["port"] == 20777
    store.save({"driver": {"name": "Ale"}})
    text = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert "# Language the engineer speaks" in text  # the example's comments came along
    assert tomllib.loads(text)["driver"]["name"] == "Ale"


def test_what_needs_a_restart(store):
    assert store.save({"radio": {"verbosity": "full"}}, running=True).restart_run
    assert not store.save({"radio": {"verbosity": "normal"}}, running=False).restart_run
    result = store.save({"panel": {"port": 8999}}, running=True)
    assert result.restart_panel and not result.restart_run


def test_secret_names_follow_the_core_rule():
    assert is_secret("api_key") and is_secret("pin_secret") and is_secret("bot_token")
    assert not is_secret("model")


def test_panel_only_listens_on_the_network_with_a_pin():
    assert PanelConfig(lan_access=True).host == "127.0.0.1"
    assert PanelConfig(lan_access=True, pin_secret="1234").host == "0.0.0.0"
    assert PanelConfig(pin_secret="1234").host == "127.0.0.1"
    with pytest.raises(ValueError):
        PanelConfig(pin_secret="12")


def test_discord_ids_survive_the_browser(tmp_path):
    """Discord ids do not fit in a JavaScript number: they travel as text."""
    store = SettingsStore(tmp_path / "config.toml")
    big = 1234567890123456789
    store.save({"discord": {"guild_id": str(big), "user_id": "42", "token": "tok_secret_value"}})
    saved = tomllib.loads((tmp_path / "config.toml").read_text("utf-8"))
    assert saved["discord"]["guild_id"] == big
    values = store.values()["discord"]
    assert values["guild_id"] == str(big) and values["token"] == {"set": True}
    with pytest.raises(SettingsError):
        store.save({"discord": {"user_id": "abc"}})


def test_changing_only_aids_asks_a_running_run_to_reload_not_restart(store):
    result = store.save({"aids.gaps": {"race": "off"}}, running=True)
    assert result.changed == ["aids.gaps.race"]
    assert result.reload_run and not result.restart_run
    result = store.save({"aids.gaps": {"race": "auto"}, "driver": {"name": "Pip"}}, running=True)
    assert result.restart_run and not result.reload_run


def test_a_wrong_aid_level_is_not_written(store):
    before = store.path.read_text(encoding="utf-8")
    with pytest.raises(SettingsError):
        store.save({"aids.coach": {"race": "loud"}})
    assert store.path.read_text(encoding="utf-8") == before


def test_the_beeps_are_a_switch_and_their_settings_are_checked(store):
    fields = {
        f.key: f for sec in store.schema if sec.name == "aids.braking_beeps" for f in sec.fields
    }
    assert fields["race"].choices == ["auto", "off"]
    result = store.save(
        {"aids.braking_beeps": {"race": "auto"}, "aids": {"beep_lead_s": 0.06}}, running=True
    )
    assert result.reload_run and not result.restart_run  # the beeps apply without a restart
    with pytest.raises(SettingsError):
        store.save({"aids.braking_beeps": {"race": "normal"}})
    with pytest.raises(SettingsError):
        store.save({"aids": {"beep_lead_s": 3}})
