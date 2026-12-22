from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Awaitable, Callable

import pytest

from muretto.core.interfaces import AudioClip, AudioOutput
from muretto.discord.audio import to_discord_pcm
from muretto.discord.output import DiscordFatal, DiscordOutput


def wait_for(condition: Callable[[], bool], timeout_s: float = 3.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met in time")
        time.sleep(0.005)


def clip(ms: int = 100, rate: int = 24_000) -> AudioClip:
    return AudioClip(pcm=b"\x01\x00" * (rate * ms // 1000), sample_rate_hz=rate)


class FakeVoice:
    def __init__(self, channel_id: int, play_s: float = 0.0) -> None:
        self.channel_id = channel_id
        self.connected = True
        self.ready = True
        self.play_s = play_s
        self.played: list[bytes] = []
        self.cut_count = 0
        self.moves: list[int] = []
        self._cut = asyncio.Event()

    def is_connected(self) -> bool:
        return self.connected

    def is_ready(self) -> bool:
        return self.connected and self.ready

    rtt_s: float | None = None

    async def play(self, pcm: bytes) -> None:
        self.played.append(pcm)
        self._cut.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._cut.wait(), self.play_s)

    def cut(self) -> None:
        self.cut_count += 1
        self._cut.set()

    async def move_to(self, channel_id: int) -> None:
        self.moves.append(channel_id)
        self.channel_id = channel_id

    async def disconnect(self) -> None:
        self.connected = False


class FakeBackend:
    """Stands in for discord.py. ``user_channel`` is where the user is when it starts."""

    instances: list[FakeBackend]

    def __init__(self, user_channel: int | None = None) -> None:
        self.user_channel = user_channel
        self.callback: Callable[[int | None], Awaitable[None]] | None = None
        self.voices: list[FakeVoice] = []
        self.start_error: Exception | None = None
        self.join_errors: list[Exception] = []
        self.play_s = 0.0
        self.not_ready_joins = 0  # the first voices joined never get their encryption ready
        self.is_alive = True
        self.closed = False
        self.loop: asyncio.AbstractEventLoop | None = None

    async def start(self, on_user_channel) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.loop = asyncio.get_running_loop()
        self.callback = on_user_channel
        await on_user_channel(self.user_channel)

    def alive(self) -> bool:
        return self.is_alive

    async def join(self, channel_id: int) -> FakeVoice:
        if self.join_errors:
            raise self.join_errors.pop(0)
        voice = FakeVoice(channel_id, self.play_s)
        if self.not_ready_joins > 0:
            self.not_ready_joins -= 1
            voice.ready = False
        self.voices.append(voice)
        return voice

    async def close(self) -> None:
        self.closed = True

    def user_moves(self, channel_id: int | None) -> None:
        assert self.loop is not None and self.callback is not None
        asyncio.run_coroutine_threadsafe(self.callback(channel_id), self.loop).result(2)


class FakeLocal:
    def __init__(self) -> None:
        self.played: list[AudioClip] = []
        self.stops = 0
        self.measured = 0

    def measure_latency(self) -> float:
        self.measured += 1
        return 0.03

    def latency_s(self) -> float:
        return 0.03

    def play(self, audio: AudioClip) -> None:
        self.played.append(audio)

    def stop(self) -> None:
        self.stops += 1


@pytest.fixture
def make():
    outputs: list[DiscordOutput] = []

    def build(*backends: FakeBackend, **options) -> tuple[DiscordOutput, FakeLocal]:
        queue = list(backends)
        local = FakeLocal()
        options.setdefault("watch_s", 0.02)
        options.setdefault("retry_s", 0.02)
        options.setdefault("max_retry_s", 0.05)
        out = DiscordOutput(lambda: queue.pop(0) if len(queue) > 1 else queue[0], local, **options)
        outputs.append(out)
        out.start()
        return out, local

    yield build
    for out in outputs:
        out.close()


def test_it_is_an_audio_output(make) -> None:
    out, _ = make(FakeBackend(10))
    assert isinstance(out, AudioOutput)


def test_joins_the_channel_of_the_user_and_speaks_there(make) -> None:
    backend = FakeBackend(user_channel=10)
    out, local = make(backend)
    wait_for(lambda: backend.voices)
    assert backend.voices[0].channel_id == 10
    audio = clip()
    out.play(audio)
    assert backend.voices[0].played == [to_discord_pcm(audio.pcm, audio.sample_rate_hz, 1)]
    assert local.played == []


def test_follows_the_user_to_another_channel_and_leaves_with_them(make) -> None:
    backend = FakeBackend(user_channel=10)
    out, local = make(backend)
    wait_for(lambda: backend.voices)
    backend.user_moves(20)
    wait_for(lambda: backend.voices[0].moves == [20])
    backend.user_moves(None)
    wait_for(lambda: not backend.voices[0].connected)
    out.play(clip())  # nobody to talk to on Discord: the local output speaks
    assert len(local.played) == 1


def test_joins_when_the_user_arrives_later(make) -> None:
    backend = FakeBackend(user_channel=None)
    out, local = make(backend)
    wait_for(lambda: backend.callback is not None)
    out.play(clip())
    assert len(local.played) == 1
    backend.user_moves(30)
    wait_for(lambda: backend.voices)
    out.play(clip())
    assert len(local.played) == 1  # the second one went to Discord
    assert len(backend.voices[0].played) == 1


def test_falls_back_once_with_a_warning_and_recovers_with_a_notice(make, caplog) -> None:
    caplog.set_level(logging.INFO)
    backend = FakeBackend(user_channel=None)
    out, _local = make(backend)
    wait_for(lambda: backend.callback is not None)
    out.play(clip())
    out.play(clip())
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "local output" in warnings[0].getMessage()
    backend.user_moves(10)
    wait_for(lambda: backend.voices)
    out.play(clip())
    assert any("back" in r.getMessage() for r in caplog.records)


def test_a_failed_join_is_retried_and_meanwhile_the_local_output_speaks(make) -> None:
    backend = FakeBackend(user_channel=10)
    # Joins fail until the test lets them work: a slow machine must not get in first.
    backend.join_errors = [ConnectionError("down")] * 10_000
    out, local = make(backend)
    wait_for(lambda: len(backend.join_errors) <= 9_998)  # tried, and tried again
    out.play(clip())
    assert len(local.played) == 1
    backend.join_errors.clear()
    wait_for(lambda: backend.voices)  # the watch loop got in after the errors
    wait_for(lambda: backend.voices[0].is_ready())
    out.play(clip())
    assert len(backend.voices[0].played) == 1


def test_a_dropped_connection_is_rebuilt(make) -> None:
    backend = FakeBackend(user_channel=10)
    out, _ = make(backend)
    wait_for(lambda: backend.voices)
    backend.voices[0].connected = False
    wait_for(lambda: len(backend.voices) == 2)
    out.play(clip())
    assert len(backend.voices[1].played) == 1


def test_a_dead_gateway_gets_a_new_backend(make) -> None:
    first, second = FakeBackend(10), FakeBackend(10)
    out, _ = make(first, second)
    wait_for(lambda: first.voices)
    first.is_alive = False
    wait_for(lambda: first.closed and second.voices)
    out.play(clip())
    assert len(second.voices[0].played) == 1


def test_startup_errors_are_retried(make) -> None:
    broken, working = FakeBackend(10), FakeBackend(10)
    broken.start_error = ConnectionError("no network")
    out, local = make(broken, working)
    wait_for(lambda: working.voices)
    out.play(clip())
    assert len(working.voices[0].played) == 1 and local.played == []


def test_a_fatal_error_is_not_retried(make, caplog) -> None:
    backend = FakeBackend(10)
    backend.start_error = DiscordFatal("Discord refused the token: check [discord] token")
    out, local = make(backend)
    wait_for(lambda: any("disabled" in r.getMessage() for r in caplog.records))
    time.sleep(0.15)
    out.play(clip())
    assert len(local.played) == 1 and backend.voices == []


def test_encryption_not_ready_means_fallback_not_silence(make) -> None:
    backend = FakeBackend(10)
    out, local = make(backend, ready_timeout_s=0.1)
    wait_for(lambda: backend.voices)
    backend.voices[0].ready = False
    out.play(clip())
    assert len(local.played) == 1 and backend.voices[0].played == []


def test_a_clip_never_waits_for_the_encryption(make) -> None:
    backend = FakeBackend(10)
    out, local = make(backend)
    wait_for(lambda: backend.voices)
    voice = backend.voices[0]
    voice.ready = False
    threading.Timer(0.3, lambda: setattr(voice, "ready", True)).start()
    started = time.monotonic()
    out.play(clip())
    assert time.monotonic() - started < 0.2  # no wait at all, not even a short one
    assert len(local.played) == 1 and voice.played == []
    assert out.last_played_on == "local"


def test_a_join_that_never_gets_ready_is_retried_and_discord_comes_back(make, caplog) -> None:
    caplog.set_level(logging.INFO, logger="muretto.discord.output")
    backend = FakeBackend(10)
    backend.not_ready_joins = 2
    out, local = make(backend, ready_timeout_s=0.05, rejoin_s=0.05)
    wait_for(lambda: len(backend.voices) >= 3)  # two stuck joins, then one that works
    wait_for(lambda: "speaks there again" in caplog.text)
    out.play(clip())
    assert len(backend.voices[-1].played) == 1 and local.played == []
    assert "still not ready, joining again" in caplog.text
    assert not any(v.connected for v in backend.voices[:-1])  # the stuck ones were left


def test_a_clip_while_the_encryption_is_not_ready_goes_to_the_local_output(make) -> None:
    backend = FakeBackend(10)
    backend.not_ready_joins = 100
    out, local = make(backend, ready_timeout_s=0.05, rejoin_s=5.0)
    wait_for(lambda: backend.voices)
    out.play(clip())
    assert len(local.played) == 1


def test_stop_cuts_the_clip_in_progress(make) -> None:
    backend = FakeBackend(10)
    backend.play_s = 5.0
    out, _ = make(backend)
    wait_for(lambda: backend.voices)
    done = threading.Event()
    threading.Thread(target=lambda: (out.play(clip()), done.set())).start()
    wait_for(lambda: backend.voices[0].played)
    started = time.monotonic()
    out.stop()
    assert done.wait(2)
    assert time.monotonic() - started < 1
    assert backend.voices[0].cut_count == 1


def test_a_stop_before_play_cancels_that_clip_only(make) -> None:
    backend = FakeBackend(10)
    out, local = make(backend)
    wait_for(lambda: backend.voices)
    out.stop()
    out.play(clip())
    assert backend.voices[0].played == [] and local.played == []
    out.play(clip())  # the request was consumed
    assert len(backend.voices[0].played) == 1


def test_stop_reaches_the_local_output_only_while_it_speaks(make) -> None:
    backend = FakeBackend(None)
    out, local = make(backend)
    wait_for(lambda: backend.callback is not None)
    out.stop()  # nothing playing: must not poison the next local clip
    assert local.stops == 0


def test_close_leaves_the_channel(make) -> None:
    backend = FakeBackend(10)
    out, _ = make(backend)
    wait_for(lambda: backend.voices)
    out.close()
    assert not backend.voices[0].connected and backend.closed


def test_a_clip_that_cannot_be_converted_goes_to_the_fallback(make) -> None:
    backend = FakeBackend(10)
    out, local = make(backend)
    wait_for(lambda: backend.voices)
    five = AudioClip(pcm=b"\x00\x00" * 30, sample_rate_hz=24_000, channels=3)
    out.play(five)
    assert local.played == [five]


def test_the_delay_is_a_frame_plus_half_the_round_trip_and_the_local_one_without_discord(
    make,
) -> None:
    out, _ = make(FakeBackend(user_channel=None))
    assert out.latency_s() == 0.03  # not in a voice channel: the local output plays
    backend = FakeBackend(user_channel=10)
    out, local = make(backend)
    wait_for(lambda: backend.voices)
    assert out.latency_s() == pytest.approx(0.02)  # no round trip measured yet
    backend.voices[0].rtt_s = 0.06
    assert out.latency_s() == pytest.approx(0.05)
    assert out.measure_latency() == 0.03 and local.measured == 1


def test_it_gives_up_after_two_new_tries_says_so_once_and_stays_local(make, caplog) -> None:
    caplog.set_level(logging.INFO, logger="muretto.discord.output")
    backend = FakeBackend(10)
    backend.not_ready_joins = 100
    out, local = make(backend, ready_timeout_s=0.03, rejoin_s=0.03, max_rejoins=2)
    notices: list[str] = []
    out.on_notice = notices.append
    wait_for(lambda: notices)
    assert notices == ["discord_off"]
    joins = len(backend.voices)
    assert joins == 3  # the first join and two new tries
    time.sleep(0.3)
    assert len(backend.voices) == joins  # no more joining
    assert notices == ["discord_off"]
    assert out.status() == {"mode": "local", "state": "gave_up", "rejoins": 2}
    out.play(clip())
    assert len(local.played) == 1 and out.last_played_on == "local"
    backend.user_moves(None)
    backend.user_moves(10)  # the user leaves and comes back: still no join
    time.sleep(0.2)
    assert len(backend.voices) == joins


def test_retry_after_giving_up_joins_again_and_discord_comes_back(make) -> None:
    backend = FakeBackend(10)
    backend.not_ready_joins = 3
    out, _local = make(backend, ready_timeout_s=0.03, rejoin_s=0.03, max_rejoins=2)
    notices: list[str] = []
    out.on_notice = notices.append
    wait_for(lambda: notices)
    assert out.retry()
    wait_for(lambda: out.status()["state"] == "ready")
    assert out.status()["mode"] == "discord"
    out.play(clip())
    assert len(backend.voices[-1].played) == 1 and out.last_played_on == "discord"


def test_the_status_says_where_the_sound_goes(make) -> None:
    out, _ = make(FakeBackend(None))
    wait_for(lambda: out.status()["state"] == "not_in_channel")
    out2, _ = make(FakeBackend(10))
    wait_for(lambda: out2.status()["state"] == "ready")
    assert out2.status()["mode"] == "discord"


def test_a_countdown_of_three_beeps_with_discord_not_ready_comes_out_on_time_locally(make) -> None:
    """The 5 December bug: each beep waited 3 s for Discord, so they came 3, 6 and 9 s late."""
    backend = FakeBackend(10)
    backend.not_ready_joins = 100
    out, local = make(backend, ready_timeout_s=0.05, rejoin_s=30.0)
    wait_for(lambda: backend.voices)
    times: list[float] = []
    local.play = lambda audio: times.append(time.monotonic())  # type: ignore[method-assign]
    start = time.monotonic() + 0.05
    for index in range(3):
        due = start + index * 0.3
        time.sleep(max(0.0, due - time.monotonic()))
        out.play(clip(60))
        assert abs(times[index] - due) < 0.25  # the bug was 3 s per beep
    assert out.last_played_on == "local"
