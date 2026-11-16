"""Language model client: OpenAI-compatible chat completions with a fallback chain.

Only the standard library is used (``urllib``), streaming with server-sent
events. A provider is skipped for the next one on a rate limit, a server or
network error, a bad key, or no first token within ``timeout_s``. Once a
provider has started answering there is no switch: what arrived is kept.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from .config import Provider
from .usage import UsageCounter

log = logging.getLogger(__name__)

Opener = Callable[..., Any]


class LLMError(Exception):
    """No provider could answer. ``offline`` when none could even be reached."""

    def __init__(self, message: str, offline: bool = False) -> None:
        super().__init__(message)
        self.offline = offline


class _Skip(Exception):
    def __init__(self, reason: str, offline: bool = False) -> None:
        super().__init__(reason)
        self.offline = offline


@dataclass(frozen=True, slots=True)
class Chunk:
    """A piece of the answer and the provider that sent it."""

    text: str
    provider: str


class ChainClient:
    """``LLMClient`` over a list of providers, tried in order."""

    def __init__(
        self,
        providers: list[Provider],
        timeout_s: float = 4.0,
        usage: UsageCounter | None = None,
        opener: Opener | None = None,
    ) -> None:
        self._providers = providers
        self._timeout = timeout_s
        self._usage = usage
        self._open = opener or urllib.request.urlopen
        self.last_provider: str | None = None

    @property
    def providers(self) -> list[str]:
        return [p.name for p in self._providers]

    def complete(self, messages: list[dict[str, str]], max_tokens: int) -> str:
        return "".join(chunk.text for chunk in self.stream(messages, max_tokens)).strip()

    def stream(self, messages: list[dict[str, str]], max_tokens: int) -> Iterator[Chunk]:
        if not self._providers:
            raise LLMError("no language model configured", offline=False)
        reasons: list[str] = []
        all_offline = True
        for provider in self._providers:
            try:
                pieces = self._start(provider, messages, max_tokens)
            except _Skip as skip:
                log.warning("llm %s skipped: %s", provider.label, skip)
                reasons.append(f"{provider.label}: {skip}")
                all_offline = all_offline and skip.offline
                continue
            self.last_provider = provider.label
            for piece in pieces:
                yield Chunk(piece, provider.label)
            return
        raise LLMError("; ".join(reasons), offline=all_offline)

    def _start(
        self, provider: Provider, messages: list[dict[str, str]], max_tokens: int
    ) -> Iterator[str]:
        """Open the stream and wait for the first piece; then hand over the rest lazily."""
        body = {
            "model": provider.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.3,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if provider.reasoning_effort:
            body["reasoning_effort"] = provider.reasoning_effort
        headers = {"Content-Type": "application/json", "User-Agent": "muretto"}
        if provider.api_key:
            headers["Authorization"] = f"Bearer {provider.api_key}"
        request = urllib.request.Request(
            f"{provider.base_url}/chat/completions",
            data=json.dumps(body).encode(),
            headers=headers,
            method="POST",
        )
        try:
            response = self._open(request, timeout=self._timeout)
        except urllib.error.HTTPError as exc:
            self._record(provider, getattr(exc, "headers", None), tokens=0)
            raise _Skip(_http_reason(exc.code)) from exc
        except TimeoutError as exc:
            raise _Skip("no answer in time") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise _Skip(f"unreachable ({exc})", offline=True) from exc
        events = _events(response)
        tokens: list[int] = []
        try:
            first = _first_text(events, tokens)
        except TimeoutError as exc:
            response.close()
            raise _Skip("no answer in time") from exc
        except (OSError, ValueError) as exc:
            response.close()
            raise _Skip(f"broken answer ({exc})") from exc
        if first is None:
            response.close()
            self._record(provider, response.headers, sum(tokens))
            raise _Skip("empty answer")
        return self._rest(provider, response, events, first, tokens)

    def _rest(
        self, provider: Provider, response: Any, events: Iterator[dict], first: str, tokens: list
    ) -> Iterator[str]:
        try:
            yield first
            for event in events:
                text = _event_text(event, tokens)
                if text:
                    yield text
        except (OSError, ValueError) as exc:
            log.warning("llm %s: answer cut short: %s", provider.label, exc)
        finally:
            response.close()
            self._record(provider, response.headers, sum(tokens))

    def _record(self, provider: Provider, headers: Any, tokens: int) -> None:
        if self._usage is None:
            return
        limit = _header_int(headers, "x-ratelimit-limit-requests")
        remaining = _header_int(headers, "x-ratelimit-remaining-requests")
        self._usage.record(provider.name, tokens, limit=limit, remaining=remaining)


def _http_reason(code: int) -> str:
    if code == 429:
        return "rate limit reached (HTTP 429)"
    if code in (401, 403):
        return f"key refused (HTTP {code})"
    if code == 404:
        return "model not found (HTTP 404)"
    return f"HTTP {code}"


def _header_int(headers: Any, name: str) -> int | None:
    if headers is None:
        return None
    value = headers.get(name)
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _events(response: Iterable[bytes]) -> Iterator[dict]:
    """Server-sent events: ``data: {...}`` lines, ended by ``data: [DONE]``."""
    for raw in response:
        line = raw.decode("utf-8").strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            return
        event = json.loads(data)
        if isinstance(event, dict):
            yield event


def _event_text(event: dict, tokens: list[int]) -> str:
    usage = event.get("usage")
    if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
        tokens.append(usage["total_tokens"])
    choices = event.get("choices") or []
    if not choices:
        return ""
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    return content if isinstance(content, str) else ""


def _first_text(events: Iterator[dict], tokens: list[int]) -> str | None:
    for event in events:
        text = _event_text(event, tokens)
        if text:
            return text
    return None


_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def sentences(chunks: Iterable[str]) -> Iterator[str]:
    """Join streamed pieces and yield each sentence as soon as it is complete."""
    buffer = ""
    for chunk in chunks:
        buffer += chunk
        parts = _SENTENCE_END.split(buffer)
        for done in parts[:-1]:
            if done.strip():
                yield done.strip()
        buffer = parts[-1]
    if buffer.strip():
        yield buffer.strip()
