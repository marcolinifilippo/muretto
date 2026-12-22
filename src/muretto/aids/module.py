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

from muretto.coach.shape import shape_key
from muretto.core.bus import (
    COACH_SUMMARY,
    ENGINEER_EVENT,
    GAME_EVENT,
    RADIO_CONTROL,
    SESSION_STARTED,
    STATE_UPDATED,
)
from muretto.core.catalog import CatalogError
from muretto.core.config import ConfigError, load_config
from muretto.core.interfaces import AudioClip
from muretto.core.types import (
    CoachSummary,
    EngineerEvent,
    GameEvent,
    GameEventType,
    PitStatus,
    Priority,
    RaceState,
    SafetyCarStatus,
    SessionInfo,
)
from muretto.strategy.rules.common import display_name, laps_to_go

from . import ers
from .beeps import LATE_S, Beep, BeepPlanner, Sample, count_beep, point_beep
from .config import AidsConfig
from .landmarks import FILE_NAME, Calibrator, LandmarkStore, spoken_sign
from .policy import AidsPolicy, column_of

if TYPE_CHECKING:
    from muretto.aids.brakepoints import BrakeMap
    from muretto.app import AppContext

logger = logging.getLogger(__name__)

STALE_S = 0.6  # a position older than this says nothing about where the car is now
TICK_S = 0.1  # the beep task looks at its plan at least this often
FIRED_KEEP_S = 30.0
CALIBRATION_POINT = "line"
# The battery plan comes this long after the first state of a session: after the briefing.
PLAN_AFTER_S = 12.0
PLAN_VALID_S = 90.0
PLAN_MAX_SPENDS = 2  # straights named in the talk: the rest is there on request
REMIND_EVERY_LAPS = 4  # at most one battery reminder in this many laps
RIVAL_EVERY_LAPS = 3  # and at most one word about a rival's battery

_active: AidsPolicy | None = None
_reload: Callable[[], None] | None = None
_module: AidsModule | None = None
_calibrate: Callable[[bool], None] | None = None
_test_beeps: Callable[[], None] | None = None
_landmarks: Callable[[bool], None] | None = None
SIGN_EVENTS = ("coach.mistake.brakes_early", "coach.mistake.overshoots")

# Plays a beep that is due at ``due_at`` (Unix seconds) and says where it went: "discord",
# "local" (the computer's own output) or "late" (not played: it could not be in time).
PlayBeep = Callable[..., Awaitable[str | None]]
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


def request_test_beeps() -> bool:
    """Play a countdown of three beeps right now, whatever the session ("Prova bip" in the
    panel). Safe to call from any thread. False if the aids are not running."""
    test = _test_beeps
    if test is None:
        return False
    test()
    return True


def request_landmarks(on: bool) -> bool:
    """Start or end marking the braking boards. Safe to call from any thread. False if the
    aids are not running."""
    call = _landmarks
    if call is None:
        return False
    call(on)
    return True


def sign_for(event: EngineerEvent, terms: dict[str, str]) -> str | None:
    """The braking point of a coach event told against a board ("10 metres after the 100"),
    or None: not an event about braking, the aid is off here, or no board is near."""
    return _module.sign_for(event, terms) if _module is not None else None


def landmark_ticks() -> list[dict[str, object]]:
    """The braking boards marked on the track of the session, for the minimap: each one
    ``{"board", "corner", "d"}`` with ``d`` the metres from the line. Empty if none."""
    return _module.landmark_ticks(_module._track) if _module is not None else []


