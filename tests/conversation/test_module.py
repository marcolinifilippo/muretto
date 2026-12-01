import asyncio
from types import SimpleNamespace

import pytest

from muretto.conversation.config import ConversationConfig
from muretto.conversation.llm import Chunk, LLMError
from muretto.conversation.module import ConversationModule
from muretto.conversation.stt import STTError
from muretto.core.bus import (
    PTT_PRESSED,
    PTT_RELEASED,
    RADIO_CONTROL,
    RADIO_MESSAGE,
    RADIO_SPOKEN,
    STATE_UPDATED,
    EventBus,
)
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.interfaces import AudioClip
from muretto.core.testing import sample_race_state
from muretto.core.types import MessageSource, Priority, RadioMessage

SPEECH = AudioClip(b"\x40\x1f" * 16000, 16000)  # a loud tone: counts as voice
SILENCE = AudioClip(b"\x01\x00" * 16000, 16000)


class FakeMic:
    def __init__(self, ready=True):
        self.recording = False
        self.is_open = ready
        self.opens = self.closes = 0

    def open(self):
        self.opens += 1
        self.is_open = True

    def close(self):
        self.closes += 1
        self.is_open = False

    def start(self):
        self.recording = True

    def stop(self):
        self.recording = False
        return SPEECH


class FakeSTT:
    def __init__(self, text="", error=None):
        self.text, self.error = text, error

    def transcribe(self, audio, lang):
        if self.error:
            raise self.error
        return self.text


class FakeLLM:
    def __init__(self, pieces=(), error=None):
        self.pieces, self.error = pieces, error
        self.calls = []
        self.last_provider = "groq"
        self.last_tools = []
        self.tool_calls = []  # (name, args) the fake model asks for before answering
        self.tool_results = []
        self.offered = None

    def stream(self, messages, max_tokens, tools=None, run_tool=None):
        self.calls.append(messages)
        self.offered = tools
        for name, args in self.tool_calls:
            self.tool_results.append(run_tool(name, args))
            self.last_tools.append(name)
        yield from (Chunk(p, "groq") for p in self.pieces)
        if self.error:
            raise self.error


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture(scope="module")
def catalog():
    return Catalog.load()


def make(catalog, stt=None, llm=None, **conf):
    bus = EventBus()
    ctx = SimpleNamespace(bus=bus, catalog=catalog, config=Config(path=None))
    said: list[RadioMessage] = []
    bus.subscribe(RADIO_MESSAGE, said.append)
    clock = Clock()
    module = ConversationModule(
        ctx,
        ConversationConfig(beeps=False, **conf),
        mic=FakeMic(),
        stt=stt or FakeSTT(),
        llm=llm or FakeLLM(),
        clock=clock,
    )
    return module, bus, said, clock


async def settle(module):
    for _ in range(50):
        await asyncio.sleep(0)
        if not module._tasks:
            return
        await asyncio.gather(*module._tasks, return_exceptions=True)


async def ask_by_voice(module, bus, clock, hold_s=2.0):
    await bus.publish(PTT_PRESSED, None)
    clock.now += hold_s
    await bus.publish(PTT_RELEASED, None)
    await settle(module)


async def test_local_answer_by_voice(catalog):
    llm = FakeLLM()
    module, bus, said, clock = make(catalog, stt=FakeSTT("chi ho davanti?"), llm=llm)
    await module.start()
    await bus.publish(STATE_UPDATED, sample_race_state())
    await ask_by_voice(module, bus, clock)
    await module.stop()
    (message,) = said
    assert "Russell" in message.text
    assert message.priority is Priority.CRITICAL and not message.interrupts
    assert llm.calls == []


async def test_model_answer_sentence_by_sentence(catalog):
    llm = FakeLLM(["Spingi ", "adesso. Le gomme ", "reggono."])
    module, bus, said, clock = make(catalog, stt=FakeSTT("come va la gara?"), llm=llm)
    await module.start()
    await bus.publish(STATE_UPDATED, sample_race_state())
    await bus.publish(
        RADIO_SPOKEN,
        RadioMessage(
            text="Box questo giro.",
            lang="it",
            priority=Priority.HIGH,
            valid_for_s=10,
            source=MessageSource.RULE,
        ),
    )
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert [m.text for m in said] == ["Spingi adesso.", "Le gomme reggono."]
    assert all(m.source is MessageSource.LLM for m in said)
    system = llm.calls[0][0]["content"]
    assert "italiano" in system and "You: P6" in system and "Box questo giro." in system
    assert llm.calls[0][-1] == {"role": "user", "content": "come va la gara?"}


