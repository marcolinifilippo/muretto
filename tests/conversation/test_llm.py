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


# --- tool calling ----------------------------------------------------------------------


def sse_call(name, arguments, call_id="call_1", split=2):
    """A stream that holds one tool call, the arguments in several pieces."""
    head = {"index": 0, "id": call_id, "function": {"name": name, "arguments": ""}}
    cut = max(1, len(arguments) // split)
    parts = [arguments[:cut], arguments[cut:]]
    events = [{"choices": [{"delta": {"tool_calls": [head]}}]}]
    for part in parts:
        piece = {"index": 0, "function": {"arguments": part}}
        events.append({"choices": [{"delta": {"tool_calls": [piece]}}]})
    events.append({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]})
    events.append({"choices": [], "usage": {"total_tokens": 100}})
    return [f"data: {json.dumps(e)}\n".encode() for e in events] + [b"data: [DONE]\n"]


class SequenceOpener:
    """One response after the other, whatever the host."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.bodies = []

    def __call__(self, request, timeout):
        self.bodies.append(json.loads(request.data))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


TOOLS = [
    {"type": "function", "function": {"name": "sectors", "description": "d", "parameters": {}}}
]


def test_a_tool_call_is_run_and_its_result_goes_back_to_the_model():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", '{"who": "Russell", "sector": 2}')),
        FakeResponse(sse("Russell fa 39.5 nel secondo settore.")),
    )
    client = ChainClient([provider("groq")], opener=opener)
    seen = []

    def run(name, args):
        seen.append((name, args))
        return {"last": 39.5}

    text = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, run))
    assert text == "Russell fa 39.5 nel secondo settore."
    assert seen == [("sectors", {"who": "Russell", "sector": 2})]
    assert client.last_tools == ["sectors"]
    first, second = opener.bodies
    assert first["tools"] == TOOLS and first["tool_choice"] == "auto"
    roles = [m["role"] for m in second["messages"]]
    assert roles == ["user", "assistant", "tool"]
    assert second["messages"][1]["tool_calls"][0]["function"]["name"] == "sectors"
    tool_message = second["messages"][2]
    assert tool_message["tool_call_id"] == "call_1"
    assert json.loads(tool_message["content"]) == {"last": 39.5}


def test_a_plain_answer_needs_no_second_request():
    opener = SequenceOpener(FakeResponse(sse("Sei P6.")))
    client = ChainClient([provider("groq")], opener=opener)
    text = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))
    assert text == "Sei P6." and len(opener.bodies) == 1 and client.last_tools == []


def test_no_tools_means_no_tools_in_the_request():
    opener = SequenceOpener(FakeResponse(sse("Ok.")))
    ChainClient([provider("groq")], opener=opener).complete(MESSAGES, 50)
    assert "tools" not in opener.bodies[0]


def test_a_tool_that_fails_gives_the_model_an_error_result():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", "{}")), FakeResponse(sse("Non ho il dato."))
    )
    client = ChainClient([provider("groq")], opener=opener)

    def run(name, args):
        raise RuntimeError("boom")

    assert "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, run)) == "Non ho il dato."
    assert "error" in json.loads(opener.bodies[1]["messages"][-1]["content"])


def test_bad_arguments_do_not_break_the_loop():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", "{not json")), FakeResponse(sse("Ripeti."))
    )
    client = ChainClient([provider("groq")], opener=opener)
    out = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))
    assert out == "Ripeti."


def test_a_model_that_never_stops_calling_tools_is_skipped():
    calls = [FakeResponse(sse_call("sectors", "{}")) for _ in range(6)]
    client = ChainClient([provider("groq")], opener=SequenceOpener(*calls))
    with pytest.raises(LLMError):
        list(client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))


def test_a_provider_that_refuses_tools_passes_to_the_next():
    opener = SequenceOpener(http_error(400), FakeResponse(sse("Dal secondo.")))
    client = ChainClient([provider("groq"), provider("gemini")], opener=opener)
    out = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))
    assert out == "Dal secondo." and client.last_provider == "gemini"


def test_a_model_that_lacks_the_data_without_asking_the_tools_is_asked_again():
    opener = SequenceOpener(
        FakeResponse(sse("Non ho questo dato.", " Mi spiace.")),
        FakeResponse(sse_call("energy", "{}")),
        FakeResponse(sse("Hai il 62 per cento di ERS.")),
    )
    client = ChainClient([provider("groq")], opener=opener)
    text = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {"ers": 62}))
    assert text == "Hai il 62 per cento di ERS."
    first, second, third = opener.bodies
    assert first["tool_choice"] == "auto" and second["tool_choice"] == "required"
    assert "tools" not in third  # the rounds are used up: it has to answer in words
    assert client.last_tools == ["energy"]


def test_lacking_the_data_after_asking_the_tools_is_left_alone():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", "{}")), FakeResponse(sse("Non ho questo dato."))
    )
    client = ChainClient([provider("groq")], opener=opener)
    text = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))
    assert text == "Non ho questo dato." and len(opener.bodies) == 2


def test_an_answer_that_does_not_lack_anything_is_not_asked_again():
    opener = SequenceOpener(FakeResponse(sse("Hai davanti Russell a 1.8.")))
    client = ChainClient([provider("groq")], opener=opener)
    text = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))
    assert text == "Hai davanti Russell a 1.8." and len(opener.bodies) == 1


def test_a_radio_command_ends_the_answer_without_another_request():
    opener = SequenceOpener(FakeResponse(sse_call("radio_control", '{"command": "mute"}')))
    client = ChainClient([provider("groq")], opener=opener)
    sent = []
    text = "".join(
        c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: sent.append(a) or {})
    )
    assert text == "" and client.last_tools == ["radio_control"]
    assert len(opener.bodies) == 1 and sent == [{"command": "mute"}]


def test_an_empty_answer_after_other_tools_is_a_failure():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", "{}")),
        FakeResponse(sse(usage=10)),
        FakeResponse(sse(usage=10)),
    )
    client = ChainClient([provider("groq")], opener=opener)
    with pytest.raises(LLMError):
        "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))


def test_tokens_of_every_round_are_counted_for_the_question():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", "{}")), FakeResponse(sse("Ok.", usage=250))
    )
    client = ChainClient([provider("groq")], opener=opener)
    "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))
    assert client.last_tokens == 350


def test_a_required_tool_is_asked_for_in_the_first_round_only():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", "{}")), FakeResponse(sse("Russell fa 39.5."))
    )
    client = ChainClient([provider("groq")], opener=opener)
    text = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}, True))
    assert text == "Russell fa 39.5."
    first, second = opener.bodies
    assert first["tool_choice"] == "required"
    assert "tools" not in second  # one round of tools: the answer does not resend them


def test_a_reasoning_model_gets_room_to_think_before_the_answer():
    plain, thinking = provider("groq"), provider("gemini")
    thinking = Provider(*(thinking.name, thinking.model, thinking.base_url, "k", 0, "low"))
    opener = SequenceOpener(FakeResponse(sse("Ok.")), FakeResponse(sse("Ok.")))
    ChainClient([plain], opener=opener).complete(MESSAGES, 120)
    ChainClient([thinking], opener=opener).complete(MESSAGES, 120)
    assert opener.bodies[0]["max_tokens"] == 120
    assert opener.bodies[1]["max_tokens"] > 120 and opener.bodies[1]["reasoning_effort"] == "low"


def test_an_answer_cut_at_the_token_limit_is_known_and_half_a_sentence_is_dropped():
    text = {"choices": [{"delta": {"content": "Spingi. Potresti consider"}}]}
    stop = {"choices": [{"delta": {}, "finish_reason": "length"}]}
    cut = [f"data: {json.dumps(e)}\n".encode() for e in (text, stop)] + [b"data: [DONE]\n"]
    client = ChainClient([provider("groq")], opener=SequenceOpener(FakeResponse(cut)))
    out = list(
        sentences(
            (c.text for c in client.stream(MESSAGES, 80)), lambda: client.last_finish != "length"
        )
    )
    assert client.last_finish == "length"
    assert out == ["Spingi."]


def test_a_sentence_said_twice_is_said_once():
    twice = "Le gomme anteriori sono usurate.Le gomme anteriori sono usurate."
    assert list(sentences([twice])) == ["Le gomme anteriori sono usurate."]
    separate = "Spingi. Spingi. Box."
    assert list(sentences(iter(separate.split(" ")[i] + " " for i in range(3)))) == [
        "Spingi.",
        "Box.",
    ]
    assert list(sentences(["Vai a 1.8 s. Poi 2.5 s."])) == ["Vai a 1.8 s.", "Poi 2.5 s."]


QWEN_CALL = (
    "<tool_call>\n<function=driver>\n<parameter=who>\nUtente\n</parameter>\n"
    "</function>\n</tool_call>"
)


def _stream_text(client, run):
    return "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, run))


@pytest.mark.parametrize(
    "pieces",
    [
        (QWEN_CALL,),
        ("<tool_call>\n<fun", "ction=driver>\n<parameter=who>Ute", "nte</parameter></function>"),
        ("<tool_call>\n<function=driver>\n<parameter=who>Utente",),  # cut short
        ('<tool_call>{"name": "driver", "arguments": {"who": "Utente"}}</tool_call>',),
        ("Controllo.\n" + QWEN_CALL,),
    ],
)
def test_a_tool_call_written_as_text_is_run_and_never_spoken(pieces):
    opener = SequenceOpener(FakeResponse(sse(*pieces)), FakeResponse(sse("Hai gomme medie.")))
    client = ChainClient([provider("qwen")], opener=opener)
    seen = []

    def run(name, args):
        seen.append((name, args))
        return {"tyre": "medium"}

    text = _stream_text(client, run)
    assert text == "Hai gomme medie."
    assert seen == [("driver", {"who": "Utente"})]
    assert client.last_tools == ["driver"]
    assert "<" not in text
    # the call goes back to the model in the structured form
    assert opener.bodies[1]["messages"][1]["tool_calls"][0]["function"]["name"] == "driver"


def test_tags_after_an_answer_are_not_spoken():
    opener = SequenceOpener(FakeResponse(sse("Sei P6. ", "<tool_call><function=driver>")))
    client = ChainClient([provider("qwen")], opener=opener)
    assert _stream_text(client, lambda n, a: {}).strip() == "Sei P6."


def test_typed_arguments_in_text_calls_are_converted():
    from muretto.conversation.llm import parse_text_calls

    (call,) = parse_text_calls(
        "<function=sectors><parameter=who>Russell</parameter><parameter=sector>2</parameter>"
    )
    assert json.loads(call.arguments) == {"who": "Russell", "sector": 2}


def test_with_a_required_tool_an_answer_without_one_is_never_taken():
    # A fallback that ignores "required" must not answer from thin air.
    opener = SequenceOpener(
        FakeResponse(sse("Una sosta sola.")), FakeResponse(sse("Una sosta sola."))
    )
    client = ChainClient([provider("groq")], opener=opener)
    with pytest.raises(LLMError, match="without looking"):
        list(client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}, True))
    assert [body["tool_choice"] for body in opener.bodies] == ["required", "required"]


def test_after_the_tools_the_model_is_told_to_answer_and_an_empty_answer_is_retried():
    opener = SequenceOpener(
        FakeResponse(sse_call("sectors", "{}")),
        FakeResponse(sse(usage=10)),  # empty, as when it wanted one more tool
        FakeResponse(sse("Russell fa 39.5.")),
    )
    client = ChainClient([provider("groq")], opener=opener)
    text = "".join(c.text for c in client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}, True))
    assert text == "Russell fa 39.5."
    assert opener.bodies[1]["messages"][-1]["role"] == "tool"
    assert "No more tool calls" in opener.bodies[2]["messages"][-1]["content"]


def test_an_error_inside_the_stream_is_the_reason_of_the_skip():
    broken = [b'data: {"error": {"message": "tool_use_failed"}}\n', b"data: [DONE]\n"]
    opener = SequenceOpener(FakeResponse(broken), FakeResponse(broken))
    client = ChainClient([provider("groq")], opener=opener)
    with pytest.raises(LLMError, match="tool_use_failed"):
        list(client.stream(MESSAGES, 80, TOOLS, lambda n, a: {}))
