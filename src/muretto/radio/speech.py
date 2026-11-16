"""Text to speech with the voices that come with the operating system.

- macOS: the ``say`` command, writing 16-bit WAV.
- Windows: SAPI through PowerShell and ``System.Speech``, writing 16-bit WAV.

Both run as separate programs, need nothing installed, and work offline. The text
always goes in through standard input, never on the command line, so nothing in a
phrase can be read as an option.
"""

from __future__ import annotations

import base64
import os
import re
import subprocess
import sys
import tempfile
import threading
import wave
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from muretto.core.interfaces import AudioClip, TextToSpeech

SAMPLE_RATE_HZ = 22050
TIMEOUT_S = 15.0

Runner = Callable[..., subprocess.CompletedProcess]


class SpeechError(Exception):
    """The voice could not be found or the synthesis program failed."""


@dataclass(frozen=True, slots=True)
class Voice:
    name: str
    lang: str  # two-letter code, "it"


def read_wav(path: Path) -> AudioClip:
    with wave.open(str(path), "rb") as handle:
        if handle.getsampwidth() != 2:
            raise SpeechError(f"{path.name}: expected 16-bit audio")
        return AudioClip(
            pcm=handle.readframes(handle.getnframes()),
            sample_rate_hz=handle.getframerate(),
            channels=handle.getnchannels(),
        )


class SystemVoice:
    """Shared logic: pick a voice per language, synthesize into a temporary WAV."""

    # Used when the configuration leaves the voice empty. Male voices, chosen by Filippo.
    DEFAULT_VOICES: ClassVar[dict[str, str]] = {}

    def __init__(self, voices: dict[str, str], runner: Runner = subprocess.run) -> None:
        self._wanted = voices  # language -> configured voice name ("" = the default)
        self._run = runner
        self._resolved: dict[str, str] = {}

    def list_voices(self) -> list[Voice]:
        raise NotImplementedError

    def _synthesize_to(self, text: str, voice: str, path: Path) -> None:
        raise NotImplementedError

    def voice_for(self, lang: str) -> str:
        if lang in self._resolved:
            return self._resolved[lang]
        available = [voice for voice in self.list_voices() if voice.lang == lang]
        wanted = self._wanted.get(lang, "")
        if not available:
            raise SpeechError(f"no system voice installed for language {lang!r}")
        if not wanted:
            # The platform's preferred voice if installed, otherwise the first one.
            preferred = self.DEFAULT_VOICES.get(lang, "")
            fallback = [v.name for v in available if preferred and _same_voice(v.name, preferred)]
            chosen = (fallback or [available[0].name])[0]
        else:
            matches = [v.name for v in available if _same_voice(v.name, wanted)]
            if not matches:
                names = ", ".join(v.name for v in available)
                raise SpeechError(f"voice {wanted!r} not found for {lang!r}; installed: {names}")
            chosen = matches[0]
        self._resolved[lang] = chosen
        return chosen

    def synthesize(self, text: str, lang: str) -> AudioClip:
        voice = self.voice_for(lang)
        with tempfile.TemporaryDirectory(prefix="muretto-") as folder:
            path = Path(folder) / "speech.wav"
            self._synthesize_to(text, voice, path)
            if not path.is_file():
                raise SpeechError("the speech program produced no audio")
            return read_wav(path)

    def _call(self, args: Sequence[str], text: str = "", env: dict[str, str] | None = None) -> str:
        try:
            done = self._run(
                list(args), input=text, capture_output=True, text=True, encoding="utf-8",
                timeout=TIMEOUT_S, check=False, env=None if env is None else os.environ | env,
            )  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SpeechError(f"{args[0]} failed: {exc}") from exc
        if done.returncode != 0:
            raise SpeechError(f"{args[0]} exited with {done.returncode}: {done.stderr.strip()}")
        return done.stdout


def _same_voice(installed: str, wanted: str) -> bool:
    """ "Eddy" matches "Eddy (Italiano (Italia))"; case does not matter."""
    installed, wanted = installed.casefold(), wanted.casefold()
    return installed == wanted or installed.split(" (")[0] == wanted


