from __future__ import annotations

import math
from array import array

from muretto.core.interfaces import AudioClip
from muretto.radio.config import RadioConfig, build_speech
from muretto.radio.effect import RadioEffectSpeech, apply_radio_effect

RATE = 22050


def tone(freq: float, seconds: float = 0.5, level: float = 0.5, channels: int = 1) -> AudioClip:
    n = int(seconds * RATE)
    samples = (round(level * 32767 * math.sin(2 * math.pi * freq * i / RATE)) for i in range(n))
    pcm = array("h", (s for s in samples for _ in range(channels)))
    return AudioClip(pcm=pcm.tobytes(), sample_rate_hz=RATE, channels=channels)


def rms(clip: AudioClip, skip_s: float = 0.1) -> float:
    pcm = array("h")
    pcm.frombytes(clip.pcm)
    body = pcm[int(skip_s * RATE) * clip.channels :]  # past the filters' settling
    return math.sqrt(sum(s * s for s in body) / len(body)) / 32768


def test_keeps_the_voice_band_and_cuts_the_rest() -> None:
    # Same input level, no normalization on the comparison: run all three together.
    mixed = [tone(f, level=0.3) for f in (80, 1000, 8000)]
    pcm = [array("h") for _ in mixed]
    for buf, clip in zip(pcm, mixed, strict=True):
        buf.frombytes(clip.pcm)
    total = array("h", (a + b + c for a, b, c in zip(*pcm, strict=True)))
    out = apply_radio_effect(AudioClip(pcm=total.tobytes(), sample_rate_hz=RATE), beeps=False)
    spectrum = {f: _level_at(out, f) for f in (80, 1000, 8000)}
    assert spectrum[1000] > 10 * spectrum[80]
    assert spectrum[1000] > 10 * spectrum[8000]


def _level_at(clip: AudioClip, freq: float) -> float:
    """Magnitude of one frequency (a single DFT bin)."""
    pcm = array("h")
    pcm.frombytes(clip.pcm)
    body = pcm[int(0.1 * RATE) :]
    re = sum(s * math.cos(2 * math.pi * freq * i / RATE) for i, s in enumerate(body))
    im = sum(s * math.sin(2 * math.pi * freq * i / RATE) for i, s in enumerate(body))
    return math.hypot(re, im) / len(body)


def test_beeps_add_time_around_the_voice() -> None:
    clip = tone(1000, seconds=1.0)
    plain = apply_radio_effect(clip, beeps=False)
    beeped = apply_radio_effect(clip, beeps=True)
    assert plain.duration_s == clip.duration_s
    assert 0.3 < beeped.duration_s - clip.duration_s < 0.5


def test_never_clips_and_keeps_channels() -> None:
    loud = tone(1000, level=1.0, channels=2)
    out = apply_radio_effect(loud)
    pcm = array("h")
    pcm.frombytes(out.pcm)
    assert out.channels == 2
    assert max(abs(s) for s in pcm) < 32767
    assert pcm[100] == pcm[101]  # both channels carry the same radio sound


def test_silence_stays_silent() -> None:
    silence = AudioClip(pcm=bytes(2 * RATE), sample_rate_hz=RATE)
    assert rms(apply_radio_effect(silence, beeps=False)) == 0


class FixedTTS:
    def synthesize(self, text: str, lang: str) -> AudioClip:
        return tone(1000, seconds=0.2)


def test_wrapper_and_builder(monkeypatch) -> None:
    wrapped = RadioEffectSpeech(FixedTTS(), beeps=False)
    assert wrapped.synthesize("x", "it").duration_s == tone(1000, 0.2).duration_s

    class FakeVoice(FixedTTS):
        def voice_for(self, lang: str) -> str:
            return "Eddy"

    monkeypatch.setattr("muretto.radio.speech.system_voice", lambda voices: FakeVoice())
    _, plain = build_speech(RadioConfig(radio_effect=False), "it")
    _, radio = build_speech(RadioConfig(), "it")  # on by default
    assert plain.synthesize("x", "it").duration_s < radio.synthesize("x", "it").duration_s
