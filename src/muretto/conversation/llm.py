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


ToolRunner = Callable[[str, dict[str, Any]], Any]
# Tools that do the whole job: after them the model has nothing to say (the radio confirms a
# command by itself), so no further request is made and nothing is spoken.
SILENT_TOOLS = frozenset({"radio_control"})
# Rounds of tool calls before the model must answer in words. One: the model calls all the
# tools it needs together, and every further round sends the whole prompt again (Groq's free
# plan allows 8000 tokens a minute, and one question used about 7500).
MAX_TOOL_ROUNDS = 1
# A model that reasons before it answers (gpt-oss) spends its reasoning tokens out of
# max_tokens: without room for them the answer is cut in the middle of a word.
REASONING_HEADROOM = 600
# Said after the results: a model that asks for one more tool when none is offered gets an
# error from the server, or an empty answer.
ANSWER_NOW = {
    "role": "system",
    "content": "Answer now, in words, from the tool results above. No more tool calls.",
}

# A first sentence saying the data is missing, from a model that asked no tool: the
# tools are asked again, this time it has to call one before it may say so.
LACKS_DATA = re.compile(
    r"\bnon\s+(?:ho|dispongo|abbiamo|so|riesco|conosco|risulta)\b|\bnon\s+\S+\s+disponibil|"
    r"\b(?:i|we)\s+(?:do\s*n[o']?t|don't|do not)\s+have\b|\bno\s+data\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class _Call:
    """A tool call the model asked for, assembled from the pieces of the stream."""

    id: str = ""
    name: str = ""
    arguments: str = ""


@dataclass(slots=True)
class _Started:
    calls: list[_Call]
    pieces: Iterator[str]


@dataclass(frozen=True, slots=True)
class Chunk:
    """A piece of the answer and the provider that sent it."""

    text: str
    provider: str


class _Tokens(list):
    """Totals reported by one response, and how much of the prompt the provider cached."""

    cached: int = 0
    prompt: int = 0
    finish: str | None = None  # why the model stopped: "stop", "length", "tool_calls"...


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
        self.last_tools: list[str] = []  # the tools the model called for the latest answer
        self.last_tokens = 0  # tokens of the latest question, all rounds of tool calls
        self.last_prompt_tokens = 0  # of those, the prompt (all rounds)
        self.last_cached_tokens = 0  # of the prompt, what the provider took from its cache
        self.last_finish: str | None = None  # why the last response stopped ("length": cut)

    @property
    def providers(self) -> list[str]:
        return [p.name for p in self._providers]

    def complete(self, messages: list[dict[str, Any]], max_tokens: int) -> str:
        return "".join(chunk.text for chunk in self.stream(messages, max_tokens)).strip()

    def stream(
        self,
        messages: list[dict[str, Any]],
        max_tokens: int,
        tools: list[dict[str, Any]] | None = None,
        run_tool: ToolRunner | None = None,
        require_tool: bool = False,
    ) -> Iterator[Chunk]:
        """The answer in pieces. With ``tools`` the model may ask for some first: each is run
        through ``run_tool(name, args)`` and its result goes back to the model. With
        ``require_tool`` it has to call at least one before it may answer in words."""
        if not self._providers:
            raise LLMError("no language model configured", offline=False)
        reasons: list[str] = []
        all_offline = True
        self.last_tools = []
        self.last_tokens = 0
        self.last_prompt_tokens = 0
        self.last_cached_tokens = 0
        self.last_finish = None
        for provider in self._providers:
            try:
                pieces = self._answer(provider, messages, max_tokens, tools, run_tool, require_tool)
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

    def _answer(
        self,
        provider: Provider,
        messages: list[dict[str, Any]],
        max_tokens: int,
        tools: list[dict[str, Any]] | None,
        run_tool: ToolRunner | None,
        require_tool: bool = False,
    ) -> Iterator[str]:
        """Rounds of tool calls, then the text of the answer (ready for its first piece)."""
        history = list(messages)
        self.last_tools = []
        choice = "required" if require_tool and tools and run_tool else "auto"
        rounds = 0  # rounds of tool calls made
        retried = False
        again = False  # one more try after an empty or broken answer
        nudge = False  # tell it to answer: it did not, after the results
        for _ in range(MAX_TOOL_ROUNDS + 4):
            offered = tools if tools and run_tool and rounds < MAX_TOOL_ROUNDS else None
            sent = [*history, ANSWER_NOW] if nudge else history
            try:
                started = self._start(provider, sent, max_tokens, offered, choice)
            except _Skip as skip:
                if again or not str(skip).startswith(("empty answer", "broken answer")):
                    raise
                log.info("llm %s: %s, asked again", provider.label, skip)
                again, nudge = True, rounds > 0
                continue
            demanded, choice = choice == "required", "auto"
            if not started.calls:
                if offered and demanded and require_tool and not self.last_tools:
                    # Every question is about data: an answer without a tool is made up.
                    if retried:
                        raise _Skip("answered without looking at the data")
                    log.info("llm %s answered without a tool: asked again", provider.label)
                    choice, retried = "required", True
                    continue
                if offered and not self.last_tools and not retried:
                    checked = _unless_lacking(started.pieces)
                    if checked is None:
                        log.info("Model said it lacks the data without the tools: asked again")
                        choice, retried = "required", True
                        continue
                    return checked
                return started.pieces
            nudge = offered is None  # it asked for a tool that was not there to ask
            history.append(
                {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {"name": call.name, "arguments": call.arguments},
                        }
                        for call in started.calls
                    ],
                }
            )
            done: set[tuple[str, str]] = set()
            refused = False
            for call in started.calls:
                if (call.name, call.arguments) in done:  # the same call twice in one round
                    result = {"done": "already"}
                else:
                    done.add((call.name, call.arguments))
                    result = self._run(run_tool, call)
                    refused = refused or (isinstance(result, dict) and "error" in result)
                self.last_tools.append(call.name)
                history.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps(result, ensure_ascii=False, default=str),
                    }
                )
            rounds += 1
            if not refused and all(call.name in SILENT_TOOLS for call in started.calls):
                return iter(())
        raise _Skip("too many tool rounds")

    @staticmethod
    def _run(run_tool: ToolRunner | None, call: _Call) -> Any:
        try:
            args = json.loads(call.arguments) if call.arguments.strip() else {}
        except ValueError:
            return {"error": "the arguments were not valid JSON"}
        try:
            assert run_tool is not None
            return run_tool(call.name, args if isinstance(args, dict) else {})
        except Exception:
            log.exception("Tool %s failed", call.name)
            return {"error": f"the tool {call.name} failed"}

    def _start(
        self,
        provider: Provider,
        messages: list[dict[str, Any]],
        max_tokens: int,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str = "auto",
    ) -> _Started:
        """Open the stream and wait for the first piece or the tool calls; the rest is lazy."""
        body: dict[str, Any] = {
            "model": provider.model,
            "messages": messages,
            "max_tokens": max_tokens + (REASONING_HEADROOM if provider.reasoning_effort else 0),
            "temperature": 0.3,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice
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
        tokens = _Tokens()
        calls: dict[int, _Call] = {}
        try:
            first = _first_text(events, tokens, calls)
        except TimeoutError as exc:
            response.close()
            raise _Skip("no answer in time") from exc
        except (OSError, ValueError) as exc:
            response.close()
            raise _Skip(f"broken answer ({exc})") from exc
        if first is not None and _CALL_START.search(first) and not calls:
            # The model wrote its tool call as text (Qwen does, now and then): read all of
            # it and run the call, instead of letting the radio read the tags aloud.
            try:
                text = first + "".join(_event_text(event, tokens) for event in events)
            except (OSError, ValueError, TimeoutError) as exc:
                response.close()
                raise _Skip(f"broken answer ({exc})") from exc
            found = parse_text_calls(text)
            if found:
                log.info("Tool call written as text: %s", ", ".join(c.name for c in found))
                first = None
                calls = dict(enumerate(found))
            else:
                first = strip_call_text(text) or None
                if first is None:
                    response.close()
                    raise _Skip("empty answer")
                events = iter(())
        if first is None:
            response.close()
            self._record(provider, response.headers, sum(tokens), tokens.cached, tokens.prompt)
            if calls:
                return _Started([c for _, c in sorted(calls.items())], iter(()))
            raise _Skip("empty answer")
        return _Started([], _hide_call_text(self._rest(provider, response, events, first, tokens)))

    def _rest(
        self, provider: Provider, response: Any, events: Iterator[dict], first: str, tokens: _Tokens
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
            self._record(provider, response.headers, sum(tokens), tokens.cached, tokens.prompt)
            self.last_finish = tokens.finish
            if tokens.finish == "length":
                log.warning("llm %s: answer cut at max_tokens", provider.label)

    def _record(
        self, provider: Provider, headers: Any, tokens: int, cached: int = 0, prompt: int = 0
    ) -> None:
        self.last_tokens += tokens
        self.last_prompt_tokens += prompt
        self.last_cached_tokens += cached
        if self._usage is None:
            return
        limit = _header_int(headers, "x-ratelimit-limit-requests")
        remaining = _header_int(headers, "x-ratelimit-remaining-requests")
        self._usage.record(provider.name, tokens, limit=limit, remaining=remaining)


# A tool call written as text instead of structured: Qwen's
# "<tool_call><function=driver><parameter=who>Utente</parameter></function></tool_call>",
# or the same with a JSON body. It can be cut short, with no closing tags.
_CALL_START = re.compile(r"^\s*<|<tool_call|<function=")
_FUNCTION = re.compile(
    r"<function=\s*([\w.\-]+)\s*>(.*?)(?=</function>|<function=|</tool_call>|$)", re.DOTALL
)
_PARAMETER = re.compile(
    r"<parameter=\s*([\w.\-]+)\s*>(.*?)(?=</parameter>|<parameter=|</function>|</tool_call>|$)",
    re.DOTALL,
)
_TOOL_BLOCK = re.compile(r"<tool_call>(.*?)(?=</tool_call>|<tool_call>|$)", re.DOTALL)


def _value(raw: str) -> Any:
    raw = raw.strip()
    if raw[:1] in '[{"' or raw in ("true", "false", "null") or re.fullmatch(r"-?\d+(\.\d+)?", raw):
        try:
            return json.loads(raw)
        except ValueError:
            pass
    return raw


def parse_text_calls(text: str) -> list[_Call]:
    """The tool calls a model wrote as text, in order; empty when there are none."""
    calls: list[_Call] = []
    for match in _FUNCTION.finditer(text):
        args = {m.group(1): _value(m.group(2)) for m in _PARAMETER.finditer(match.group(2))}
        calls.append(_Call(f"text_{len(calls)}", match.group(1), json.dumps(args)))
    if calls:
        return calls
    for block in _TOOL_BLOCK.finditer(text):
        try:
            body = json.loads(block.group(1).strip())
        except ValueError:
            continue
        if isinstance(body, dict) and isinstance(body.get("name"), str):
            args = body.get("arguments", body.get("parameters", {}))
            if not isinstance(args, str):
                args = json.dumps(args if isinstance(args, dict) else {})
            calls.append(_Call(f"text_{len(calls)}", body["name"], args))
    return calls


def strip_call_text(text: str) -> str:
    """``text`` up to where a tool call written as text begins."""
    match = re.search(r"<(?:tool_call|function=|parameter=)", text)
    return (text[: match.start()] if match else text).strip()


def _hide_call_text(pieces: Iterator[str]) -> Iterator[str]:
    """``pieces`` without a tool call written as text: it stops at the first tag."""
    buffer = ""
    for piece in pieces:
        buffer += piece
        match = re.search(r"<(?:tool_call|function=|parameter=)", buffer)
        if match:
            if buffer[: match.start()]:
                yield buffer[: match.start()]
            for _ in pieces:  # drain: the connection is closed and counted at the end
                pass
            return
        held = buffer.rfind("<")
        if held >= 0 and len(buffer) - held < 12 and ">" not in buffer[held:]:
            if held:
                yield buffer[:held]
            buffer = buffer[held:]
        else:
            yield buffer
            buffer = ""
    if buffer:
        yield buffer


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
    error = event.get("error")
    if error:  # the server gives up in the middle of the stream
        message = error.get("message") if isinstance(error, dict) else error
        raise ValueError(str(message)[:200])
    usage = event.get("usage")
    if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
        tokens.append(usage["total_tokens"])
        if isinstance(usage.get("prompt_tokens"), int) and isinstance(tokens, _Tokens):
            tokens.prompt += usage["prompt_tokens"]
        details = usage.get("prompt_tokens_details")
        cached = details.get("cached_tokens") if isinstance(details, dict) else None
        if isinstance(cached, int) and isinstance(tokens, _Tokens):
            tokens.cached += cached
    choices = event.get("choices") or []
    if not choices:
        return ""
    finish = choices[0].get("finish_reason")
    if isinstance(finish, str) and isinstance(tokens, _Tokens):
        tokens.finish = finish
    delta = choices[0].get("delta") or {}
    content = delta.get("content")
    return content if isinstance(content, str) else ""


def _collect_calls(event: dict, calls: dict[int, _Call]) -> None:
    """Add the tool-call pieces of an event: the name arrives once, the arguments in parts."""
    choices = event.get("choices") or []
    delta = (choices[0].get("delta") or {}) if choices else {}
    for piece in delta.get("tool_calls") or []:
        if not isinstance(piece, dict):
            continue
        call = calls.setdefault(int(piece.get("index") or 0), _Call())
        call.id = piece.get("id") or call.id
        function = piece.get("function") or {}
        call.name = function.get("name") or call.name
        call.arguments += function.get("arguments") or ""


def _first_text(
    events: Iterator[dict], tokens: list[int], calls: dict[int, _Call] | None = None
) -> str | None:
    """The first piece of text, or None when the stream ends first (it may hold tool calls)."""
    for event in events:
        if calls is not None:
            _collect_calls(event, calls)
        text = _event_text(event, tokens)
        if text:
            return text
    return None


def _unless_lacking(pieces: Iterator[str]) -> Iterator[str] | None:
    """``pieces`` again, or None when its first sentence says the data is missing."""
    held: list[str] = []
    for piece in pieces:
        held.append(piece)
        if _SENTENCE_END.search("".join(held)):
            break
    if LACKS_DATA.search(_SENTENCE_END.split("".join(held))[0]):
        close = getattr(pieces, "close", None)
        if close is not None:
            close()
        return None
    return _chain(held, pieces)


def _chain(held: list[str], rest: Iterator[str]) -> Iterator[str]:
    yield from held
    yield from rest


_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
# A full stop glued to the next capital ("anteriore.Le gomme"): a model that said its
# answer twice, with nothing between the copies.
_GLUED = re.compile(r"(?<=[a-zà-ÿ0-9][.!?…])(?=[A-ZÀ-Ý][a-zà-ÿ])")
_ENDS_SENTENCE = re.compile(r"[.!?…][\"')»]*$")


def _key(sentence: str) -> str:
    return re.sub(r"\W+", " ", sentence).strip().casefold()


def sentences(chunks: Iterable[str], complete: Callable[[], bool] = lambda: True) -> Iterator[str]:
    """Join streamed pieces and yield each sentence as soon as it is complete.

    A sentence already yielded is not yielded again: some models say their answer
    twice. ``complete()`` is asked at the end: False when the model was cut at its token
    limit, and then an unfinished last sentence is dropped (half a sentence on the radio
    is worse than none)."""
    seen: set[str] = set()
    buffer = ""

    def fresh(sentence: str) -> Iterator[str]:
        for part in _GLUED.split(sentence):
            part = part.strip()
            if part and _key(part) not in seen:
                seen.add(_key(part))
                yield part

    for chunk in chunks:
        buffer += chunk
        parts = _SENTENCE_END.split(buffer)
        for done in parts[:-1]:
            yield from fresh(done)
        buffer = parts[-1]
    tail = buffer.strip()
    if not tail:
        return
    parts = [p for p in _GLUED.split(tail) if p.strip()]
    for part in parts[:-1]:
        yield from fresh(part)
    last = parts[-1].strip() if parts else ""
    if complete() or _ENDS_SENTENCE.search(last):
        yield from fresh(last)
