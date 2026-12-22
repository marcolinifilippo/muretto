"""The running part of the engineer area: the briefing when a session starts, the debrief
when it ends, and the same talks on request (``engineer_briefing``, ``engineer_debrief``)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from muretto.aids.config import AidsConfig
from muretto.coach.config import CoachConfig
from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.module import library_from
from muretto.coach.reference import clean
from muretto.coach.trackmap import stable_map
from muretto.core.bus import (
    ENGINEER_EVENT,
    LAP_COMPLETED,
    RADIO_MESSAGE,
    SESSION_ENDED,
    SESSION_STARTED,
    STATE_UPDATED,
)
from muretto.core.types import (
    EngineerEvent,
    LapContext,
    LapTrace,
    MessageSource,
    Priority,
    RaceState,
    RadioMessage,
    SessionInfo,
    SessionType,
)
from muretto.engineer import talk
from muretto.engineer.losses import CornerLoss, worst_corners
from muretto.engineer.quali import QualiEngineer
from muretto.engineer.undercut import PaceBook, Radar, plan_stop_lap
from muretto.progress import index as progress_index
from muretto.progress.view import Progress

if TYPE_CHECKING:
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

BRIEFING = "briefing.session"
DEBRIEF = "debrief.session"
BRIEFING_VALID_S = 60.0
DEBRIEF_VALID_S = 120.0
WAIT_FOR_DATA_S = 10.0  # at the start of a session the grid and tyres arrive a little later
MAX_SESSION_LAPS = 80
MAX_PAST_LAPS = 40  # the most recent laps of the track read from the library

_active: EngineerModule | None = None


def active_module() -> EngineerModule | None:
    return _active


class EngineerModule:
    def __init__(self, ctx: AppContext, clock: Callable[[], float] = time.time) -> None:
        self._bus = ctx.bus
        self._catalog = ctx.catalog
        self._lang = ctx.config.driver.language
        self._library: LapLibrary = library_from(ctx.config.section("coach", CoachConfig))
        self._history = progress_index.sources_from(ctx.config).index
        aids = ctx.config.section("aids", AidsConfig)
        self._strategy_on = aids.level("strategy", "race") != "off"
        self._clock = clock
        self.state: RaceState | None = None
        self.laps: list[LapTrace] = []  # the player's laps of this session
        self.quali = QualiEngineer(clock)
        self.pace = PaceBook()
        self.radar = Radar(clock)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._briefed: int | None = None  # the session the briefing was said for
        self._task: asyncio.Task[None] | None = None
        self._unsubscribe: list[Callable[[], None]] = []

    async def start(self) -> None:
        global _active
        _active = self
        self._loop = asyncio.get_running_loop()
        subscribe = self._bus.subscribe
        self._unsubscribe = [
            subscribe(STATE_UPDATED, self._on_state),
            subscribe(LAP_COMPLETED, self._on_lap),
            subscribe(SESSION_STARTED, self._on_session_started),
            subscribe(SESSION_ENDED, self._on_session_ended),
        ]

    async def stop(self) -> None:
        global _active
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        if _active is self:
            _active = None

    # --- bus handlers (quick, never block) ---------------------------------

    async def _on_state(self, state: RaceState) -> None:
        self.state = state
        try:
            events = self.quali.update(state)
            events += self.radar.update(
                state, self.pace, self._catalog, self._lang, lambda: plan_stop_lap(state)
            )
        except Exception:
            logger.exception("The qualifying engineer failed (further failures are logged too)")
            return
        for event in events:
            await self._bus.publish(ENGINEER_EVENT, event)

    def _on_lap(self, trace: LapTrace) -> None:
        context = trace.context
        self.pace.add(trace)  # every car's laps: they say what a fresh set is worth
        if not context.is_player:
            return
        if self.laps and self.laps[0].context.session_uid != context.session_uid:
            self.laps = []
        self.laps = [lap for lap in self.laps if lap.context.lap != context.lap]  # a flashback
        self.laps.append(trace)
        del self.laps[:-MAX_SESSION_LAPS]

    def _on_session_started(self, info: SessionInfo | None) -> None:
        self.laps = []
        if info is None or info.session_uid is None:
            return
        if self._task is not None:
            self._task.cancel()
        self._task = asyncio.create_task(self._brief(info.session_uid), name="engineer-briefing")

    async def _on_session_ended(self, info: SessionInfo | None) -> None:
        state = self.state
        if state is None or (info and info.session_uid != state.session.session_uid):
            return
        if not state.player.position:
            return
        # A one-shot qualifying ends on lap 2 before the game sends the best lap.
        lap = state.player.current_lap or 0
        timed = state.player.best_lap_ms or (lap >= 2 and state.player.last_lap_ms)
        if not timed and lap <= 2:
            return  # left the session at once: nothing to sum up
        try:
            said = self.debrief_talk(state)
        except Exception:
            logger.exception("The debrief could not be made")
            return
        if said.text:
            await self._say(
                DEBRIEF, said.text, DEBRIEF_VALID_S, state, f"debrief.{info and info.session_uid}"
            )

    # --- the talks ---------------------------------------------------------

    def send(self, text: str) -> None:
        """Say a talk the driver asked for: straight to the radio, whatever the aids say.
        Safe to call from the thread a tool runs in."""
        loop = self._loop
        if loop is None or not text:
            return
        message = RadioMessage(
            text=text,
            lang=self._lang,
            priority=Priority.NORMAL,
            valid_for_s=DEBRIEF_VALID_S,
            source=MessageSource.RULE,
        )
        loop.call_soon_threadsafe(
            lambda: loop.create_task(self._bus.publish(RADIO_MESSAGE, message))
        )

    async def _brief(self, uid: int) -> None:
        state = await self._wait_for_data(uid)
        if state is None or self._briefed == uid:
            return
        self._briefed = uid
        try:
            # On the grid the strategy rules say grid and tyres themselves, a moment before.
            said = await asyncio.to_thread(
                self.briefing_talk, state, start_said=self._on_the_grid(state)
            )
        except Exception:
            logger.exception("The briefing could not be made")
            return
        if said.text:
            await self._say(BRIEFING, said.text, BRIEFING_VALID_S, state, f"briefing.{uid}")

    def _on_the_grid(self, state: RaceState) -> bool:
        racing = state.session.session_type in (SessionType.RACE, SessionType.SPRINT)
        return racing and self._strategy_on and (state.player.current_lap or 0) <= 1

    async def _wait_for_data(self, uid: int) -> RaceState | None:
        """The first state of this session that has what the briefing needs."""
        deadline = self._clock() + WAIT_FOR_DATA_S
        while True:
            state = self.state
            if state is not None and state.session.session_uid == uid:
                racing = state.session.session_type in (SessionType.RACE, SessionType.SPRINT)
                if not racing or (
                    state.player.grid_position is not None
                    and state.player.compound_visual is not None
                ):
                    return state
                if self._clock() >= deadline:
                    return state
            elif self._clock() >= deadline:
                return None
            await asyncio.sleep(0.5)

    async def _say(self, kind: str, text: str, valid_s: float, state: RaceState, key: str) -> None:
        event = EngineerEvent(
            type=kind,
            priority=Priority.NORMAL,
            timestamp=self._clock(),
            valid_for_s=valid_s,
            dedupe_key=key,
            data={"text": text},
            lap=state.player.current_lap,
        )
        await self._bus.publish(ENGINEER_EVENT, event)

    def past_worst_corners(self, session: SessionInfo, count: int = 3) -> tuple[CornerLoss, ...]:
        """Where the driver lost most on this track in the laps saved before."""
        context = LapContext(
            car_index=0,
            lap=0,
            track_id=session.track_id,
            track_name=session.track_name,
        )
        try:
            saved = self._library.laps(track_folder(context))
        except OSError:
            return ()
        own = [
            trace
            for entry, trace in saved
            if entry.origin == "recorded" and trace.context.is_player
        ]
        return worst_corners(own[-MAX_PAST_LAPS:], count, library=self._library)

    def briefing_talk(self, state: RaceState, *, start_said: bool = False) -> talk.Talk:
        """The briefing for this state (reads the library: not for the event loop)."""
        worst = self.past_worst_corners(state.session)
        return talk.briefing(
            state,
            worst,
            self._catalog,
            self._lang,
            plan=_plan_of(state),
            recurring=self.recurring_error(state.session),
            start_said=start_said,
        )

    def debrief_talk(self, state: RaceState) -> talk.Talk:
        """The debrief for this state, from the laps of this session."""
        return talk.debrief(
            state,
            worst_corners(self.laps, library=self._library),
            self._catalog,
            self._lang,
            since=self.since_before(state.session),
        )

    def _track_history(self, session: SessionInfo) -> tuple[Progress, str]:
        context = LapContext(
            car_index=0, lap=0, track_id=session.track_id, track_name=session.track_name
        )
        return Progress(progress_index.load(self._history)), track_folder(context)

    def recurring_error(self, session: SessionInfo) -> dict[str, Any] | None:
        """The error the driver repeats on this track, from the history (area 14)."""
        try:
            history, track = self._track_history(session)
            return history.recurring(track, not_uid=session.session_uid)
        except Exception:
            logger.exception("The history could not be read for the briefing")
            return None

    def since_before(self, session: SessionInfo) -> tuple[str, str] | None:
        """The corner of that error and how it went today against the sessions before."""
        own = [lap for lap in self.laps if lap.context.session_uid == session.session_uid]
        if not own:
            return None
        try:
            history, track = self._track_history(session)
            error = history.recurring(track, not_uid=session.session_uid)
            first = next((lap for lap in own if clean(lap)), None)
            if error is None or first is None:
                return None
            corners = stable_map(self._library, first, own, store=False)
            verdict = history.since(track, error, own, corners)
        except Exception:
            logger.exception("The history could not be read for the debrief")
            return None
        return None if verdict is None else (error["corner"], verdict)


def _plan_of(state: RaceState) -> Any:
    """The quickest pit plan the rules have right now, None if they have none."""
    try:
        from muretto.strategy.options import strategy_options

        options = strategy_options(state)
    except Exception:
        logger.debug("No pit plan for the briefing", exc_info=True)
        return None
    return options.fastest if options is not None else None
