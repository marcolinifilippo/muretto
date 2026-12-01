import json
import socket
import tomllib
import urllib.error

import pytest

from muretto import cli
from muretto.setup import configfile
from muretto.setup.command import Wizard
from muretto.setup.devices import Device
from muretto.setup.keys import KeyCheckError, choose_gemini, choose_groq, list_models
from muretto.setup.priority import BELOW_NORMAL_PRIORITY_CLASS, lower_priority
from muretto.setup.probe import ProbeResult, probe_telemetry

# ----------------------------------------------------------------- config file


def test_set_value_replaces_adds_and_creates():
    text = "[a]\n# note\nx = 1  # old\n\n[b]\ny = 2\n"
    out = configfile.set_value(text, "a", "x", 5)
    assert "x = 5\n" in out and "# note" in out and "# old" not in out
    out = configfile.set_value(out, "a", "z", "c\\d")
    assert tomllib.loads(out)["a"] == {"x": 5, "z": "c\\d"}
    out = configfile.set_value(out, "new", "k", True)
    assert tomllib.loads(out)["new"] == {"k": True}
    assert tomllib.loads(out)["b"] == {"y": 2}


def test_apply_on_example_file_keeps_comments_and_validates():
    text = configfile.base_text(configfile.Path("/nonexistent/config.toml"))
    out = configfile.apply(text, {("llm.groq", "api_key"): "k", ("driver", "name"): "Marco"})
    data = tomllib.loads(out)
    assert data["llm"]["groq"]["api_key"] == "k" and data["driver"]["name"] == "Marco"
    assert data["llm"]["chain"] == ["groq", "gemini"]
    assert "# How the engineer calls you" in out


def test_apply_with_accented_name():
    out = configfile.apply("[driver]\n", {("driver", "name"): "Nicolò"})
    assert tomllib.loads(out)["driver"]["name"] == "Nicolò"


# ------------------------------------------------------------------------ keys


class _Response:
    def __init__(self, payload):
        self._data = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self._data


def test_list_models_strips_gemini_prefix():
    opener = lambda request, timeout: _Response({"data": [{"id": "models/gemini-x"}]})  # noqa: E731
    assert list_models("gemini", "k", opener) == ["gemini-x"]


@pytest.mark.parametrize(("code", "rejected"), [(401, True), (400, True), (500, False)])
def test_list_models_errors(code, rejected):
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, code, "x", {}, None)

    with pytest.raises(KeyCheckError) as info:
        list_models("groq", "k", opener)
    assert info.value.rejected is rejected


def test_list_models_unreachable():
    def opener(request, timeout):
        raise urllib.error.URLError("down")

    with pytest.raises(KeyCheckError) as info:
        list_models("groq", "k", opener)
    assert not info.value.rejected


def test_choose_models():
    both = choose_groq(["openai/gpt-oss-120b", "qwen/qwen3.8-27b", "other"])
    assert both.model == "qwen/qwen3.8-27b"
    assert (both.fallback_model, both.fallback_reasoning_effort) == ("openai/gpt-oss-120b", "low")
    assert choose_groq(["other"]).model == ""
    ids = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3-flash-lite-preview"]
    assert choose_gemini(ids).model == "gemini-2.5-flash-lite"
    assert choose_gemini(["gemini-2.5-flash"]).model == ""


# ------------------------------------------------------------------- priority


class _Kernel:
    def __init__(self, result=1):
        self.result = result
        self.calls = []

    def GetCurrentProcess(self):
        return 42

    def SetPriorityClass(self, handle, cls):
        self.calls.append((handle, cls))
        return self.result


def test_lower_priority_windows_only():
    kernel = _Kernel()
    assert lower_priority("win32", kernel) is True
    assert kernel.calls == [(42, BELOW_NORMAL_PRIORITY_CLASS)]
    assert lower_priority("darwin", kernel) is False
    assert lower_priority("win32", _Kernel(0)) is False


# ----------------------------------------------------------------------- probe


def test_probe_counts_f1_packets():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    import threading
    import time

    def send():
        time.sleep(0.2)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
            for _ in range(3):
                out.sendto((2025).to_bytes(2, "little") + b"\0" * 20, ("127.0.0.1", port))
            out.sendto(b"\x01\x00junk", ("127.0.0.1", port))

    threading.Thread(target=send).start()
    result = probe_telemetry("127.0.0.1", port, seconds=3, enough=3)
    assert result.ok and result.recognised == 3 and result.sender == "127.0.0.1"


def test_probe_times_out_and_detects_busy_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as holder:
        holder.bind(("127.0.0.1", 0))
        port = holder.getsockname()[1]
        assert probe_telemetry("127.0.0.1", port, seconds=1).port_busy
    assert probe_telemetry("127.0.0.1", port, seconds=0.6) == ProbeResult()


# ---------------------------------------------------------------------- wizard


