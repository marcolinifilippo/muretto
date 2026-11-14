import logging

from muretto.core import bus
from muretto.core.bus import EventBus
from muretto.core.interfaces import AudioClip, AudioOutput


class ProbeModule:
    """A stand-in for an area module: listens on one topic, publishes on another."""

    def __init__(self, event_bus: EventBus) -> None:
        self.bus = event_bus
        self.received: list[object] = []
        event_bus.subscribe(bus.GAME_EVENT, self.on_game_event)

    async def on_game_event(self, payload: object) -> None:
        self.received.append(payload)
        await self.bus.publish(bus.ENGINEER_EVENT, f"derived from {payload}")


async def test_module_publishes_and_receives():
    event_bus = EventBus()
    probe = ProbeModule(event_bus)
    derived: list[object] = []
    event_bus.subscribe(bus.ENGINEER_EVENT, derived.append)  # sync handler

    await event_bus.publish(bus.GAME_EVENT, "lights_out")

    assert probe.received == ["lights_out"]
    assert derived == ["derived from lights_out"]


async def test_publish_without_subscribers_is_fine():
    await EventBus().publish("nobody.listens", 1)


async def test_unsubscribe_stops_delivery():
    event_bus = EventBus()
    seen: list[object] = []
    unsubscribe = event_bus.subscribe("t", seen.append)
    await event_bus.publish("t", 1)
    unsubscribe()
    unsubscribe()  # calling it twice is harmless
    await event_bus.publish("t", 2)
    assert seen == [1]


async def test_failing_handler_does_not_stop_the_others(caplog):
    event_bus = EventBus()
    seen: list[object] = []

    def broken(_: object) -> None:
        raise RuntimeError("boom")

    event_bus.subscribe("t", broken)
    event_bus.subscribe("t", seen.append)
    with caplog.at_level(logging.ERROR):
        await event_bus.publish("t", 1)

    assert seen == [1]
    assert "boom" in caplog.text


def test_audio_clip_duration():
    clip = AudioClip(pcm=b"\x00" * 48000, sample_rate_hz=24000)
    assert clip.duration_s == 1.0


def test_protocols_are_structural():
    class Speaker:
        def play(self, audio: AudioClip) -> None: ...
        def stop(self) -> None: ...

    assert isinstance(Speaker(), AudioOutput)
