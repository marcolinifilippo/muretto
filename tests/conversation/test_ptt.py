import pytest

from muretto.conversation.ptt import PushToTalk, Recording, StopReason


class Log:
    def __init__(self) -> None:
        self.starts = 0
        self.stops: list[Recording] = []

    def start(self) -> None:
        self.starts += 1

    def stop(self, rec: Recording) -> None:
        self.stops.append(rec)


def make(mode: str = "hold", max_s: float = 10.0, min_s: float = 0.3):
    log = Log()
    return PushToTalk(mode, max_s, min_s, log.start, log.stop), log


def test_hold_press_and_release():
    ptt, log = make()
    ptt.press(100.0)
    assert ptt.listening and log.starts == 1
    ptt.release(102.5)
    assert not ptt.listening
    (rec,) = log.stops
    assert rec.reason is StopReason.RELEASED
    assert rec.duration_s == pytest.approx(2.5)
    assert not rec.too_short


def test_hold_short_tap_is_too_short():
    ptt, log = make()
    ptt.press(0.0)
    ptt.release(0.1)
    assert log.stops[0].too_short


def test_repeated_press_while_holding_is_ignored():
    ptt, log = make()
    ptt.press(0.0)
    ptt.press(1.0)
    assert log.starts == 1
    ptt.release(2.0)
    assert log.stops[0].duration_s == pytest.approx(2.0)


def test_lost_release_stops_at_max_listen():
    ptt, log = make(max_s=10.0)
    ptt.press(0.0)
    ptt.tick(9.9)
    assert ptt.listening
    ptt.tick(12.0)
    (rec,) = log.stops
    assert rec.reason is StopReason.TIMEOUT
    assert rec.stopped_at == pytest.approx(10.0)


def test_late_release_after_timeout_does_not_start_or_stop():
    ptt, log = make(max_s=10.0)
    ptt.press(0.0)
    ptt.tick(10.0)
    ptt.release(20.0)
    assert log.starts == 1 and len(log.stops) == 1
    ptt.press(30.0)
    assert ptt.listening and log.starts == 2


def test_release_without_press_is_ignored():
    ptt, log = make()
    ptt.release(1.0)
    assert log.stops == [] and log.starts == 0


def test_toggle_press_twice():
    ptt, log = make("toggle")
    ptt.press(0.0)
    ptt.release(0.2)  # ignored in toggle mode
    assert ptt.listening
    ptt.press(3.0)
    (rec,) = log.stops
    assert rec.reason is StopReason.PRESSED_AGAIN
    assert rec.duration_s == pytest.approx(3.0)


def test_toggle_timeout_then_press_starts_again():
    ptt, log = make("toggle", max_s=5.0)
    ptt.press(0.0)
    ptt.tick(6.0)
    ptt.press(7.0)
    assert ptt.listening and log.starts == 2


def test_cancel_is_always_dropped():
    ptt, log = make()
    ptt.press(0.0)
    ptt.cancel(5.0)
    assert log.stops[0].reason is StopReason.CANCELLED
    assert log.stops[0].too_short
    ptt.cancel(6.0)  # nothing to cancel
    assert len(log.stops) == 1


def test_unknown_mode():
    with pytest.raises(ValueError):
        PushToTalk("push", 1, 0, lambda: None, lambda r: None)
