from __future__ import annotations

import asyncio
import threading
import time
from dataclasses import replace

import pytest

from muretto.app import AppContext
from muretto.core.bus import (
    ENGINEER_EVENT,
    GAME_EVENT,
    PTT_PRESSED,
    PTT_RELEASED,
    RADIO_CONTROL,
    RADIO_MESSAGE,
    RADIO_SPOKEN,
    SESSION_ENDED,
    STATE_UPDATED,
    EventBus,
)
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.interfaces import AudioClip
from muretto.core.testing import sample_race_state
from muretto.core.types import (
    EngineerEvent,
    GameEvent,
    GameEventType,
    MessageSource,
    Priority,
    RadioMessage,
)
from muretto.radio.module import RadioModule

PHRASES = {
    "it": {
        "gap.ahead_closing": ("{driver} a {gap_s:.1f}.",),
        "tyre.wear_high": ("Gomme al {wear_pct:.0f}%.",),
        "safety_car.deployed": ("Safety car!",),
        "system.nothing_to_repeat": ("Niente da ripetere.",),
        "system.radio_muted": ("Silenzio radio.",),
        "system.beep_calibration_on": ("Calibrazione: bip al traguardo.",),
        "system.discord_off_mac": ("Discord non va, parlo dal Mac.",),
        "system.discord_off_pc": ("Discord non va, parlo dal PC.",),
        "system.radio_unmuted": ("Radio attiva.",),
        "system.verbosity_essential": ("Essenziale.",),
        "system.verbosity_normal": ("Normale.",),
        "system.verbosity_full": ("Tutto.",),
        "system.verbosity_min": ("Minimo.",),
        "system.verbosity_max": ("Massimo.",),
    }
}


def button(action: int, pressed: bool = True) -> GameEvent:
    return GameEvent(type=GameEventType.UDP_ACTION, timestamp=time.time(),
                     data={"action": action, "pressed": pressed})  # fmt: skip


class FakeTTS:
    def __init__(self, delay_s: float = 0.0) -> None:
        self.delay_s = delay_s
        self.texts: list[str] = []

    def synthesize(self, text: str, lang: str) -> AudioClip:
        time.sleep(self.delay_s)
        self.texts.append(text)
        return AudioClip(pcm=b"\x00\x00" * 100, sample_rate_hz=1000)


class FakeOutput:
    """Each clip "plays" for play_s seconds unless stopped. Like the real output, a
    stop() that comes before play() cancels that clip. start_delay_s is the time the
    clip's thread takes to get going, after RADIO_SPOKEN has been published."""

    def __init__(self, play_s: float = 0.05, start_delay_s: float = 0.0) -> None:
        self.play_s = play_s
        self.start_delay_s = start_delay_s
        self.played = 0
        self.cancelled = 0
        self.stopped = 0
        self.playing = threading.Event()
        self._stop = threading.Event()

    def play(self, audio: AudioClip) -> None:
        time.sleep(self.start_delay_s)
        if self._stop.is_set():
            self._stop.clear()
            self.cancelled += 1
            return
        self.playing.set()
        self._stop.wait(self.play_s)
        self._stop.clear()
        self.playing.clear()
        self.played += 1

    def stop(self) -> None:
        self.stopped += 1
        self._stop.set()


def event(kind: str, priority: Priority, key: str, valid_for_s: float = 30.0, **data):
    return EngineerEvent(type=kind, priority=priority, timestamp=time.time(),
                         valid_for_s=valid_for_s, dedupe_key=key, data=data)  # fmt: skip


def message(text: str, priority: Priority = Priority.NORMAL,
            source: MessageSource = MessageSource.LLM) -> RadioMessage:  # fmt: skip
    return RadioMessage(text=text, lang="it", priority=priority, valid_for_s=30,
                        source=source)  # fmt: skip


