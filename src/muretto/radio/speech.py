"""Text to speech with the voices that come with the operating system.

- macOS: the ``say`` command, writing 16-bit WAV.
- Windows: through PowerShell, both kinds of installed voices: SAPI (``System.Speech``)
  and OneCore (``Windows.Media.SpeechSynthesis``), writing 16-bit WAV.

Both run as separate programs, need nothing installed, and work offline. The text
always goes in through standard input, never on the command line, so nothing in a
phrase can be read as an option.
"""

from __future__ import annotations

import base64
import logging
import math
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

logger = logging.getLogger(__name__)

SAMPLE_RATE_HZ = 22050
TIMEOUT_S = 15.0
SAY_WORDS_PER_MINUTE = 175  # what ``say`` does without -r, roughly

Runner = Callable[..., subprocess.CompletedProcess]


class SpeechError(Exception):
    """The voice could not be found or the synthesis program failed."""


@dataclass(frozen=True, slots=True)
class Voice:
    name: str
    lang: str  # two-letter code, "it"
    engine: str = ""  # "say", "sapi", "onecore" or "piper"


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

    def __init__(
        self, voices: dict[str, str], runner: Runner = subprocess.run, rate: float = 1.0
    ) -> None:
        self._wanted = voices  # language -> configured voice name ("" = the default)
        self._run = runner
        self.rate = rate  # 1.0 is the voice's own speed
        self._resolved: dict[str, str] = {}
        self.missing: dict[str, str] = {}  # language -> configured voice that is not installed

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
        matches = [v.name for v in available if wanted and same_voice(v.name, wanted)]
        chosen = matches[0] if matches else self.default_voice(lang, available)
        if wanted and not matches:
            self.missing[lang] = wanted
            names = ", ".join(v.name for v in available)
            logger.warning(
                "Voice %r is not installed for %r, using %r; installed: %s",
                wanted, lang, chosen, names,
            )  # fmt: skip
        self._resolved[lang] = chosen
        return chosen

    def default_voice(self, lang: str, available: Sequence[Voice]) -> str:
        """The platform's preferred voice if installed, otherwise the first one."""
        preferred = self.DEFAULT_VOICES.get(lang, "")
        fallback = [v.name for v in available if preferred and same_voice(v.name, preferred)]
        return (fallback or [available[0].name])[0]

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


def same_voice(installed: str, wanted: str) -> bool:
    """ "Eddy" matches "Eddy (Italiano (Italia))", and "Microsoft Elsa" matches
    "Microsoft Elsa Desktop"; case does not matter."""
    installed, wanted = installed.casefold(), wanted.casefold()
    return wanted in (installed, installed.split(" (")[0]) or _base(installed) == _base(wanted)


def _base(name: str) -> str:
    return name.casefold().removesuffix(" desktop")


_SAY_LINE = re.compile(r"^(?P<name>.+?)\s+(?P<locale>[a-z]{2,3})[_-][A-Za-z0-9]+\s+#")


