from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from muretto.cli import main
from muretto.core.config import Config, ConfigError
from muretto.core.interfaces import AudioClip, AudioOutput
from muretto.radio import output as output_module
from muretto.radio.config import AudioConfig
from muretto.radio.output import (
    AudioDeviceError,
    LocalOutput,
    find_output_device,
    list_output_devices,
)

DEVICES = [
    {"name": "MacBook Air Microphone", "max_output_channels": 0},
    {"name": "Altoparlanti MacBook Air", "max_output_channels": 2},
    {"name": "AirPods di Filippo", "max_output_channels": 2},
    {"name": "AirPods Max", "max_output_channels": 2},
]


class FakeStream:
    def __init__(self, sd: FakeSoundDevice, **kwargs) -> None:
        self.sd = sd
        self.kwargs = kwargs
        self.aborted = False

    def __enter__(self) -> FakeStream:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def write(self, data: bytes) -> None:
        self.sd.written.append(data)
        if self.sd.on_write:
            self.sd.on_write()

    def abort(self) -> None:
        self.aborted = True


class FakeSoundDevice:
    def __init__(self, fail_open: bool = False) -> None:
        self.default = SimpleNamespace(device=(0, 1))
        self.written: list[bytes] = []
        self.streams: list[FakeStream] = []
        self.on_write = None
        self.fail_open = fail_open

    def query_devices(self):
        return DEVICES

    def RawOutputStream(self, **kwargs):  # mirrors sounddevice
        if self.fail_open:
            raise RuntimeError("device busy")
        stream = FakeStream(self, **kwargs)
        self.streams.append(stream)
        return stream


def clip(seconds: float = 1.0, rate: int = 1000) -> AudioClip:
    return AudioClip(pcm=b"\x00\x00" * int(seconds * rate), sample_rate_hz=rate)


def test_lists_only_outputs_and_marks_default() -> None:
    devices = list_output_devices(FakeSoundDevice())
    assert [(d.index, d.is_default) for d in devices] == [(1, True), (2, False), (3, False)]


def test_device_lookup() -> None:
    devices = list_output_devices(FakeSoundDevice())
    assert find_output_device("", devices) is None
    assert find_output_device("altoparlanti", devices).index == 1
    assert find_output_device("airpods max", devices).index == 3  # exact beats partial
    with pytest.raises(AudioDeviceError, match="several"):
        find_output_device("AirPods", devices)
    with pytest.raises(AudioDeviceError, match="available"):
        find_output_device("Discord", devices)


def test_play_writes_whole_clip_in_blocks() -> None:
    sd = FakeSoundDevice()
    out = LocalOutput("altoparlanti", sd=sd)
    out.play(clip(1.0))
    assert b"".join(sd.written) == clip(1.0).pcm
    assert len(sd.written) == 20  # 50 ms blocks
    assert sd.streams[0].kwargs == {
        "samplerate": 1000, "channels": 1, "dtype": "int16", "device": 1,
    }  # fmt: skip
    assert isinstance(out, AudioOutput)


def test_stop_cuts_playback_short() -> None:
    sd = FakeSoundDevice()
    out = LocalOutput(sd=sd)
    sd.on_write = lambda: len(sd.written) == 3 and out.stop()
    out.play(clip(1.0))
    assert len(sd.written) == 3
    assert sd.streams[0].aborted
    assert sd.streams[0].kwargs["device"] is None  # system default
    sd.on_write = None
    out.play(clip(0.1))  # a new clip plays again after a stop
    assert len(sd.written) == 5


def test_stop_before_play_cancels_that_clip() -> None:
    sd = FakeSoundDevice()
    out = LocalOutput(sd=sd)
    out.stop()  # arrives before the clip's thread has started
    out.play(clip(1.0))
    assert sd.written == []
    assert sd.streams == []
    out.play(clip(0.1))  # the request was used up: the next clip plays in full
    assert len(sd.written) == 2


def test_stop_during_the_last_block_does_not_cut_the_next_clip() -> None:
    sd = FakeSoundDevice()
    out = LocalOutput(sd=sd)
    sd.on_write = lambda: len(sd.written) == 2 and out.stop()  # last block of the clip
    out.play(clip(0.1))
    assert len(sd.written) == 2
    sd.on_write = None
    out.play(clip(0.1))
    assert len(sd.written) == 4


def test_stop_from_another_thread() -> None:
    sd = FakeSoundDevice()
    out = LocalOutput(sd=sd)
    started = threading.Event()
    gate = threading.Event()

    def slow_write() -> None:
        started.set()
        gate.wait(1)

    sd.on_write = slow_write
    player = threading.Thread(target=out.play, args=(clip(10.0),))
    player.start()
    started.wait(1)
    out.stop()
    gate.set()
    player.join(1)
    assert not player.is_alive()
    assert len(sd.written) < 10


def test_open_failure_is_reported() -> None:
    with pytest.raises(AudioDeviceError, match="device busy"):
        LocalOutput(sd=FakeSoundDevice(fail_open=True)).play(clip())


def test_audio_config() -> None:
    raw = {"audio": {"output_device": "AirPods"}}
    assert Config(path=None, raw=raw).section("audio", AudioConfig).output_device == "AirPods"
    assert (
        Config(path=None, raw={"audio": {"output": "discord"}}).section("audio", AudioConfig).output
        == "discord"
    )
    with pytest.raises(ConfigError):
        Config(path=None, raw={"audio": {"output": "bluetooth"}}).section("audio", AudioConfig)


def test_devices_command(monkeypatch, capsys) -> None:
    monkeypatch.setattr(output_module, "_load_sounddevice", FakeSoundDevice)
    assert main(["audio", "devices"]) == 0
    out = capsys.readouterr().out
    assert "Altoparlanti MacBook Air  (default)" in out
    assert "Microphone" not in out


def test_test_command_with_unknown_device(monkeypatch, capsys, tmp_path) -> None:
    monkeypatch.setattr(output_module, "_load_sounddevice", FakeSoundDevice)
    monkeypatch.setattr("muretto.radio.command.build_speech", lambda radio, lang: (None, None))
    missing = tmp_path / "none.toml"
    assert main(["--config", str(missing), "audio", "test", "--device", "Discord"]) == 1
    assert "no audio output called 'Discord'" in capsys.readouterr().err
