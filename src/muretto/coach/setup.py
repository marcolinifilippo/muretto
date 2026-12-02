"""Settings the driver can change on track: brake bias and the on-throttle differential.

F1 25 lets the driver change these two while driving (the rest of the setup is
locked once the car leaves the garage). The coach does two things with them, both
from the driver's clean laps of the session:

1. **Advice**, from a few declared rules. They are indications, not certainties:
   - front wheels lock under braking, lap after lap: bias more to the rear;
   - rear wheels lock under braking, lap after lap: bias more to the front;
   - rear wheelspin out of the corners, lap after lap: a more open differential.
   A rule fires only when the same figures show in at least ``MIN_LAPS`` of the last
   ``WINDOW`` clean laps run with the same settings, so one bad lap says nothing.

2. **The effect of a change**: after the driver changes a setting, the laps before
   and after are put side by side (lockups, wheelspin, lap time) and the numbers are
   told. It is what makes the advice believable.

Laps in which a setting changed (``LapContext.setup_changed``) are in neither side:
they mix two settings. The settings of a lap are those at its start.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from muretto.coach.corners import CornerMap
from muretto.coach.reference import clean
from muretto.coach.tyres import tyre_measures
from muretto.core.types import LapTrace

FRONT_LOCKUPS, REAR_LOCKUPS, EXIT_WHEELSPIN = "front_lockups", "rear_lockups", "exit_wheelspin"
RULES = (FRONT_LOCKUPS, REAR_LOCKUPS, EXIT_WHEELSPIN)

WINDOW = 4  # the last clean laps with the same settings that are looked at
MIN_LAPS = 3  # of them, this many must show the problem
LOCK_M = 15.0  # metres of one axle locked in a lap that count as a lockup
SPIN_M = 40.0  # metres of rear wheelspin in a lap that count as a problem
BIAS_STEP = 2.0  # what is suggested, in brake bias points
DIFF_STEP = 5.0  # in differential points
MIN_SIDE_LAPS = 2  # laps needed on each side of a change to measure its effect
EFFECT_SHARE = 0.2  # a figure that moves by this much, and at least ``EFFECT_MIN_M``, moved
EFFECT_MIN_M = 5.0
SIDE_LAPS = 3  # laps taken on each side of a change


@dataclass(frozen=True, slots=True)
class Figures:
    """What one lap did to the tyres, per axle, in metres."""

    front_lock_m: float
    rear_lock_m: float
    rear_spin_m: float


@dataclass(frozen=True, slots=True)
class SetupAdvice:
    rule: str
    laps: int  # laps with the problem...
    of: int  # ...out of these
    metres: float  # mean metres per lap of the problem, over those laps
    brake_bias_pct: float | None  # the settings now
    diff_on_throttle_pct: float | None
    suggested: float | None  # the value to try, or None where the setting is not known


@dataclass(frozen=True, slots=True)
class SetupEffect:
    """The laps before and after a change, side by side."""

    changed: str  # "brake_bias", "diff_on_throttle" or "both"
    before: tuple[float | None, float | None]  # (bias, diff)
    after: tuple[float | None, float | None]
    laps_before: int
    laps_after: int
    figures_before: Figures
    figures_after: Figures
    time_delta_s: float | None  # mean lap time after minus before, same compound only
    target: str | None  # the figure the change aimed at: a field of ``Figures``
    verdict: str  # "better", "worse" or "unclear"


@dataclass(frozen=True, slots=True)
class SetupReport:
    advice: SetupAdvice | None = None
    effect: SetupEffect | None = None


def settings_of(lap: LapTrace) -> tuple[float | None, float | None]:
    """(brake bias, on-throttle differential) at the start of the lap."""
    setup = lap.context.setup
    if setup is None:
        return (None, None)
    return (setup.front_brake_bias_pct, setup.diff_on_throttle_pct)


def figures(lap: LapTrace, corners: CornerMap) -> Figures | None:
    """Lockups and wheelspin of the lap by axle, or None without wheel slip (only the
    player's lap has it)."""
    measured = tyre_measures(lap, corners)
    if measured is None:
        return None
    front = rear = spin = 0.0
    for corner in measured:
        front += sum(corner.wheel(w).lock_m or 0.0 for w in ("front_left", "front_right"))
        rear += sum(corner.wheel(w).lock_m or 0.0 for w in ("rear_left", "rear_right"))
        spin += sum(corner.wheel(w).spin_m or 0.0 for w in ("rear_left", "rear_right"))
    return Figures(front, rear, spin)


def report(laps: Sequence[LapTrace], corners: CornerMap) -> SetupReport:
    """Advice and effect from the driver's laps of the session, oldest first."""
    usable = [
        lap
        for lap in sorted(laps, key=lambda lap: lap.context.lap)
        if clean(lap) and lap.context.setup_changed is False and None not in settings_of(lap)
    ]
    if not usable:
        return SetupReport()
    cache: dict[int, Figures | None] = {}

    def of(lap: LapTrace) -> Figures | None:
        if id(lap) not in cache:
            cache[id(lap)] = figures(lap, corners)
        return cache[id(lap)]

    return SetupReport(advice=_advice(usable, of), effect=_effect(usable, of))


def _same_settings(laps: Sequence[LapTrace]) -> list[LapTrace]:
    """The latest laps that were run with the settings of the last one."""
    now = settings_of(laps[-1])
    run: list[LapTrace] = []
    for lap in reversed(laps):
        if settings_of(lap) != now:
            break
        run.append(lap)
    return list(reversed(run))


def _advice(laps: Sequence[LapTrace], of) -> SetupAdvice | None:
    window = [(lap, of(lap)) for lap in _same_settings(laps)[-WINDOW:]]
    window = [(lap, f) for lap, f in window if f is not None]
    if len(window) < MIN_LAPS:
        return None
    bias, diff = settings_of(window[-1][0])
    candidates = []
    for rule, field, limit in (
        (FRONT_LOCKUPS, "front_lock_m", LOCK_M),
        (REAR_LOCKUPS, "rear_lock_m", LOCK_M),
        (EXIT_WHEELSPIN, "rear_spin_m", SPIN_M),
    ):
        bad = [getattr(f, field) for _, f in window if getattr(f, field) >= limit]
        if len(bad) >= MIN_LAPS:
            candidates.append((sum(bad) / len(bad), rule, len(bad)))
    locks = {rule for _, rule, _ in candidates} & {FRONT_LOCKUPS, REAR_LOCKUPS}
    if len(locks) == 2:  # both axles lock: the bias is not the cure, say nothing on it
        candidates = [c for c in candidates if c[1] == EXIT_WHEELSPIN]
    if not candidates:
        return None
    metres, rule, count = max(candidates)
    suggested = None
    if rule == FRONT_LOCKUPS and bias is not None:
        suggested = bias - BIAS_STEP
    elif rule == REAR_LOCKUPS and bias is not None:
        suggested = bias + BIAS_STEP
    elif rule == EXIT_WHEELSPIN and diff is not None:
        suggested = max(diff - DIFF_STEP, 0.0)
    return SetupAdvice(rule, count, len(window), metres, bias, diff, suggested)


def _effect(laps: Sequence[LapTrace], of) -> SetupEffect | None:
    after = _same_settings(laps)
    if len(after) == len(laps):
        return None  # the settings never changed
    before_laps = _same_settings(laps[: len(laps) - len(after)])
    pairs_after = [(lap, of(lap)) for lap in after[:SIDE_LAPS]]
    pairs_before = [(lap, of(lap)) for lap in before_laps[-SIDE_LAPS:]]
    pairs_after = [(lap, f) for lap, f in pairs_after if f is not None]
    pairs_before = [(lap, f) for lap, f in pairs_before if f is not None]
    if len(pairs_after) < MIN_SIDE_LAPS or len(pairs_before) < MIN_SIDE_LAPS:
        return None
    was, now = settings_of(before_laps[-1]), settings_of(after[0])
    bias_moved = was[0] != now[0]
    diff_moved = was[1] != now[1]
    changed = (
        "both" if bias_moved and diff_moved else "brake_bias" if bias_moved else "diff_on_throttle"
    )
    mean_before, mean_after = _mean(pairs_before), _mean(pairs_after)
    target = _target(changed, was, now)
    return SetupEffect(
        changed=changed,
        before=was,
        after=now,
        laps_before=len(pairs_before),
        laps_after=len(pairs_after),
        figures_before=mean_before,
        figures_after=mean_after,
        time_delta_s=_time_delta(pairs_before, pairs_after),
        target=target,
        verdict=_verdict(target, mean_before, mean_after),
    )


def _mean(pairs: Sequence[tuple[LapTrace, Figures]]) -> Figures:
    n = len(pairs)
    return Figures(
        sum(f.front_lock_m for _, f in pairs) / n,
        sum(f.rear_lock_m for _, f in pairs) / n,
        sum(f.rear_spin_m for _, f in pairs) / n,
    )


def _target(changed: str, was: tuple, now: tuple) -> str | None:
    """The figure a change aims at: bias to the rear against front lockups, to the front
    against rear lockups, a more open differential against rear wheelspin."""
    if changed == "brake_bias" and None not in (was[0], now[0]):
        return "front_lock_m" if now[0] < was[0] else "rear_lock_m"
    if changed == "diff_on_throttle" and None not in (was[1], now[1]) and now[1] < was[1]:
        return "rear_spin_m"
    return None  # both at once, or a stiffer differential: no single aim


def _verdict(target: str | None, before: Figures, after: Figures) -> str:
    if target is None:
        return "unclear"
    a, b = getattr(before, target), getattr(after, target)
    if abs(b - a) < EFFECT_MIN_M or abs(b - a) < EFFECT_SHARE * a:
        return "unclear"
    return "better" if b < a else "worse"


def _time_delta(
    before: Sequence[tuple[LapTrace, Figures]], after: Sequence[tuple[LapTrace, Figures]]
) -> float | None:
    """Mean lap time after minus before, when the laps are on the same compound: another
    compound, or a different session, would say nothing of the setting."""
    laps = [lap for lap, _ in (*before, *after)]
    compounds = {lap.context.compound_visual for lap in laps}
    sessions = {lap.context.session_uid for lap in laps}
    times = [lap.time_s[-1] for lap in laps]
    if len(compounds) != 1 or None in compounds or len(sessions) != 1 or None in times:
        return None
    n = len(before)
    mean_before = sum(times[:n]) / n  # type: ignore[arg-type]
    mean_after = sum(times[n:]) / len(after)  # type: ignore[arg-type]
    return mean_after - mean_before