async def test_history_is_sent_with_the_next_question(catalog):
    llm = FakeLLM(["Tutto bene."])
    module, *_ = make(catalog, llm=llm)
    await module.handle_question("come va?")
    await module.handle_question("e adesso?")
    roles = [m["role"] for m in llm.calls[1]]
    assert roles == ["system", "user", "assistant", "user"]


async def test_offline_says_cannot_connect(catalog):
    llm = FakeLLM(error=LLMError("down", offline=True))
    module, _, said, _ = make(catalog, llm=llm)
    await module.handle_question("come va la gara?")
    assert said[0].text in catalog._phrases["it"]["conversation.offline"]


async def test_offline_local_answers_still_work(catalog):
    llm = FakeLLM(error=LLMError("down", offline=True))
    module, _, said, _ = make(catalog, llm=llm)
    module.state = sample_race_state()
    await module.handle_question("benzina?")
    assert "giri" in said[0].text


async def test_transcription_failure(catalog):
    module, bus, said, clock = make(catalog, stt=FakeSTT(error=STTError("offline")))
    await module.start()
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert said[0].text in catalog._phrases["it"]["conversation.offline"]


async def test_nothing_heard_is_ignored_in_silence(catalog):
    module, bus, said, clock = make(catalog, stt=FakeSTT("  "))
    await module.start()
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert said == []


class SilentMic(FakeMic):
    def stop(self):
        self.recording = False
        return SILENCE


async def test_recording_without_voice_does_not_reach_the_transcriber(catalog):
    stt = FakeSTT("dov'è Hamilton?")
    calls = []
    stt.transcribe = lambda audio, lang: calls.append(1) or "benzina"
    module, bus, said, clock = make(catalog, stt=stt)
    module._mic = SilentMic()
    await module.start()
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert calls == [] and said == []


@pytest.mark.parametrize("text", ["Grazie.", "ok, grazie", "Sottotitoli a cura di qualcuno"])
async def test_thanks_and_noise_get_no_answer(catalog, text):
    llm = FakeLLM(["Di nulla."])
    module, bus, said, clock = make(catalog, stt=FakeSTT(text), llm=llm)
    await module.start()
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert said == [] and llm.calls == []


@pytest.mark.parametrize(
    "text",
    ["Ho fatto danni con il contatto con", "Ma modificate la strategia, adesso...", "Quanti?"],
)
async def test_a_sentence_that_makes_no_sense_is_asked_again(catalog, text):
    llm = FakeLLM(["Boh."])
    module, bus, said, clock = make(catalog, stt=FakeSTT(text), llm=llm)
    await module.start()
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert said[0].text in catalog._phrases["it"]["conversation.repeat_please"]
    assert llm.calls == []


async def test_doubtful_transcription_is_asked_again(catalog):
    from muretto.conversation.stt import Quality

    stt = FakeSTT("la safety card dura altre tragedie")
    stt.last_quality = Quality(no_speech_prob=0.1, avg_logprob=-1.4)
    module, bus, said, clock = make(catalog, stt=stt)
    await module.start()
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert said[0].text in catalog._phrases["it"]["conversation.repeat_please"]


async def test_the_hint_with_the_drivers_goes_to_the_transcriber(catalog):
    stt = FakeSTT("chi ho davanti?")
    hints = []
    stt.set_hint = hints.append
    module, bus, _, clock = make(catalog, stt=stt)
    await module.start()
    await bus.publish(STATE_UPDATED, sample_race_state())
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert hints and "Russell" in hints[0] and "ERS" in hints[0]


async def test_misheard_driver_name_is_corrected(catalog):
    module, bus, said, clock = make(catalog, stt=FakeSTT("distacco da Rusel"))
    await module.start()
    await bus.publish(STATE_UPDATED, sample_race_state())
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert "Russell" in said[0].text


async def test_a_timeout_does_not_say_there_is_no_connection(catalog):
    llm = FakeLLM(error=LLMError("groq: no answer in time", offline=False))
    module, _, said, _ = make(catalog, llm=llm)
    await module.handle_question("come va la gara?")
    assert said[0].text in catalog._phrases["it"]["conversation.no_answer"]