class Harness:
    def __init__(self, tts: FakeTTS, output: FakeOutput, raw: dict | None = None) -> None:
        self.bus = EventBus()
        ctx = AppContext(config=Config(path=None, raw=raw or {"radio": {"verbosity": "full"}}),
                         bus=self.bus, catalog=Catalog(PHRASES))  # fmt: skip
        self.module = RadioModule(ctx, tts=tts, output=output)
        self.spoken: list[str] = []
        self.bus.subscribe(RADIO_SPOKEN, lambda m: self.spoken.append(m.text))

    async def wait_for(self, count: int, timeout: float = 2.0) -> None:
        deadline = time.monotonic() + timeout
        while len(self.spoken) < count and time.monotonic() < deadline:
            await asyncio.sleep(0.01)


@pytest.fixture
async def radio():
    harnesses: list[Harness] = []

    async def make(tts=None, output=None, raw=None) -> Harness:
        harness = Harness(tts or FakeTTS(), output or FakeOutput(), raw)
        await harness.module.start()
        harnesses.append(harness)
        return harness

    yield make
    for harness in harnesses:
        await harness.module.stop()


async def test_engineer_event_is_rendered_and_spoken(radio) -> None:
    h = await radio()
    await h.bus.publish(ENGINEER_EVENT, event("gap.ahead_closing", Priority.HIGH, "gap",
                                              driver="Russell", gap_s=1.43))  # fmt: skip
    await h.wait_for(1)
    assert h.spoken == ["Russell a 1.4."]


async def test_an_aid_that_is_off_is_not_spoken_but_critical_is(radio) -> None:
    from muretto.aids.config import AidsConfig
    from muretto.aids.module import active_policy
    from muretto.core.types import SessionType

    h = await radio()
    policy = active_policy()
    saved = policy.config, policy.session_type
    policy.config = AidsConfig(gaps={"race": "off"}, strategy={"race": "off"})
    policy.session_type = SessionType.RACE
    try:
        await h.bus.publish(ENGINEER_EVENT, event("gap.ahead_closing", Priority.HIGH, "gap",
                                                  driver="Russell", gap_s=1.43))  # fmt: skip
        await h.bus.publish(ENGINEER_EVENT, event("tyre.wear_high", Priority.HIGH, "tyre",
                                                  wear_pct=62.0))  # fmt: skip
        await h.bus.publish(ENGINEER_EVENT, event("safety_car.deployed", Priority.CRITICAL, "sc"))
        await h.wait_for(1)
        await asyncio.sleep(0.2)
        assert h.spoken == ["Safety car!"]
    finally:
        policy.config, policy.session_type = saved


async def test_most_urgent_goes_first(radio) -> None:
    output = FakeOutput(play_s=0.2)
    h = await radio(output=output)
    await h.bus.publish(RADIO_MESSAGE, message("primo"))
    await asyncio.sleep(0.05)  # "primo" is playing now
    await h.bus.publish(RADIO_MESSAGE, message("basso", Priority.LOW))
    await h.bus.publish(RADIO_MESSAGE, message("alto", Priority.HIGH))
    await h.wait_for(3)
    assert h.spoken == ["primo", "alto", "basso"]


async def test_critical_cuts_off_the_current_message(radio) -> None:
    output = FakeOutput(play_s=5.0, start_delay_s=0.1)  # stop lands before the clip starts
    h = await radio(output=output)
    await h.bus.publish(ENGINEER_EVENT, event("tyre.wear_high", Priority.NORMAL, "tyre",
                                              wear_pct=62.0))  # fmt: skip
    await h.wait_for(1)
    started = time.monotonic()
    await h.bus.publish(ENGINEER_EVENT, event("safety_car.deployed", Priority.CRITICAL, "sc"))
    await h.wait_for(2)
    assert h.spoken == ["Gomme al 62%.", "Safety car!"]
    assert time.monotonic() - started < 1.0
    assert output.stopped >= 1


async def test_talk_button_stops_and_holds_the_radio(radio) -> None:
    output = FakeOutput(play_s=5.0, start_delay_s=0.1)  # stop lands before the clip starts
    h = await radio(output=output)
    await h.bus.publish(RADIO_MESSAGE, message("lungo"))
    await h.wait_for(1)
    await h.bus.publish(PTT_PRESSED, None)
    await asyncio.sleep(0.05)
    assert output.stopped == 1
    await h.bus.publish(RADIO_MESSAGE, message("dopo", Priority.CRITICAL))
    await asyncio.sleep(0.4)
    assert h.spoken == ["lungo"]  # nothing while the driver talks, not even critical
    await h.bus.publish(PTT_RELEASED, None)
    await h.wait_for(2)
    assert h.spoken == ["lungo", "dopo"]


