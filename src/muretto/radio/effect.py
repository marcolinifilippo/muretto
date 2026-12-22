"""Optional team-radio sound: narrow telephone band, a little grit, beeps.

Pure Python on 16-bit PCM (no numpy): a few tens of milliseconds for a sentence.
The filters are the biquads of Robert Bristow-Johnson's "Audio EQ Cookbook"
(formulas, no code copied).
"""

from __future__ import annotations

import math
from array import array
from collections.abc import Sequence

from muretto.core.interfaces import AudioClip, TextToSpeech
from muretto.radio.speech import close_speech

LOW_CUT_HZ = 300.0
HIGH_CUT_HZ = 3400.0
DRIVE = 2.5  # soft saturation amount; 1 is clean
OUTPUT_PEAK = 0.8  # of full scale, leaves room for the beeps
BEEP_IN = ((1400.0, 0.06), (0.0, 0.03), (1400.0, 0.06))  # (Hz, seconds); 0 Hz is a pause
BEEP_OUT = ((900.0, 0.08),)
BEEP_LEVEL = 0.25
GAP_S = 0.08  # silence between the beep and the voice


def _biquad(samples: Sequence[float], b: tuple[float, float, float],
            a: tuple[float, float]) -> list[float]:  # fmt: skip
    b0, b1, b2 = b
    a1, a2 = a
    x1 = x2 = y1 = y2 = 0.0
    out = []
    for x in samples:
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x, y1, y
        out.append(y)
    return out


def _coefficients(kind: str, cutoff_hz: float, rate_hz: int, q: float = 0.707):
    w0 = 2 * math.pi * cutoff_hz / rate_hz
    alpha = math.sin(w0) / (2 * q)
    cos_w0 = math.cos(w0)
    a0 = 1 + alpha
    if kind == "low":
        b = ((1 - cos_w0) / 2, 1 - cos_w0, (1 - cos_w0) / 2)
    else:
        b = ((1 + cos_w0) / 2, -(1 + cos_w0), (1 + cos_w0) / 2)
    return (b[0] / a0, b[1] / a0, b[2] / a0), (-2 * cos_w0 / a0, (1 - alpha) / a0)


def _tone(spec: Sequence[tuple[float, float]], rate_hz: int) -> list[float]:
    out: list[float] = []
    for freq, seconds in spec:
        n = int(seconds * rate_hz)
        ramp = max(1, int(0.004 * rate_hz))  # 4 ms fades: no clicks
        for i in range(n):
            envelope = min(1.0, i / ramp, (n - 1 - i) / ramp)
            value = math.sin(2 * math.pi * freq * i / rate_hz) if freq else 0.0
            out.append(BEEP_LEVEL * envelope * value)
    return out


def apply_radio_effect(clip: AudioClip, beeps: bool = True) -> AudioClip:
    rate, channels = clip.sample_rate_hz, clip.channels
    pcm = array("h")
    pcm.frombytes(clip.pcm)
    # Work on a mono mix: the voices are mono anyway, and radio is.
    mono = [sum(pcm[i : i + channels]) / (channels * 32768.0) for i in range(0, len(pcm), channels)]

    shaped = _biquad(mono, *_coefficients("high", LOW_CUT_HZ, rate))
    shaped = _biquad(shaped, *_coefficients("high", LOW_CUT_HZ, rate))  # steeper
    shaped = _biquad(shaped, *_coefficients("low", HIGH_CUT_HZ, rate))
    shaped = _biquad(shaped, *_coefficients("low", HIGH_CUT_HZ, rate))
    peak = max((abs(s) for s in shaped), default=0.0) or 1.0
    norm = math.tanh(DRIVE)
    voice = [OUTPUT_PEAK * math.tanh(DRIVE * s / peak) / norm for s in shaped]

    if beeps:
        gap = [0.0] * int(GAP_S * rate)
        voice = _tone(BEEP_IN, rate) + gap + voice + gap + _tone(BEEP_OUT, rate)

    out = array("h", (max(-32768, min(32767, round(s * 32767))) for s in voice))
    if channels > 1:
        out = array("h", (s for s in out for _ in range(channels)))
    return AudioClip(pcm=out.tobytes(), sample_rate_hz=rate, channels=channels)


class RadioEffectSpeech:
    """Wraps a ``TextToSpeech`` so every clip comes out with the radio sound."""

    def __init__(self, inner: TextToSpeech, beeps: bool = True) -> None:
        self._inner = inner
        self._beeps = beeps

    def synthesize(self, text: str, lang: str) -> AudioClip:
        return apply_radio_effect(self._inner.synthesize(text, lang), self._beeps)

    def close(self) -> None:
        close_speech(self._inner)
