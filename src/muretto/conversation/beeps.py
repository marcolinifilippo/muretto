"""Short confirmation tones for the talk button, in pure Python."""

from __future__ import annotations

import math
import struct

from muretto.core.interfaces import AudioClip

SAMPLE_RATE_HZ = 22050


def tone(freqs_hz: list[float], each_s: float = 0.07, gap_s: float = 0.03) -> AudioClip:
    """Tones one after the other, with a short fade to avoid clicks."""
    samples: list[int] = []
    fade = int(0.005 * SAMPLE_RATE_HZ)
    for index, freq in enumerate(freqs_hz):
        count = int(each_s * SAMPLE_RATE_HZ)
        for n in range(count):
            envelope = min(1.0, n / fade, (count - n) / fade) if fade else 1.0
            value = 0.35 * envelope * math.sin(2 * math.pi * freq * n / SAMPLE_RATE_HZ)
            samples.append(round(value * 32767))
        if index < len(freqs_hz) - 1:
            samples.extend([0] * int(gap_s * SAMPLE_RATE_HZ))
    return AudioClip(struct.pack(f"<{len(samples)}h", *samples), SAMPLE_RATE_HZ)


def start_beep() -> AudioClip:
    """Rising: the engineer is listening."""
    return tone([880.0, 1320.0])


def stop_beep() -> AudioClip:
    """Falling: listening is over."""
    return tone([1320.0, 880.0])