async def test_talk_button_before_the_clip_starts_keeps_it_silent(radio) -> None:
    output = FakeOutput(play_s=5.0, start_delay_s=0.2)
    h = await radio(output=output)
    await h.bus.publish(RADIO_MESSAGE, message("lungo"))
    await h.wait_for(1)  # announced; the clip's thread has not started yet
    await h.bus.publish(PTT_PRESSED, None)
    await asyncio.sleep(0.5)
    assert output.cancelled == 1
    assert output.played == 0
    assert not output.playing.is_set()
    await h.bus.publish(PTT_RELEASED, None)
    await h.bus.publish(RADIO_MESSAGE, message("dopo"))
    await h.wait_for(2)
    assert h.spoken == ["lungo", "dopo"]


async def test_critical_before_the_clip_starts_replaces_it(radio) -> None:
    output = FakeOutput(play_s=0.1, start_delay_s=0.2)
    h = await radio(output=output)
    await h.bus.publish(RADIO_MESSAGE, message("lungo"))
    await h.wait_for(1)
    await h.bus.publish(ENGINEER_EVENT, event("safety_car.deployed", Priority.CRITICAL, "sc"))
    await h.wait_for(2)
    await asyncio.sleep(0.5)
    assert h.spoken == ["lungo", "Safety car!"]
    assert output.cancelled == 1  # the first clip never sounded
    assert output.played == 1  # only the critical one did


async def test_non_critical_waits_for_a_straight(radio) -> None:
    h = await radio()
    base = sample_race_state()
    corner = replace(base, player=replace(base.player, throttle=0.2, steer=0.7))
    await h.bus.publish(STATE_UPDATED, corner)
    await h.bus.publish(RADIO_MESSAGE, message("normale"))
    await h.bus.publish(RADIO_MESSAGE, message("critico", Priority.CRITICAL))
    await h.wait_for(1)
    await asyncio.sleep(0.3)
    assert h.spoken == ["critico"]
    for _ in range(8):  # straight for 0.8 s
        await h.bus.publish(STATE_UPDATED, base)
        await asyncio.sleep(0.1)
    await h.wait_for(2)
    assert h.spoken == ["critico", "normale"]


async def test_message_stale_after_synthesis_is_dropped(radio) -> None:
    h = await radio(tts=FakeTTS(delay_s=0.3))
    stale = RadioMessage(text="vecchio", lang="it", priority=Priority.NORMAL,
                         valid_for_s=0.2, source=MessageSource.RULE)  # fmt: skip
    await h.bus.publish(RADIO_MESSAGE, stale)
    await h.bus.publish(RADIO_MESSAGE, message("fresco"))
    await h.wait_for(1)
    assert h.spoken == ["fresco"]


async def test_unknown_phrase_is_skipped(radio, caplog) -> None:
    h = await radio()
    await h.bus.publish(ENGINEER_EVENT, event("pit.unknown", Priority.HIGH, "pit"))
    await h.bus.publish(RADIO_MESSAGE, message("ok"))
    await h.wait_for(1)
    assert h.spoken == ["ok"]
    assert "pit.unknown" in caplog.text


async def test_failing_synthesis_does_not_stop_the_radio(radio) -> None:
    class Flaky(FakeTTS):
        def synthesize(self, text: str, lang: str) -> AudioClip:
            if text == "rotto":
                raise RuntimeError("say crashed")
            return super().synthesize(text, lang)

    h = await radio(tts=Flaky())
    await h.bus.publish(RADIO_MESSAGE, message("rotto", Priority.HIGH))
    await h.bus.publish(RADIO_MESSAGE, message("ok"))
    await h.wait_for(1)
    assert h.spoken == ["ok"]


