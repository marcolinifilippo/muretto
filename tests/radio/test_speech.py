from __future__ import annotations

import base64
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from muretto.core.interfaces import AudioClip, TextToSpeech
from muretto.radio.speech import (
    CachedSpeech,
    MacSay,
    SpeechError,
    WindowsSapi,
    system_voice,
)

SAY_LIST = """\
Albert              en_US    # Hello! My name is Albert.
Alice               it_IT    # Ciao! Mi chiamo Alice.
Eddy (Italiano (Italia)) it_IT    # Ciao! Mi chiamo Eddy.
Reed (Italiano (Italia)) it_IT    # Ciao! Mi chiamo Reed.
"""


def write_wav(path: Path, frames: bytes = b"\x01\x00\x02\x00") -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(22050)
        handle.writeframes(frames)


class FakeRunner:
    """Stands in for subprocess.run: answers voice lists, writes WAVs on synthesis."""

    def __init__(self, listing: str = SAY_LIST, returncode: int = 0) -> None:
        self.listing = listing
        self.returncode = returncode
        self.calls: list[dict] = []

    def __call__(self, args, **kwargs):
        self.calls.append({"args": args, **kwargs})
        out = ""
        if "-o" in args:
            write_wav(Path(args[args.index("-o") + 1]))
        elif kwargs.get("env") and "MURETTO_WAV" in kwargs["env"]:
            write_wav(Path(kwargs["env"]["MURETTO_WAV"]))
        else:
            out = self.listing
        return subprocess.CompletedProcess(args, self.returncode, out, "boom")


def test_mac_lists_voices_with_spaces_in_names() -> None:
    voices = MacSay({}, runner=FakeRunner()).list_voices()
    assert [(v.name, v.lang) for v in voices] == [
        ("Albert", "en"), ("Alice", "it"),
        ("Eddy (Italiano (Italia))", "it"), ("Reed (Italiano (Italia))", "it"),
    ]  # fmt: skip


def test_mac_voice_by_short_name_and_text_on_stdin() -> None:
    runner = FakeRunner()
    tts = MacSay({"it": "reed"}, runner=runner)
    clip = tts.synthesize("-Box, box.", "it")
    assert clip == AudioClip(pcm=b"\x01\x00\x02\x00", sample_rate_hz=22050)
    call = runner.calls[-1]
    assert call["args"][:3] == ["say", "-v", "Reed (Italiano (Italia))"]
    assert "-Box, box." not in call["args"]  # never on the command line
    assert call["input"] == "-Box, box."
    assert isinstance(tts, TextToSpeech)


def test_empty_voice_takes_the_default_then_the_first() -> None:
    assert MacSay({"it": ""}, runner=FakeRunner()).voice_for("it") == "Alice"
    without_alice = SAY_LIST.replace("Alice", "Flo")
    assert MacSay({}, runner=FakeRunner(without_alice)).voice_for("it") == "Flo"


def test_a_voice_that_is_not_installed_gives_the_default_and_a_warning(caplog) -> None:
    tts = MacSay({"it": "Federica"}, runner=FakeRunner())
    assert tts.voice_for("it") == "Alice"
    assert tts.missing == {"it": "Federica"}
    assert "Federica" in caplog.text and "Eddy" in caplog.text  # what there is instead


def test_missing_language_and_failing_program() -> None:
    with pytest.raises(SpeechError, match="'fr'"):
        MacSay({}, runner=FakeRunner()).voice_for("fr")
    with pytest.raises(SpeechError, match="exited with 1"):
        MacSay({}, runner=FakeRunner(returncode=1)).list_voices()


def test_windows_passes_voice_and_path_outside_the_script() -> None:
    runner = FakeRunner(listing="it-IT\tMicrosoft Cosimo\nen-US\tMicrosoft David\n")
    tts = WindowsSapi({"it": "Microsoft Cosimo"}, runner=runner)
    clip = tts.synthesize("Box, box.", "it")
    assert clip.sample_rate_hz == 22050
    call = runner.calls[-1]
    assert call["args"][:4] == ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand"]
    script = base64.b64decode(call["args"][4]).decode("utf-16-le")
    assert "System.Speech" in script and "Box" not in script
    assert call["env"]["MURETTO_VOICE"] == "Microsoft Cosimo"
    assert call["input"] == "Box, box."


def test_platform_choice() -> None:
    assert isinstance(system_voice({}, platform="darwin"), MacSay)
    assert isinstance(system_voice({}, platform="win32"), WindowsSapi)
    with pytest.raises(SpeechError):
        system_voice({}, platform="linux")


class CountingTTS:
    def __init__(self) -> None:
        self.calls = 0

    def synthesize(self, text: str, lang: str) -> AudioClip:
        self.calls += 1
        return AudioClip(pcm=text.encode(), sample_rate_hz=8000)


def test_cache_reuses_and_evicts_oldest() -> None:
    inner = CountingTTS()
    cache = CachedSpeech(inner, max_entries=2)
    cache.prewarm([("Radio check.", "it"), ("Box.", "it")])
    assert cache.synthesize("Radio check.", "it").pcm == b"Radio check."
    assert inner.calls == 2
    cache.synthesize("Gomme.", "it")  # evicts "Box.", the least recently used
    cache.synthesize("Box.", "it")
    assert inner.calls == 4


@pytest.mark.skipif(sys.platform != "darwin" or not shutil.which("say"), reason="macOS only")
def test_real_mac_voice() -> None:
    clip = MacSay({"it": ""}).synthesize("Radio check.", "it")
    assert clip.sample_rate_hz == 22050
    assert 0.3 < clip.duration_s < 5
