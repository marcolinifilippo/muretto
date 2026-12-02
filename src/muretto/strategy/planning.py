"""A pit plan that does not change its mind every few laps.

The plan comes from a model with a wear rate measured on a few laps, so the quickest
plan jumps around by a lap or two, or between one and two stops, while the rate settles.
Said out loud, that sounds like an engineer who does not know what he is doing.

``PlanKeeper`` remembers the plan it committed to for this stint (the first stop and the
number of stops) and keeps it while it is still possible and the quickest plan is not
clearly better. When it does change it knows why, so the engineer can say it. The plan
the radio announces, the window and "box" calls, and the answers to the driver all read
the same committed plan.

Process-wide on purpose (one session at a time): ``keeper`` below. Tests reset it.
"""

from __future__ import annotations

from dataclasses import dataclass

from muretto.core.types import RaceState
from muretto.strategy.pitmodel import Plan

PLAN_SHIFT_LAPS = 3  # a first stop moving by this much is news; less is changed quietly
SWITCH_S = 2.0  # the quickest plan must be this much better than the committed one to switch
SETTLE_LAPS = 3  # for this many laps after a commit the bar is twice as high

# Why a plan changed.
WING = "wing"  # a damaged wing means a stop now
TYRES = "tyres"  # the old plan no longer works: the tyres would not last, or its lap has passed
FASTER = "faster"  # another plan is clearly quicker


@dataclass(frozen=True, slots=True)
class Signature:
    """What makes a plan 'the same plan': the number of stops, the first stop and its tyres."""

    stops: int
    lap: int | None  # race lap at the end of which the first stop is made
    compound: str | None


def signature(plan: Plan, lap: int) -> Signature:
    if not plan.stops:
        return Signature(0, None, None)
    first = plan.stops[0]
    return Signature(len(plan.stops), lap + first.after_laps - 1, str(first.compound))


def _material(old: Signature, new: Signature) -> bool:
    """Worth telling: another number of stops or tyres, or a first stop well away."""
    if (old.stops, old.compound) != (new.stops, new.compound):
        return True
    return old.lap is not None and new.lap is not None and abs(new.lap - old.lap) >= PLAN_SHIFT_LAPS


@dataclass(slots=True)
class Change:
    """A plan committed to now: the first of a stint (``reason`` None) or a change."""

    reason: str | None
    gain_s: float = 0.0  # for FASTER: how much quicker the new plan is than the old one
    announced: bool = False


@dataclass(slots=True)
class _Committed:
    sig: Signature
    lap: int  # the lap it was committed in
    estimate: bool
    change: Change


class PlanKeeper:
    def __init__(self) -> None:
        self._key: tuple[int | None, int] | None = None
        self._committed: _Committed | None = None

    def reset(self) -> None:
        self._key = None
        self._committed = None

    def choose(
        self, state: RaceState, found: list[Plan], *, estimate: bool, wing: bool
    ) -> list[Plan]:
        """``found`` (quickest first) with the committed plan first, or the quickest if the
        committed one has to go. Empty stays empty."""
        player = state.player
        if not found or player.current_lap is None:
            return found
        lap = player.current_lap
        key = (state.session.session_uid, player.pit_stops or 0)
        if key != self._key:  # a new session, or a new stint after a stop
            self._key, self._committed = key, None
        best = found[0]
        mine = self._committed
        if mine is None:
            self._commit(best, lap, estimate, Change(None))
            return found
        same = [p for p in found if signature(p, lap) == mine.sig]
        if same:
            kept = min(same, key=lambda p: p.time_s)
            gain = kept.time_s - best.time_s
            bar = SWITCH_S * (2 if lap - mine.lap < SETTLE_LAPS else 1)
            if mine.estimate and not estimate:
                # The first plan was a guess: now the wear is measured. Whatever the best
                # plan is now it is said as the plan, not as a change.
                self._commit(best, lap, estimate, Change(None))
                return found
            if gain < bar:
                return [kept, *(p for p in found if p is not kept)]
            self._commit(best, lap, estimate, Change(FASTER, round(gain, 1)))
            return found
        if mine.estimate and not estimate:
            self._commit(best, lap, estimate, Change(None))
        else:
            self._commit(best, lap, estimate, Change(WING if wing else TYRES))
        return found

    def _commit(self, plan: Plan, lap: int, estimate: bool, change: Change) -> None:
        new = signature(plan, lap)
        before = self._committed
        if change.reason is not None and before is not None and not _material(before.sig, new):
            change.announced = True  # a small move: the plan follows, nothing to say
        self._committed = _Committed(new, lap, estimate, change)

    def last_change(self) -> tuple[str, int, float] | None:
        """Why and when the plan of this stint last changed: (reason, lap, seconds gained)."""
        mine = self._committed
        if mine is None or mine.change.reason is None:
            return None
        return mine.change.reason, mine.lap, mine.change.gain_s

    def take_change(self) -> Change | None:
        """The commit not yet said out loud, once: the plan of a new stint, or why it changed."""
        mine = self._committed
        if mine is None or mine.change.announced:
            return None
        mine.change.announced = True
        return mine.change


keeper = PlanKeeper()
