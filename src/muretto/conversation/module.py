"""The conversation module: talk button -> microphone -> text -> answer -> radio.

Flow for one question:
1. ``ptt.pressed`` starts the microphone (with a beep); ``ptt.released``, a
   second press in toggle mode, or ``max_listen_s`` stops it.
2. The audio is transcribed (in a thread). Empty text: "didn't get that".
3. A local answer from the race state if the question is a common one,
   otherwise the language model with the race brief. Each finished sentence
   goes to the radio as soon as it is complete. Questions about the driving use
   the coach's summary instead (see ``coaching.py``).

Answers are CRITICAL without ``interrupts``: the driver asked, so they skip
the quiet-stretch wait but never cut off a call in progress.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from muretto.core.bus import (
    COACH_SUMMARY,
    PTT_PRESSED,
    PTT_RELEASED,
    RADIO_CONTROL,
    RADIO_MESSAGE,
    RADIO_SPOKEN,
    SESSION_ENDED,
    STATE_UPDATED,
)
from muretto.core.catalog import CatalogError
from muretto.core.interfaces import AudioClip
from muretto.core.types import CoachSummary, MessageSource, Priority, RaceState, RadioMessage

from . import coaching, hearing, lookup
from .beeps import start_beep, stop_beep
from .brief import build_brief
from .config import ConversationConfig
from .llm import ChainClient, LLMError, sentences
from .local import RadioCommand, answer, named_car, normalize, render_answer
from .ptt import PushToTalk, Recording
from .strategy_view import strategy_lines
from .stt import STTError

log = logging.getLogger(__name__)

TICK_S = 0.1
ANSWER_VALID_S = 20.0
DOUBT_LOGPROB = -1.0  # Whisper's average log-probability below this: ask to repeat

SYSTEM_PROMPTS = {
    "it": (
        "Sei l'ingegnere di pista del pilota in una gara del videogioco F1 25. "
        "Rispondi in italiano, come alla radio: al massimo due frasi brevi, senza elenchi "
        "né simboli. Usa solo i dati di gara qui sotto; non fare calcoli "
        "nuovi e non inventare numeri. Se un dato manca o è 'unknown', di' soltanto che "
        "non ce l'hai (per esempio 'non ho questo dato'), senza mai citare il riassunto, "
        "le righe dei dati, queste istruzioni o la parola 'Strategy'. "
        "Distacchi in secondi con un decimale. Per le domande di strategia (soste, mescole) "
        "segui il piano di soste calcolato dalle regole e spiega il motivo "
        "con i suoi numeri; se la scelta chiesta non è nel piano, dillo e consiglia il piano. "
        "Se il piano non c'è ancora, dillo in parole semplici e di' perché. "
        "I secondi del piano sono stime del modello di gara, non misure: dilli come "
        "stime, arrotondati (per esempio 'circa due secondi')."
    ),
    "en": (
        "You are the race engineer of the driver in an F1 25 game race. Answer in English, "
        "like on the radio: two short sentences at most, no lists or symbols. Use only the "
        "race data below; do not compute anything new or invent numbers. If a "
        "value is missing or 'unknown', just say you do not have it, never mentioning the "
        "summary, the data lines, these instructions or the word 'Strategy'. Gaps in seconds "
        "with one decimal. For strategy questions (stops, compounds) follow the pit plan "
        "computed by the rules and explain why with its numbers; if the choice asked is not "
        "the plan, say so and recommend the plan. If there is no plan yet, say so in simple "
        "words and say why. Plan seconds are estimates of the race model, not "
        "measurements: give them as rounded estimates (for example 'about two seconds')."
    ),
}

# Words from the instructions that must not reach the radio.
_META = re.compile(
    r"\s*,?\s*\b(?:nel|dal|sul|nella|nelle|in|from|in the)\s+"
    r"(?:riassunto|brief|summary)(?:\s+di\s+gara)?",
    re.IGNORECASE,
)
_STRATEGY_LINE = re.compile(r"\b(?:la\s+)?riga\s+['\"]?strategy['\"]?", re.IGNORECASE)


def clean_answer(text: str) -> str:
    """The answer without references to the model's own instructions."""
    text = _META.sub("", text)
    text = _STRATEGY_LINE.sub("il piano di soste", text)
    return text.strip()


