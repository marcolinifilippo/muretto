import datetime
import json
import threading
import urllib.error
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from muretto.conversation.config import Provider
from muretto.conversation.llm import ChainClient, LLMError, sentences
from muretto.conversation.usage import UsageCounter

MESSAGES = [{"role": "user", "content": "Come va?"}]


def sse(*pieces: str, usage: int | None = 42) -> list[bytes]:
    lines = [
        f"data: {json.dumps({'choices': [{'delta': {'content': p}}]})}\n".encode() for p in pieces
    ]
    if usage is not None:
        lines.append(
            f"data: {json.dumps({'choices': [], 'usage': {'total_tokens': usage}})}\n".encode()
        )
    lines.append(b"data: [DONE]\n")
    return lines


class FakeResponse:
    def __init__(self, lines, headers=None):
        self._lines = lines
        self.headers = Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.closed = False

    def __iter__(self):
        return iter(self._lines)

    def close(self):
        self.closed = True


class FakeOpener:
    """Answers per base URL: a list of lines, or an exception to raise."""

    def __init__(self, plan):
        self.plan = plan
        self.calls = []

    def __call__(self, request, timeout):
        host = request.full_url.split("/")[2]
        self.calls.append((host, json.loads(request.data), request.headers, timeout))
        result = self.plan[host]
        if isinstance(result, Exception):
            raise result
        return result


def provider(name, key="k"):
    return Provider(name, f"model-{name}", f"https://{name}.test/v1", key, 0)


def http_error(code, headers=None):
    msg = Message()
    for k, v in (headers or {}).items():
        msg[k] = v
    return urllib.error.HTTPError("u", code, "err", msg, None)


def test_streams_from_first_provider():
    opener = FakeOpener({"groq.test": FakeResponse(sse("Sei ", "P6. ", "Ottimo."))})
    client = ChainClient([provider("groq"), provider("gemini")], opener=opener)
    assert client.complete(MESSAGES, 50) == "Sei P6. Ottimo."
    _, body, headers, timeout = opener.calls[0]
    assert body["model"] == "model-groq" and body["stream"] is True
    assert body["max_tokens"] == 50
    assert headers["Authorization"] == "Bearer k"
    assert timeout == 4.0
    assert client.last_provider == "groq"


@pytest.mark.parametrize(
    "failure",
    [
        http_error(429),
        http_error(500),
        http_error(401),
        TimeoutError("slow"),
        urllib.error.URLError("no route"),
        FakeResponse([b"data: not json\n"]),
        FakeResponse(sse(usage=None)),
    ],
)
def test_falls_back_to_next_provider(failure):
    opener = FakeOpener({"groq.test": failure, "gemini.test": FakeResponse(sse("Ok."))})
    client = ChainClient([provider("groq"), provider("gemini")], opener=opener)
    chunks = list(client.stream(MESSAGES, 50))
    assert [c.provider for c in chunks] == ["gemini"]
    assert client.last_provider == "gemini"


def test_all_offline():
    opener = FakeOpener(
        {"groq.test": urllib.error.URLError("x"), "gemini.test": urllib.error.URLError("y")}
    )
    with pytest.raises(LLMError) as info:
        ChainClient([provider("groq"), provider("gemini")], opener=opener).complete(MESSAGES, 9)
    assert info.value.offline


def test_all_limited_is_not_offline():
    opener = FakeOpener({"groq.test": http_error(429), "gemini.test": urllib.error.URLError("y")})
    with pytest.raises(LLMError) as info:
        ChainClient([provider("groq"), provider("gemini")], opener=opener).complete(MESSAGES, 9)
    assert not info.value.offline
    assert "429" in str(info.value)


def test_no_providers():
    with pytest.raises(LLMError):
        ChainClient([]).complete(MESSAGES, 9)


def test_keyless_provider_sends_no_authorization():
    opener = FakeOpener({"ollama.test": FakeResponse(sse("Ok."))})
    ChainClient([provider("ollama", key="")], opener=opener).complete(MESSAGES, 9)
    assert "Authorization" not in opener.calls[0][2]