class MacSay(SystemVoice):
    DEFAULT_VOICES: ClassVar[dict[str, str]] = {"it": "Alice"}

    def list_voices(self) -> list[Voice]:
        voices = []
        for line in self._call(["say", "-v", "?"]).splitlines():
            match = _SAY_LINE.match(line)
            if match:
                voices.append(Voice(match["name"].strip(), match["locale"], "say"))
        return voices

    def _synthesize_to(self, text: str, voice: str, path: Path) -> None:
        speed = [] if self.rate == 1.0 else ["-r", str(round(SAY_WORDS_PER_MINUTE * self.rate))]
        self._call(
            ["say", "-v", voice, *speed, "--file-format=WAVE",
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
$s.Rate = [int]$env:MURETTO_RATE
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


# Windows PowerShell 5.1 and the WinRT voices: no module, no admin rights, no registry.
_ONECORE_SETUP = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.SpeechSynthesis.SpeechSynthesizer, Windows.Media.SpeechSynthesis, ContentType = WindowsRuntime]
"""  # noqa: E501 - PowerShell wants a type name in brackets on one line

_ONECORE_LIST = (
    _ONECORE_SETUP
    + """
foreach ($v in [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices) {
    "$($v.Language)`t$($v.DisplayName)"
}
"""
)

_ONECORE_SPEAK = (
    _ONECORE_SETUP
    + """
$in = [Console]::OpenStandardInput()
$text = (New-Object IO.StreamReader($in, [Text.Encoding]::UTF8)).ReadToEnd()
$asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
$s = New-Object Windows.Media.SpeechSynthesis.SpeechSynthesizer
$s.Voice = [Windows.Media.SpeechSynthesis.SpeechSynthesizer]::AllVoices |
    Where-Object { $_.DisplayName -eq $env:MURETTO_VOICE } | Select-Object -First 1
$rate = [double]::Parse($env:MURETTO_RATE, [Globalization.CultureInfo]::InvariantCulture)
if ($rate -ne 1.0) { $s.Options.SpeakingRate = $rate }
$task = $asTask.MakeGenericMethod([Windows.Media.SpeechSynthesis.SpeechSynthesisStream]).Invoke(
    $null, @($s.SynthesizeTextToStreamAsync($text)))
$null = $task.Wait(-1)
$audio = [System.IO.WindowsRuntimeStreamExtensions]::AsStreamForRead($task.Result)
$file = [IO.File]::Create($env:MURETTO_WAV)
$audio.CopyTo($file)
$file.Dispose()
$s.Dispose()
"""
)


def _sapi_rate(rate: float) -> int:
    """SAPI counts from -10 to 10, where 10 is about three times as fast."""
    return max(-10, min(10, round(10 * math.log(rate) / math.log(3))))


class WindowsSapi(SystemVoice):
    """Both kinds of Windows voices, one list: SAPI ones, then the OneCore ones it lacks."""

    DEFAULT_VOICES: ClassVar[dict[str, str]] = {"it": "Microsoft Cosimo"}

    @staticmethod
    def _powershell(script: str) -> list[str]:
        # -EncodedCommand avoids every quoting problem between Python and PowerShell.
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        return ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]

    def __init__(
        self, voices: dict[str, str], runner: Runner = subprocess.run, rate: float = 1.0
    ) -> None:
        super().__init__(voices, runner, rate)
        self._onecore: set[str] = set()  # names that only the OneCore side can speak
        self._listed: list[Voice] | None = None

    def _list(self, script: str, engine: str) -> list[Voice]:
        voices = []
        for line in self._call(self._powershell(script)).splitlines():
            culture, _, name = line.strip().partition("\t")
            if name:
                voices.append(Voice(name, culture.split("-")[0].lower(), engine))
        return voices

    def list_voices(self) -> list[Voice]:
        if self._listed is not None:
            return self._listed
        voices: list[Voice] = []
        errors: list[SpeechError] = []
        for script, engine in ((_SAPI_LIST, "sapi"), (_ONECORE_LIST, "onecore")):
            try:
                found = self._list(script, engine)
            except SpeechError as exc:
                errors.append(exc)
                logger.debug("Cannot list the %s voices: %s", engine, exc)
                continue
            known = {(v.lang, _base(v.name)) for v in voices}
            voices += [v for v in found if (v.lang, _base(v.name)) not in known]
        if len(errors) == 2:
            raise errors[0]
        self._onecore = {v.name for v in voices if v.engine == "onecore"}
        self._listed = voices
        return voices

    def _synthesize_to(self, text: str, voice: str, path: Path) -> None:
        env = {"MURETTO_VOICE": voice, "MURETTO_WAV": str(path)}
        if voice in self._onecore:
            env["MURETTO_RATE"] = f"{max(0.5, min(6.0, self.rate)):.2f}"
            self._call(self._powershell(_ONECORE_SPEAK), text, env)
        else:
            env["MURETTO_RATE"] = str(_sapi_rate(self.rate))
            self._call(self._powershell(_SAPI_SPEAK), text, env)

    def synthesize(self, text: str, lang: str) -> AudioClip:
        try:
            return super().synthesize(text, lang)
        except SpeechError as exc:
            # A OneCore voice that does not work must not leave the driver in silence.
            spare = [v for v in self.list_voices() if v.lang == lang and v.engine == "sapi"]
            if self._resolved.get(lang) not in self._onecore or not spare:
                raise
            logger.warning("%s: using %r from now on", exc, spare[0].name)
            self._resolved[lang] = spare[0].name
            return super().synthesize(text, lang)


def system_voice(
    voices: dict[str, str], platform: str = sys.platform, rate: float = 1.0
) -> SystemVoice:
    if platform == "darwin":
        return MacSay(voices, rate=rate)
    if platform == "win32":
        return WindowsSapi(voices, rate=rate)
    raise SpeechError(f"no system voice support for {platform!r}")


def close_speech(speech: object) -> None:
    """Stop whatever a speech keeps running; most keep nothing."""
    closer = getattr(speech, "close", None)
    if callable(closer):
        closer()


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

    def close(self) -> None:
        close_speech(self._inner)

    def prewarm(self, phrases: Sequence[tuple[str, str]]) -> None:
        """Synthesize ``(text, lang)`` pairs ahead of time, for example at start-up."""
        for text, lang in phrases:
            self.synthesize(text, lang)