async def test_repeat_button_says_the_last_message_again(radio) -> None:
    h = await radio()
    await h.bus.publish(GAME_EVENT, button(2))
    await h.wait_for(1)
    await h.bus.publish(RADIO_MESSAGE, message("Box questo giro."))
    await h.wait_for(2)
    await h.bus.publish(GAME_EVENT, button(2, pressed=False))  # release does nothing
    await h.bus.publish(GAME_EVENT, button(2))
    await h.wait_for(3)
    await h.bus.publish(GAME_EVENT, button(2))  # a repeat is not what gets repeated
    await h.wait_for(4)
    assert h.spoken == ["Niente da ripetere.", "Box questo giro.", "Box questo giro.",
                        "Box questo giro."]  # fmt: skip


async def test_repeat_does_not_bring_back_a_message_of_the_last_session(radio) -> None:
    h = await radio()
    await h.bus.publish(RADIO_MESSAGE, message("Box questo giro."))
    await h.wait_for(1)
    await h.bus.publish(SESSION_ENDED, None)
    await h.bus.publish(GAME_EVENT, button(2))
    await h.wait_for(2)
    assert h.spoken == ["Box questo giro.", "Niente da ripetere."]


async def test_repeat_does_not_wait_for_a_straight(radio) -> None:
    h = await radio()
    await h.bus.publish(RADIO_MESSAGE, message("Gomme ok."))
    await h.wait_for(1)
    base = sample_race_state()
    await h.bus.publish(STATE_UPDATED, replace(base, player=replace(base.player, steer=0.8)))
    await h.bus.publish(GAME_EVENT, button(2))
    await h.wait_for(2)
    assert h.spoken == ["Gomme ok.", "Gomme ok."]


async def test_mute_keeps_only_critical_calls(radio) -> None:
    output = FakeOutput(play_s=5.0)
    h = await radio(output=output)
    await h.bus.publish(RADIO_MESSAGE, message("lungo"))
    await h.wait_for(1)
    await h.bus.publish(RADIO_MESSAGE, message("in attesa"))
    await h.bus.publish(GAME_EVENT, button(4))
    await h.wait_for(2)
    assert h.module.muted
    assert output.stopped >= 1  # the long message was cut off
    output.play_s = 0.05
    await h.bus.publish(RADIO_MESSAGE, message("normale", Priority.HIGH))
    await h.bus.publish(ENGINEER_EVENT, event("safety_car.deployed", Priority.CRITICAL, "sc"))
    await h.wait_for(3)
    await h.bus.publish(GAME_EVENT, button(4))
    await h.wait_for(4)
    assert not h.module.muted
    assert h.spoken == ["lungo", "Silenzio radio.", "Safety car!", "Radio attiva."]


async def test_controls_follow_the_config(radio) -> None:
    h = await radio(raw={"radio": {"repeat_action": 7, "mute_action": 0}})
    await h.bus.publish(GAME_EVENT, button(4))
    await h.bus.publish(GAME_EVENT, button(2))
    await asyncio.sleep(0.3)
    assert h.spoken == []
    await h.bus.publish(GAME_EVENT, button(7))
    await h.wait_for(1)
    assert h.spoken == ["Niente da ripetere."]


async def test_identical_answers_are_both_spoken(radio) -> None:
    h = await radio()
    answer = RadioMessage(text="Gomme al 40%.", lang="it", priority=Priority.CRITICAL,
                          valid_for_s=30, source=MessageSource.LLM)  # fmt: skip
    await h.bus.publish(RADIO_MESSAGE, answer)
    await h.wait_for(1)
    await h.bus.publish(RADIO_MESSAGE, answer)
    await h.wait_for(2)
    assert h.spoken == ["Gomme al 40%.", "Gomme al 40%."]


async def test_rule_messages_on_the_bus_keep_dedupe(radio) -> None:
    h = await radio()
    await h.bus.publish(RADIO_MESSAGE, message("uguale", source=MessageSource.RULE))
    await h.wait_for(1)
    await h.bus.publish(RADIO_MESSAGE, message("uguale", source=MessageSource.RULE))
    await asyncio.sleep(0.3)
    assert h.spoken == ["uguale"]


