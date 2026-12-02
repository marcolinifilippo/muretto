"""The ``[conversation]`` and ``[llm]`` sections of ``config.toml``."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from muretto.core.config import Config, parse_section

PTT_MODES = ("hold", "toggle")

# Known OpenAI-compatible endpoints. A provider table may override base_url.
DEFAULT_BASE_URLS: dict[str, str] = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "ollama": "http://localhost:11434/v1",
}
# Providers that work without an API key.
KEYLESS_PROVIDERS = frozenset({"ollama"})


@dataclass(frozen=True, slots=True)
class ConversationConfig:
    # "hold": talk while the button is held. "toggle": press to start, press to stop.
    ptt_mode: str = "hold"
    # A recording stops after this long, also when the button release is lost.
    max_listen_s: float = 15.0
    # Recordings shorter than this are taken as an accidental press and ignored.
    min_listen_s: float = 0.3
    # Short beeps when listening starts and stops.
    beeps: bool = True
    # Input device by name, or a unique part of it. Empty: system default microphone.
    input_device: str = ""
    # Groq Whisper model for speech-to-text (uses the api_key of [llm.groq]).
    stt_api_model: str = "whisper-large-v3-turbo"
    # How many past question/answer pairs go to the model with each question.
    history_turns: int = 3
    # How many recent radio messages go to the model with each question.
    radio_context: int = 5
    # A recording needs at least min_voice_s of audio louder than min_voice_dbfs (20 ms
    # blocks) to be sent for transcription: silence and key bumps are dropped.
    min_voice_dbfs: float = -46.0
    min_voice_s: float = 0.3

    def __post_init__(self) -> None:
        if self.ptt_mode not in PTT_MODES:
            raise ValueError(f"ptt_mode must be one of {', '.join(PTT_MODES)}")
        if self.max_listen_s <= 0:
            raise ValueError("max_listen_s must be positive")
        if not 0 <= self.min_listen_s < self.max_listen_s:
            raise ValueError("min_listen_s must be between 0 and max_listen_s")
        if not -90 <= self.min_voice_dbfs <= 0:
            raise ValueError("min_voice_dbfs must be between -90 and 0")
        if self.min_voice_s < 0:
            raise ValueError("min_voice_s must not be negative")
        for name in ("history_turns", "radio_context"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    """One ``[llm.<name>]`` table: an OpenAI-compatible service."""

    # Model name. Empty: the provider is skipped (free models change often).
    model: str = ""
    api_key: str = ""
    # Empty: the known address for groq, gemini or ollama.
    base_url: str = ""
    # Daily request limit of the free plan, for the usage warning. 0: unknown.
    daily_requests: int = 0
    # For models that reason before answering (gpt-oss): "low", "medium" or "high".
    # Empty: not sent. Low keeps answers fast and within max_tokens.
    reasoning_effort: str = ""
    # A second model of the same provider, tried right after the first one fails or is
    # slow, before the next provider of the chain. Empty: none.
    fallback_model: str = ""
    fallback_reasoning_effort: str = ""

    def __post_init__(self) -> None:
        for effort in (self.reasoning_effort, self.fallback_reasoning_effort):
            if effort not in ("", "low", "medium", "high"):
                raise ValueError("reasoning_effort must be low, medium, high or empty")
        if self.daily_requests < 0:
            raise ValueError("daily_requests must not be negative")


@dataclass(frozen=True, slots=True)
class Provider:
    """A provider ready to use: name plus resolved settings."""

    name: str
    model: str
    base_url: str
    api_key: str = field(repr=False)
    daily_requests: int
    reasoning_effort: str = ""
    fallback: bool = False  # the second model of a provider

    @property
    def label(self) -> str:
        """For logs: the provider, and the model when it is a fallback."""
        return f"{self.name}:{self.model}" if self.fallback else self.name


@dataclass(frozen=True, slots=True)
class LLMConfig:
    # Providers tried in this order; on a limit, error or slow answer the next one.
    chain: list[str] = field(default_factory=lambda: ["groq", "gemini"])
    # A provider that does not start answering within this many seconds is skipped.
    timeout_s: float = 4.0
    # Most tokens in an answer: two short sentences need few.
    max_tokens: int = 120
    # Warn when today's requests reach this share of a provider's daily limit.
    warn_at_pct: float = 80.0
    # Where the daily usage counter is kept.
    usage_file: str = "sessions/llm_usage.json"
    groq: dict[str, Any] = field(default_factory=dict)
    gemini: dict[str, Any] = field(default_factory=dict)
    ollama: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in self.chain:
            if name not in DEFAULT_BASE_URLS:
                raise ValueError(f"chain: unknown provider {name!r}")
        if len(set(self.chain)) != len(self.chain):
            raise ValueError("chain must not list a provider twice")
        if self.timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be at least 1")
        if not 0 < self.warn_at_pct <= 100:
            raise ValueError("warn_at_pct must be between 0 and 100")


# Settings a provider has when the table does not say. Groq: its own bigger model second,
# so a rate limit on the first model (separate limits per model) does not stop the engineer.
PROVIDER_DEFAULTS: dict[str, dict[str, Any]] = {
    "groq": {"fallback_model": "openai/gpt-oss-120b", "fallback_reasoning_effort": "low"},
}


def load_providers(llm: LLMConfig, config: Config) -> tuple[list[Provider], list[str]]:
    """Providers of the chain that can be used, and why the others were skipped."""
    ready: list[Provider] = []
    skipped: list[str] = []
    for name in llm.chain:
        raw = {**PROVIDER_DEFAULTS.get(name, {}), **getattr(llm, name)}
        table = parse_section(f"llm.{name}", ProviderConfig, raw, config.path)
        if not table.model:
            skipped.append(f"{name}: no model set")
            continue
        if not table.api_key and name not in KEYLESS_PROVIDERS:
            skipped.append(f"{name}: no api_key set")
            continue
        base_url = (table.base_url or DEFAULT_BASE_URLS[name]).rstrip("/")
        ready.append(
            Provider(
                name,
                table.model,
                base_url,
                table.api_key,
                table.daily_requests,
                table.reasoning_effort,
            )
        )
        if table.fallback_model and table.fallback_model != table.model:
            ready.append(
                Provider(
                    name,
                    table.fallback_model,
                    base_url,
                    table.api_key,
                    table.daily_requests,
                    table.fallback_reasoning_effort,
                    fallback=True,
                )
            )
    return ready, skipped
