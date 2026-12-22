"""List the voices of this computer, speak with each engine, and time Piper.

Used by the "Voices" workflow to try on a real Windows machine what cannot be tried
here. Downloads Piper (about 130 MB per voice): run it with MURETTO_PIPER_DIR set.

    uv run python tools/check_voices.py [--piper]
"""

from __future__ import annotations

import argparse
import sys
import time

from muretto.radio import piper
from muretto.radio.speech import system_voice


def check_system() -> None:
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


def check_piper() -> None:
    for voice in piper.VOICES:
        started = time.perf_counter()
        seconds = piper.install(voice)
        total = time.perf_counter() - started
        slow = "SLOW" if seconds > piper.SLOW_ABOVE_S else "ok"
        print(f"piper  {voice.name}: {seconds:.2f} s a phrase ({slow}), set up in {total:.0f} s")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--piper", action="store_true", help="also download Piper and time it")
    args = parser.parse_args()
    check_system()
    if args.piper:
        check_piper()
    return 0


if __name__ == "__main__":
    sys.exit(main())
