import pytest

from muretto.conversation import mic as micmod
from muretto.conversation.mic import LocalMic, MicError, find_input_device, list_input_devices


class FakeStream:
    hang_on_stop = False

    def __init__(self, callback, **kwargs):
        self.callback = callback
        self.kwargs = kwargs
        self.started = self.closed = False
        self.stops = 0

    def start(self):
        self.started = True

    def stop(self):
        self.stops += 1
        if self.hang_on_stop:
            import time

            time.sleep(60)

    def close(self):
        self.closed = True


class FakeDefault:
    device = (1, 0)


class FakeSD:
    default = FakeDefault()

    def __init__(self):
        self.streams: list[FakeStream] = []

    def query_devices(self):
        return [
            {"name": "Speakers", "max_input_channels": 0},
            {"name": "MacBook Air Microphone", "max_input_channels": 1},
            {"name": "AirPods Pro", "max_input_channels": 1},
        ]

    def RawInputStream(self, callback, **kwargs):
        stream = FakeStream(callback, **kwargs)
        self.streams.append(stream)
        return stream


def test_lists_only_inputs_and_marks_default():
    devices = list_input_devices(FakeSD())
    assert [d.name for d in devices] == ["MacBook Air Microphone", "AirPods Pro"]
    assert devices[0].is_default


def test_find_by_part_of_name():
    devices = list_input_devices(FakeSD())
    assert find_input_device("airpods", devices).index == 2
    assert find_input_device("", devices) is None
    with pytest.raises(MicError, match="no microphone"):
        find_input_device("usb", devices)


def test_records_16k_mono_between_start_and_stop():
    sd = FakeSD()
    mic = LocalMic("AirPods", sd=sd)
    mic.start()
    stream = sd.streams[0]
    assert stream.kwargs["samplerate"] == 16000 and stream.kwargs["channels"] == 1
    assert stream.kwargs["device"] == 2
    stream.callback(b"\x01\x00" * 160, 160, None, None)
    stream.callback(b"\x02\x00" * 160, 160, None, None)
    clip = mic.stop()
    assert not stream.closed and stream.stops == 0  # the stream stays open
    stream.callback(b"\x03\x00" * 160, 160, None, None)  # after stop: thrown away
    assert clip.sample_rate_hz == 16000
    assert clip.duration_s == pytest.approx(0.02)


def test_memory_cap(monkeypatch):
    monkeypatch.setattr(micmod, "MAX_BYTES", 100)
    sd = FakeSD()
    mic = LocalMic(sd=sd)
    mic.start()
    for _ in range(5):
        sd.streams[0].callback(b"\x00" * 40, 20, None, None)
    assert len(mic.stop().pcm) == 80


def test_stop_without_start_gives_empty_clip():
    assert LocalMic(sd=FakeSD()).stop().pcm == b""


def test_level_dbfs():
    from muretto.conversation.command import level_dbfs

    assert level_dbfs(b"") is None
    assert level_dbfs(b"\x00\x00" * 10) is None
    assert level_dbfs(b"\x00\x40") == pytest.approx(-6.0, abs=0.1)


def test_stream_is_opened_once_for_many_questions():
    sd = FakeSD()
    mic = LocalMic(sd=sd)
    for _ in range(20):
        mic.start()
        sd.streams[0].callback(b"\x01\x00" * 160, 160, None, None)
        assert mic.stop().duration_s == pytest.approx(0.01)
    assert len(sd.streams) == 1 and sd.streams[0].stops == 0
    mic.close()
    assert sd.streams[0].closed and not mic.is_open


def test_audio_before_start_is_not_kept():
    sd = FakeSD()
    mic = LocalMic(sd=sd)
    mic.open()
    sd.streams[0].callback(b"\x01\x00" * 160, 160, None, None)
    mic.start()
    assert mic.stop().pcm == b""


def test_hanging_close_gives_up(monkeypatch):
    sd = FakeSD()
    mic = LocalMic(sd=sd, timeout_s=0.2)
    mic.open()
    monkeypatch.setattr(FakeStream, "hang_on_stop", True)
    with pytest.raises(MicError, match="did not close"):
        mic.close()
    assert not mic.is_open


def test_open_failure_is_a_mic_error():
    class BrokenSD(FakeSD):
        def RawInputStream(self, callback, **kwargs):
            raise RuntimeError("device busy")

    with pytest.raises(MicError, match="device busy"):
        LocalMic(sd=BrokenSD()).start()


def test_a_late_stream_of_an_open_that_timed_out_is_closed_not_used():
    import threading

    release = threading.Event()

    class SlowSD(FakeSD):
        slow = True

        def RawInputStream(self, callback, **kwargs):
            if self.slow:
                self.slow = False
                stream = FakeStream(callback, **kwargs)
                real_start = stream.start

                def slow_start():
                    release.wait(5)
                    real_start()

                stream.start = slow_start
                self.streams.append(stream)
                return stream
            return super().RawInputStream(callback, **kwargs)

    sd = SlowSD()
    mic = LocalMic(sd=sd, timeout_s=0.1)
    with pytest.raises(MicError, match="did not open"):
        mic.open()
    mic.open()  # the second try works
    assert mic.is_open
    release.set()  # the first stream finally opens...
    import time

    deadline = time.monotonic() + 2
    while not sd.streams[0].closed and time.monotonic() < deadline:
        time.sleep(0.01)
    assert sd.streams[0].closed  # ...and is closed at once
    assert not sd.streams[1].closed