def test_usage_counts_requests_tokens_and_reported_limits(tmp_path):
    warnings = []
    usage = UsageCounter(
        tmp_path / "u.json", warn_at_pct=50, on_warning=lambda *w: warnings.append(w)
    )
    headers = {"x-ratelimit-limit-requests": "4", "x-ratelimit-remaining-requests": "2"}
    opener = FakeOpener({"groq.test": FakeResponse(sse("Ok."), headers)})
    ChainClient([provider("groq")], usage=usage, opener=opener).complete(MESSAGES, 9)
    today = usage.today()["groq"]
    assert today["requests"] == 1 and today["tokens"] == 42
    assert today["reported_limit"] == 4 and today["reported_remaining"] == 2
    assert warnings == [("groq", 2, 4)]
    # Survives a restart.
    assert UsageCounter(tmp_path / "u.json").today()["groq"]["requests"] == 1


def test_usage_rate_limit_is_counted(tmp_path):
    usage = UsageCounter(None)
    opener = FakeOpener({"groq.test": http_error(429), "gemini.test": FakeResponse(sse("Ok."))})
    ChainClient([provider("groq"), provider("gemini")], usage=usage, opener=opener).complete(
        MESSAGES, 9
    )
    assert usage.today()["groq"]["requests"] == 1
    assert usage.today()["gemini"]["requests"] == 1


def test_usage_resets_each_day():
    day = [datetime.date(2026, 11, 15)]
    usage = UsageCounter(None, daily_limits={"groq": 10}, today=lambda: day[0])
    usage.record("groq", 5)
    day[0] = datetime.date(2026, 11, 16)
    assert usage.today() == {}


def test_usage_warns_once_on_configured_limit():
    warnings = []
    usage = UsageCounter(
        None, daily_limits={"gemini": 5}, warn_at_pct=80, on_warning=lambda *w: warnings.append(w)
    )
    for _ in range(6):
        usage.record("gemini", 1)
    assert warnings == [("gemini", 4, 5)]


def test_sentences_yield_as_soon_as_complete():
    out = []
    pieces = iter(["Sei a 1", ".2 da Russ", "ell. Dietro ", "Alonso a 3 secondi."])
    gen = sentences(pieces)
    out.append(next(gen))
    assert out == ["Sei a 1.2 da Russell."]
    assert list(gen) == ["Dietro Alonso a 3 secondi."]


def test_sentences_keep_unfinished_tail():
    assert list(sentences(["Box questo giro", ""])) == ["Box questo giro"]


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers["Content-Length"])
        json.loads(self.rfile.read(length))
        if self.server.limited:
            self.send_response(429)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for line in sse("Tutto ", "a posto."):
            self.wfile.write(line)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.limited = False
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def test_real_http_stream_and_fallback(server):
    url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    local = Provider("ollama", "m", url, "", 0)
    assert ChainClient([local], timeout_s=2).complete(MESSAGES, 9) == "Tutto a posto."
    server.limited = True
    dead = Provider("groq", "m", "http://127.0.0.1:9/v1", "k", 0)
    with pytest.raises(LLMError) as info:
        ChainClient([local, dead], timeout_s=2).complete(MESSAGES, 9)
    assert "429" in str(info.value) and not info.value.offline


def test_reasoning_effort_is_sent_only_when_set():
    import dataclasses

    opener = FakeOpener(
        {"groq.test": FakeResponse(sse("Ok.")), "gemini.test": FakeResponse(sse("Ok."))}
    )
    low = dataclasses.replace(provider("groq"), reasoning_effort="low")
    ChainClient([low], opener=opener).complete(MESSAGES, 9)
    ChainClient([provider("gemini")], opener=opener).complete(MESSAGES, 9)
    assert opener.calls[0][1]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in opener.calls[1][1]