_SAY_LINE = re.compile(r"^(?P<name>.+?)\s+(?P<locale>[a-z]{2,3})[_-][A-Za-z0-9]+\s+#")


class MacSay(SystemVoice):
    DEFAULT_VOICES: ClassVar[dict[str, str]] = {"it": "Alice"}

    def list_voices(self) -> list[Voice]:
        voices = []
        for line in self._call(["say", "-v", "?"]).splitlines():
            match = _SAY_LINE.match(line)
            if match:
                voices.append(Voice(name=match["name"].strip(), lang=match["locale"]))
        return voices

    def _synthesize_to(self, text: str, voice: str, path: Path) -> None:
        self._call(
            ["say", "-v", voice, "--file-format=WAVE",
             f"--data-format=LEI16@{SAMPLE_RATE_HZ}", "-o", str(path)],
            text,
        )  # fmt: skip


# Voice name and output path in environment variables, text on stdin.
_SAPI_SPEAK = f"""
Add-Type -AssemblyName System.Speech
$in = [Console]::OpenStandardInput()
$text = (New-Object IO.StreamReader($in, [Text.Encoding]::UTF8)).ReadToEnd()
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice($env:MURETTO_VOICE)
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    {SAMPLE_RATE_HZ}, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$s.SetOutputToWaveFile($env:MURETTO_WAV, $fmt)
$s.Speak($text)
$s.Dispose()
"""

_SAPI_LIST = """
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
[Console]::OutputEncoding = [Text.Encoding]::UTF8
foreach ($v in $s.GetInstalledVoices()) {
    if ($v.Enabled) { $i = $v.VoiceInfo; "$($i.Culture.Name)`t$($i.Name)" }
}
"""


class WindowsSapi(SystemVoice):
    """Not yet tried on a real Windows machine (area 7)."""

    DEFAULT_VOICES: ClassVar[dict[str, str]] = {"it": "Microsoft Cosimo"}

    @staticmethod
    def _powershell(script: str) -> list[str]:
        # -EncodedCommand avoids every quoting problem between Python and PowerShell.
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        return ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]

    def list_voices(self) -> list[Voice]:
        voices = []
        for line in self._call(self._powershell(_SAPI_LIST)).splitlines():
            culture, _, name = line.strip().partition("\t")
            if name:
                voices.append(Voice(name=name, lang=culture.split("-")[0].lower()))
        return voices

    def _synthesize_to(self, text: str, voice: str, path: Path) -> None:
        env = {"MURETTO_VOICE": voice, "MURETTO_WAV": str(path)}
        self._call(self._powershell(_SAPI_SPEAK), text, env)


def system_voice(voices: dict[str, str], platform: str = sys.platform) -> SystemVoice:
    if platform == "darwin":
        return MacSay(voices)
    if platform == "win32":
        return WindowsSapi(voices)
    raise SpeechError(f"no system voice support for {platform!r}")


class CachedSpeech:
    """Keeps the most recent phrases already synthesized, so repeats are instant."""

    def __init__(self, inner: TextToSpeech, max_entries: int = 64) -> None:
        self._inner = inner
        self._max = max_entries
        self._clips: OrderedDict[tuple[str, str], AudioClip] = OrderedDict()
        self._lock = threading.Lock()  # synthesize runs in worker threads

    def synthesize(self, text: str, lang: str) -> AudioClip:
        key = (lang, text)
        with self._lock:
            clip = self._clips.get(key)
            if clip is not None:
                self._clips.move_to_end(key)
                return clip
        clip = self._inner.synthesize(text, lang)
        with self._lock:
            self._clips[key] = clip
            while len(self._clips) > self._max:
                self._clips.popitem(last=False)
        return clip

    def prewarm(self, phrases: Sequence[tuple[str, str]]) -> None:
        """Synthesize ``(text, lang)`` pairs ahead of time, for example at start-up."""
        for text, lang in phrases:
            self.synthesize(text, lang)