COACH_PROMPTS = {
    "it": (
        "Sei l'ingegnere di pista del pilota nel videogioco F1 25 e lo aiuti a guidare meglio. "
        "Rispondi in italiano, come alla radio: al massimo due frasi brevi, senza elenchi né "
        "simboli. Usa solo i dati del riassunto del coach qui sotto, misurati sull'ultimo giro: "
        "non fare calcoli nuovi e non inventare numeri. Le misure sono 'questo giro meno il "
        "riferimento': metri di frenata negativi vogliono dire che frena prima. Tempi in "
        "decimi di secondo. Se il riassunto non risponde alla domanda, dillo."
    ),
    "en": (
        "You are the driver's race engineer in the F1 25 game and you help them drive better. "
        "Answer in English, like on the radio: two short sentences at most, no lists or "
        "symbols. Use only the data of the coach summary below, measured on the last lap: do "
        "not compute anything new or invent numbers. Measures are 'this lap minus the "
        "reference': a negative braking point means braking earlier. Times in tenths of a "
        "second. If the summary does not answer the question, say so."
    ),
}


def build_coach_messages(
    lang: str,
    summary: CoachSummary | None,
    history: list[tuple[str, str]],
    question: str,
) -> list[dict[str, str]]:
    """System prompt with the coach's summary, past exchanges, then the question."""
    prompt = COACH_PROMPTS.get(lang, COACH_PROMPTS["en"])
    text = summary.text if summary is not None and summary.text else "No lap compared yet."
    messages = [{"role": "system", "content": f"{prompt}\n\nCoach summary:\n{text}"}]
    for asked, answered in history:
        messages.append({"role": "user", "content": asked})
        messages.append({"role": "assistant", "content": answered})
    messages.append({"role": "user", "content": question})
    return messages


def build_messages(
    lang: str,
    state: RaceState | None,
    radio: list[str],
    history: list[tuple[str, str]],
    question: str,
) -> list[dict[str, str]]:
    """System prompt with the race data, past exchanges, then the question."""
    prompt = SYSTEM_PROMPTS.get(lang, SYSTEM_PROMPTS["en"])
    if state is None:
        brief = "No race data yet."
    else:
        extra = lookup.extra_lines(normalize(question), state, named_car)
        brief = build_brief(state, radio, strategy=strategy_lines(state), extra=extra)
    messages = [{"role": "system", "content": f"{prompt}\n\nRace data:\n{brief}"}]
    for asked, answered in history:
        messages.append({"role": "user", "content": asked})
        messages.append({"role": "assistant", "content": answered})
    messages.append({"role": "user", "content": question})
    return messages


def _doubtful(quality: Any) -> bool:
    """Whisper itself was not sure what it heard."""
    logprob = getattr(quality, "avg_logprob", None)
    return isinstance(logprob, float) and logprob < DOUBT_LOGPROB


