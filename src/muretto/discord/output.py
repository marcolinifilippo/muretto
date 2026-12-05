"""``AudioOutput`` that speaks in a Discord voice channel, with the local output as fallback.

``DiscordOutput`` runs its own event loop in a thread, so the radio can keep calling the
blocking ``play`` from its worker thread. Everything that needs ``discord.py`` is behind the
small ``Backend``/``Voice`` interfaces (see ``backend.py``), so the logic here (follow the user,
reconnect, fall back) is tested with a fake client.

When Discord cannot be used right now (not connected, user not in a voice channel, encryption
not ready) the clip goes to the fallback output and the log says so once.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from muretto.core.interfaces import AudioClip, AudioOutput
from muretto.discord.audio import to_discord_pcm

logger = logging.getLogger(__name__)

FRAME_S = 0.02  # Discord voice is sent in frames of 20 ms
MAX_REJOINS = 2  # joins again at most this many times when the encryption does not get ready

_active: DiscordOutput | None = None


def active_output() -> DiscordOutput | None:
    """The Discord output of the running app, for the panel's status. None without one."""
    return _active


class DiscordUnavailable(Exception):
    """Discord cannot play this clip right now. The fallback output takes it."""


class DiscordFatal(Exception):
    """Retrying will not help (wrong token, bot not in the server, missing library)."""


class Voice(Protocol):
    """A connection to one voice channel."""

    @property
    def channel_id(self) -> int: ...

    def is_connected(self) -> bool: ...

    def is_ready(self) -> bool:
        """Connected, and what is sent now can be heard (encryption negotiated)."""
        ...

    async def play(self, pcm: bytes) -> None:
        """Send 48 kHz stereo PCM. Returns when it has finished or ``cut`` was called."""
        ...

    def cut(self) -> None:
        """End the clip being played (called on the event loop)."""
        ...

    async def move_to(self, channel_id: int) -> None: ...

    async def disconnect(self) -> None: ...


class Backend(Protocol):
    async def start(self, on_user_channel: Callable[[int | None], Awaitable[None]]) -> None:
        """Log in and return once ready. ``on_user_channel`` is called with the channel the
        user is in now, and again at every change (``None``: not in a channel of the server).
        """
        ...

    def alive(self) -> bool:
        """False once the connection to Discord is gone for good and must be rebuilt."""
        ...

    async def join(self, channel_id: int) -> Voice: ...

    async def close(self) -> None: ...


