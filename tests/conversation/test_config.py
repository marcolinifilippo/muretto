import pytest

from muretto.conversation.config import ConversationConfig, LLMConfig, load_providers
from muretto.core.config import Config, ConfigError


def _config(raw: dict) -> Config:
    return Config(path=None, raw=raw)


def test_defaults_without_sections():
    config = _config({})
    conv = config.section("conversation", ConversationConfig)
    assert conv.ptt_mode == "hold"
    assert conv.max_listen_s > 0
    llm = config.section("llm", LLMConfig)
    assert llm.chain == ["groq", "gemini"]


@pytest.mark.parametrize(
    "raw",
    [
        {"ptt_mode": "push"},
        {"stt": "cloud"},
        {"max_listen_s": 0},
        {"min_listen_s": 20.0},
        {"history_turns": -1},
    ],
)
def test_conversation_rejects_bad_values(raw):
    with pytest.raises(ConfigError):
        _config({"conversation": raw}).section("conversation", ConversationConfig)


@pytest.mark.parametrize(
    "raw",
    [{"chain": ["openai"]}, {"chain": ["groq", "groq"]}, {"timeout_s": 0}, {"warn_at_pct": 0}],
)
def test_llm_rejects_bad_values(raw):
    with pytest.raises(ConfigError):
        _config({"llm": raw}).section("llm", LLMConfig)


def test_providers_skip_missing_model_or_key():
    config = _config(
        {
            "llm": {
                "chain": ["groq", "gemini", "ollama"],
                "groq": {"model": "m1", "api_key": "k1"},
                "gemini": {"model": "m2"},
                "ollama": {"model": "m3"},
            }
        }
    )
    llm = config.section("llm", LLMConfig)
    ready, skipped = load_providers(llm, config)
    assert [p.name for p in ready] == ["groq", "ollama"]
    assert ready[0].base_url == "https://api.groq.com/openai/v1"
    assert skipped == ["gemini: no api_key set"]


def test_provider_key_never_in_repr():
    config = _config({"llm": {"chain": ["groq"], "groq": {"model": "m", "api_key": "s3cret"}}})
    ready, _ = load_providers(config.section("llm", LLMConfig), config)
    assert "s3cret" not in repr(ready[0])


def test_provider_unknown_key_is_error():
    config = _config({"llm": {"chain": ["groq"], "groq": {"modle": "m"}}})
    with pytest.raises(ConfigError, match=r"llm\.groq"):
        load_providers(config.section("llm", LLMConfig), config)


def test_secret_detected_in_nested_table():
    config = _config({"llm": {"groq": {"api_key": "s3cret"}}})
    assert "s3cret" in config.secrets()
