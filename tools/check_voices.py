"""List the voices of this computer, speak with each engine, and time Piper.

Also speaks ten radio calls full of numbers (written out by ``radio/spoken.py``) with
the system voice and Piper. With a Groq key (``MURETTO_GROQ_KEY``, or ``--config``
for the one in config.toml) Whisper transcribes them and the numbers are compared.
The key is never printed.

Used by the "Voices" workflow to try on a real Windows machine what cannot be tried
here. Downloads Piper (about 130 MB per voice): run it with MURETTO_PIPER_DIR set.

    uv run python tools/check_voices.py [--piper] [--config config.toml]
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
import tomllib
from pathlib import Path

from muretto.conversation.stt import GroqWhisper, STTError
from muretto.core.interfaces import TextToSpeech
from muretto.radio import piper
from muretto.radio.speech import close_speech, system_voice
from muretto.radio.spoken import SpokenSpeech, _italian, _ordinal, speak_numbers

PHRASES = (
    "Giro in 1:20.407, primo tempo.",
    "Il suo miglior giro è 1:05.032.",
    "Ultimo giro 1:32.9.",
    "Sei a 0.4 da Leclerc. Puoi attaccare.",
    "Perdi 0.42 secondi in curva 6.",
    "Perdi 6.8 secondi rispetto al piano e rientri in P12.",
    "Usura delle gomme al 56 %, box al giro 14.",
    "Hai speso 0,71 MJ nel primo settore.",
    "Pioggia al 92% tra 30 minuti.",
    "Rientri 19ª a 2,8 s dietro Hadjar.",
)
# Number words back to digits, to compare what was said with what Whisper heard.
_WORDS = {_italian(n): str(n) for n in range(1000)}
_WORDS.update({_ordinal(n, "it", fem): str(n) for n in range(1, 31) for fem in (False, True)})


def digits_of(text: str) -> str:
    text = re.sub(r"\bun (?=decimo|centesimo|millesimo|giro|secondo|minuto)", "1 ", text.lower())
    words = re.findall(r"[^\W\d_]+|\d+", text)
    return "".join(_WORDS.get(w, w if w.isdigit() else "") for w in words)


def groq_key(config: str | None) -> str:
    if config:
        data = tomllib.loads(Path(config).read_text(encoding="utf-8"))
        return data.get("llm", {}).get("groq", {}).get("api_key", "")
    return os.environ.get("MURETTO_GROQ_KEY", "")


def check_numbers(name: str, voice: TextToSpeech, key: str) -> None:
    """Speak the ten phrases; with a key, listen again and compare the numbers."""
    speech = SpokenSpeech(voice)
    whisper = GroqWhisper(key, timeout_s=30) if key else None
    matched = 0
    for phrase in PHRASES:
        clip = speech.synthesize(phrase, "it")
        assert any(clip.pcm) and clip.duration_s > 0.5, f"no sound for {phrase!r}"
        if whisper is None:
            continue
        heard = None
        for wait_s in (30, 60, 0):
            try:
                heard = whisper.transcribe(clip, "it")
                break
            except STTError as exc:
                if "429" not in str(exc) or not wait_s:
                    print(f"listen {name}: stopped, {exc}")
                    return
                time.sleep(wait_s)  # the rate limit of the free plan
        # Whisper writes digits or words: the same figures either way count as heard.
        same = re.sub(r"\D", "", heard) == re.sub(r"\D", "", phrase) or digits_of(
            speak_numbers(heard, "it")
        ) == digits_of(speak_numbers(phrase, "it"))
        matched += same
        print(f"listen {name} {'ok ' if same else 'NO '} {phrase!r} -> {heard!r}")
        time.sleep(3)  # the free plan allows twenty requests a minute
    if whisper is None:
        print(f"numbers {name}: {len(PHRASES)} phrases spoken; no key, not transcribed")
    else:
        print(f"numbers {name}: {matched}/{len(PHRASES)} with the same numbers")


def check_system(key: str) -> None:
    voices = system_voice({}).list_voices()
    for voice in voices:
        print(f"voice  {voice.engine:7} {voice.lang}  {voice.name}")
    italian = any(v.lang == "it" for v in voices)
    lang = "it" if italian else "en"
    print(f"Italian voice installed: {italian}")
    for engine in sorted({v.engine for v in voices}):
        mine = [v for v in voices if v.engine == engine and v.lang == lang]
        if not mine:
            continue
        tts = system_voice({lang: mine[0].name})
        tts.voice_for(lang)  # listing the voices happens once, at start-up
        took = []
        for _ in range(3):
            started = time.perf_counter()
            clip = tts.synthesize(piper.TIMING_PHRASES[lang], lang)
            took.append(time.perf_counter() - started)
            assert any(clip.pcm) and clip.duration_s > 1, "no sound in the WAV"
        times = ", ".join(f"{s:.2f}" for s in took)
        print(
            f"spoke  {engine:7} {mine[0].name}: {clip.duration_s:.1f} s of audio, "
            f"{clip.sample_rate_hz} Hz, seconds per phrase: {times}"
        )
    if italian:
        check_numbers("system", system_voice({}), key)
    else:
        print("numbers system: no Italian voice here, not tried")


class _NoFallback:
    """A Piper failure must fail the check, not be hidden by the system voice."""

    def synthesize(self, text: str, lang: str):
        raise AssertionError(f"Piper did not speak {text!r}")


def check_piper(key: str) -> None:
    for voice in piper.VOICES:
        started = time.perf_counter()
        seconds = piper.install(voice)
        total = time.perf_counter() - started
        slow = "SLOW" if seconds > piper.SLOW_ABOVE_S else "ok"
        print(f"piper  {voice.name}: {seconds:.2f} s a phrase ({slow}), set up in {total:.0f} s")
        if voice.lang == "it":
            process = piper.PiperProcess(voice)
            speech = piper.PiperSpeech(process, _NoFallback())
            try:
                check_numbers(voice.name, speech, key)
            finally:
                close_speech(speech)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--piper", action="store_true", help="also download Piper and time it")
    parser.add_argument("--config", help="config.toml to read the Groq key from")
    args = parser.parse_args()
    key = groq_key(args.config)
    check_system(key)
    if args.piper:
        check_piper(key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
