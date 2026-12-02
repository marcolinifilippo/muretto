"""Audio conversion for Discord: any 16-bit PCM clip to 48 kHz stereo, what Opus expects."""

from __future__ import annotations

import array
import sys
from functools import lru_cache

DISCORD_RATE_HZ = 48_000
FRAME_BYTES = 3840  # 20 ms of 48 kHz stereo 16-bit: what discord.PCMAudio reads at a time


def _to_native(pcm: bytes, channels: int) -> array.array:
    samples = array.array("h")
    usable = len(pcm) - len(pcm) % (2 * channels)
    samples.frombytes(pcm[:usable])
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def _resample(samples: array.array, rate_hz: int) -> array.array:
    """Mono ``samples`` to 48 kHz. Whole ratios (24000, 16000...) are repeats, fast."""
    if rate_hz == DISCORD_RATE_HZ or not samples:
        return samples
    if DISCORD_RATE_HZ % rate_hz == 0:
        factor = DISCORD_RATE_HZ // rate_hz
        out = array.array("h", bytes(2 * len(samples) * factor))
        for offset in range(factor):
            out[offset::factor] = samples
        return out
    count = len(samples)
    out_count = int(count * DISCORD_RATE_HZ / rate_hz)
    step = rate_hz / DISCORD_RATE_HZ
    out = array.array("h", bytes(2 * out_count))
    for i in range(out_count):
        pos = i * step
        j = int(pos)
        frac = pos - j
        k = min(j + 1, count - 1)
        j = min(j, count - 1)
        out[i] = int(samples[j] + (samples[k] - samples[j]) * frac)
    return out


@lru_cache(maxsize=32)
def to_discord_pcm(pcm: bytes, rate_hz: int, channels: int) -> bytes:
    """Signed 16-bit PCM, mono or stereo at any rate, to 48 kHz stereo.

    Cached: the radio replays the same phrases, and converting is the slow part.
    """
    if channels not in (1, 2):
        raise ValueError(f"only mono and stereo clips are supported, not {channels} channels")
    samples = _to_native(pcm, channels)
    left = _resample(samples[0::channels], rate_hz)
    right = _resample(samples[1::channels], rate_hz) if channels == 2 else left
    out = array.array("h", bytes(4 * len(left)))
    out[0::2] = left
    out[1::2] = right
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()