async def test_answers_never_mention_the_summary(catalog):
    llm = FakeLLM(["Non ho dati sul giro più veloce nel riassunto di gara."])
    module, _, said, _ = make(catalog, llm=llm)
    await module.handle_question("com'è andata la gara?")
    assert said[0].text == "Non ho dati sul giro più veloce."


async def test_short_tap_is_ignored(catalog):
    stt = FakeSTT("benzina")
    module, bus, said, clock = make(catalog, stt=stt)
    await module.start()
    await ask_by_voice(module, bus, clock, hold_s=0.1)
    await module.stop()
    assert said == []


async def test_lost_release_stops_listening(catalog):
    module, bus, said, clock = make(catalog, stt=FakeSTT("benzina"), max_listen_s=1.0)
    await module.start()
    await bus.publish(STATE_UPDATED, sample_race_state())
    await bus.publish(PTT_PRESSED, None)
    assert module._mic.recording
    clock.now += 2.0
    await asyncio.sleep(0.25)  # the ticker notices the time limit
    await settle(module)
    assert not module._mic.recording
    assert said and "giri" in said[0].text
    await module.stop()


async def test_stop_closes_open_microphone(catalog):
    module, bus, *_ = make(catalog)
    await module.start()
    await bus.publish(PTT_PRESSED, None)
    await module.stop()
    assert not module._mic.recording


async def test_voice_commands_go_to_radio_control(catalog):
    module, bus, said, _ = make(catalog)
    commands = []
    bus.subscribe(RADIO_CONTROL, commands.append)
    for question in ("ripeti", "parla di meno", "silenzio radio"):
        await module.handle_question(question)
    assert commands == ["repeat", "less", "mute"]
    assert said == []


async def test_microphone_opened_at_start_and_closed_at_stop(catalog):
    module, *_ = make(catalog)
    module._mic.is_open = False
    await module.start()
    await settle(module)
    assert module._mic.opens == 1 and module._mic.is_open
    await module.stop()
    assert module._mic.closes == 1


async def test_press_with_microphone_not_ready_does_not_block(catalog):
    module, bus, said, clock = make(catalog, stt=FakeSTT("benzina"))
    await module.start()
    await settle(module)
    module._mic.is_open = False
    await ask_by_voice(module, bus, clock)
    assert said == [] and not module._mic.recording
    assert module._mic.is_open  # reopened for the next question
    await module.stop()


async def test_a_lookup_without_the_figure_goes_to_the_model(catalog):
    import dataclasses

    llm = FakeLLM(["Per ora non so il distacco."])
    module, _, said, _ = make(catalog, llm=llm)
    state = sample_race_state()
    module.state = dataclasses.replace(
        state, player=dataclasses.replace(state.player, gap_to_ahead_ms=None)
    )
    await module.handle_question("distacco davanti")
    assert llm.calls and said[0].source is MessageSource.LLM


async def test_a_question_with_if_goes_to_the_model(catalog):
    llm = FakeLLM(["Sì, conviene."])
    module, _, said, _ = make(catalog, llm=llm)
    module.state = sample_race_state()
    await module.handle_question("Quindi non mi fermo neanche se ho l'ala danneggiata?")
    assert llm.calls and said[0].source is MessageSource.LLM


async def test_model_gets_the_tools_and_they_read_the_race_state(catalog):
    llm = FakeLLM(["Ti dico subito."])
    llm.tool_calls = [("race", {})]
    module, bus, said, clock = make(
        catalog, stt=FakeSTT("com'è andato il giro di Hamilton?"), llm=llm
    )
    await module.start()
    await bus.publish(STATE_UPDATED, sample_race_state())
    await ask_by_voice(module, bus, clock)
    await module.stop()
    names = [spec["function"]["name"] for spec in llm.offered]
    assert "race" in names
    assert llm.tool_results and "error" not in llm.tool_results[0]
    assert said and said[0].text == "Ti dico subito."


async def test_radio_command_and_local_answer_never_reach_the_model(catalog):
    llm = FakeLLM(["no"])
    module, bus, _said, clock = make(catalog, stt=FakeSTT("chi ho davanti?"), llm=llm)
    await module.start()
    await bus.publish(STATE_UPDATED, sample_race_state())
    await ask_by_voice(module, bus, clock)
    await module.stop()
    assert llm.calls == [] and llm.offered is None
