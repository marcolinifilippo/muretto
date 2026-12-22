"""Optional neural voices with Piper, a separate program downloaded only on request.

Piper (piper-tts, GPL-3.0-or-later) is **not** part of muretto and is never imported
here: it is installed in its own virtual environment, in the user's data folder, and
run as a program that reads text on standard input and writes WAV files. Versions and
hashes are pinned in ``piper-requirements.txt`` and in :data:`VOICES`.

The program stays running, so the voice model is loaded once. If anything goes wrong
the radio speaks with the system voice instead.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from muretto.core.interfaces import AudioClip, TextToSpeech

from .speech import SpeechError, Voice, read_wav

logger = logging.getLogger(__name__)

REQUIREMENTS = Path(__file__).with_name("piper-requirements.txt")
# A commit, not "main": the files behind the hashes below never change.
VOICES_URL = (
    "https://huggingface.co/rhasspy/piper-voices/resolve/97f2183611472245675bc257b5849a85ad0e853e/"
)
# Roughly what the program and its libraries weigh to download.
PROGRAM_MB = 70
START_TIMEOUT_S = 30.0  # the first phrase also loads the model
PHRASE_TIMEOUT_S = 10.0
SLOW_ABOVE_S = 1.0
# Twelve words, like a long radio call.
TIMING_PHRASES = {
    "it": "Box questo giro, monta le gialle e tieni d'occhio le temperature dietro.",
    "en": "Box this lap, fit the mediums and keep an eye on rear temperatures.",
}


@dataclass(frozen=True, slots=True)
class PiperVoiceFile:
    name: str  # as written in config.toml
    lang: str
    path: str  # under VOICES_URL, without extension
    model_sha256: str
    config_sha256: str
    size_mb: int
    license: str


# Only voices whose recordings are public domain (CC0); see THIRD_PARTY_NOTICES.md.
VOICES: tuple[PiperVoiceFile, ...] = (
    PiperVoiceFile(
        "Piper Paola",
        "it",
        "it/it_IT/paola/medium/it_IT-paola-medium",
        "f9b8658aa8c01f8280aa88488f6e7643a639b6225a81514c40440a01f6364a20",
        "10e46e8534dd2d4051f1534ba6542f189f854454acea44a6d45ff464a83260fa",
        64,
        "CC0",
    ),
    PiperVoiceFile(
        "Piper Joe",
        "en",
        "en/en_US/joe/medium/en_US-joe-medium",
        "abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2",
        "9b91a652090ffa8a49e36569afa9acc8ead2b3a22a950e8e6ca11914f3e85d56",
        64,
        "CC0",
    ),
)


def voice_named(name: str) -> PiperVoiceFile | None:
    return next((v for v in VOICES if v.name.casefold() == name.casefold()), None)


def data_dir() -> Path:
    """Where the program and the voices live: outside the muretto folder, so updates keep them."""
    override = os.environ.get("MURETTO_PIPER_DIR")
    if override:
        return Path(override)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "muretto" / "piper"


def _python(root: Path) -> Path:
    sub = ("Scripts", "python.exe") if sys.platform == "win32" else ("bin", "python")
    return root.joinpath("venv", *sub)


def _model(root: Path, voice: PiperVoiceFile) -> Path:
    return root / "voices" / (Path(voice.path).name + ".onnx")


def installed(voice: PiperVoiceFile, root: Path | None = None) -> bool:
    root = root or data_dir()
    # The marker is written last, after the hashes and a first phrase.
    return _python(root).is_file() and _model(root, voice).with_suffix(".ok").is_file()


def installed_voices(root: Path | None = None) -> list[Voice]:
    return [Voice(v.name, v.lang, "piper") for v in VOICES if installed(v, root)]


def synthesis_seconds(voice: PiperVoiceFile, root: Path | None = None) -> float | None:
    """How long a twelve word phrase took on this computer, measured after the download."""
    try:
        text = _model(root or data_dir(), voice).with_suffix(".ok").read_text(encoding="utf-8")
        return float(json.loads(text)["seconds"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def download_size_mb(voice: PiperVoiceFile, root: Path | None = None) -> int:
    root = root or data_dir()
    return voice.size_mb + (0 if _python(root).is_file() else PROGRAM_MB)


class PiperProcess:
    """One running Piper: a line of text in, a WAV file out."""

    def __init__(
        self,
        voice: PiperVoiceFile,
        rate: float = 1.0,
        root: Path | None = None,
        command: list[str] | None = None,
    ) -> None:
        self.voice = voice
        root = root or data_dir()
        self._command = command or [str(_python(root)), "-m", "piper_tts"]
        self._args = ["-m", str(_model(root, voice)), "--length-scale", f"{1 / rate:.3f}"]
        self._proc: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._folder: tempfile.TemporaryDirectory[str] | None = None
        self._lock = threading.Lock()

    def _start(self) -> None:
        self._folder = tempfile.TemporaryDirectory(prefix="muretto-piper-")
        command = [*self._command, *self._args, "-d", self._folder.name]
        flags = 0
        if sys.platform == "win32":
            # The game runs on the same computer: it comes first.
            flags = subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW
        elif shutil.which("nice"):
            command = ["nice", "-n", "10", *command]
        self._lines = queue.Queue()
        self._proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
            env=os.environ | {"PYTHONUTF8": "1"},
        )
        threading.Thread(target=self._read, args=(self._proc, self._lines), daemon=True).start()

    @staticmethod
    def _read(proc: subprocess.Popen[str], lines: queue.Queue[str | None]) -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            lines.put(line)
        lines.put(None)

    def synthesize(self, text: str) -> AudioClip:
        with self._lock:
            try:
                timeout = PHRASE_TIMEOUT_S
                if self._proc is None or self._proc.poll() is not None:
                    self._close()
                    self._start()
                    timeout = START_TIMEOUT_S
                return self._ask(" ".join(text.split()), timeout)
            except (OSError, SpeechError, EOFError) as exc:
                self._close()
                raise SpeechError(f"Piper failed: {exc}") from exc

    def _ask(self, line: str, timeout: float) -> AudioClip:
        assert self._proc is not None and self._proc.stdin is not None and self._folder
        self._proc.stdin.write(line + "\n")
        self._proc.stdin.flush()
        deadline = time.monotonic() + timeout
        last = ""
        while True:
            try:
                said = self._lines.get(timeout=max(0.0, deadline - time.monotonic()))
            except queue.Empty:
                raise SpeechError(f"no answer within {timeout:.0f} s {last}".strip()) from None
            if said is None:
                raise SpeechError(f"the program stopped {last}".strip())
            last = said.strip()
            if "Wrote " in said:
                break
        files = sorted(Path(self._folder.name).glob("*.wav"))
        if not files:
            raise SpeechError("the program produced no audio")
        clip = read_wav(files[-1])
        for path in files:
            path.unlink(missing_ok=True)
        return clip

    def _close(self) -> None:
        if self._proc is not None:
            self._proc.kill()
            self._proc.wait()
            for stream in (self._proc.stdin, self._proc.stderr):
                if stream is not None:
                    with contextlib.suppress(OSError):
                        stream.close()
            self._proc = None
        if self._folder is not None:
            self._folder.cleanup()
            self._folder = None

    def close(self) -> None:
        with self._lock:
            self._close()


class PiperSpeech:
    """Speaks ``lang`` with Piper, everything else and every failure with ``fallback``."""

    def __init__(self, process: PiperProcess, fallback: TextToSpeech) -> None:
        self._process = process
        self._fallback = fallback
        self.lang = process.voice.lang

    def synthesize(self, text: str, lang: str) -> AudioClip:
        if lang == self.lang:
            try:
                return self._process.synthesize(text)
            except SpeechError as exc:
                logger.warning("%s: using the system voice instead", exc)
        return self._fallback.synthesize(text, lang)

    def close(self) -> None:
        self._process.close()


# --- download -----------------------------------------------------------


def find_uv() -> str | None:
    found = os.environ.get("UV") or shutil.which("uv")
    if found:
        return found
    name = "uv.exe" if sys.platform == "win32" else "uv"
    local = Path.home() / ".local" / "bin" / name
    return str(local) if local.is_file() else None


def fetch(url: str, sha256: str, target: Path) -> None:
    """Download into ``target``, which appears only if the hash is the expected one."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as out:
            while chunk := response.read(1 << 16):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != sha256:
            raise SpeechError(f"{target.name}: wrong hash, the file was thrown away")
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)


