"""The running part of the radio area: bus -> queue -> voice -> speaker.

One worker task speaks one message at a time. It wakes up when something is
queued, the race state changes or the talk button moves, and at least every
``TICK_S`` so time-based rules (expiry, stale state, a lost button release) apply.
Synthesis and playback block, so they run in threads.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from muretto.aids.beeps import LATE_S as BEEP_LATE_S
from muretto.aids.module import (
    active_policy,
    braking_zone_within,
    register_beep_output,
    sign_for,
    unregister_beep_output,
)
from muretto.core.bus import (
    ENGINEER_EVENT,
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
from muretto.core.config import load_config
from muretto.core.interfaces import AudioClip, AudioOutput, TextToSpeech
from muretto.core.types import (
    EngineerEvent,
    GameEvent,
    GameEventType,
    MessageSource,
    Priority,
    RaceState,
    RadioMessage,
)

from .config import VERBOSITY_LEVELS, RadioConfig, build_speech
from .gate import TalkGate
from .queue import MessageQueue, PushResult, QueuedMessage
from .speech import close_speech
from .stats import RadioStats

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

TICK_S = 0.25
SUMMARY_AFTER_S = 10.0  # after a session ends: time for the debrief to be queued
# A sentence needs this much more than its length clear of the beeps, to start and to end.
ZONE_MARGIN_S = 0.3
# Confirmations and repeats: spoken soon, never repeated themselves.
LOCAL_DEVICE = "mac" if sys.platform == "darwin" else "pc"  # where the engineer speaks instead
CONTROL_KEY = "radio.control"
CONTROL_VALID_S = 10.0
# Bus messages from the driver's conversation: each gets its own dedupe key.
ANSWER_KEY = "radio.answer"
VERBOSITY_ORDER = tuple(VERBOSITY_LEVELS)  # essential, normal, full
# Said after strategy and gaps of the same priority: driving advice and the battery.
LATER_KINDS = ("coach.", "ers.")

_active: RadioModule | None = None
_reload_voice: Callable[[], None] | None = None


def request_voice_reload() -> bool:
    """Read [radio] again and change voice without restarting. False if not running."""
    if _reload_voice is None:
        return False
    _reload_voice()
    return True


def status() -> dict[str, object] | None:
    """How much the radio says right now, for the panel. None if it is not running."""
    if _active is None:
        return None
    return {"verbosity": _active.verbosity, "muted": _active.muted}


class RadioModule:
    def __init__(
        self,
        ctx: AppContext,
        tts: TextToSpeech,
        output: AudioOutput,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._ctx = ctx
        self._reloading: asyncio.Task[None] | None = None
        self._bus = ctx.bus
        self._catalog = ctx.catalog
        self._lang = ctx.config.driver.language
        self._driver = ctx.config.driver.name
        config = ctx.config.section("radio", RadioConfig)
        self._repeat_action = config.repeat_action
        self._mute_action = config.mute_action
        if ctx.config.telemetry.ptt_action in (config.repeat_action, config.mute_action):
            logger.warning("A radio control uses the same button as the talk button")
        self.muted = False
        self.last_spoken: RadioMessage | None = None
        self._controls = 0
        self._answers = 0
        self.stats = RadioStats()
        self._counted: set[int] = set()  # said messages, so one cut by a beep counts once
        self._summary_at: float | None = None  # when the last session ended, until it is logged
        self._clock = clock
        self.queue = MessageQueue(config, clock, self._on_dropped)
        self._configured_verbosity = config.verbosity
        self.gate = TalkGate(config, clock)
        self._tts = tts
        self._output = output
        self._wake = asyncio.Event()
        # One sound at a time on the output: a beep waits for the sentence it has cut off to let go.
        self._play_lock = asyncio.Lock()
        self._phrase_playing = False
        self._cut_for_beep = False
        self._unsubscribe: list[Callable[[], None]] = []
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        global _active, _reload_voice
        _active = self
        loop = asyncio.get_running_loop()

        # The panel's command arrives from another thread.
        def _reload_voice():
            return loop.call_soon_threadsafe(self._start_voice_reload)

        handlers = {
            ENGINEER_EVENT: self.on_engineer_event,
            GAME_EVENT: self.on_game_event,
            RADIO_MESSAGE: self.on_radio_message,
            RADIO_CONTROL: self.on_radio_control,
            STATE_UPDATED: self.on_state,
            PTT_PRESSED: self.on_ptt_pressed,
            PTT_RELEASED: self.on_ptt_released,
            SESSION_ENDED: self.on_session_ended,
            SESSION_STARTED: self.on_session_started,
        }
        self._unsubscribe = [self._bus.subscribe(t, h) for t, h in handlers.items()]
        # An output that connects to something (the Discord one) has start() and close().
        opener = getattr(self._output, "start", None)
        if callable(opener):
            opener()
        # The braking beeps (aids) play on this output and need to know how late it is.
        measure = getattr(self._output, "measure_latency", None)
        if callable(measure):
            await asyncio.to_thread(measure)
        register_beep_output(self.play_beep, self.output_latency_s)
        if hasattr(self._output, "on_notice"):  # the Discord output tells what happened to it
            loop = asyncio.get_running_loop()
            self._output.on_notice = lambda kind: loop.call_soon_threadsafe(
                self.on_radio_control, f"say:system.{kind}_{LOCAL_DEVICE}"
            )
        self._task = asyncio.create_task(self._run(), name="radio")

    async def stop(self) -> None:
        global _active
        if _active is self:
            _active = None
        unregister_beep_output(self.play_beep)
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        self._output.stop()
        if _active is None:
            global _reload_voice
            _reload_voice = None
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self._log_summary()
        await asyncio.to_thread(close_speech, self._tts)
        closer = getattr(self._output, "close", None)
        if callable(closer):
            await asyncio.to_thread(closer)

    def _spoken(self, data: dict[str, Any]) -> dict[str, Any]:
        """The data with the short form of a corner next to its number: ``corner_shape``
        ("left_2", from the corner map) becomes "6, la sinistra in seconda,"."""
        key = data.get("corner_shape")
        if key is None:
            return data
        words = self._catalog.terms(self._lang, "shape").get(str(key))
        spoken = {k: v for k, v in data.items() if k != "corner_shape"}
        if words and "corner" in data:
            spoken["corner"] = f"{data['corner']}, {words},"
        return spoken

    # --- bus handlers (quick, never block) --------------------------------

    def on_engineer_event(self, event: EngineerEvent) -> None:
        if not active_policy().allows(event):
            logger.debug("Engineer event '%s' not spoken: aid is off here", event.type)
            self._note(event.type, "aid_off", None)
            return
        try:
            event_type, data = event.type, self._spoken(event.data)
            sign = sign_for(event, dict(self._catalog.terms(self._lang, "landmark_sign")))
            if sign and f"{event_type}.sign" in self._catalog.types(self._lang):
                event_type, data = f"{event_type}.sign", {**data, "sign": sign}
            text = _tidy(self._catalog.render(event_type, data, self._lang))
        except CatalogError as exc:
            logger.warning("Engineer event '%s' not spoken: %s", event.type, exc)
            return
        message = RadioMessage(
            text=text,
            lang=self._lang,
            priority=event.priority,
            valid_for_s=event.valid_for_s,
            source=MessageSource.RULE,
            interrupts=event.priority is Priority.CRITICAL,
        )
        # A level chosen for the aid counts over the verbosity of the configuration, not
        # over the driver asking for less during the session.
        asked_less = VERBOSITY_ORDER.index(self.verbosity) < VERBOSITY_ORDER.index(
            self._configured_verbosity
        )
        self._push(
            message,
            kind=event.type,
            dedupe_key=event.dedupe_key,
            created_at=event.timestamp,
            rank=1 if event.type.startswith(LATER_KINDS) else 0,
            limit=None if asked_less else active_policy().limit(event),
        )

    def on_radio_message(self, message: RadioMessage) -> None:
        if message.source is MessageSource.RULE:
            self._push(message, kind="talk")  # the text is the dedupe key
            return
        # Answers to the driver are always spoken, even if identical to a recent one.
        self._answers += 1
        self._push(message, kind="answer", dedupe_key=f"{ANSWER_KEY}.{self._answers}")

    def on_session_started(self, _: object = None) -> None:
        """A new session starts as configured: what the driver asked in the last one ends."""
        self._log_summary()  # of the session before, if it was not logged yet
        self.queue.verbosity = self._configured_verbosity
        self.muted = False

    def on_radio_control(self, command: str) -> None:
        actions = {
            "repeat": self.repeat,
            "mute": lambda: self.set_muted(True),
            "unmute": lambda: self.set_muted(False),
            "less": lambda: self.change_verbosity(-1),
            "more": lambda: self.change_verbosity(+1),
        }
        if command.startswith("say:"):  # another module asks for a phrase of the system catalog
            self._say_control(command[4:])
            return
        action = actions.get(command)
        if action is None:
            logger.warning("Unknown radio control command: %r", command)
            return
        action()

    def on_state(self, state: RaceState) -> None:
        self.gate.on_state(state)
        self._wake.set()

    def on_ptt_pressed(self, _: None = None) -> None:
        self.gate.on_ptt_pressed()
        if self.queue.current is not None:
            self._output.stop()  # never talk over the driver

    def on_ptt_released(self, _: None = None) -> None:
        self.gate.on_ptt_released()
        self._wake.set()

    def on_session_ended(self, _: object = None) -> None:
        self.queue.clear()
        self.last_spoken = None  # "repeat" must not bring back a message of the last session
        self._summary_at = self._clock()  # logged once the debrief has been said

    def on_game_event(self, event: GameEvent) -> None:
        if event.type is not GameEventType.UDP_ACTION or not event.data.get("pressed"):
            return
        action = event.data.get("action")
        if action and action == self._repeat_action:
            self.repeat()
        elif action and action == self._mute_action:
            self.toggle_mute()

    # --- braking beeps ------------------------------------------------------

    def output_latency_s(self) -> float | None:
        """How long the output takes to make a sound heard, when it can tell."""
        latency = getattr(self._output, "latency_s", None)
        return latency() if callable(latency) else None

    async def play_beep(self, clip: AudioClip, due_at: float | None = None) -> str:
        """Play a beep now. It comes before everything: a sentence being spoken is cut off
        (and goes back in the queue, to be said when the braking is over).

        A beep never plays late: if it is more than ``LATE_S`` past ``due_at`` (Unix seconds)
        when the output is free, it is dropped. Returns where it played: ``discord``,
        ``local``, or ``late`` when it was dropped."""
        if self._phrase_playing:
            self._cut_for_beep = True
            self._output.stop()
        async with self._play_lock:
            if due_at is not None and time.time() - due_at > BEEP_LATE_S:
                return "late"
            started = time.monotonic()
            await asyncio.to_thread(self._output.play, clip)
            if time.monotonic() - started < clip.duration_s / 2:
                # A stop meant for the sentence found the beep instead: play it again.
                await asyncio.to_thread(self._output.play, clip)
            return getattr(self._output, "last_played_on", None) or "local"

    # --- controls ---------------------------------------------------------

    def repeat(self) -> None:
        """Say the last message again, as soon as possible."""
        if self.last_spoken is None:
            self._say_control("system.nothing_to_repeat")
        else:
            self._say_control(text=self.last_spoken.text)

    def toggle_mute(self) -> None:
        self.set_muted(not self.muted)

    def set_muted(self, muted: bool) -> None:
        """Mute keeps only critical calls; waiting messages are dropped.
        Asking for the state the radio is already in just confirms it."""
        if not muted:
            self.muted = False
            self._say_control("system.radio_unmuted")
            return
        self.queue.clear()
        if self.queue.current is not None:
            self._output.stop()
        self._say_control("system.radio_muted")
        self.muted = True

    @property
    def verbosity(self) -> str:
        return self.queue.verbosity

    def change_verbosity(self, step: int) -> None:
        """Move one level towards essential (-1) or full (+1), for this session."""
        index = VERBOSITY_ORDER.index(self.queue.verbosity) + step
        if index < 0:
            self._say_control("system.verbosity_min")
        elif index >= len(VERBOSITY_ORDER):
            self._say_control("system.verbosity_max")
        else:
            self.queue.verbosity = VERBOSITY_ORDER[index]
            self._say_control(f"system.verbosity_{self.queue.verbosity}")

    def _say_control(self, phrase: str | None = None, text: str | None = None) -> None:
        if text is None:
            try:
                text = self._catalog.render(phrase, {"driver": self._driver}, self._lang)
            except CatalogError as exc:
                logger.warning("Radio control not spoken: %s", exc)
                return
        self._controls += 1
        # CRITICAL so it passes mute, verbosity and the quiet-stretch wait; it does
        # not interrupt, since the driver asked for it.
        message = RadioMessage(
            text=text, lang=self._lang, priority=Priority.CRITICAL,
            valid_for_s=CONTROL_VALID_S, source=MessageSource.SYSTEM,
        )  # fmt: skip
        self._push(message, kind="control", dedupe_key=f"{CONTROL_KEY}.{self._controls}")

    def _push(self, message: RadioMessage, kind: str, **kwargs) -> None:
        if self.muted and message.priority is not Priority.CRITICAL:
            logger.debug("Radio muted, dropped: %s", message.text)
            self._note(kind, "muted", message)
            return
        result = self.queue.push(message, kind=kind, **kwargs)
        logger.debug("Radio %s: %s", result, message.text)
        if result in (PushResult.FILTERED, PushResult.EXPIRED, PushResult.DUPLICATE):
            self._note(kind, result.value, message)
        if result is PushResult.INTERRUPT:
            self._output.stop()
        self._wake.set()

    # --- counts -----------------------------------------------------------

    def _note(self, kind: str, outcome: str, message: RadioMessage | None) -> None:
        """What became of a message: said, or why not. ``message``: None if never built."""
        self.stats.add(kind, outcome)

    def _on_dropped(self, item: QueuedMessage, reason: str) -> None:
        self._note(item.kind, reason, item.message)

    def _log_summary(self) -> None:
        self._summary_at = None
        self._counted.clear()
        line = self.stats.take()
        if line:
            logger.info("Radio this session: %s", line)

    # --- worker -----------------------------------------------------------

    # --- voice ------------------------------------------------------------

    def _start_voice_reload(self) -> None:
        self._reloading = asyncio.get_running_loop().create_task(self.reload_voice())

    async def reload_voice(self, build: Callable[..., tuple] | None = None) -> None:
        """A new voice from the config file. The new cache is empty: nothing said with
        the old voice is replayed. If it cannot be built, the old one stays."""
        try:
            config = load_config(self._ctx.config.path).section("radio", RadioConfig)
            _, tts = await asyncio.to_thread(build or build_speech, config, self._lang)
        except Exception as exc:
            logger.warning("Voice not changed, the old one stays: %s", exc)
            return
        old, self._tts = self._tts, tts
        await asyncio.to_thread(close_speech, old)
        logger.info("Voice changed")

    async def _run(self) -> None:
        while True:
            item = await self._next_speakable()
            try:
                clip = await asyncio.to_thread(
                    self._tts.synthesize, item.message.text, item.message.lang
                )
            except Exception:
                logger.exception("Synthesis failed: %s", item.message.text)
                continue
            if not await self._wait_until_speakable(item, clip.duration_s):
                continue
            spoken_s = 0.0
            self.queue.start(item)
            if item.seq not in self._counted:
                self._counted.add(item.seq)
                self._note(item.kind, "spoken", item.message)
            if not item.dedupe_key.startswith(CONTROL_KEY):
                self.last_spoken = item.message
            try:
                await self._bus.publish(RADIO_SPOKEN, item.message)
                async with self._play_lock:
                    self._phrase_playing = True
                    began = time.monotonic()
                    try:
                        await asyncio.to_thread(self._output.play, clip)
                    finally:
                        self._phrase_playing = False
                        spoken_s = time.monotonic() - began
            except Exception:
                logger.exception("Playback failed: %s", item.message.text)
            finally:
                self.queue.finish()
                if self._cut_for_beep:
                    # A beep cut it off: it goes back in line and is said if it is still valid
                    # (not if it had all but ended).
                    self._cut_for_beep = False
                    if spoken_s < clip.duration_s - 0.2:
                        self.queue.put_back(item)
                        self._wake.set()

    async def _next_speakable(self) -> QueuedMessage:
        while True:
            priority = self.queue.peek_priority()
            if priority is not None and self.gate.can_speak(priority):
                item = self.queue.pop()
                if item is not None:
                    return item
            if (
                self._summary_at is not None
                and self._clock() - self._summary_at >= SUMMARY_AFTER_S
                and not len(self.queue)
            ):
                self._log_summary()
            await self._sleep()

    async def _wait_until_speakable(self, item: QueuedMessage, duration_s: float = 0.0) -> bool:
        """After synthesis: give way to something more urgent, wait for a quiet
        moment again if needed, and drop the message if it went stale. A sentence does not
        start where it would run into the braking beeps (a critical call does not wait)."""
        while True:
            if self.queue.is_expired(item):
                logger.debug("Radio expired before speaking: %s", item.message.text)
                self._note(item.kind, "expired", item.message)
                return False
            waiting = self.queue.peek_priority()
            if waiting is not None and waiting < item.message.priority:
                self.queue.put_back(item)
                return False
            critical = item.message.priority is Priority.CRITICAL
            if (critical or not braking_zone_within(duration_s + ZONE_MARGIN_S)) and (
                self.gate.can_speak(item.message.priority)
            ):
                return True
            await self._sleep()

    async def _sleep(self) -> None:
        self._wake.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), TICK_S)


def _tidy(text: str) -> str:
    """A comma where the sentence already has one or a colon: ",," and ",:" are one mark."""
    return text.replace(",,", ",").replace(",:", ":").replace(",.", ".").replace(", ,", ",")