class DiscordOutput:
    def __init__(
        self,
        backend_factory: Callable[[], Backend],
        fallback: AudioOutput,
        *,
        watch_s: float = 2.0,
        retry_s: float = 5.0,
        max_retry_s: float = 60.0,
        ready_timeout_s: float = 10.0,
        play_margin_s: float = 15.0,
        rejoin_s: float = 15.0,
        max_rejoins: int = MAX_REJOINS,
    ) -> None:
        self._backend_factory = backend_factory
        self._fallback = fallback
        self._watch_s = watch_s
        self._retry_s = retry_s
        self._max_retry_s = max_retry_s
        self._ready_timeout_s = ready_timeout_s
        self._play_margin_s = play_margin_s
        self._rejoin_s = rejoin_s
        self._max_rejoins = max_rejoins
        self._retry_task: asyncio.Future[None] | None = None
        self._gave_up = False  # no more tries this session: everything goes to the fallback
        self.on_notice: Callable[[str], None] | None = None  # the radio says what happened
        self.last_played_on: str | None = None  # "discord" or "local": where the last sound went
        self._unready_since: float | None = None  # joined, but the encryption is not ready
        self._rejoins = 0

        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._closing: asyncio.Event | None = None
        self._lock: asyncio.Lock | None = None
        self._backend: Backend | None = None
        self._voice: Voice | None = None
        self._target: int | None = None  # channel the user is in, None: nowhere
        self._stop = threading.Event()
        self._state = threading.Lock()
        self._playing_on: str | None = None  # "discord", "fallback" or None
        self._degraded = False  # the last clip went to the fallback

    # --- lifecycle ----------------------------------------------------------------

    def start(self) -> None:
        """Start connecting in the background. Returns at once."""
        global _active
        if self._thread is not None:
            return
        _active = self
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._thread_main, name="discord", daemon=True)
        self._thread.start()

    def close(self) -> None:
        """Leave the channel and stop the background loop."""
        global _active
        if _active is self:
            _active = None
        loop, thread = self._loop, self._thread
        if loop is None or thread is None:
            return
        with contextlib.suppress(RuntimeError):  # loop already closed
            loop.call_soon_threadsafe(self._request_close)
        thread.join(timeout=10)
        self._thread = None
        self._loop = None

    def _request_close(self) -> None:
        if self._closing is not None:
            self._closing.set()

    def _thread_main(self) -> None:
        assert self._loop is not None
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        finally:
            self._loop.close()

    # --- the background loop --------------------------------------------------------

    async def _main(self) -> None:
        self._closing = asyncio.Event()
        self._lock = asyncio.Lock()
        delay = self._retry_s
        try:
            while not self._closing.is_set():
                try:
                    self._backend = self._backend_factory()
                    await self._backend.start(self._on_user_channel)
                    delay = self._retry_s
                    await self._watch()
                    if self._closing.is_set():
                        break
                    logger.warning("Discord connection lost: reconnecting")
                except DiscordFatal as exc:
                    logger.error("Discord output disabled: %s", exc)
                    await self._closing.wait()
                    break
                except Exception as exc:
                    logger.warning("Cannot reach Discord (%s): retrying in %.0f s", exc, delay)
                await self._discard_backend()
                await self._sleep(delay)
                delay = min(delay * 2, self._max_retry_s)
        finally:
            await self._discard_backend()

    async def _sleep(self, seconds: float) -> None:
        assert self._closing is not None
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._closing.wait(), seconds)

    async def _discard_backend(self) -> None:
        voice, backend = self._voice, self._backend
        self._voice = None
        self._backend = None
        if voice is not None:
            with contextlib.suppress(Exception):
                await voice.disconnect()
        if backend is not None:
            with contextlib.suppress(Exception):
                await backend.close()

    async def _watch(self) -> None:
        """Keep the voice connection alive until closing or the backend dies."""
        assert self._closing is not None and self._backend is not None
        while not self._closing.is_set() and self._backend.alive():
            voice = self._voice
            if self._target is not None and (voice is None or not voice.is_connected()):
                self._unready_since = None
                await self._sync()
            elif voice is not None and voice.is_connected():
                await self._check_ready(voice)
            await self._sleep(self._watch_s)

    async def _check_ready(self, voice: Voice) -> None:
        """Joined but the encryption never gets ready (it happens on some starts): keep
        trying in the background, joining again with growing pauses, and say when it works."""
        if voice.is_ready():
            if self._unready_since is not None or self._degraded:
                self._unready_since, self._rejoins = None, 0
                self._degraded = False
                logger.info("Discord: voice encryption is ready, the engineer speaks there again")
            return
        now = time.monotonic()
        if self._unready_since is None:
            self._unready_since = now
            return
        if self._rejoins >= self._max_rejoins:
            pause = self._rejoin_s  # the last try has had its time
        else:
            pause = min(self._rejoin_s * 2**self._rejoins, max(self._max_retry_s, self._rejoin_s))
        if now - self._unready_since < pause or self._target is None:
            return
        if self._rejoins >= self._max_rejoins:
            await self._give_up(voice)
            return
        self._rejoins += 1
        logger.warning(
            "Discord: voice encryption still not ready, joining again (try %d); "
            "the engineer speaks on the local output meanwhile",
            self._rejoins,
        )
        async with self._lock:  # type: ignore[union-attr]
            self._voice = None
            with contextlib.suppress(Exception):
                await voice.disconnect()
        await self._sync()
        self._unready_since = time.monotonic()

    async def _give_up(self, voice: Voice) -> None:
        """The encryption never gets ready: leave the channel and stay on the local output
        for the rest of the session (``retry`` lets the driver try again). Said once."""
        logger.warning(
            "Discord: the voice encryption did not get ready after %d new tries: "
            "the engineer speaks on the local output for the rest of the session. "
            "Press 'Riprova Discord' in the panel to try again. %s",
            self._max_rejoins,
            self._diagnostics(voice),
        )
        self._gave_up = True
        self._degraded = True
        self._unready_since = None
        async with self._lock:  # type: ignore[union-attr]
            self._voice = None
            with contextlib.suppress(Exception):
                await voice.disconnect()
        self._notice("discord_off")

    def _diagnostics(self, voice: Voice | None) -> str:
        describe = getattr(voice, "diagnostics", None)
        try:
            return str(describe()) if callable(describe) else ""
        except Exception:
            return ""

    def _notice(self, kind: str) -> None:
        handler = self.on_notice
        if handler is None:
            return
        try:
            handler(kind)
        except Exception:
            logger.exception("Discord notice %s not delivered", kind)

    def retry(self) -> bool:
        """Try Discord again after the output gave up (or while it is on the local output).
        Safe to call from any thread. False if the output is not running."""
        loop = self._loop
        if loop is None or self._thread is None:
            return False
        with contextlib.suppress(RuntimeError):  # loop already closed
            loop.call_soon_threadsafe(self._reset_and_sync)
        return True

    def _reset_and_sync(self) -> None:
        logger.info("Discord: trying again at the driver's request")
        self._gave_up = False
        self._rejoins = 0
        self._unready_since = None
        self._retry_task = asyncio.ensure_future(self._retry_join())

    async def _retry_join(self) -> None:
        voice = self._voice
        if voice is not None and voice.is_connected() and not voice.is_ready():
            self._voice = None
            with contextlib.suppress(Exception):
                await voice.disconnect()
        if self._backend is not None and self._lock is not None:
            await self._sync()

    def status(self) -> dict[str, object]:
        """Where the sound goes now, for the panel: ``mode`` is ``discord`` or ``local`` and
        ``state`` says why (ready, connecting, gave_up, not_in_channel)."""
        voice = self._voice
        if self._gave_up:
            state = "gave_up"
        elif voice is not None and voice.is_ready():
            state = "ready"
        elif voice is not None or self._target is not None:
            state = "connecting"
        else:
            state = "not_in_channel"
        return {
            "mode": "discord" if state == "ready" else "local",
            "state": state,
            "rejoins": self._rejoins,
        }

    async def _on_user_channel(self, channel_id: int | None) -> None:
        self._target = channel_id
        await self._sync()

    async def _sync(self) -> None:
        """Make the bot's voice connection match the channel the user is in."""
        assert self._lock is not None and self._backend is not None
        if self._gave_up and self._target is not None:
            return  # no more tries until the driver asks
        async with self._lock:
            target, voice = self._target, self._voice
            try:
                if target is None:
                    if voice is not None:
                        self._voice = None
                        await voice.disconnect()
                        logger.info("Discord: you left the voice channel, so did the engineer")
                    return
                if voice is not None and voice.is_connected():
                    if voice.channel_id != target:
                        await voice.move_to(target)
                        logger.info("Discord: following you to another voice channel")
                    return
                if voice is not None:
                    self._voice = None
                    with contextlib.suppress(Exception):
                        await voice.disconnect()
                self._voice = await self._backend.join(target)
                logger.info("Discord: the engineer joined your voice channel")
                await self._wait_ready(self._voice, self._ready_timeout_s)
            except DiscordFatal:
                raise
            except Exception as exc:
                self._voice = None
                if not self._degraded:
                    logger.warning("Discord: cannot join your voice channel (%s)", exc)
                else:
                    logger.debug("Discord: join failed again (%s)", exc)

    async def _wait_ready(self, voice: Voice, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while not voice.is_ready():
            if time.monotonic() >= deadline or not voice.is_connected():
                logger.warning(
                    "Discord: voice encryption not ready after %.0f s (%s)",
                    timeout_s,
                    self._diagnostics(voice),
                )
                return False
            await asyncio.sleep(0.05)
        return True

    # --- delay of a sound ---------------------------------------------------------------

    def measure_latency(self) -> float | None:
        """Measure the local fallback, which plays whenever Discord cannot."""
        measure = getattr(self._fallback, "measure_latency", None)
        return measure() if callable(measure) else None

    def latency_s(self) -> float | None:
        """How late a sound is, as far as this computer can tell: one frame of 20 ms plus half
        the round trip to Discord's voice server. What the voice channel and the console add
        on the way to the headphones cannot be measured from here: the driver sets it with the
        beep calibration. While the clips go to the local fallback, that one's delay."""
        voice = self._voice
        if voice is not None and not self._degraded:
            rtt = getattr(voice, "rtt_s", None)
            return FRAME_S + (rtt / 2 if rtt else 0.0)
        local = getattr(self._fallback, "latency_s", None)
        return local() if callable(local) else None

    # --- AudioOutput ----------------------------------------------------------------

    def play(self, audio: AudioClip) -> None:
        # A stop() that came before this call is for this clip: honour it, like LocalOutput.
        if self._stop.is_set():
            self._stop.clear()
            return
        try:
            self._play(audio)
        finally:
            self._stop.clear()

    def _play(self, audio: AudioClip) -> None:
        loop = self._loop
        voice = self._voice
        if loop is None or voice is None:
            self._play_fallback(audio, "not in a voice channel")
            return
        if not voice.is_ready():
            # Never wait for Discord: a sentence or a beep that cannot go out now goes to the
            # local output now (a late beep is worse than none).
            self._play_fallback(audio, "voice encryption not ready")
            return
        try:
            pcm = to_discord_pcm(audio.pcm, audio.sample_rate_hz, audio.channels)
        except ValueError as exc:
            self._play_fallback(audio, str(exc))
            return
        future = asyncio.run_coroutine_threadsafe(self._play_on_discord(pcm), loop)
        try:
            future.result(timeout=audio.duration_s + self._play_margin_s)
        except DiscordUnavailable as exc:
            self._play_fallback(audio, str(exc))
        except Exception as exc:  # timeout or an error while sound was already going out
            future.cancel()
            logger.warning("Discord playback failed (%s)", exc)
        else:
            self._note_available()
        finally:
            self._set_playing(None)

    async def _play_on_discord(self, pcm: bytes) -> None:
        voice = self._voice
        if voice is None or not voice.is_connected():
            raise DiscordUnavailable("not connected to the voice channel")
        if not voice.is_ready():
            raise DiscordUnavailable("voice encryption not ready")
        if self._stop.is_set():
            return
        self._set_playing("discord")
        self.last_played_on = "discord"
        await voice.play(pcm)

    def _play_fallback(self, audio: AudioClip, reason: str) -> None:
        if not self._degraded:
            logger.warning("Discord not available (%s): speaking on the local output", reason)
            self._degraded = True
        self._set_playing("fallback")
        self.last_played_on = "local"
        try:
            self._fallback.play(audio)
        finally:
            self._set_playing(None)

    def _note_available(self) -> None:
        if self._degraded:
            self._degraded = False
            logger.info("Discord is back: the engineer speaks there again")

    def _set_playing(self, where: str | None) -> None:
        with self._state:
            self._playing_on = where

    def stop(self) -> None:
        self._stop.set()
        with self._state:
            where = self._playing_on
        if where == "fallback":
            self._fallback.stop()
        elif where == "discord" and self._loop is not None:
            voice = self._voice
            if voice is not None:
                with contextlib.suppress(RuntimeError):
                    self._loop.call_soon_threadsafe(voice.cut)
