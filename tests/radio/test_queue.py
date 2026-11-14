from __future__ import annotations

import pytest

from muretto.core.config import Config, ConfigError
from muretto.core.testing import SAMPLE_TIMESTAMP, fake_engineer_events
from muretto.core.types import MessageSource, Priority, RadioMessage
from muretto.radio.config import RadioConfig
from muretto.radio.queue import MessageQueue, PushResult


class Clock:
    def __init__(self, now: float = SAMPLE_TIMESTAMP) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def msg(text: str, priority: Priority = Priority.NORMAL, valid_for_s: float = 30.0,
        interrupts: bool = False) -> RadioMessage:  # fmt: skip
    return RadioMessage(text=text, lang="it", priority=priority, valid_for_s=valid_for_s,
                        source=MessageSource.RULE, interrupts=interrupts)  # fmt: skip


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def queue(clock: Clock) -> MessageQueue:
    return MessageQueue(RadioConfig(verbosity="full"), clock=clock)


def test_most_urgent_first_then_arrival_order(queue: MessageQueue) -> None:
    queue.push(msg("low", Priority.LOW))
    queue.push(msg("normal 1"))
    queue.push(msg("critical", Priority.CRITICAL))
    queue.push(msg("normal 2"))
    order = [queue.pop().message.text for _ in range(4)]
    assert order == ["critical", "normal 1", "normal 2", "low"]
    assert queue.pop() is None


def test_expired_messages_are_dropped(queue: MessageQueue, clock: Clock) -> None:
    queue.push(msg("short", valid_for_s=5))
    queue.push(msg("long", valid_for_s=50))
    clock.now += 10
    assert queue.peek_priority() is Priority.NORMAL
    assert queue.pop().message.text == "long"
    assert queue.pop() is None


def test_validity_counts_from_creation_time(queue: MessageQueue, clock: Clock) -> None:
    result = queue.push(msg("old", valid_for_s=5), created_at=clock.now - 6)
    assert result is PushResult.EXPIRED
    assert len(queue) == 0


def test_message_can_expire_during_synthesis(queue: MessageQueue, clock: Clock) -> None:
    queue.push(msg("gap", valid_for_s=2))
    item = queue.pop()
    assert not queue.is_expired(item)
    clock.now += 2.5  # synthesis was slow
    assert queue.is_expired(item)


def test_critical_interrupts_only_while_speaking(queue: MessageQueue) -> None:
    sc = msg("safety car", Priority.CRITICAL, interrupts=True)
    assert queue.push(sc) is PushResult.QUEUED  # nothing playing yet
    queue.pop()
    queue.push(msg("tyres"))
    queue.start(queue.pop())
    assert queue.push(msg("red flag", Priority.CRITICAL, interrupts=True)) is PushResult.INTERRUPT
    interrupted = queue.finish()
    assert interrupted.message.text == "tyres"
    assert queue.pop().message.text == "red flag"
    assert queue.pop() is None  # the interrupted message is not resumed


def test_critical_without_interrupt_flag_waits(queue: MessageQueue) -> None:
    queue.push(msg("tyres"))
    queue.start(queue.pop())
    assert queue.push(msg("pit now", Priority.CRITICAL)) is PushResult.QUEUED


def test_same_key_not_repeated_within_window(queue: MessageQueue, clock: Clock) -> None:
    queue.push(msg("Russell a 1.4"), dedupe_key="gap.ahead")
    queue.start(queue.pop())
    queue.finish()
    clock.now += 30
    assert queue.push(msg("Russell a 1.2"), dedupe_key="gap.ahead") is PushResult.DUPLICATE
    clock.now += 31
    assert queue.push(msg("Russell a 0.9"), dedupe_key="gap.ahead") is PushResult.QUEUED


def test_waiting_duplicate_is_replaced_by_fresher_one(queue: MessageQueue) -> None:
    queue.push(msg("usura 62"), dedupe_key="tyre.wear")
    assert queue.push(msg("usura 62.5"), dedupe_key="tyre.wear") is PushResult.REPLACED
    assert len(queue) == 1
    assert queue.pop().message.text == "usura 62.5"


def test_text_is_the_key_by_default(queue: MessageQueue) -> None:
    queue.push(msg("Radio check."))
    queue.start(queue.pop())
    assert queue.push(msg("Radio check.")) is PushResult.DUPLICATE
    assert queue.push(msg("Altro.")) is PushResult.QUEUED


@pytest.mark.parametrize(
    ("verbosity", "spoken"),
    [
        ("essential", {Priority.CRITICAL, Priority.HIGH}),
        ("normal", {Priority.CRITICAL, Priority.HIGH, Priority.NORMAL}),
        ("full", set(Priority)),
    ],
)
def test_verbosity_filters_by_priority(clock: Clock, verbosity: str, spoken: set) -> None:
    queue = MessageQueue(RadioConfig(verbosity=verbosity), clock=clock)
    for priority in Priority:
        result = queue.push(msg(priority.name, priority))
        assert (result is PushResult.QUEUED) == (priority in spoken)


def test_full_queue_drops_least_urgent_oldest(clock: Clock) -> None:
    queue = MessageQueue(RadioConfig(verbosity="full", max_queued=3), clock=clock)
    queue.push(msg("low old", Priority.LOW))
    queue.push(msg("low new", Priority.LOW))
    queue.push(msg("high", Priority.HIGH))
    queue.push(msg("normal"))
    texts = [queue.pop().message.text for _ in range(3)]
    assert texts == ["high", "normal", "low new"]


def test_fake_engineer_events_flow(clock: Clock) -> None:
    queue = MessageQueue(RadioConfig(), clock=clock)
    results = []
    for event in fake_engineer_events():
        clock.now = event.timestamp
        text = f"{event.type} {dict(event.data)}"
        message = RadioMessage(text=text, lang="it", priority=event.priority,
                               valid_for_s=event.valid_for_s, source=MessageSource.RULE,
                               interrupts=event.priority is Priority.CRITICAL)  # fmt: skip
        results.append(queue.push(message, dedupe_key=event.dedupe_key,
                                  created_at=event.timestamp))  # fmt: skip
    # LOW is filtered at "normal"; the second tyre event replaces the first.
    assert results[0] is PushResult.FILTERED
    assert results[2] is PushResult.REPLACED
    clock.now = SAMPLE_TIMESTAMP + 200
    # The tyre message (valid 60 s from t=35) is gone; then urgency, then arrival.
    order = [item.dedupe_key for item in iter(queue.pop, None)]
    assert order == ["safety_car", "weather.rain", "pit.window"]


def test_config_from_file(tmp_path) -> None:
    config = Config(path=None, raw={"radio": {"verbosity": "essential"}})
    assert config.section("radio", RadioConfig).least_urgent_spoken is Priority.HIGH
    with pytest.raises(ConfigError):
        Config(path=None, raw={"radio": {"verbosity": "chatty"}}).section("radio", RadioConfig)
    with pytest.raises(ConfigError):
        Config(path=None, raw={"radio": {"max_queued": 0}}).section("radio", RadioConfig)
