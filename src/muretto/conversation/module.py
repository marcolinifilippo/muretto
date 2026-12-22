"""The conversation module: talk button -> microphone -> text -> answer -> radio.

Flow for one question:
1. ``ptt.pressed`` starts the microphone (with a beep); ``ptt.released``, a
   second press in toggle mode, or ``max_listen_s`` stops it.
2. The audio is transcribed (in a thread). Empty text: "didn't get that".
3. A local answer from the race state if the question is a common one,
   otherwise the language model with the race brief. Each finished sentence
   goes to the radio as soon as it is complete.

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
    GAME_EVENT,
    PTT_PRESSED,
    PTT_RELEASED,
    RADIO_CONTROL,
    RADIO_MESSAGE,
    RADIO_SPOKEN,
    SESSION_ENDED,
    SESSION_STARTED,
    STATE_UPDATED,
)
from muretto.core.catalog import CatalogError
from muretto.core.interfaces import AudioClip
from muretto.core.names import apply_names
from muretto.core.types import MessageSource, Priority, RaceState, RadioMessage

from . import hearing
from .beeps import start_beep, stop_beep
from .brief import build_brief
from .config import ConversationConfig
from .events import recent as recent_events
from .llm import ChainClient, LLMError, sentences
from .ptt import PushToTalk, Recording
from .radio_words import asked_commands
from .strategy_view import strategy_lines
from .stt import STTError
from .timing import with_best_lap_gaps
from .tools import ToolRegistry, default_registry

log = logging.getLogger(__name__)

TICK_S = 0.1
ANSWER_VALID_S = 20.0
DOUBT_LOGPROB = -1.0  # Whisper's average log-probability below this: ask to repeat

SYSTEM_PROMPTS = {
    "it": (
        "Sei l'ingegnere di pista del pilota in F1 25. Rispondi in italiano, come alla radio: "
        "massimo due frasi brevi, senza elenchi né simboli, distacchi in secondi con un "
        "decimale. Non fare calcoli né inventare numeri: usa solo i 'Dati di gara' e gli "
        "strumenti. Ciò che non è nei 'Dati di gara' (altri piloti, giri, settori, qualifica, "
        "ERS, danni, meteo, piano soste, strategia del gioco) chiedilo allo strumento: mai "
        "'non ho il dato' senza averlo chiamato; se manca anche lì, dillo e basta. "
        "Confronto con un altro pilota: sectors; senza settori usa driver o pace e dì cosa "
        "hai, mai rifiutare. Guida (dove perdo tempo, curve, frenata, ERS sprecato, "
        "differenziale): strumenti coach, non compare_options; com'è fatta una curva (dov'è, "
        "qual è, direzione, marcia, tipo): corner_info, e non descrivere mai la forma di una "
        "curva se uno strumento non te la dà; dove o in che settore consumo "
        "le gomme: coach_tyres, non coach_lap_losses. Se sto migliorando, su cosa lavorare, "
        "il mio errore più frequente: progress. Incidenti, penalità, ritiri, sorpassi: "
        "events. Gomme a fine gara: se manca il piano è una stima dall'usura per giro, dì che "
        "è una stima e su quali giri si basa. "
        "Comandi radio (ripeti, silenzio, parla di meno o di più): radio_control, poi nessuna "
        "parola. Decisioni del pilota (altre gomme, fermarsi prima o ora, undercut, andare in "
        "fondo senza sosta): non accettarle né bocciarle e non dire 'segui il piano'; chiama "
        "compare_options e dai i numeri dell'alternativa: secondi persi rispetto al piano, "
        "usura a fine gara, posizione al rientro, distacco dall'auto per l'undercut. I secondi "
        "del piano sono stime: arrotondali. Senza piano, dillo e di' perché."
    ),
    "en": (
        "You are the driver's race engineer in F1 25. Answer in English, like on the radio: "
        "two short sentences at most, no lists or symbols, gaps in seconds with one decimal. "
        "Do not compute or invent numbers: use only the 'Race data' and the tools. What is "
        "not in the 'Race data' (other drivers, laps, sectors, qualifying, ERS, damage, "
        "weather, pit plan, the game's own strategy) ask the tool: never say you lack a "
        "value without having called it; if the tool lacks it too, say so. Against another "
        "driver: sectors; without sectors use driver or pace and say what you have, never "
        "refuse. Driving (where I lose time, corners, braking, wasted ERS, differential): "
        "coach tools, not compare_options; what a corner is like (where is it, which one, "
        "direction, gear, kind): corner_info, and never describe the shape of a corner that "
        "no tool described; where or in which sector I wear the tyres: "
        "coach_tyres, not coach_lap_losses. Am I improving, what to work on, my most frequent "
        "mistake: progress. Incidents, penalties, retirements, overtakes: "
        "events. Tyres at the flag: without a plan it is an estimate from the wear per lap, "
        "say so and on which laps. Radio commands "
        "(repeat, mute, talk less or more): radio_control, then no words. Driver decisions "
        "(other tyres, stopping earlier or now, an undercut, going to the end with no stop): "
        "neither accept nor reject them and do not say 'follow the plan'; call "
        "compare_options and give the numbers of the alternative: seconds lost against the "
        "plan, tyre wear at the flag, rejoin position, gap to the car for the undercut. Plan "
        "seconds are estimates: round them. With no plan, say so and why."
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


def build_messages(
    lang: str,
    state: RaceState | None,
    radio: list[str],
    history: list[tuple[str, str]],
    question: str,
) -> list[dict[str, str]]:
    """Instructions first and always the same (the provider caches that prefix), then the
    past exchanges, and the race data last: it changes with every question."""
    prompt = SYSTEM_PROMPTS.get(lang, SYSTEM_PROMPTS["en"])
    label = "Dati di gara" if lang == "it" else "Race data"
    asked = "Domanda" if lang == "it" else "Question"
    if state is None:
        brief = "No race data yet." if lang != "it" else "Ancora nessun dato di gara."
    else:
        brief = build_brief(state, radio, strategy=strategy_lines(state))
    messages = [{"role": "system", "content": prompt}]
    for old, answered in history:
        messages.append({"role": "user", "content": old})
        messages.append({"role": "assistant", "content": answered})
    messages.append({"role": "user", "content": f"{label}:\n{brief}\n\n{asked}: {question}"})
    return messages


def _doubtful(quality: Any) -> bool:
    """Whisper itself was not sure what it heard."""
    logprob = getattr(quality, "avg_logprob", None)
    return isinstance(logprob, float) and logprob < DOUBT_LOGPROB


MIC_TRIES = 3  # attempts to open the microphone before telling the driver


class ConversationModule:
    mic_retry_s = 1.0  # pause between two attempts to open the microphone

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
        tools: ToolRegistry | None = None,
    ) -> None:
        self._bus = ctx.bus
        self._catalog = ctx.catalog
        self._lang = ctx.config.driver.language
        self._driver = ctx.config.driver
        self._config = config
        self._mic = mic
        self._stt = stt
        self._llm = llm
        self._loop: asyncio.AbstractEventLoop | None = None
        self._tools = tools if tools is not None else default_registry(self._send_radio)
        self._output = output
        self._max_tokens = max_tokens
        self._clock = clock
        self._ptt = PushToTalk(
            config.ptt_mode, config.max_listen_s, config.min_listen_s,
            self._on_start, self._on_stop,
        )  # fmt: skip
        self.state: RaceState | None = None
        self._radio: deque[str] = deque(maxlen=max(1, config.radio_context))
        self._history: deque[tuple[str, str]] = deque(maxlen=max(1, config.history_turns))
        self._unsubscribe: list[Callable[[], None]] = []
        self._tasks: set[asyncio.Task] = set()
        self._ticker: asyncio.Task | None = None
        self._mic_open = False
        self._opening = False  # a try to open the microphone is running
        # Timings of the last question, for measurements: seconds from stop.
        self.last_timing: dict[str, float] = {}

    # --- lifecycle --------------------------------------------------------

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        handlers = {
            STATE_UPDATED: self._on_state,
            PTT_PRESSED: self._on_pressed,
            PTT_RELEASED: self._on_released,
            SESSION_ENDED: self._on_session_ended,
            SESSION_STARTED: self._on_session_started,
            GAME_EVENT: self._on_game_event,
            RADIO_SPOKEN: self._on_spoken,
        }
        self._unsubscribe = [self._bus.subscribe(t, h) for t, h in handlers.items()]
        self._ticker = asyncio.create_task(self._tick())
        # The microphone stays open while muretto runs (see mic.py): open it now,
        # off the event loop, so the first question does not wait for it.
        self._spawn(self._open_mic())

    async def _open_mic(self) -> None:
        """Open the microphone, trying again before giving up (the first open can time out
        on the Mac), and tell the driver over the radio if it never opens."""
        opener = getattr(self._mic, "open", None)
        if opener is None or self._opening:
            return
        self._opening = True
        try:
            last: Exception | None = None
            for attempt in range(1, MIC_TRIES + 1):
                try:
                    await asyncio.to_thread(opener)
                except Exception as exc:
                    last = exc
                    log.warning(
                        "Microphone did not open (try %d of %d): %s", attempt, MIC_TRIES, exc
                    )
                    if attempt < MIC_TRIES:
                        await asyncio.sleep(self.mic_retry_s)
                    continue
                suffix = f" (after {attempt} tries)" if attempt > 1 else ""
                log.info("Microphone ready: %s%s", getattr(self._mic, "device_name", "?"), suffix)
                return
            log.error("Microphone not available: %s", last)
            await self._say_phrase("conversation.mic_unavailable")
        finally:
            self._opening = False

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
        self.state = with_best_lap_gaps(apply_names(state, self._driver))

    def _on_spoken(self, message: RadioMessage) -> None:
        if message.source is not MessageSource.SYSTEM:
            self._radio.append(message.text)

    def _on_pressed(self, _: object = None) -> None:
        self._ptt.press(self._clock())

    def _on_released(self, _: object = None) -> None:
        self._ptt.release(self._clock())

    def _on_session_started(self, _: object = None) -> None:
        recent_events.clear()

    def _on_game_event(self, event: Any) -> None:
        player = self.state.player if self.state is not None else None
        recent_events.add(event, player.current_lap if player is not None else None)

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
        """Every question goes to the model, which has the tools for the data and for the
        radio commands. No keyword answers: without a connection only "can't connect"."""
        started = self._clock() if started is None else started
        await self._ask_model(question, started)

    async def _ask_model(self, question: str, started: float) -> None:
        messages = self._messages(question)
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str | BaseException | None] = asyncio.Queue()

        # The radio is commanded only when the driver's words ask for it.
        asked = asked_commands(question)
        specs = [
            spec
            for spec in self._tools.specs()
            if asked or spec["function"]["name"] != "radio_control"
        ]

        def run_tool(name: str, args: dict) -> Any:
            if name == "radio_control" and args.get("command") not in asked:
                log.info("Radio command %r not asked for: ignored", args.get("command"))
                return {"error": "the driver did not ask for this: answer the question"}
            return self._tools.call(name, args, self.state)

        def produce() -> None:
            try:
                stream = self._llm.stream(
                    messages,
                    self._max_tokens,
                    specs,
                    run_tool,
                    require_tool=True,  # every question is about data: look before answering
                )
                chunks = (c.text for c in stream)
                cut = lambda: getattr(self._llm, "last_finish", None) != "length"  # noqa: E731
                for sentence in sentences(chunks, cut):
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
            log.info(
                "Answered by %s (tools: %s): %s",
                self._llm.last_provider,
                ", ".join(self._llm.last_tools) or "none",
                " ".join(spoken),
            )

    def _messages(self, question: str) -> list[dict[str, str]]:
        history = (
            list(self._history)[-self._config.history_turns :] if self._config.history_turns else []
        )
        return build_messages(self._lang, self.state, list(self._radio), history, question)

    def _send_radio(self, command: str) -> None:
        """A radio command from the model (it runs in a worker thread)."""
        log.info("Radio command by voice: %s", command)
        if self._loop is not None:
            asyncio.run_coroutine_threadsafe(self._bus.publish(RADIO_CONTROL, command), self._loop)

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
