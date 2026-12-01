"""Check API keys with the provider's model list, and pick the models to use."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

BASE_URLS = {
    "groq": "https://api.groq.com/openai/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
}

# Groq models in order of preference (the first is the main one, the next the fallback).
# Each is (name, reasoning_effort).
GROQ_PREFERENCE = (("qwen/qwen3.8-27b", ""), ("openai/gpt-oss-120b", "low"))
_GEMINI_SKIP = ("preview", "exp", "tts", "image", "embedding", "live", "thinking")


class KeyCheckError(Exception):
    def __init__(self, message: str, rejected: bool = False) -> None:
        super().__init__(message)
        self.rejected = rejected  # the provider answered and said no (versus unreachable)


@dataclass(frozen=True, slots=True)
class ModelChoice:
    model: str = ""
    reasoning_effort: str = ""
    fallback_model: str = ""
    fallback_reasoning_effort: str = ""


def list_models(provider: str, key: str, opener: Any = None, timeout_s: float = 8.0) -> list[str]:
    """Model ids the key can use. Raises ``KeyCheckError`` if the key does not work."""
    request = urllib.request.Request(
        f"{BASE_URLS[provider]}/models",
        headers={"Authorization": f"Bearer {key}", "User-Agent": "muretto"},
    )
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout_s) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403):
            raise KeyCheckError("la chiave e' stata rifiutata", rejected=True) from exc
        raise KeyCheckError(f"il servizio ha risposto con errore {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise KeyCheckError("non riesco a collegarmi a internet o al servizio") from exc
    except ValueError as exc:
        raise KeyCheckError("risposta del servizio non valida") from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise KeyCheckError("risposta del servizio non valida")
    ids = [str(item["id"]).removeprefix("models/") for item in data if "id" in item]
    return ids


def choose_groq(ids: list[str]) -> ModelChoice:
    available = [pref for pref in GROQ_PREFERENCE if pref[0] in ids]
    if not available:
        return ModelChoice()
    first = available[0]
    second = available[1] if len(available) > 1 else ("", "")
    return ModelChoice(first[0], first[1], second[0], second[1])


def choose_gemini(ids: list[str]) -> ModelChoice:
    candidates = sorted(
        i for i in ids if "flash-lite" in i and not any(bad in i for bad in _GEMINI_SKIP)
    )
    return ModelChoice(candidates[-1]) if candidates else ModelChoice()
