"""The undercut and overcut radar: what a stop of a car close to us means for ours.

When a car within ``WINDOW_S`` seconds of the player goes into the pits, we work out where
the player would come out if they stopped on the next lap, against that car. Everything is
information: the pit plan (``strategy.planning``) is never touched, so its hysteresis stays
what it is, and the plan's own stop lap is added to the message when there is one.

How much a fresh set of tyres is worth is MEASURED on this session's laps: for every stop
we see, the pace of the two laps before the pit laps against the two laps after them, taking
the median over the stops. Only when fewer than ``MIN_STOPS`` stops have been seen is a fixed
guess used, and the message says so. On the recordings of 3/12 the AI cars show no gain
(see docs/areas/12-ingegnere.md): their wear numbers grow, their lap times do not.
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from muretto.core.types import (
    CarState,
    EngineerEvent,
    LapTrace,
    PitStatus,
    Priority,
    RaceState,
    SessionType,
)
from muretto.engineer.talk import Piece, compose

WINDOW_S = 25.0  # cars farther than this from the player are not followed
MIN_STOPS = 4  # stops needed to trust the measured gain of a fresh set
GUESS_GAIN_S = 0.7  # used until then, and said to be a guess
COOLDOWN_S = 90.0  # one message per car per stop
PIT_STATES = (PitStatus.PITTING, PitStatus.IN_PIT_AREA)
RACING = (SessionType.RACE, SessionType.SPRINT)
MAX_WORDS = 40


# --- what a fresh set is worth, from the laps of the session --------------------------


@dataclass(frozen=True, slots=True)
class FreshGain:
    seconds: float  # lap time lost on the old tyres compared to the fresh ones, never below 0
    measured: bool  # False: the fixed guess
    samples: int  # stops it comes from


@dataclass(frozen=True, slots=True)
class _Lap:
    lap: int
    time_s: float | None
    pit: bool


class PaceBook:
    """The laps of every car of the session, from ``lap.completed``."""

    def __init__(self) -> None:
        self._cars: dict[int, dict[int, _Lap]] = {}
        self._session: int | None = None

    def add(self, trace: LapTrace) -> None:
        context = trace.context
        if context.session_uid != self._session:
            self._cars = {}
            self._session = context.session_uid
        time_s = context.lap_time_ms / 1000 if context.lap_time_ms and context.valid else None
        self._cars.setdefault(context.car_index, {})[context.lap] = _Lap(
            context.lap, time_s, bool(context.pit_lane)
        )

    def gains(self) -> list[float]:
        """For every stop seen: the pace before it minus the pace after it, in seconds."""
        found: list[float] = []
        for laps in self._cars.values():
            numbers = sorted(laps)
            run: list[int] = []
            for number in [*numbers, None]:
                if number is not None and laps[number].pit:
                    run.append(number)
                    continue
                if run:
                    gain = _gain_around(laps, run[0], run[-1])
                    if gain is not None:
                        found.append(gain)
                run = []
        return found

    def fresh_gain(self) -> FreshGain:
        gains = self.gains()
        if len(gains) >= MIN_STOPS:
            return FreshGain(max(0.0, round(statistics.median(gains), 2)), True, len(gains))
        return FreshGain(GUESS_GAIN_S, False, len(gains))


def _gain_around(laps: Mapping[int, _Lap], first_pit: int, last_pit: int) -> float | None:
    before = [laps.get(n) for n in (first_pit - 2, first_pit - 1)]
    after = [laps.get(n) for n in (last_pit + 1, last_pit + 2)]
    rows = [*before, *after]
    if any(r is None or r.pit or r.time_s is None for r in rows) or first_pit - 2 < 2:
        return None  # the first lap of the race is not a pace lap
    return statistics.mean(r.time_s for r in before) - statistics.mean(r.time_s for r in after)  # type: ignore[union-attr]


# --- a car stops ---------------------------------------------------------------------


def seconds_ahead(state: RaceState, other: CarState) -> float | None:
    """How many seconds ``other`` is ahead of the player on the road (negative: behind)."""
    mine, theirs = state.player.gap_to_leader_ms, other.gap_to_leader_ms
    if mine is None or theirs is None:
        return None
    return (mine - theirs) / 1000


@dataclass(frozen=True, slots=True)
class Outlook:
    """What a stop on the next lap would give against the car that just stopped."""

    driver: str
    gap_s: float  # seconds the car is ahead of the player now (negative: behind)
    gain_s: float  # what its fresh tyres are worth over that lap
    result_s: float  # after both stops: positive, the player is ahead of it by that much
    measured: bool


def outlook(state: RaceState, other: CarState, gain: FreshGain) -> Outlook | None:
    gap = seconds_ahead(state, other)
    if gap is None:
        return None
    # The car that stopped first gets the fresh tyres a lap earlier: it gains ``gain`` on us.
    return Outlook(
        driver=other.driver_name or other.team or f"car {other.index}",
        gap_s=round(gap, 1),
        gain_s=gain.seconds,
        result_s=round(-gap - gain.seconds, 1),
        measured=gain.measured,
    )


def pieces_for(outlook_: Outlook, plan_lap: int | None) -> list[Piece]:
    how = "measured" if outlook_.measured else "guess"
    if outlook_.gap_s < 0 and outlook_.result_s >= 0:
        main = Piece(
            "undercut.cover",
            {"driver": outlook_.driver, "how": how, "margin_s": f"{outlook_.result_s:.1f}"},
        )
    elif outlook_.gap_s < 0:
        main = Piece(
            "undercut.lost",
            {"driver": outlook_.driver, "how": how, "short_s": f"{-outlook_.result_s:.1f}"},
        )
    else:
        main = Piece(
            "undercut.ahead",
            {
                "driver": outlook_.driver,
                "gap_s": f"{outlook_.gap_s:.1f}",
                "how": how,
                "behind_s": f"{-outlook_.result_s:.1f}",
            },
        )
    pieces = [main]
    if plan_lap is not None:
        pieces.append(Piece("undercut.plan_was", {"plan_lap": plan_lap}))
    return pieces


class Radar:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._in_pit: dict[int, bool] = {}
        self._told: dict[int, float] = {}
        self._session: int | None = None

    def update(
        self,
        state: RaceState,
        book: PaceBook,
        catalog: Any,
        lang: str,
        plan_lap: Callable[[], int | None],
    ) -> list[EngineerEvent]:
        session = state.session
        if session.session_type not in RACING:
            return []
        if session.session_uid != self._session:
            self._session = session.session_uid
            self._in_pit, self._told = {}, {}
        now = self._clock()
        found: list[EngineerEvent] = []
        for car in state.cars:
            if car.index == state.player.index:
                continue
            was = self._in_pit.get(car.index)
            now_in = car.pit_status in PIT_STATES
            self._in_pit[car.index] = now_in
            if not now_in or was is not False:  # only a car that was out and goes in
                continue
            if state.player.pit_status in PIT_STATES:
                continue  # we are in the pits ourselves: nothing to decide
            if now - self._told.get(car.index, -COOLDOWN_S) < COOLDOWN_S:
                continue
            seen = outlook(state, car, book.fresh_gain())
            if seen is None or abs(seen.gap_s) > WINDOW_S:
                continue
            self._told[car.index] = now
            text, _, _ = compose(pieces_for(seen, plan_lap()), catalog, lang, MAX_WORDS)
            if not text:
                continue
            found.append(
                EngineerEvent(
                    type="undercut.radar",
                    priority=Priority.HIGH,
                    timestamp=now,
                    valid_for_s=25.0,
                    dedupe_key=f"undercut.{session.session_uid}.{car.index}.{car.pit_stops}",
                    data={"text": text},
                    lap=state.player.current_lap,
                )
            )
        return found


# --- "if I stop now, do I come out ahead of X?" ------------------------------------------


def rejoin(state: RaceState, other: CarState, pit_loss_s: float) -> dict[str, Any]:
    """Where the player would come out if they stopped now, and against ``other``."""
    mine = state.player.gap_to_leader_ms
    if mine is None:
        return {"note": "the gap of the player to the leader is not known"}
    me_after_s = mine / 1000 + pit_loss_s
    out: dict[str, Any] = {"pit_loss_s": pit_loss_s}
    gaps = [
        c.gap_to_leader_ms / 1000
        for c in state.cars
        if c.index != state.player.index and c.gap_to_leader_ms is not None
    ]
    out["rejoin_position"] = 1 + sum(1 for g in gaps if g < me_after_s)
    theirs = other.gap_to_leader_ms
    if theirs is None:
        out["note"] = "the gap of that car is not known"
        return out
    margin = theirs / 1000 - me_after_s
    out.update(
        {
            "driver": other.driver_name or other.team,
            "comes_out_ahead_of_them": margin > 0,
            "margin_s": round(abs(margin), 1),
            "they_have_stopped": bool(other.pit_stops),
            "they_are_in_the_pits_now": other.pit_status in PIT_STATES,
        }
    )
    if not other.pit_stops:
        out["caveat"] = "they have not stopped yet: if they stop too the picture changes"
    return out


def plan_stop_lap(state: RaceState) -> int | None:
    """The next stop of the pit plan the rules hold, None if they have none. Read only."""
    try:
        from muretto.strategy.options import strategy_options

        options = strategy_options(state)
    except Exception:
        return None
    if options is None or not options.fastest.stop_laps:
        return None
    lap = options.fastest.stop_laps[0]
    current = state.player.current_lap or 0
    return lap if lap >= current else None