def status() -> dict[str, object] | None:
    """What the beeps are doing, for the panel. None if the aids are not running."""
    return _module.status() if _module is not None else None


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
        self._lap: int | None = None
        self._counts = _new_counts()
        self._last_lap_counts: dict[str, object] | None = None
        # Braking boards.
        self._marking: Calibrator | None = None
        self._marking_lap: int | None = None
        self._presses = 0
        self._spoken = 0
        self._store: LandmarkStore | None = None
        # Battery.
        self._plan_task: asyncio.Task[None] | None = None
        self._energy_plan: ers.EnergyPlan | None = None
        self._plan_corners = None
        self._plan_told = False
        self._first_state_at: float | None = None
        self._reminded_lap: int | None = None
        self._rival_lap: int | None = None
        self._lead_armed = {"ahead": True, "behind": True}
        self._remind_armed: dict[float, bool] = {}

    # --- lifecycle ------------------------------------------------------------------

    async def start(self) -> None:
        global _active, _reload, _module, _calibrate, _test_beeps, _landmarks
        self._loop = asyncio.get_running_loop()
        _active = self.policy
        _reload = self._threadsafe(self.reload)
        _calibrate = self._threadsafe_calibrate
        _test_beeps = self._threadsafe(self._start_test)
        _landmarks = self._threadsafe_landmarks
        _module = self
        self._unsubscribe = [
            self._bus.subscribe(STATE_UPDATED, self._on_state),
            self._bus.subscribe(COACH_SUMMARY, self._on_summary),
            self._bus.subscribe(SESSION_STARTED, self._on_session),
            self._bus.subscribe(GAME_EVENT, self._on_game_event),
        ]
        self._task = asyncio.create_task(self._run_beeps(), name="aids-beeps")

    async def stop(self) -> None:
        global _active, _reload, _module, _calibrate, _test_beeps, _landmarks
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        for task in (self._task, self._loading, self._plan_task, *self._playing):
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
        _test_beeps = None
        _landmarks = None

    def _threadsafe(self, call: Callable[[], None]) -> Callable[[], None]:
        def request() -> None:
            if self._loop is not None:
                self._loop.call_soon_threadsafe(call)

        return request

    def _threadsafe_calibrate(self, on: bool) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self.set_calibration, on)

    def _threadsafe_landmarks(self, on: bool) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self.set_landmark_marking, on)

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
            self._say("system.beep_calibration_on")
            if not self.policy.config.beeps_on(self._column):
                self._say("system.beeps_off_here")
        else:
            logger.info("Beep calibration off")
            self._say("system.beep_calibration_off")
        self._wake.set()

    def _say(self, phrase: str) -> None:
        """Ask the radio to say a phrase of the system catalog."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return  # not running: nobody to say it
        task = loop.create_task(self._bus.publish(RADIO_CONTROL, f"say:{phrase}"))
        self._playing.add(task)
        task.add_done_callback(self._playing.discard)

    def status(self) -> dict[str, object]:
        """For the panel: are the beeps on in each kind of session, is a calibration going,
        where the beeps of the last lap went."""
        config = self.policy.config
        return {
            "on": {
                column: config.beeps_on(column) for column in ("time_trial", "qualifying", "race")
            },
            "column": self._column,
            "calibrating": self._calibrating,
            "has_output": self.player is not None,
            "last_lap": self._last_lap_counts,
        }

    # --- test beeps ---------------------------------------------------------------------

    def _start_test(self) -> None:
        if self.player is None:
            logger.warning("Beep test: no output to play on")
            return
        if not self.policy.config.beeps_on(self._column):
            self._say("system.beeps_off_here")
        task = asyncio.create_task(self._run_test(), name="aids-beep-test")
        self._playing.add(task)
        task.add_done_callback(self._playing.discard)

    async def _run_test(self) -> None:
        """Three beeps, now, at the interval of the settings, the last one longer."""
        interval = self._planner.interval_s
        start = self._clock() + 0.1
        results = []
        for index in range(self._planner.count):
            due = start + index * interval
            await asyncio.sleep(max(0.0, due - self._clock()))
            results.append(await self._play_beep(index, due, "test"))
        logger.info("Beep test: %s", ", ".join(str(r) for r in results))

    def _on_session(self, session: SessionInfo) -> None:
        self._forget_session(session)

    def _forget_session(self, session: SessionInfo) -> None:
        self._session_uid = session.session_uid
        self._track = track_key(session)
        self._brake_map = None
        self._marking = None
        self._energy_plan, self._plan_corners, self._plan_told = None, None, False
        self._first_state_at = self._reminded_lap = self._rival_lap = None
        self._remind_armed = {}
        self._plan = []
        self._fired.clear()
        if self._worst is not None:
            self._worst.clear()
        self._start_loading(session)
        self._start_plan(session)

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
        self._note_lap(state.player.current_lap)
        self._check_energy(state)
        player = state.player
        in_pit = player.pit_status not in (None, PitStatus.NONE)
        if player.lap_distance_m is None or player.speed_kph is None or in_pit:
            self._sample = None
            self._plan = []
            return
        self._sample = Sample(state.timestamp, player.lap_distance_m, player.speed_kph)
        self._replan()
        self._wake.set()

    def _check_energy(self, state: RaceState) -> None:
        """The battery calls: the plan once, a reminder before a straight, a rival's charge."""
        column = self._column
        if self.policy.config.level("ers", column) == "off":
            return
        now = self._clock()
        if self._first_state_at is None:
            self._first_state_at = now
        if (
            not self._plan_told
            and self._energy_plan is not None
            and column != "time_trial"
            and now - self._first_state_at >= PLAN_AFTER_S
        ):
            self._plan_told = True
            self._tell_plan(self._energy_plan)
            self._reminded_lap = state.player.current_lap  # no reminder on top of the plan
        # Behind a safety car the battery fills up by itself: nothing to say about it.
        if state.session.safety_car in (SafetyCarStatus.FULL, SafetyCarStatus.VIRTUAL):
            return
        self._remind(state)
        self._rival(state)

    def _rival(self, state: RaceState) -> None:
        found = ers.rival_with_more_battery(state)
        if found is None:
            for side, car in (("behind", state.car_behind), ("ahead", state.car_ahead)):
                lead = None if car is None else ers.battery_lead_pct(state.player, car)
                if car is None or (lead is not None and lead < ers.LEAD_RESET_PCT):
                    self._lead_armed[side] = True
            return
        car, side, lead = found
        lap = state.player.current_lap
        if not self._lead_armed[side] or _too_soon(self._rival_lap, lap, RIVAL_EVERY_LAPS):
            return
        name = display_name(state, car)
        if name is None:
            return
        self._lead_armed[side] = False
        self._rival_lap = lap
        self._tell(
            f"ers.rival_more_battery.{side}",
            {"driver": name, "diff_pct": round(lead)},
            Priority.NORMAL,
        )

    def _remind(self, state: RaceState) -> None:
        plan, player = self._energy_plan, state.player
        if plan is None or player.lap_distance_m is None or player.ers_store_pct is None:
            return
        if not self._plan_told:
            return  # "the plan says" means nothing before the plan has been said
        # A race only: a flying lap empties the battery by design. Not on the first lap,
        # not on the last (spend it all), and not every other corner.
        lap, left = player.current_lap, laps_to_go(state.session, player)
        if self._column != "race" or lap is None or lap < 2 or left is None or left < 2:
            return
        if _too_soon(self._reminded_lap, lap, REMIND_EVERY_LAPS):
            return
        length = plan.track_length_m
        for spend in plan.spends:
            ahead = (spend.start_m - player.lap_distance_m) % length
            if ahead > ers.REMIND_AHEAD_M * 3:
                self._remind_armed[spend.start_m] = True  # left the zone: ready for next lap
                continue
            if not self._remind_armed.get(spend.start_m, True) or ahead > ers.REMIND_AHEAD_M:
                continue
            if player.ers_store_pct < spend.start_pct - ers.REMIND_BELOW_PCT:
                self._remind_armed[spend.start_m] = False
                self._reminded_lap = lap
                data: dict[str, object] = {
                    "corner": spend.corner.label,
                    "planned_pct": spend.start_pct,
                    "actual_pct": round(player.ers_store_pct),
                }
                key = shape_key(spend.corner)
                if key:
                    data["corner_shape"] = key
                self._tell("ers.reminder", data, Priority.NORMAL)
                return

    def _start_plan(self, session: SessionInfo) -> None:
        if self._plan_task is not None:
            self._plan_task.cancel()
        column = column_of(session.session_type)
        if self._track is None or column == "time_trial":
            return
        mode = ers.RACE if column == "race" else ers.QUALIFYING
        self._plan_task = asyncio.create_task(
            self._load_plan(self._track, mode, session.session_uid)
        )

    async def _load_plan(self, track: str, mode: str, session_uid: int | None) -> None:
        try:
            plan, corners = await asyncio.to_thread(self._read_plan, track, mode)
        except Exception:
            logger.exception("Battery plan not made")
            return
        if session_uid != self._session_uid:
            return
        if isinstance(plan, ers.NoPlan):
            logger.info("No battery plan for %s: %s (%d laps)", track, plan.reason, plan.laps)
            return
        logger.info(
            "Battery plan for %s: %d straights from %d laps", track, len(plan.spends), plan.laps
        )
        self._energy_plan, self._plan_corners = plan, corners

    def _read_plan(self, track: str, mode: str):  # type: ignore[no-untyped-def]
        from muretto.coach.config import CoachConfig
        from muretto.coach.library import LapLibrary

        config = self._ctx.config.section("coach", CoachConfig)
        library = LapLibrary(Path(config.library_directory), max_mb=config.max_library_mb)
        return ers.plan_from_library(library, track, mode)

    def _tell_plan(self, plan: ers.EnergyPlan) -> None:
        """The plan, said once and as one talk: the mode, the main straights, the recovery."""
        lines = [(f"ers.plan.{plan.mode}", {})]
        spends = sorted(plan.spends, key=lambda s: not s.main)[:PLAN_MAX_SPENDS]
        for spend in spends:
            data: dict[str, object] = {"until_pct": spend.until_pct}
            if spend.main:
                lines.append(("ers.plan.main", data))
                continue
            data["corner"] = spend.corner.label
            key = shape_key(spend.corner)
            if key:
                data["corner_shape"] = key
            lines.append(("ers.plan.spend", data))
        for recover in plan.recovers[:1]:
            if recover.first.label == recover.last.label:
                lines.append(("ers.plan.recover_one", {"corner": recover.first.label}))
            else:
                data = {"first": recover.first.label, "last": recover.last.label}
                lines.append(("ers.plan.recover", data))
        main = next((s for s in plan.spends if s.main), None)
        if plan.mode == ers.RACE and main is not None:
            lines.append(("ers.plan.defend", {"reserve_pct": main.start_pct}))
        text = " ".join(filter(None, (self._render(kind, data) for kind, data in lines)))
        if text:
            self._tell("ers.plan.talk", {"text": text}, Priority.NORMAL, PLAN_VALID_S)

    def _render(self, kind: str, data: dict[str, object]) -> str | None:
        """A phrase of the catalog, with the short form of a corner next to its number."""
        catalog, lang = self._ctx.catalog, self._ctx.config.driver.language
        data = dict(data)
        key = data.pop("corner_shape", None)
        words = None if key is None else catalog.terms(lang, "shape").get(str(key))
        if words:
            data["corner"] = f"{data['corner']}, {words},"
        try:
            text = catalog.render(kind, data, lang)
        except CatalogError as exc:
            logger.warning("Battery plan: %s", exc)
            return None
        return text.replace(",,", ",").replace(",:", ":").replace(",.", ".")

    def _note_lap(self, lap: int | None) -> None:
        """One line in the log for every lap: how many beeps played, dropped, and where."""
        if lap is None or lap == self._lap:
            return
        if self._marking is not None and lap != self._marking_lap:
            self._marking_lap = lap
            self._marking_lap_done()
        previous, counts = self._lap, self._counts
        self._lap, self._counts = lap, _new_counts()
        if previous is None:
            return
        on = self.policy.config.beeps_on(self._column)
        if not (on or self._calibrating or any(counts.values())):
            return  # the beeps are off and nothing was tried: nothing to say
        summary: dict[str, object] = {"lap": previous, "on": on, "calibrating": self._calibrating,
                                      **counts}  # fmt: skip
        self._last_lap_counts = summary
        played = counts["discord"] + counts["local"]
        logger.info(
            "Beeps of lap %d: %d played (discord %d, local %d), %d dropped late, "
            "%d not played%s%s",
            previous, played, counts["discord"], counts["local"], counts["dropped"],
            counts["discarded"],
            "" if on else " [beeps are off in this session]",
            " [calibration]" if self._calibrating else "",
        )  # fmt: skip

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

    # --- braking boards -----------------------------------------------------------------

    def _landmark_store(self) -> LandmarkStore:
        if self._store is None:
            from muretto.coach.config import CoachConfig

            config = self._ctx.config.section("coach", CoachConfig)
            self._store = LandmarkStore(Path(config.library_directory) / FILE_NAME)
        return self._store

    def set_landmark_marking(self, on: bool) -> None:
        """Start or end marking the boards: from now on the landmark Action marks one."""
        if not on:
            if self._marking is not None:
                self._finish_marking("landmarks.stopped")
            return
        track = self._track
        if track is None or not self._length_m:
            logger.warning("Landmark marking not started: no session on a known track")
            self._tell("landmarks.no_session", {})
            return
        task = asyncio.create_task(self._start_marking(track, self._length_m))
        self._playing.add(task)
        task.add_done_callback(self._playing.discard)

    async def _start_marking(self, track: str, length_m: float) -> None:
        try:
            corners = await asyncio.to_thread(self._read_corner_map, track)
        except Exception:
            logger.exception("Corner map not read")
            corners = None
        if corners is None:
            self._tell("landmarks.no_map", {})
            return
        self._marking = Calibrator(corners, length_m)
        self._marking_lap = self._lap
        self._presses = 0
        logger.info("Landmark marking on for %s: press the action at each board", track)
        self._tell("landmarks.start", {})

    def _read_corner_map(self, track: str):  # type: ignore[no-untyped-def]
        from muretto.coach.config import CoachConfig
        from muretto.coach.library import LapLibrary
        from muretto.coach.trackmap import map_path, read_map

        config = self._ctx.config.section("coach", CoachConfig)
        library = LapLibrary(Path(config.library_directory), max_mb=config.max_library_mb)
        stored = read_map(map_path(library, track))
        return None if stored is None else stored.corners

    def _on_game_event(self, event: GameEvent) -> None:
        if event.type is not GameEventType.UDP_ACTION or not event.data.get("pressed"):
            return
        if event.data.get("action") != self.policy.config.landmark_action:
            return
        marking, sample = self._marking, self._sample
        if marking is None:
            return
        if sample is None or self._clock() - sample.timestamp > STALE_S * 2:
            self._tell("landmarks.ignored", {})
            return
        press = marking.press(sample.distance_m)
        self._presses += 1
        if press.status == "ok" and press.board is not None and press.corner is not None:
            self._tell("landmarks.marked", {"board": press.board, "corner": press.corner})
            boards = marking.marked.get(press.corner, {})
            if len(boards) == 3 and self._length_m and self._track:
                try:
                    self._landmark_store().set_corner(
                        self._track, self._length_m, press.corner, boards
                    )
                except OSError as exc:
                    logger.warning("Landmarks not saved: %s", exc)
        else:
            self._tell("landmarks.ignored", {})

    def _finish_marking(self, phrase: str) -> None:
        self._marking = None
        self._tell(phrase, {})

    def _marking_lap_done(self) -> None:
        """At the end of a lap of marking: how many corners have their boards, which are left."""
        marking = self._marking
        if marking is None or not self._presses:
            return
        stored = self._landmark_store().track(self._track or "")
        done = set(stored.corners) if stored is not None else set()
        left = [c.label for c in marking.corners.corners if c.label not in done]
        data: dict[str, object] = {"done": len(done), "total": len(marking.corners.corners)}
        if left:
            data["left"] = ", ".join(left[:6]) + (" e altre" if len(left) > 6 else "")
        self._tell("landmarks.summary" if left else "landmarks.complete", data)
        self._presses = 0

    def _tell(
        self,
        kind: str,
        data: dict[str, object],
        priority: Priority = Priority.HIGH,
        valid_s: float | None = None,
    ) -> None:
        """Say a line of the landmark marking through the radio (it goes through the aids table)."""
        self._spoken += 1
        event = EngineerEvent(
            type=kind,
            priority=priority,
            timestamp=self._clock(),
            valid_for_s=valid_s or (8.0 if priority is Priority.HIGH else 20.0),
            dedupe_key=f"landmarks.{self._spoken}",
            data=data,
        )
        try:
            task = asyncio.get_running_loop().create_task(self._bus.publish(ENGINEER_EVENT, event))
        except RuntimeError:
            return
        self._playing.add(task)
        task.add_done_callback(self._playing.discard)

    def sign_for(self, event: EngineerEvent, terms: dict[str, str]) -> str | None:
        """See ``sign_for`` at the top of the module."""
        if (
            event.type not in SIGN_EVENTS
            or self.policy.config.level("landmarks", self._column) == "off"
        ):
            return None
        label = event.data.get("corner")
        track = self._track
        if not isinstance(label, str) or track is None:
            return None
        from muretto.coach.tools import latest

        comparison = latest.comparison
        if comparison is None:
            return None
        found = next((r for r in comparison.corners if r.corner.label == label), None)
        point = None if found is None else found.reference.brake_point_m
        if point is None:
            return None
        return spoken_sign(terms, self._landmark_store().track(track), label, point)

    def landmark_ticks(self, track: str | None) -> list[dict[str, object]]:
        """The marked boards of a track, for the minimap: board, corner, distance in metres."""
        if track is None:
            return []
        found = self._landmark_store().track(track)
        if found is None:
            return []
        return [
            {"board": board, "corner": label, "d": round(d)}
            for label, boards in found.corners.items()
            for board, d in sorted(boards.items())
        ]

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
            self._counts["dropped"] += 1
            return
        # Its own task: playing a beep must not delay the next one.
        task = asyncio.create_task(self._play(beep), name="aids-beep")
        self._playing.add(task)
        task.add_done_callback(self._playing.discard)

    async def _play(self, beep: Beep) -> None:
        await self._play_beep(beep.index, beep.at, beep.label)

    async def _play_beep(self, index: int, due_at: float, label: str) -> str | None:
        play = self.player
        if play is None:
            self._counts["discarded"] += 1
            return None
        if self._clips is None:
            self._clips = (count_beep(), point_beep())
        clip = self._clips[1] if index == self._planner.count - 1 else self._clips[0]
        try:
            where = await play(clip, due_at=due_at)
        except Exception:
            logger.exception("Beep not played")
            self._counts["discarded"] += 1
            return None
        if where == "late":
            self._counts["dropped"] += 1
        elif where == "discord":
            self._counts["discord"] += 1
        else:
            self._counts["local"] += 1
        return where or "local"


def _too_soon(last: int | None, lap: int | None, every: int) -> bool:
    """True if less than ``every`` laps passed since ``last`` (a flashback does not count)."""
    return last is not None and lap is not None and 0 <= lap - last < every


def _new_counts() -> dict[str, int]:
    return {"discord": 0, "local": 0, "dropped": 0, "discarded": 0}