class FakeAudio:
    def __init__(self, peaks=(-20.0,)):
        self.spoken = []
        self.peaks = list(peaks)

    def outputs(self):
        return [Device("Speakers"), Device("Cuffie G", True)]

    def inputs(self):
        return [Device("Mic Cuffie", True)]

    def speak(self, device, text, lang):
        self.spoken.append((device, text))

    def echo(self, input_device, output_device, seconds):
        return self.peaks.pop(0)


def make_wizard(tmp_path, answers, secrets, audio=None, opener=None, **kw):
    said = []
    answers = iter(answers)
    secrets = iter(secrets)
    wizard = Wizard(
        target=tmp_path / "config.toml",
        audio=audio or FakeAudio(),
        ask=lambda prompt: next(answers),
        ask_secret=lambda prompt: next(secrets),
        say=said.append,
        check_telemetry=False,
        opener=opener,
        **kw,
    )
    return wizard, said


def ok_opener(request, timeout):
    if "groq" in request.full_url:
        return _Response({"data": [{"id": "qwen/qwen3.8-27b"}, {"id": "openai/gpt-oss-120b"}]})
    return _Response({"data": [{"id": "models/gemini-2.5-flash-lite"}]})


def test_wizard_writes_a_working_config(tmp_path):
    # name, output number, heard? yes, mic number, heard? yes
    wizard, said = make_wizard(
        tmp_path, ["Marco", "2", "s", "1", "s"], ["gsk_secret", "gem_secret"], opener=ok_opener
    )
    assert wizard.run() == 0
    data = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert data["driver"]["name"] == "Marco"
    assert data["llm"]["groq"]["api_key"] == "gsk_secret"
    assert data["llm"]["groq"]["model"] == "qwen/qwen3.8-27b"
    assert data["llm"]["groq"]["fallback_model"] == "openai/gpt-oss-120b"
    assert data["llm"]["gemini"]["model"] == "gemini-2.5-flash-lite"
    assert data["audio"]["output_device"] == "Cuffie G"
    assert data["conversation"]["input_device"] == "Mic Cuffie"
    assert wizard.audio.spoken[0][0] == "Cuffie G"
    assert not any("gsk_secret" in line for line in said)
    # the result is a valid config for muretto itself
    from muretto.conversation.config import LLMConfig, load_providers
    from muretto.core.config import load_config

    config = load_config(tmp_path / "config.toml")
    assert config.driver.name == "Marco"
    providers, problems = load_providers(config.section("llm", LLMConfig), config)
    assert [p.name for p in providers] == ["groq", "groq", "gemini"] and not problems


def test_wizard_rejected_key_then_skip(tmp_path):
    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "no", {}, None)

    wizard, said = make_wizard(tmp_path, ["", "", "s", "", "s"], ["bad", "", ""], opener=opener)
    assert wizard.run() == 0
    data = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert data["llm"]["groq"]["api_key"] == ""
    assert any("rifiutata" in line for line in said)


def test_wizard_repeats_device_test_until_heard(tmp_path):
    audio = FakeAudio(peaks=[None, -10.0])
    # output pick, heard? no -> pick again, heard? yes; mic pick, heard? no, pick, yes
    wizard, _ = make_wizard(
        tmp_path, ["", "1", "n", "2", "s", "", "n", "1", "s"], ["", ""], audio=audio
    )
    assert wizard.run() == 0
    assert len(audio.spoken) == 2
    data = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert data["audio"]["output_device"] == "Cuffie G"


def test_wizard_keeps_existing_settings(tmp_path):
    (tmp_path / "config.toml").write_text(
        '[driver]\nname = "Luca"\n\n[telemetry]\nport = 20888\n', encoding="utf-8"
    )
    wizard, _ = make_wizard(tmp_path, ["", "", "s", "", "s"], ["", ""])
    assert wizard.run() == 0
    data = tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))
    assert data["driver"]["name"] == "Luca" and data["telemetry"]["port"] == 20888


@pytest.mark.parametrize(
    ("result", "text"),
    [
        (ProbeResult(5, 5, "127.0.0.1"), "Tutto a posto"),
        (ProbeResult(2, 0, "127.0.0.1"), "2025"),
        (ProbeResult(), "Nessun dato"),
        (ProbeResult(port_busy=True), "occupata"),
    ],
)
def test_wizard_telemetry_messages(tmp_path, result, text):
    wizard, said = make_wizard(tmp_path, [], [], probe=lambda *a, **k: result)
    wizard.step_telemetry("0.0.0.0", 20777)
    assert any(text in line for line in said)


# ------------------------------------------------------------------------ cli


def test_setup_is_registered():
    assert cli.build_parser().parse_args(["setup"]).func.__name__ == "cmd_setup"


def test_doctor_mentions_missing_groq_key(tmp_path, capsys):
    from muretto.core.config import Config
    from muretto.setup.doctor import check_setup

    lines = []

    class R:
        ok = info = warn = fail = lambda self, text: lines.append(text)

    check_setup(R(), Config(path=None))
    assert any("Groq key missing" in line for line in lines)
