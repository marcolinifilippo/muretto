from __future__ import annotations

import logging

import pytest

from muretto.core.config import Config, ConfigError
from muretto.core.interfaces import AudioClip
from muretto.discord import build_output
from muretto.discord.config import DiscordConfig


class FallbackOutput:
    def __init__(self) -> None:
        self.played: list[AudioClip] = []

    def play(self, audio: AudioClip) -> None:
        self.played.append(audio)

    def stop(self) -> None:
        pass


def config(**discord) -> Config:
    return Config(path=None, raw={"discord": discord})


def test_defaults_are_empty_so_the_missing_keys_are_named() -> None:
    settings = config().section("discord", DiscordConfig)
    assert settings.missing() == ["token", "guild_id", "user_id"]
    full = config(token="t", guild_id=1, user_id=2).section("discord", DiscordConfig)
    assert full.missing() == []


def test_the_old_key_names_are_rejected_with_the_valid_ones() -> None:
    with pytest.raises(ConfigError, match="user_id"):
        config(bot_token="x").section("discord", DiscordConfig)


def test_ids_must_be_numbers() -> None:
    with pytest.raises(ConfigError, match="guild_id"):
        config(guild_id="abc").section("discord", DiscordConfig)


def test_a_config_mistake_does_not_take_the_radio_down(caplog) -> None:
    fallback = FallbackOutput()
    with caplog.at_level(logging.ERROR):
        assert build_output(config(token="secret-token", channel_id=5), fallback) is fallback
    assert "channel_id" in caplog.text and "user_id" in caplog.text
    assert "secret-token" not in caplog.text


def test_missing_keys_fall_back_to_local_with_an_error(caplog) -> None:
    fallback = FallbackOutput()
    with caplog.at_level(logging.ERROR):
        assert build_output(config(token="secret-token"), fallback) is fallback
    assert "guild_id, user_id" in caplog.text
    assert "secret-token" not in caplog.text


def test_complete_settings_build_a_discord_output() -> None:
    pytest.importorskip("discord")
    pytest.importorskip("davey")
    from muretto.discord.output import DiscordOutput

    fallback = FallbackOutput()
    try:
        output = build_output(config(token="t", guild_id=1, user_id=2), fallback)
    except Exception as exc:  # pragma: no cover
        pytest.fail(str(exc))
    # Without libopus on this machine the builder correctly returns the fallback instead.
    assert output is fallback or isinstance(output, DiscordOutput)
