"""The qualifying engineer: the cut in Q1 and Q2, clear air and battery before the flying lap,
and whether there is time for one more lap.

Pure logic on ``RaceState``: ``QualiEngineer.update`` is given every state and returns the
events to say; nothing here talks to the bus. All numbers are worked out here.

Rules this rests on (the game's 2025 formats, checked on the recordings of 3/12 for 20 cars):
Q1 sends 15 of 20 through, Q2 sends 10; with another number of cars the same shares apply.
The cut is the best lap of the last car that is through. The player is through if their
best lap is as good. In the one-lap qualifying nothing is said: there is no cut to watch.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from muretto.core.types import (
    CarState,
    EngineerEvent,
    PitStatus,
    Priority,
    RaceState,
    SessionType,
)
from muretto.strategy.rules.pace import lap_time_text

ADVANCE_SHARE = {1: 0.75, 2: 0.5}  # of the cars that start the part, how many go on
HYSTERESIS_MS = 50  # being through or out must change by this much to be told again
APPROACH_M = 1200.0  # the launch advice comes in the last stretch before the line
LINE_M = 120.0  # no advice this close to the line: too late to act on
AHEAD_MIN_S = 5.0  # less than this to the car ahead and the lap is held up
MAX_FREE_S = 30  # "free" is never said as more than this
FULL_BATTERY_PCT = 90.0
PIT_TO_LINE_S = 25.0  # from the garage to the line, the pit lane limit included
HURRY_S = 15.0  # a lap that needs the clock to have this much left is "only if you go now"
PIT_STATES = (PitStatus.PITTING, PitStatus.IN_PIT_AREA)


@dataclass(frozen=True, slots=True)
class Cut:
    part: int
    advancing: int  # cars that go through
    cut_ms: int  # best lap of the last car through
    position: int | None  # the player's place among the cars with a time
    best_ms: int | None  # the player's best lap
    through: bool | None  # None until the player has a time
    miss_ms: int | None  # how far the player is from the cut when out
    next_ms: int | None  # best lap of the first car out, when there is one


def cut_of(state: RaceState) -> Cut | None:
    """Where the cut is now, None when it cannot be known (not Q1 or Q2, one lap, or not
    enough cars have a time yet)."""
    session = state.session
    if session.session_type is not SessionType.QUALIFYING or session.one_shot_qualifying:
        return None
    share = ADVANCE_SHARE.get(session.qualifying_part or 0)
    if share is None:
        return None
    advancing = int(len(state.cars) * share + 0.5)
    times = sorted(c.best_lap_ms for c in state.cars if c.best_lap_ms)
    if advancing < 1 or len(times) < advancing:
        return None
    cut_ms = times[advancing - 1]
    mine = state.player.best_lap_ms or None
    through = None if mine is None else mine <= cut_ms
    return Cut(
        part=session.qualifying_part or 0,
        advancing=advancing,
        cut_ms=cut_ms,
        position=None if mine is None else 1 + sum(1 for t in times if t < mine),
        best_ms=mine,
        through=through,
        miss_ms=mine - cut_ms if mine is not None and mine > cut_ms else None,
        next_ms=times[advancing] if len(times) > advancing else None,
    )


def _event(
    kind: str,
    data: dict[str, Any],
    priority: Priority,
    valid_s: float,
    key: str,
    state: RaceState,
    now: float,
) -> EngineerEvent:
    return EngineerEvent(
        type=f"quali.{kind}",
        priority=priority,
        timestamp=now,
        valid_for_s=valid_s,
        dedupe_key=key,
        data=data,
        lap=state.player.current_lap,
    )


def _out_phrase(miss_ms: int) -> tuple[str, dict[str, Any]]:
    """How far from the cut: in tenths under a second, in seconds above."""
    seconds = miss_ms / 1000
    if seconds < 1.0:
        tenths = max(1, round(seconds * 10))
        return ("one" if tenths == 1 else "tenths"), {"tenths": tenths}
    return "seconds", {"miss_s": round(seconds, 1)}


class QualiEngineer:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._key: tuple[int | None, int | None] | None = None
        self._clear()

    def _clear(self) -> None:
        self._told_cut = False
        self._my_best: int | None = None
        self._through: bool | None = None  # what the driver was last told
        self._was_in_pits = False
        self._out_lap = False
        self._launch_said: str | None = None  # "slow" or "go" for this approach
        self._last_to_line: float | None = None

    # --- every state ---------------------------------------------------------

    def update(self, state: RaceState) -> list[EngineerEvent]:
        session = state.session
        if session.session_type is not SessionType.QUALIFYING or session.one_shot_qualifying:
            return []
        key = (session.session_uid, session.qualifying_part)
        if key != self._key:
            self._reset(key)
        found = self._cut_events(state)
        found += self._launch_events(state)
        return found

    def _reset(self, key: tuple[int | None, int | None]) -> None:
        self._clear()
        self._key = key

    # --- the cut ---------------------------------------------------------------

    def _cut_events(self, state: RaceState) -> list[EngineerEvent]:
        cut = cut_of(state)
        if cut is None:
            return []
        now = self._clock()
        uid = self._key
        if cut.best_ms is None:
            if self._told_cut:
                return []
            self._told_cut = True
            data = {"cut_time": lap_time_text(cut.cut_ms)}
            return [_event("cut_info", data, Priority.NORMAL, 25, f"quali.cut.{uid}", state, now)]
        if cut.best_ms != self._my_best:
            self._my_best = cut.best_ms
            self._through = cut.through
            return [self._status(cut, state, now, flipped=False)]
        if self._through is None or cut.through is None:
            return []
        # Others' laps move the cut: tell only when the driver's situation changes.
        if self._through and cut.best_ms > cut.cut_ms + HYSTERESIS_MS:
            self._through = False
            return [self._status(cut, state, now, flipped=True)]
        if not self._through and cut.best_ms <= cut.cut_ms - HYSTERESIS_MS:
            self._through = True
            return [self._status(cut, state, now, flipped=True)]
        return []

    def _status(self, cut: Cut, state: RaceState, now: float, *, flipped: bool) -> EngineerEvent:
        data: dict[str, Any] = {"position": cut.position, "cut_time": lap_time_text(cut.cut_ms)}
        priority = Priority.HIGH if flipped else Priority.NORMAL
        key = f"quali.cut.{self._key}.{cut.best_ms}.{int(self._through or 0)}"
        if cut.through:
            kind = "now_in" if flipped else "cut_in"
            return _event(kind, data, priority, 20, key, state, now)
        size, extra = _out_phrase(cut.miss_ms or 0)
        prefix = "now_out" if flipped else "cut_out"
        return _event(f"{prefix}_{size}", {**data, **extra}, priority, 20, key, state, now)

    # --- the launch lap --------------------------------------------------------

    def _launch_events(self, state: RaceState) -> list[EngineerEvent]:
        player = state.player
        length = state.session.track_length_m
        in_pits = player.pit_status in PIT_STATES
        if self._was_in_pits and not in_pits:
            self._out_lap = True  # just left the pits: this is an out lap
            self._launch_said = None
            self._last_to_line = None
        self._was_in_pits = in_pits
        if not self._out_lap or in_pits or length is None or player.lap_distance_m is None:
            return []
        to_line = _to_line_m(player.lap_distance_m, length)
        last, self._last_to_line = self._last_to_line, to_line
        if last is not None and to_line > last + 500.0:  # the distance jumped: the line is behind
            self._out_lap = False
            return []
        if not LINE_M < to_line <= APPROACH_M:
            return []
        if self._launch_said == "go":
            return []
        ahead = nearest_ahead(state, length)
        free_s = None if ahead is None else ahead[1]
        now = self._clock()
        uid = self._key
        if free_s is not None and free_s < AHEAD_MIN_S:
            if self._launch_said == "slow":
                return []
            self._launch_said = "slow"
            data = {"driver": ahead[0], "gap_s": round(free_s, 1)}
            return [_event("launch_slow", data, Priority.HIGH, 12, f"quali.slow.{uid}", state, now)]
        self._launch_said = "go"
        seconds = MAX_FREE_S if free_s is None else min(int(free_s), MAX_FREE_S)
        battery = player.ers_store_pct
        if battery is not None and battery < FULL_BATTERY_PCT:
            data = {"seconds": seconds, "pct": round(battery)}
            return [
                _event("launch_low_battery", data, Priority.HIGH, 12, f"quali.go.{uid}", state, now)
            ]
        return [
            _event(
                "launch_go", {"seconds": seconds}, Priority.HIGH, 12, f"quali.go.{uid}", state, now
            )
        ]


def _to_line_m(distance_m: float, length_m: float) -> float:
    """Metres to the line: negative distances are before it, the others are on the lap."""
    return -distance_m if distance_m < 0 else length_m - distance_m


def nearest_ahead(state: RaceState, length_m: float) -> tuple[str, float] | None:
    """The car just ahead of the player ON THE TRACK (not in the standings) and the seconds
    to it at the player's speed. Cars in the pits and cars with no position are left out."""
    player = state.player
    if player.lap_distance_m is None:
        return None
    mine = player.lap_distance_m % length_m
    speed_mps = max(player.speed_kph or 0.0, 60.0) / 3.6
    best: tuple[str, float] | None = None
    for car in state.cars:
        if car.index == player.index or car.lap_distance_m is None:
            continue
        if car.pit_status in PIT_STATES:
            continue
        gap_m = (car.lap_distance_m % length_m - mine) % length_m
        if gap_m == 0 or gap_m > length_m / 2:
            continue  # beside us, or behind
        seconds = gap_m / speed_mps
        if best is None or seconds < best[1]:
            best = (_name(car), seconds)
    return best


