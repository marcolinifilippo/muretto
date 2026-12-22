"""The optional Piper voices, with a stand-in for the program: nothing is downloaded."""

from __future__ import annotations

import hashlib
import subprocess
import sys

import pytest

from muretto.core.interfaces import AudioClip
from muretto.radio import piper
from muretto.radio.config import RadioConfig, build_speech
from muretto.radio.speech import SpeechError

# Behaves like ``python -m piper_tts -d DIR``: a line in, a WAV file and "Wrote" out.
FAKE = """
import sys, wave
folder = sys.argv[sys.argv.index("-d") + 1]
for number, line in enumerate(sys.stdin):
    if line.startswith("die"):
        sys.exit(3)
    with wave.open(f"{folder}/{number}.wav", "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(22050)
        out.writeframes(line.strip().encode("utf-8").ljust(64, b"."))
    print("INFO:__main__:Wrote", number, file=sys.stderr, flush=True)
"""


def process(voice=None, root=None, **kwargs) -> piper.PiperProcess:
    return piper.PiperProcess(
        voice or piper.VOICES[0], root=root, command=[sys.executable, "-c", FAKE], **kwargs
    )


class Spare:
    def synthesize(self, text: str, lang: str) -> AudioClip:
        return AudioClip(pcm=b"spare", sample_rate_hz=8000)


def test_the_program_stays_up_and_answers_line_by_line(tmp_path) -> None:
    running = process(root=tmp_path)
    try:
        first = running.synthesize("Box, box:\nè ora.")
        assert first.pcm.startswith("Box, box: è ora.".encode())  # one line, UTF-8
        pid = running._proc.pid
        assert running.synthesize("Gomme.").pcm.startswith(b"Gomme.")
        assert running._proc.pid == pid
    finally:
        running.close()


def test_when_it_fails_the_system_voice_speaks_and_it_is_started_again(tmp_path, caplog) -> None:
    speech = piper.PiperSpeech(process(root=tmp_path), Spare())
    try:
        assert speech.synthesize("die", "it").pcm == b"spare"
        assert "system voice" in caplog.text
        assert speech.synthesize("Box.", "it").pcm.startswith(b"Box.")
        assert speech.synthesize("Box.", "en").pcm == b"spare"  # not its language
    finally:
        speech.close()


def test_a_program_that_is_not_there(tmp_path) -> None:
    missing = piper.PiperProcess(piper.VOICES[0], root=tmp_path, command=[str(tmp_path / "no")])
    with pytest.raises(SpeechError):
        missing.synthesize("Box.")


def test_a_file_with_the_wrong_hash_is_thrown_away(tmp_path) -> None:
    source = tmp_path / "source"
    source.write_bytes(b"model")
    target = tmp_path / "voices" / "model.onnx"
    with pytest.raises(SpeechError, match="hash"):
        piper.fetch(source.as_uri(), "0" * 64, target)
    assert list(target.parent.iterdir()) == []
    piper.fetch(source.as_uri(), hashlib.sha256(b"model").hexdigest(), target)
    assert target.read_bytes() == b"model"


def fake_install(tmp_path, voice, fail=False):
    steps = []

    def run(step, **kwargs):
        steps.append(step)
        python = piper._python(tmp_path)
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_bytes(b"")
        return subprocess.CompletedProcess(step, 0, "", "")

    def download(url, sha256, target):
        if fail:
            raise SpeechError("wrong hash")
        assert url.startswith("https://huggingface.co/rhasspy/piper-voices/resolve/")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"model")

    seconds = piper.install(voice, root=tmp_path, run=run, download=download, process=process)
    return seconds, steps


def test_install_marks_the_voice_only_when_everything_worked(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("UV", "uv")
    voice = piper.VOICES[0]
    assert piper.download_size_mb(voice, tmp_path) == voice.size_mb + piper.PROGRAM_MB
    with pytest.raises(SpeechError):
        fake_install(tmp_path, voice, fail=True)
    assert not piper.installed(voice, tmp_path)
    seconds, steps = fake_install(tmp_path, voice)
    assert "--require-hashes" in steps[-1] and str(piper.REQUIREMENTS) in steps[-1]
    assert piper.installed(voice, tmp_path)
    assert piper.synthesis_seconds(voice, tmp_path) == round(seconds, 2)
    assert piper.download_size_mb(voice, tmp_path) == voice.size_mb
    assert [v.name for v in piper.installed_voices(tmp_path)] == [voice.name]


def test_a_piper_name_that_was_not_downloaded_means_the_system_voice(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("MURETTO_PIPER_DIR", str(tmp_path))
    asked = []

    class Voice(Spare):
        def voice_for(self, lang: str) -> str:
            asked.append(lang)
            return "Alice"

    monkeypatch.setattr("muretto.radio.speech.system_voice", lambda voices: Voice())
    _, speech = build_speech(RadioConfig(voice_it="Piper Paola", radio_effect=False), "it")
    assert asked == ["it"] and speech.synthesize("Box.", "it").pcm == b"spare"


def test_the_requirements_pin_every_package_with_a_hash() -> None:
    text = piper.REQUIREMENTS.read_text(encoding="utf-8")
    pinned = [line for line in text.splitlines() if line and not line.startswith((" ", "#"))]
    assert "piper-tts==1.9.2 \\" in pinned
    assert all("==" in line and line.endswith("\\") for line in pinned)
    assert "piper" not in (piper.REQUIREMENTS.parents[3] / "pyproject.toml").read_text()


def test_muretto_never_imports_piper() -> None:
    for path in piper.REQUIREMENTS.parents[1].rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "import piper_tts" not in source and "from piper_tts" not in source, path