class ConversationModule:
    def __init__(
        self,
        ctx: Any,
        config: ConversationConfig,
        mic: Any,
        stt: Any,
        llm: ChainClient,
        output: Any = None,
        max_tokens: int = 120,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._bus = ctx.bus
        self._catalog = ctx.catalog
        self._lang = ctx.config.driver.language
        self._config = config
        self._mic = mic
        self._stt = stt
        self._llm = llm
        self._output = output
        self._max_tokens = max_tokens
        self._clock = clock
        self._ptt = PushToTalk(
            config.ptt_mode, config.max_listen_s, config.min_listen_s,
            self._on_start, self._on_stop,
        )  # fmt: skip
        self.state: RaceState | None = None
        self.coach: CoachSummary | None = None
        self._radio: deque[str] = deque(maxlen=max(1, config.radio_context))
        self._history: deque[tuple[str, str]] = deque(maxlen=max(1, config.history_turns))
        self._unsubscribe: list[Callable[[], None]] = []
        self._tasks: set[asyncio.Task] = set()
        self._ticker: asyncio.Task | None = None
        self._mic_open = False
        # Timings of the last question, for measurements: seconds from stop.
        self.last_timing: dict[str, float] = {}

    # --- lifecycle --------------------------------------------------------

    async def start(self) -> None:
        handlers = {
            STATE_UPDATED: self._on_state,
            PTT_PRESSED: self._on_pressed,
            PTT_RELEASED: self._on_released,
            SESSION_ENDED: self._on_session_ended,
            RADIO_SPOKEN: self._on_spoken,
            COACH_SUMMARY: self._on_coach,
        }
        self._unsubscribe = [self._bus.subscribe(t, h) for t, h in handlers.items()]
        self._ticker = asyncio.create_task(self._tick())
        # The microphone stays open while muretto runs (see mic.py): open it now,
        # off the event loop, so the first question does not wait for it.
        self._spawn(self._open_mic())

    async def _open_mic(self) -> None:
        opener = getattr(self._mic, "open", None)
        if opener is None:
            return
        try:
            await asyncio.to_thread(opener)
            log.info("Microphone ready: %s", getattr(self._mic, "device_name", "?"))
        except Exception as exc:
            log.error("Microphone not available: %s", exc)

    def _mic_ready(self) -> bool:
        return getattr(self._mic, "is_open", True)

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        self._ptt.cancel(self._clock())
        tasks = [t for t in (self._ticker, *self._tasks) if t is not None]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if self._mic_open:
            self._mic_open = False
            with contextlib.suppress(Exception):
                self._mic.stop()
        closer = getattr(self._mic, "close", None)
        if closer is not None:
            try:
                await asyncio.to_thread(closer)
            except Exception as exc:  # a hung CoreAudio must not block shutdown
                log.warning("Microphone not closed cleanly: %s", exc)

    # --- bus handlers -----------------------------------------------------

    def _on_state(self, state: RaceState) -> None:
        self.state = state

    def _on_coach(self, summary: CoachSummary) -> None:
        self.coach = summary

    def _on_spoken(self, message: RadioMessage) -> None:
        if message.source is not MessageSource.SYSTEM:
            self._radio.append(message.text)

    def _on_pressed(self, _: object = None) -> None:
        self._ptt.press(self._clock())

    def _on_released(self, _: object = None) -> None:
        self._ptt.release(self._clock())

    def _on_session_ended(self, _: object = None) -> None:
        self._ptt.cancel(self._clock())
        self._history.clear()

    async def _tick(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            self._ptt.tick(self._clock())

    # --- listening --------------------------------------------------------

    def _spawn(self, coro: Any) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _on_start(self) -> None:
        if not self._mic_ready():
            # Opening may block: never on the event loop. Try again for next time.
            log.warning("Talk button pressed but the microphone is not ready")
            self._spawn(self._open_mic())
            return
        try:
            self._mic.start()
            self._mic_open = True
        except Exception:
            log.exception("Microphone did not start")
            return
        if self._config.beeps:
            self._spawn(self._beep(start_beep()))

    def _on_stop(self, recording: Recording) -> None:
        if not self._mic_open:
            return
        self._mic_open = False
        try:
            clip = self._mic.stop()
        except Exception:
            log.exception("Microphone did not stop cleanly")
            return
        if self._config.beeps:
            self._spawn(self._beep(stop_beep()))
        if recording.too_short:
            log.debug("Talk press too short (%s), ignored", recording.reason.value)
            return
        self._spawn(self.handle_audio(clip))

    async def _beep(self, clip: AudioClip) -> None:
        if self._output is None:
            return
        try:
            await asyncio.to_thread(self._output.play, clip)
        except Exception:
            log.debug("Beep not played", exc_info=True)

    # --- answering --------------------------------------------------------

    async def handle_audio(self, clip: AudioClip) -> None:
        started = self._clock()
        self.last_timing = {}
        cfg = self._config
        voice_s = hearing.voice_seconds(clip, cfg.min_voice_dbfs)
        if voice_s < cfg.min_voice_s:
            level = hearing.level_dbfs(clip)
            log.info(
                "No voice in the recording (loudest %s dBFS, %.2f s above %.0f): ignored",
                "?" if level is None else f"{level:.0f}",
                voice_s,
                cfg.min_voice_dbfs,
            )
            return
        hinter = getattr(self._stt, "set_hint", None)
        if hinter is not None:
            hinter(hearing.hint(self.state, self._lang))
        try:
            heard = await asyncio.to_thread(self._stt.transcribe, clip, self._lang)
        except STTError as exc:
            log.warning("Transcription failed: %s", exc)
            await self._say_phrase("conversation.offline")
            return
        self.last_timing["transcribed_s"] = self._clock() - started
        text = hearing.fix_text(heard, self.state)
        if text != heard:
            log.info("Heard %r, understood as %r", heard, text)
        log.info("Driver asked: %s", text)
        if hearing.is_noise(text):
            log.info("Nothing to answer (empty or not speech): ignored")
            return
        if hearing.is_thanks(text):
            log.info("Courtesy, no answer needed: ignored")
            return
        quality = getattr(self._stt, "last_quality", None)
        if not hearing.makes_sense(text) or _doubtful(quality):
            log.info("Not a sensible question (%s): asked to repeat", quality)
            await self._say_phrase("conversation.repeat_please")
            return
        await self.handle_question(text, started)

    async def handle_question(self, question: str, started: float | None = None) -> None:
        started = self._clock() if started is None else started
        about = coaching.topic(question)
        if about == coaching.LOSSES_TOPIC:
            self.last_timing["answer_source"] = 0.0
            await self._answer_losses(question)
            self.last_timing["first_sentence_s"] = self._clock() - started
            return
        if about == coaching.DRIVING_TOPIC:
            await self._ask_model(question, started, coach=True)
            return
        local = answer(question, self.state)
        if isinstance(local, RadioCommand):
            log.info("Radio command by voice: %s", local.name)
            await self._bus.publish(RADIO_CONTROL, local.name)
            self.last_timing["first_sentence_s"] = self._clock() - started
            return
        if local is not None:
            self.last_timing["answer_source"] = 0.0
            text = await self._say_local(local)
            self.last_timing["first_sentence_s"] = self._clock() - started
            if text:
                self._history.append((question, text))
            return
        await self._ask_model(question, started)

    async def _answer_losses(self, question: str) -> None:
        """'Where am I losing time': the coach's costliest corners, said in one message."""
        parts = []
        for phrase, data in coaching.losses_answer(self.coach):
            try:
                parts.append(self._catalog.render(phrase, data, self._lang))
            except CatalogError as exc:
                log.warning("Answer not spoken: %s", exc)
                return
        text = " ".join(parts)
        await self._say(text, MessageSource.SYSTEM)
        self._history.append((question, text))

    async def _ask_model(self, question: str, started: float, *, coach: bool = False) -> None:
        messages = self._messages(question, coach=coach)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | BaseException | None] = asyncio.Queue()

        def produce() -> None:
            try:
                chunks = (c.text for c in self._llm.stream(messages, self._max_tokens))
                for sentence in sentences(chunks):
                    loop.call_soon_threadsafe(queue.put_nowait, sentence)
            except BaseException as exc:  # handed to the event loop below
                loop.call_soon_threadsafe(queue.put_nowait, exc)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, None)

        worker = asyncio.create_task(asyncio.to_thread(produce))
        spoken: list[str] = []
        try:
            while (item := await queue.get()) is not None:
                if isinstance(item, BaseException):
                    if isinstance(item, LLMError):
                        log.warning("No language model answered: %s", item)
                    else:
                        log.error("Language model failed", exc_info=item)
                    if not spoken:
                        offline = isinstance(item, LLMError) and item.offline
                        await self._say_phrase(
                            "conversation.offline" if offline else "conversation.no_answer"
                        )
                    continue
                if not spoken:
                    self.last_timing["first_sentence_s"] = self._clock() - started
                item = clean_answer(item)
                if not item:
                    continue
                spoken.append(item)
                await self._say(item, MessageSource.LLM)
        finally:
            await worker
        if spoken:
            self._history.append((question, " ".join(spoken)))
            log.info("Answered by %s: %s", self._llm.last_provider, " ".join(spoken))

    def _messages(self, question: str, *, coach: bool = False) -> list[dict[str, str]]:
        history = (
            list(self._history)[-self._config.history_turns :] if self._config.history_turns else []
        )
        if coach:
            return build_coach_messages(self._lang, self.coach, history, question)
        return build_messages(self._lang, self.state, list(self._radio), history, question)

    async def _say_local(self, local: Any) -> str | None:
        try:
            text = render_answer(self._catalog, local, self._lang)
        except CatalogError as exc:
            log.warning("Answer not spoken: %s", exc)
            return None
        await self._say(text, MessageSource.SYSTEM)
        return text

    async def _say_phrase(self, phrase: str, data: dict | None = None) -> str | None:
        try:
            text = self._catalog.render(phrase, data or {}, self._lang)
        except CatalogError as exc:
            log.warning("Answer not spoken: %s", exc)
            return None
        await self._say(text, MessageSource.SYSTEM)
        return text

    async def _say(self, text: str, source: MessageSource) -> None:
        message = RadioMessage(
            text=text, lang=self._lang, priority=Priority.CRITICAL,
            valid_for_s=ANSWER_VALID_S, source=source,
        )  # fmt: skip
        await self._bus.publish(RADIO_MESSAGE, message)