def _install_program(root: Path, run: Callable[..., subprocess.CompletedProcess]) -> None:
    uv = find_uv()
    if not uv:
        raise SpeechError("uv not found: it is the program that installs Piper")
    steps = []
    if not _python(root).is_file():
        steps.append([uv, "venv", "--python", "3.12", str(root / "venv")])
    steps.append(
        [uv, "pip", "install", "--python", str(_python(root)), "--require-hashes",
         "--only-binary", ":all:", "-r", str(REQUIREMENTS)]
    )  # fmt: skip
    for step in steps:
        done = run(step, capture_output=True, text=True, errors="replace", timeout=600, check=False)
        if done.returncode != 0:
            raise SpeechError(f"installing Piper failed: {done.stderr.strip()[-500:]}")


def install(
    voice: PiperVoiceFile,
    root: Path | None = None,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    download: Callable[[str, str, Path], None] = fetch,
    process: Callable[..., PiperProcess] = PiperProcess,
) -> float:
    """Download program and voice, try them, and return the seconds a phrase takes."""
    root = root or data_dir()
    root.mkdir(parents=True, exist_ok=True)
    marker = _model(root, voice).with_suffix(".ok")
    marker.unlink(missing_ok=True)
    try:
        _install_program(root, run)
        model = _model(root, voice)
        download(VOICES_URL + voice.path + ".onnx", voice.model_sha256, model)
        download(
            VOICES_URL + voice.path + ".onnx.json",
            voice.config_sha256,
            model.with_name(model.name + ".json"),
        )
        piper = process(voice, root=root)
        try:
            phrase = TIMING_PHRASES[voice.lang]
            piper.synthesize(phrase)  # loads the model
            started = time.perf_counter()
            piper.synthesize(phrase)
            seconds = time.perf_counter() - started
        finally:
            piper.close()
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SpeechError(f"download failed: {exc}") from exc
    marker.write_text(json.dumps({"seconds": round(seconds, 2)}), encoding="utf-8")
    logger.info("%s installed, %.2f s for a phrase", voice.name, seconds)
    return seconds
