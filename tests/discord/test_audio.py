from __future__ import annotations

import array

import pytest

from muretto.discord.audio import to_discord_pcm


def pcm(*samples: int) -> bytes:
    return array.array("h", samples).tobytes()


def unpack(data: bytes) -> list[int]:
    out = array.array("h")
    out.frombytes(data)
    return list(out)


def test_mono_at_a_whole_ratio_is_repeated_into_both_channels() -> None:
    out = unpack(to_discord_pcm(pcm(10, 20), 24_000, 1))
    assert out == [10, 10, 10, 10, 20, 20, 20, 20]  # 2 frames -> 4 frames, left = right


def test_stereo_keeps_its_channels() -> None:
    out = unpack(to_discord_pcm(pcm(1, -1, 2, -2), 48_000, 2))
    assert out == [1, -1, 2, -2]


def test_other_rates_are_interpolated_to_the_right_length() -> None:
    one_second = pcm(*([1000] * 22_050))
    out = to_discord_pcm(one_second, 22_050, 1)
    assert len(out) == 48_000 * 4  # 1 s of 48 kHz stereo 16-bit
    assert set(unpack(out)) == {1000}


def test_empty_and_odd_lengths() -> None:
    assert to_discord_pcm(b"", 22_050, 1) == b""
    assert len(to_discord_pcm(pcm(5) + b"\x01", 24_000, 1)) == 2 * 2 * 2  # stray byte dropped


def test_more_than_two_channels_are_refused() -> None:
    with pytest.raises(ValueError, match="channels"):
        to_discord_pcm(b"\x00" * 12, 48_000, 3)
