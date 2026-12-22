"""The running part of the coach: the laps published on ``lap.completed``.

Every lap is first kept in the library. Every lap of the player is saved; for the
other cars ``save_other_cars`` decides: by default only each car's best clean lap
of the session (complete, valid, no pit lane), which is what a reference needs, so
a race of twenty cars does not fill the disk.

Then each lap of the player is compared with its reference (``session.py``): the
summary goes on ``coach.summary`` and, if one corner cost enough, one piece of
advice on ``engineer.event`` for the radio. All of this happens in a worker
thread, never inside a bus handler.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from muretto.coach import ghost as coach_ghost
from muretto.coach import tools as coach_tools
from muretto.coach.config import CoachConfig
from muretto.coach.fit import mend
from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary
from muretto.coach.reference import clean as trace_clean
from muretto.coach.session import SessionCoach
from muretto.coach.summary import (
    advice,
    corner_reference_event,
    reference_event,
    reference_key,
    setup_event,
)
from muretto.core.bus import COACH_SUMMARY, ENGINEER_EVENT, LAP_COMPLETED
from muretto.core.types import LapTrace, SessionType

if TYPE_CHECKING:
    from collections.abc import Callable

    from muretto.app import AppContext

logger = logging.getLogger(__name__)

STOP_TIMEOUT_S = 10.0


def clean(trace: LapTrace) -> bool:
    """A lap fit to be a reference: seen whole, valid, no pit lane."""
    return trace_clean(trace) and trace.context.lap_time_ms is not None


class LapKeeper:
    """Decides which laps go to the library, and saves them. Used by the running
    module and by ``muretto coach extract``, so both keep the same laps."""

    def __init__(self, library: LapLibrary, save_other_cars: str) -> None:
        self.library = library
        self.save_other_cars = save_other_cars
        # (session, car) -> (lap time, file) of the best lap kept for another car.
        self._best: dict[tuple[int | None, int], tuple[int, Path]] = {}
        self.saved = 0  # files written
        self.kept: set[Path] = set()  # files written and still there

    def keep(self, trace: LapTrace) -> Path | None:
        """Save the lap if the policy wants it. Never raises: the race goes on."""
        try:
            return self._keep(trace)
        except OSError as exc:
            logger.error(
                "Cannot save lap %d of car %d: %s",
                trace.context.lap,
                trace.context.car_index,
                exc,
            )
            return None

    def _keep(self, trace: LapTrace) -> Path | None:
        context = trace.context
        if context.is_player or self.save_other_cars == "all":
            return self._save(trace)
        ghost = coach_ghost.is_ghost(trace)
        if self.save_other_cars == "none":
            if ghost:
                logger.info(
                    "Ghost lap %s not saved: 'save_other_cars' is none", coach_ghost.which(trace)
                )
            return None
        mended = mend(trace)
        if not clean(mended):
            if ghost:
                logger.info(
                    "Ghost lap %s not saved: %s",
                    coach_ghost.which(trace),
                    coach_ghost.why_not_full(mended),
                )
            return None
        key = (context.session_uid, context.car_index)
        best = self._best.get(key)
        assert context.lap_time_ms is not None  # checked by clean()
        if best is not None and best[0] <= context.lap_time_ms:
            if ghost:
                logger.info(
                    "Ghost lap %s not saved: not faster than the one already kept",
                    coach_ghost.which(trace),
                )
            return None
        path = self._save(trace)
        if best is not None and best[1] != path and self.library.delete(best[1]):
            self.kept.discard(best[1])
        self._best[key] = (context.lap_time_ms, path)
        return path

    def _save(self, trace: LapTrace) -> Path:
        path = self.library.save(trace).resolve()
        self.saved += 1
        self.kept.add(path)
        for removed in self.library.enforce_limit():
            self.kept.discard(removed)
            logger.info("Lap library over its limit: removed %s", removed.name)
        return path


def library_from(config: CoachConfig) -> LapLibrary:
    return LapLibrary(Path(config.library_directory), max_mb=config.max_library_mb)


class CoachModule:
    def __init__(self, ctx: AppContext) -> None:
        self._bus = ctx.bus
        self.config = ctx.config.section("coach", CoachConfig)
        self.library = library_from(self.config)
        self.keeper = LapKeeper(self.library, self.config.save_other_cars)
        self.coach = SessionCoach(self.library, progressive=self.config.progressive)
        coach_tools.latest.library = self.library  # where `corner_info` finds the corner map
        self._failures = 0
        self._told_reference: tuple | None = None  # the reference last said on the radio
        self._told_why: str | None = None  # the reason last logged for a lap not compared
        self._told_setup: set[tuple] = set()  # setting advice and effects already said
        self._queue: asyncio.Queue[LapTrace | None] = asyncio.Queue()  # None: stop
        self._task: asyncio.Task[None] | None = None
        self._unsubscribe: Callable[[], None] | None = None

    @property
    def saved(self) -> int:
        return self.keeper.saved

    def keep(self, trace: LapTrace) -> Path | None:
        return self.keeper.keep(trace)

    async def start(self) -> None:
        self._unsubscribe = self._bus.subscribe(LAP_COMPLETED, self._queue.put_nowait)
        self._task = asyncio.create_task(self._worker(), name="coach-library")

    async def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._task is not None:
            # Laps already received, and the one being written, are finished first.
            self._queue.put_nowait(None)
            try:
                await asyncio.wait_for(asyncio.shield(self._task), STOP_TIMEOUT_S)
            except TimeoutError:
                logger.warning("Lap library still writing after %.0f s: stopped", STOP_TIMEOUT_S)
                self._task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._task
            self._task = None

    async def _worker(self) -> None:
        while (trace := await self._queue.get()) is not None:
            path = await asyncio.to_thread(self.keep, trace)
            await self._ghost(trace, path)
            await self._coach(trace)

    async def _ghost(self, trace: LapTrace, path: Path | None) -> None:
        """A time trial ghost faster than the reference is put forward, never swapped in."""
        if path is None or not coach_ghost.is_ghost(trace):
            return
        try:
            told = await asyncio.to_thread(coach_ghost.propose, self.library, trace, path)
        except (OSError, LapFileError):
            logger.exception("Cannot propose the ghost lap")
            return
        if told is not None:
            logger.info(
                "Ghost lap %s by %s is faster than the reference: 'muretto coach reference "
                "accept' makes it the reference",
                told.data["lap_time"],
                told.data["driver"],
            )
            await self._bus.publish(ENGINEER_EVENT, told)

    async def _coach(self, trace: LapTrace) -> None:
        try:
            summary = await asyncio.to_thread(self.coach.add, trace)
        except Exception:
            # A bug in the analysis must not stop the library or the race.
            self._failures += 1
            if self._failures == 1:
                logger.exception("Coach analysis failed (further failures not logged)")
            return
        if summary is None:
            # The tools answer from the session coach's last comparison: reset with the
            # session, so a race never talks about the comparison of a time trial.
            coach_tools.latest.comparison = self.coach.last_comparison
            coach_tools.latest.why = self.coach.why
            # Said once: every lap another car ends comes through here with the same reason.
            if trace.context.is_player and self.coach.why and self.coach.why != self._told_why:
                logger.info("Coach: lap %d not compared: %s", trace.context.lap, self.coach.why)
            if trace.context.is_player:
                self._told_why = self.coach.why
            return
        self._told_why = None
        coach_tools.latest.why = None
        worst = next((f for f in summary.findings if f.kind == "time"), None)
        logger.info(
            "Coach: lap %d against the %s lap%s%s",
            summary.lap,
            summary.reference,
            f", {summary.lap_delta_s:+.3f} s" if summary.lap_delta_s is not None else "",
            f"; turn {worst.corner} costs {worst.loss_s:.2f} s ({worst.cause or 'cause unknown'})"
            if worst
            else "",
        )
        coach_tools.latest.comparison = self.coach.last_comparison
        await self._bus.publish(COACH_SUMMARY, summary)
        if self.coach.one_shot:
            return  # one-shot qualifying: the summary is there to be asked for, nothing is said
        session_type = trace.context.session_type or SessionType.UNKNOWN
        key = reference_key(summary)
        if key != self._told_reference:
            told = reference_event(summary, session_type, speak_in_race=self.config.speak_in_race)
            if told is not None:
                self._told_reference = key
                await self._bus.publish(ENGINEER_EVENT, told)
        event = advice(
            summary,
            trace.context.session_type or SessionType.UNKNOWN,
            speak_in_race=self.config.speak_in_race,
            min_loss_s=self.config.min_loss_s,
        )
        if event is None:  # at most one piece of advice a lap: the settings fill a free one
            told = setup_event(
                summary,
                self._told_setup,
                trace.context.session_type or SessionType.UNKNOWN,
                speak_in_race=self.config.speak_in_race,
            )
            if told is not None:
                self._told_setup.add(told[1])
                await self._bus.publish(ENGINEER_EVENT, told[0])
        if event is not None:
            racing = trace.context.session_type is SessionType.RACE
            with_whom = corner_reference_event(summary, event, racing=racing)
            if with_whom is not None:
                await self._bus.publish(ENGINEER_EVENT, with_whom)
            await self._bus.publish(ENGINEER_EVENT, event)