def _name(car: CarState) -> str:
    return car.driver_name or car.team or f"car {car.index}"


# --- the answers to questions ----------------------------------------------------


def status(state: RaceState) -> dict[str, Any]:
    """Where the driver stands against the cut, and whether there is time for a lap."""
    out: dict[str, Any] = {}
    cut = cut_of(state)
    if cut is None:
        out["cut"] = "not known: not in Q1 or Q2, or not enough cars have a time yet"
    else:
        out["cut"] = {
            "part": cut.part,
            "cars_through": cut.advancing,
            "cut_time": lap_time_text(cut.cut_ms),
            "my_position": cut.position,
            "through": cut.through,
            "miss_s": None if cut.miss_ms is None else round(cut.miss_ms / 1000, 3),
        }
    out["another_lap"] = another_lap(state)
    return out


def another_lap(state: RaceState) -> dict[str, Any]:
    """Is there time to start one more flying lap: the line must be crossed before the clock
    ends (a lap started in time counts to the end)."""
    player = state.player
    left = state.session.time_left_s
    lap_ms = player.best_lap_ms or player.last_lap_ms
    if left is None or not lap_ms:
        return {"verdict": "unknown", "note": "no time left or no lap time to judge from"}
    length = state.session.track_length_m
    if player.pit_status in PIT_STATES or length is None or player.lap_distance_m is None:
        to_line_s = PIT_TO_LINE_S
    else:
        speed = max(player.speed_kph or 0.0, 100.0) / 3.6
        to_line_s = _to_line_m(player.lap_distance_m, length) / speed
    if left > to_line_s + HURRY_S:
        verdict = "yes"
    elif left > to_line_s:
        verdict = "only_if_you_go_now"
    else:
        verdict = "no"
    return {
        "verdict": verdict,
        "time_left_s": round(left),
        "seconds_to_the_line": round(to_line_s),
        "lap_time": lap_time_text(lap_ms),
    }