async def test_control_repeat_says_the_last_answer(radio) -> None:
    h = await radio()
    await h.bus.publish(RADIO_CONTROL, "repeat")
    await h.wait_for(1)
    await h.bus.publish(RADIO_MESSAGE, message("risposta"))
    await h.wait_for(2)
    await h.bus.publish(RADIO_CONTROL, "repeat")
    await h.wait_for(3)
    assert h.spoken == ["Niente da ripetere.", "risposta", "risposta"]


async def test_control_mute_and_unmute_are_explicit(radio) -> None:
    h = await radio()
    for command in ("unmute", "mute", "mute"):
        await h.bus.publish(RADIO_CONTROL, command)
        await h.wait_for(len(h.spoken) + 1)
    assert h.module.muted
    await h.bus.publish(RADIO_MESSAGE, message("taciuto", Priority.HIGH))
    await h.bus.publish(RADIO_CONTROL, "unmute")
    await h.wait_for(4)
    assert not h.module.muted
    assert h.spoken == ["Radio attiva.", "Silenzio radio.", "Silenzio radio.", "Radio attiva."]


async def test_control_less_and_more_change_verbosity(radio) -> None:
    h = await radio(raw={"radio": {"verbosity": "normal"}})
    expected = []
    for command, said, level in (
        ("less", "Essenziale.", "essential"),
        ("less", "Minimo.", "essential"),
        ("more", "Normale.", "normal"),
        ("more", "Tutto.", "full"),
        ("more", "Massimo.", "full"),
    ):
        await h.bus.publish(RADIO_CONTROL, command)
        expected.append(said)
        await h.wait_for(len(expected))
        assert h.module.verbosity == level
    await h.bus.publish(RADIO_MESSAGE, message("basso", Priority.LOW))
    await h.wait_for(len(expected) + 1)
    assert h.spoken == [*expected, "basso"]


async def test_less_filters_normal_messages(radio) -> None:
    h = await radio(raw={"radio": {"verbosity": "normal"}})
    await h.bus.publish(RADIO_CONTROL, "less")
    await h.wait_for(1)
    await h.bus.publish(RADIO_MESSAGE, message("normale"))
    await asyncio.sleep(0.3)
    assert h.spoken == ["Essenziale."]


async def test_unknown_control_is_ignored(radio, caplog) -> None:
    h = await radio()
    await h.bus.publish(RADIO_CONTROL, "louder")
    await asyncio.sleep(0.2)
    assert h.spoken == []
    assert "louder" in caplog.text


# --- braking beeps: they come before the voice -----------------------------------------

BEEP = AudioClip(pcm=b"\x00\x00" * 100, sample_rate_hz=1000)  # 0.1 s


async def test_a_beep_cuts_a_sentence_and_the_sentence_is_said_again_afterwards(radio) -> None:
    class LongTTS(FakeTTS):
        def synthesize(self, text: str, lang: str) -> AudioClip:
            return AudioClip(pcm=b"\x00\x00" * 1000, sample_rate_hz=1000)  # a 1 s sentence

    output = FakeOutput(play_s=0.6)
    h = await radio(tts=LongTTS(), output=output)
    await h.bus.publish(ENGINEER_EVENT, event("tyre.wear_high", Priority.NORMAL, "tyre",
                                              wear_pct=62.0))  # fmt: skip
    await h.wait_for(1)
    await asyncio.sleep(0.15)  # the sentence is playing
    await h.module.play_beep(BEEP)  # (the fake plays every clip for 0.6 s)
    await h.wait_for(2, timeout=4.0)
    assert h.spoken == ["Gomme al 62%.", "Gomme al 62%."]
    assert output.stopped == 1


async def test_a_beep_on_a_quiet_radio_plays_at_once_and_stops_nothing(radio) -> None:
    output = FakeOutput(play_s=0.15)  # a real output takes as long as the clip (0.1 s)
    h = await radio(output=output)
    await h.module.play_beep(BEEP)
    assert output.played == 1 and output.stopped == 0


