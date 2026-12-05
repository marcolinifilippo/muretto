"""The running part of the aids area: keeps the policy up to date and plays the braking beeps."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING

from muretto.core.bus import COACH_SUMMARY, SESSION_STARTED, STATE_UPDATED
from muretto.core.config import ConfigError, load_config
from muretto.core.interfaces import AudioClip
from muretto.core.types import CoachSummary, PitStatus, RaceState, SessionInfo

from .beeps import LATE_S, Beep, BeepPlanner, Sample, count_beep, point_beep
from .config import AidsConfig
from .policy import AidsPolicy, column_of

if TYPE_CHECKING:
    from muretto.aids.brakepoints import BrakeMap
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

STALE_S = 0.6  # a position older than this says nothing about where the car is now
TICK_S = 0.1  # the beep task looks at its plan at least this often
FIRED_KEEP_S = 30.0
CALIBRATION_POINT = "line"

_active: AidsPolicy | None = None
_reload: Callable[[], None] | None = None
_module: AidsModule | None = None
_calibrate: Callable[[bool], None] | None = None

PlayBeep = Callable[[AudioClip], Awaitable[None]]
Latency = Callable[[], float | None]


def active_policy() -> AidsPolicy:
    """The policy of the running app. Without one (tests, other commands) everything passes."""
    global _active
    if _active is None:
        _active = AidsPolicy()
    return _active


def request_reload() -> bool:
    """Ask the running app to read ``[aids]`` again. Safe to call from any thread."""
    reload = _reload
    if reload is None:
        return False
    reload()
    return True


def request_calibration(on: bool) -> bool:
    """Start or end the beep calibration: the beeps count down to the start/finish line on
    every lap, whatever the session. Safe to call from any thread."""
    calibrate = _calibrate
    if calibrate is None:
        return False
    calibrate(on)
    return True


def register_beep_output(play: PlayBeep, latency_s: Latency) -> None:
    """The radio tells where beeps are played and how late its output is. Without it the beeps
    are not played."""
    if _module is not None:
        _module.player, _module.output_latency = play, latency_s


def unregister_beep_output(play: PlayBeep) -> None:
    if _module is not None and _module.player is play:
        _module.player, _module.output_latency = None, None


def braking_zone_within(seconds: float) -> bool:
    """True if a countdown of beeps starts within ``seconds`` or is going on. The radio asks
    it before it starts a sentence, which must not run into the beeps."""
    return _module.zone_within(seconds) if _module is not None else False


def track_key(session: SessionInfo) -> str | None:
    """The folder name of the track, as the lap library names it."""
    if session.track_name:
        slug = re.sub(r"[^a-z0-9]+", "-", session.track_name.lower()).strip("-")
        if slug:
            return slug
    if session.track_id is not None:
        return f"track-{session.track_id}"
    return None


class AidsModule:
    def __init__(self, ctx: AppContext, clock: Callable[[], float] = time.time) -> None:
        self._bus = ctx.bus
        self._path = ctx.config.path
        self._ctx = ctx
        self._clock = clock
        self.policy = AidsPolicy(ctx.config.section("aids", AidsConfig))
        self._loop: asyncio.AbstractEventLoop | None = None
        self._unsubscribe: list[Callable[[], None]] = []
        # Braking beeps.
        self.player: PlayBeep | None = None
        self.output_latency: Latency | None = None
        self._planner = BeepPlanner(self.policy.config.beep_interval_s)
        self._brake_map: BrakeMap | None = None
        self._session_uid: int | None = None
        self._track: str | None = None
        self._column = "race"
        self._sample: Sample | None = None
        self._plan: list[Beep] = []
        self._fired: dict[tuple[str, int], float] = {}
        self._calibrating = False
        self._worst = None
        self._library = None
        self._wake = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._loading: asyncio.Task[None] | None = None
        self._clips: tuple[AudioClip, AudioClip] | None = None
        self._length_m: float | None = None
        self._playing: set[asyncio.Task[None]] = set()

    # --- lifecycle ------------------------------------------------------------------

    async def start(self) -> None:
        global _active, _reload, _module, _calibrate
        self._loop = asyncio.get_running_loop()
        _active = self.policy
        _reload = self._threadsafe(self.reload)
        _calibrate = self._threadsafe_calibrate
        _module = self
        self._unsubscribe = [
            self._bus.subscribe(STATE_UPDATED, self._on_state),
            self._bus.subscribe(COACH_SUMMARY, self._on_summary),
            self._bus.subscribe(SESSION_STARTED, self._on_session),
        ]
        self._task = asyncio.create_task(self._run_beeps(), name="aids-beeps")

    async def stop(self) -> None:
        global _active, _reload, _module, _calibrate
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        for task in (self._task, self._loading, *self._playing):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        self._task = self._loading = None
        if _active is self.policy:
            _active = None
        if _module is self:
            _module = None
        _reload = None
        _calibrate = None

    def _threadsafe(self, call: Callable[[], None]) -> Callable[[], None]:
        def request() -> None:
            if self._loop is not None:
                self._loop.call_soon_threadsafe(call)

        return request

    def _threadsafe_calibrate(self, on: bool) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self.set_calibration, on)

    def reload(self) -> None:
        """Read ``[aids]`` again. A file that does not load leaves the settings as they are."""
        if self._path is None:
            return
        try:
            self.policy.config = load_config(self._path).section("aids", AidsConfig)
        except ConfigError as exc:
            logger.warning("Aids not reloaded, the old settings stay: %s", exc)
            return
        self._planner.interval_s = self.policy.config.beep_interval_s
        self._plan = []
        logger.info("Aids settings reloaded")

    # --- what the beeps are about -----------------------------------------------------

    def set_calibration(self, on: bool) -> None:
        self._calibrating = on
        self._plan = []
        if on:
            logger.info("Beep calibration on: the beeps count down to the start/finish line")
        else:
            logger.info("Beep calibration off")
        self._wake.set()

    def _on_session(self, session: SessionInfo) -> None:
        self._forget_session(session)

    def _forget_session(self, session: SessionInfo) -> None:
        self._session_uid = session.session_uid
        self._track = track_key(session)
        self._brake_map = None
        self._plan = []
        self._fired.clear()
        if self._worst is not None:
            self._worst.clear()
        self._start_loading(session)

    def _start_loading(self, session: SessionInfo) -> None:
        """The map of a time trial (and of "best" elsewhere) comes from the saved laps."""
        if self._loading is not None:
            self._loading.cancel()
        config = self.policy.config
        column = column_of(session.session_type)
        if column != "time_trial" and config.reference_for_beeps != "best":
            return  # race and qualifying against the others: from the first compared lap
        if self._track is None:
            return
        prefer = "chosen" if column == "time_trial" else "best"
        self._loading = asyncio.create_task(self._load_map(self._track, prefer, self._session_uid))

    async def _load_map(self, track: str, prefer: str, session_uid: int | None) -> None:
        try:
            brake_map = await asyncio.to_thread(self._read_library, track, prefer)
        except Exception:
            logger.exception("Braking points not read from the lap library")
            return
        if (
            brake_map is not None
            and session_uid == self._session_uid
            and self._brake_map is None  # a compared lap came first: it is the better one
        ):
            logger.info(
                "Braking beeps: %d braking points of the %s lap of %s",
                len(brake_map.points), brake_map.source, track,
            )  # fmt: skip
            self._brake_map = brake_map

    def _read_library(self, track: str, prefer: str) -> BrakeMap | None:
        from muretto.aids.brakepoints import from_library
        from muretto.coach.config import CoachConfig
        from muretto.coach.library import LapLibrary

        config = self._ctx.config.section("coach", CoachConfig)
        library = LapLibrary(Path(config.library_directory), max_mb=config.max_library_mb)
        return from_library(library, track, prefer=prefer)

    def _on_summary(self, summary: CoachSummary) -> None:
        from muretto.aids.brakepoints import WorstCorners, from_comparison
        from muretto.coach.tools import latest

        if summary.session_uid != self._session_uid:
            return
        if self._worst is None:
            self._worst = WorstCorners()
        self._worst.add(summary)
        comparison = latest.comparison
        if comparison is None:
            return
        config = self.policy.config
        if column_of(comparison.lap.context.session_type) != "time_trial" and (
            config.reference_for_beeps == "best"
        ):
            return  # the driver's own best lap, from the library, not what the coach used
        found = from_comparison(comparison)
        if found is not None:
            self._brake_map = found

    def _wanted_map(self) -> BrakeMap | None:
        """The map for what is wanted now: calibration, or the corners the settings ask for."""
        if self._calibrating:
            return self._calibration_map()
        if self._brake_map is None or self._brake_map.track != self._track:
            return None
        config = self.policy.config
        if not config.beeps_on(self._column):
            return None
        if config.beep_corners == "worst" and self._worst is not None:
            labels = self._worst.labels()
            if labels:
                return self._brake_map.only(labels)
        return self._brake_map

    def _calibration_map(self) -> BrakeMap | None:
        from muretto.aids.brakepoints import BrakeMap, BrakePoint

        length = self._length_m
        if not length or self._track is None:
            return None
        return BrakeMap(self._track, length, (BrakePoint(CALIBRATION_POINT, 0.0),), "calibration")

    def _on_state(self, state: RaceState) -> None:
        session_type = state.session.session_type
        self.policy.session_type = session_type
        self._column = column_of(session_type)
        if state.session.session_uid != self._session_uid and state.session.session_uid:
            self._forget_session(state.session)
        self._length_m = state.session.track_length_m
        player = state.player
        in_pit = player.pit_status not in (None, PitStatus.NONE)
        if player.lap_distance_m is None or player.speed_kph is None or in_pit:
            self._sample = None
            self._plan = []
            return
        self._sample = Sample(state.timestamp, player.lap_distance_m, player.speed_kph)
        self._replan()
        self._wake.set()

    def _delay_s(self) -> float:
        measured = self.output_latency() if self.output_latency is not None else None
        return (measured or 0.0) + self.policy.config.beep_lead_s

    def _replan(self) -> None:
        sample = self._sample
        brake_map = self._wanted_map()
        if sample is None or brake_map is None or self.player is None:
            self._plan = []
            return
        beeps = self._planner.plan(brake_map, sample, delay_s=self._delay_s())
        self._plan = [beep for beep in beeps if beep.key not in self._fired]

    def zone_within(self, seconds: float) -> bool:
        sample, brake_map = self._sample, self._wanted_map()
        if sample is None or brake_map is None or self.player is None:
            return False
        now = self._clock()
        if now - sample.timestamp > STALE_S:
            return False
        return self._planner.zone_within(
            brake_map, sample, now=now, seconds=seconds, delay_s=self._delay_s()
        )

    # --- playing ----------------------------------------------------------------------

    async def _run_beeps(self) -> None:
        while True:
            await self._next_beep()

    async def _next_beep(self) -> None:
        now = self._clock()
        sample = self._sample
        if sample is not None and now - sample.timestamp > STALE_S:
            self._plan = []  # the game stopped talking: the plan is not about now
        if not self._plan:
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), TICK_S)
            return
        beep = self._plan[0]
        wait = beep.at - now
        if wait > 0:
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), min(wait, TICK_S))
            return  # a new plan may have moved it: look again
        self._plan.pop(0)
        self._fired[beep.key] = now  # played or dropped, it is not planned again
        self._fired = {k: t for k, t in self._fired.items() if now - t < FIRED_KEEP_S}
        if -wait > LATE_S:
            logger.debug(
                "Beep %d of corner %s dropped: %.0f ms late", beep.index, beep.label, -wait * 1000
            )
            return
        # Its own task: playing a beep must not delay the next one.
        task = asyncio.create_task(self._play(beep), name="aids-beep")
        self._playing.add(task)
        task.add_done_callback(self._playing.discard)

    async def _play(self, beep: Beep) -> None:
        play = self.player
        if play is None:
            return
        if self._clips is None:
            self._clips = (count_beep(), point_beep())
        clip = self._clips[1] if beep.index == self._planner.count - 1 else self._clips[0]
        try:
            await play(clip)
        except Exception:
            logger.exception("Beep not played")