async def test_a_sentence_waits_for_the_countdown_but_a_critical_call_does_not(
    radio, monkeypatch
) -> None:
    import muretto.radio.module as radio_module

    zone = {"on": True}
    monkeypatch.setattr(radio_module, "braking_zone_within", lambda seconds: zone["on"])
    h = await radio()
    await h.bus.publish(ENGINEER_EVENT, event("tyre.wear_high", Priority.NORMAL, "tyre",
                                              wear_pct=62.0))  # fmt: skip
    await asyncio.sleep(0.5)
    assert h.spoken == []  # held back
    await h.bus.publish(ENGINEER_EVENT, event("safety_car.deployed", Priority.CRITICAL, "sc"))
    await h.wait_for(1)
    assert h.spoken == ["Safety car!"]
    zone["on"] = False
    await h.wait_for(2)
    assert h.spoken == ["Safety car!", "Gomme al 62%."]


async def test_a_sentence_that_waited_too_long_for_the_beeps_is_dropped(radio, monkeypatch) -> None:
    import muretto.radio.module as radio_module

    monkeypatch.setattr(radio_module, "braking_zone_within", lambda seconds: True)
    h = await radio()
    await h.bus.publish(ENGINEER_EVENT, event("tyre.wear_high", Priority.NORMAL, "tyre",
                                              valid_for_s=0.3, wear_pct=62.0))  # fmt: skip
    await asyncio.sleep(0.6)
    assert h.spoken == []
    assert len(h.module.queue) == 0


async def test_the_radio_reports_the_delay_of_its_output(radio) -> None:
    class Timed(FakeOutput):
        def latency_s(self) -> float:
            return 0.045

    h = await radio(output=Timed())
    assert h.module.output_latency_s() == 0.045
    plain = await radio()
    assert plain.module.output_latency_s() is None


async def test_a_beep_that_cannot_be_in_time_is_dropped_not_played_late(radio) -> None:
    output = FakeOutput(play_s=0.15)
    h = await radio(output=output)
    assert await h.module.play_beep(BEEP, due_at=time.time() - 1.0) == "late"
    assert output.played == 0
    assert await h.module.play_beep(BEEP, due_at=time.time()) == "local"
    assert output.played == 1


async def test_another_module_can_ask_for_a_system_phrase(radio) -> None:
    h = await radio()
    await h.bus.publish(RADIO_CONTROL, "say:system.beep_calibration_on")
    await h.wait_for(1)
    assert h.spoken == ["Calibrazione: bip al traguardo."]


async def test_the_discord_output_notice_is_said_once_on_the_local_device(radio) -> None:
    import sys

    output = FakeOutput()
    output.on_notice = None  # what the Discord output has
    h = await radio(output=output)
    assert callable(output.on_notice)
    output.on_notice("discord_off")  # from the Discord thread
    await h.wait_for(1)
    assert h.spoken == ["Discord non va, parlo dal Mac." if sys.platform == "darwin"
                        else "Discord non va, parlo dal PC."]  # fmt: skip


async def test_braking_advice_uses_the_board_phrase_when_there_is_a_board(
    radio, monkeypatch
) -> None:
    h = await radio()
    h.module._catalog = Catalog(
        {"it": {"coach.mistake.brakes_early": ("Alla {corner} freni {brake_m:.0f} metri prima.",),
                "coach.mistake.brakes_early.sign": ("Alla {corner} frena {sign}.",)}},
        terms={"it": {"landmark_sign": {"after": "{m} metri dopo il {board}"}}},
    )  # fmt: skip
    seen = {}

    def sign_for(event, terms):
        seen.update(terms)
        return "10 metri dopo il 100"

    monkeypatch.setattr("muretto.radio.module.sign_for", sign_for)
    await h.bus.publish(ENGINEER_EVENT, event("coach.mistake.brakes_early", Priority.NORMAL,
                                              "k1", corner="6", brake_m=20.0))  # fmt: skip
    await h.wait_for(1)
    assert h.spoken == ["Alla 6 frena 10 metri dopo il 100."]
    assert "after" in seen  # the radio gave the words of the language
    monkeypatch.setattr("muretto.radio.module.sign_for", lambda event, terms: None)
    await h.bus.publish(ENGINEER_EVENT, event("coach.mistake.brakes_early", Priority.NORMAL,
                                              "k2", corner="6", brake_m=20.0))  # fmt: skip
    await h.wait_for(2)
    assert h.spoken[1] == "Alla 6 freni 20 metri prima."
