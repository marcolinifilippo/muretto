"""Which lap to compare with, and whether the comparison is fair.

In order, unless the configuration says otherwise:
1. the reference chosen for the track (``muretto coach reference set``): someone
   faster, an AI lap, a friend's lap;
2. the fastest lap of the session with full data (time, speed, throttle and brake
   all along), of any car: the AI, the teammate, the driver. Not when it is the lap
   being compared;
3. the driver's ideal lap: their best pass through each corner, from their clean
   laps of the same session (of any time trial), put together. It shows the time
   already in their hands;
4. the driver's best lap of the same session.

With ``progressive``, a reference lap of someone else (chosen or fastest) becomes a
lap halfway between it and the driver's best: a nearer target, to close the gap a
step at a time (see ``progressive``).

Only clean laps count: complete, valid, no pit lane. A lap from other conditions
can still be the reference, but what differs is said (``differences``).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace

from muretto.coach.compare import Reference, tract_time
from muretto.coach.corners import CornerMap
from muretto.coach.disturbance import (
    MIN_DISTURBED_M,
    corner_reasons,
    drs_metres,
    undisturbed_corners,
)
from muretto.coach.fit import unfit
from muretto.coach.peers import TIERS, tier
from muretto.core.types import LapContext, LapTrace, SessionType, Weather

CHOSEN, FASTEST, IDEAL, BEST = "chosen", "fastest", "ideal", "best"
# For each corner, the best pass of the other cars of the session (see ``session_reference``).
SESSION = "session"
PROGRESSIVE = "progressive"
ORDER = (CHOSEN, SESSION, IDEAL, BEST)
RACE_WINDOW_LAPS = 5  # in a race, laps of the last five (this one included)
TYRE_AGE_LAPS = 3  # in a race, tyres this many laps apart in age are alike
WET = {Weather.LIGHT_RAIN, Weather.HEAVY_RAIN, Weather.STORM}

# Keys of what can differ between two laps, for the phrases and the summary.
TRACK, WEATHER, COMPOUND, ASSISTS, CAR, WINGS, FUEL = (
    "track",
    "weather",
    "compound",
    "assists",
    "car",
    "wings",
    "fuel",
)
FUEL_KG = 5.0  # a lap with this much more or less fuel is not alike


def clean(trace: LapTrace) -> bool:
    """Seen whole, valid, no pit lane: fit to compare with. Holes are filled before
    (``fit.mend``); the reason a lap is not is ``fit.unfit``."""
    return trace.complete and unfit(trace) is None


def same_lap(a: LapContext, b: LapContext) -> bool:
    return (a.session_uid, a.car_index, a.lap) == (b.session_uid, b.car_index, b.lap)


def differences(lap: LapContext, reference: LapContext) -> tuple[str, ...]:
    """What makes the two laps unalike. Unknown values are not differences."""
    found = []
    if _differ(lap.track_id, reference.track_id):
        found.append(TRACK)
    if _differ(_wet(lap), _wet(reference)):
        found.append(WEATHER)
    if _differ(lap.compound_visual, reference.compound_visual):
        found.append(COMPOUND)
    if _differ(_aids(lap), _aids(reference)):
        found.append(ASSISTS)
    if _differ(lap.team, reference.team):
        found.append(CAR)
    if _differ(_wings(lap), _wings(reference)):
        found.append(WINGS)
    fuel = (lap.fuel_kg, reference.fuel_kg)
    if None not in fuel and abs(fuel[0] - fuel[1]) > FUEL_KG:  # type: ignore[operator]
        found.append(FUEL)
    return tuple(found)


def _differ(a: object, b: object) -> bool:
    return a is not None and b is not None and a != b


def _wet(context: LapContext) -> bool | None:
    return None if context.weather is None else context.weather in WET


def _aids(context: LapContext) -> tuple | None:
    # Only what both sides know: the game tells traction control and ABS for every
    # car, the other aids for the player only.
    a = context.assists
    return None if a is None else (a.traction_control, a.anti_lock_brakes)


def _wings(context: LapContext) -> tuple | None:
    setup = context.setup
    return None if setup is None else (setup.front_wing, setup.rear_wing)


def ideal(laps: Sequence[LapTrace], corner_map: CornerMap) -> Reference | None:
    """The best pass through each corner among ``laps``, or None without two laps."""
    usable = [lap for lap in laps if clean(lap)]
    if len(usable) < 2:
        return None
    best: list[LapTrace] = []
    total = 0.0
    for position in range(len(corner_map.corners)):
        timed = [(tract_time(lap, corner_map, position), lap) for lap in usable]
        timed = [(time, lap) for time, lap in timed if time is not None]
        if not timed:
            return None
        time, lap = min(timed, key=lambda item: item[0])
        best.append(lap)
        total += time
    return Reference(IDEAL, tuple(best), total)


def eligible(lap: LapTrace, other: LapTrace) -> bool:
    """Whether ``other`` can be a reference for ``lap``: another car's clean lap with
    full data, same track, weather and session, the same compound (unknown is not a
    difference) and, in a race, one of the last laps on tyres of a similar age."""
    if other.context.car_index == lap.context.car_index or not full_data(other):
        return False
    if not _comparable_own(lap, other):
        return False
    a, b = lap.context, other.context
    if _differ(a.compound_visual, b.compound_visual):
        return False
    if a.session_type is SessionType.RACE:
        if not lap.context.lap - RACE_WINDOW_LAPS < b.lap <= lap.context.lap:
            return False
        ages = (a.tyre_age_laps, b.tyre_age_laps)
        if None not in ages and abs(ages[0] - ages[1]) > TYRE_AGE_LAPS:  # type: ignore[operator]
            return False
    return True


def session_reference(
    lap: LapTrace, candidates: Iterable[LapTrace], corner_map: CornerMap
) -> Reference | None:
    """For each corner, the fastest pass of another car, or None if no other car did
    better anywhere.

    Only laps that ``eligible`` accepts, and only their corners driven alone (no
    traffic, slipstream, DRS or safety car). The order of preference is the
    teammate, then a car of similar pace, then the others (``peers``): the first of
    them that was faster than the driver in that corner. Where nobody was, the
    reference is the driver's own lap, so there is nothing to lose. The same where
    the driver's own pass was not alone. Not for time trials (the ghost, or a lap
    brought in, is the reference there)."""
    if lap.context.session_type is SessionType.TIME_TRIAL:
        return None
    pool = [c for c in candidates if eligible(lap, c)]
    if not pool:
        return None
    ranks = {id(c): tier(lap, c) for c in pool}
    free = {id(c): undisturbed_corners(c, corner_map, drs=False) for c in pool}
    mine_disturbed = corner_reasons(lap, corner_map, drs=False)
    picks: list[LapTrace] = []
    left_out: list[tuple[str, tuple[str, ...]]] = []
    total: float | None = 0.0
    found = False
    for position, corner in enumerate(corner_map.corners):
        own = tract_time(lap, corner_map, position)
        chosen: tuple[float | None, LapTrace] = (own, lap)
        if corner.index in mine_disturbed:
            left_out.append((corner.label, mine_disturbed[corner.index]))
        else:
            for rank in TIERS:
                timed = [
                    (time, c)
                    for c in pool
                    if ranks[id(c)] == rank
                    and corner.index in free[id(c)]
                    and _same_drs(lap, c, corner_map, position)
                    for time in [tract_time(c, corner_map, position)]
                    if time is not None and (own is None or time < own)
                ]
                if timed:
                    chosen = min(timed, key=lambda item: item[0])  # type: ignore[arg-type,return-value]
                    found = True
                    break
        picks.append(chosen[1])
        total = None if total is None or chosen[0] is None else total + chosen[0]
    if not found:
        return None
    return Reference(SESSION, tuple(picks), total, left_out=tuple(left_out))


def _same_drs(lap: LapTrace, other: LapTrace, corner_map: CornerMap, position: int) -> bool:
    """The DRS open for about as long in the tract of the corner in both laps."""
    parts = corner_map.tract_parts(position)
    mine = sum(drs_metres(lap, start, end) for start, end in parts)
    theirs = sum(drs_metres(other, start, end) for start, end in parts)
    return abs(mine - theirs) < MIN_DISTURBED_M


def order_for(session_type: SessionType | None, order: Sequence[str]) -> tuple[str, ...]:
    """The order of references that make sense in this kind of session.

    The chosen reference (an accepted ghost, an imported lap) is for time trials only:
    in qualifying, sprint and race the driver is compared with the other cars of the
    session, corner by corner, and with nothing else (no own best lap, and never the
    standing start of lap 1). Practice and unknown sessions keep the rest of the order."""
    if session_type is SessionType.TIME_TRIAL:
        return tuple(order)
    if session_type in (SessionType.QUALIFYING, SessionType.SPRINT, SessionType.RACE):
        return (SESSION,)
    return tuple(kind for kind in order if kind != CHOSEN)


def choose(
    lap: LapTrace,
    own_laps: Iterable[LapTrace],
    corner_map: CornerMap,
    *,
    chosen: LapTrace | None = None,
    order: Sequence[str] = ORDER,
    others: Iterable[LapTrace] = (),
    progressive: bool = False,
    by_session: bool = True,
) -> Reference | None:
    """The first reference of ``order`` that can be made, or None.

    ``by_session``: the kind of session limits the order (``order_for``). Off for a
    reference asked for by hand (``muretto coach review --with``).

    ``own_laps`` are the driver's laps of the track; ``lap`` may be among them.
    ``others``: laps of the other cars (and saved laps), for the fastest lap.
    """
    own = [other for other in own_laps if clean(other) and _comparable_own(lap, other)]
    progressive = progressive or PROGRESSIVE in order  # "progressive" in the order: a flag
    for kind in order_for(lap.context.session_type, order) if by_session else order:
        if kind == CHOSEN and chosen is not None and not same_lap(chosen.context, lap.context):
            return _maybe_halfway(
                Reference.of(chosen, corner_map, CHOSEN), lap, own, corner_map, progressive
            )
        if kind == SESSION:
            found = session_reference(lap, others, corner_map)
            if found is not None:
                return found
        if kind == FASTEST:
            fastest = _fastest(lap, [*own, *others])
            if fastest is not None:
                found = Reference.of(fastest, corner_map, FASTEST)
                return _maybe_halfway(found, lap, own, corner_map, progressive)
        if kind == IDEAL:
            found = ideal(
                [lap, *[o for o in own if not same_lap(o.context, lap.context)]], corner_map
            )
            if found is not None:
                return found
        if kind == BEST:
            others = [o for o in own if not same_lap(o.context, lap.context) and o.time_s[-1]]
            if others:
                return Reference.of(min(others, key=lambda o: o.time_s[-1]), corner_map, BEST)
    return None


def _maybe_halfway(
    found: Reference,
    lap: LapTrace,
    own: Sequence[LapTrace],
    corner_map: CornerMap,
    wanted: bool,
) -> Reference:
    """The progressive reference, when wanted and the driver's best is slower."""
    target = found.laps[0]
    if not wanted or target.context.is_player:
        return found
    mine = [o for o in [lap, *own] if clean(o) and o.time_s[-1] is not None]
    if not mine:
        return found
    best = min(mine, key=lambda o: o.time_s[-1])  # type: ignore[arg-type,return-value]
    if best.time_s[-1] <= target.time_s[-1]:  # type: ignore[operator]
        return found  # already as fast: nothing to close
    return Reference.of(progressive(best, target), corner_map, PROGRESSIVE)


def progressive(best: LapTrace, target: LapTrace) -> LapTrace:
    """A lap halfway between the driver's best and a faster lap: at every point of the
    track its time is the mean of the two, its speed follows from that time. Braking,
    throttle, gears and line are the faster lap's: the causes are measured against
    something a driver did. Its context is the faster lap's, with the halfway time."""
    times: list[float | None] = []
    for a, b in zip(best.time_s, target.time_s, strict=True):
        times.append(None if a is None or b is None else (a + b) / 2)
    speeds: list[float | None] = []
    for k, now in enumerate(times):
        before = times[k - 1] if k > 0 else None
        after = times[k + 1] if k + 1 < len(times) else None
        if now is not None and after is not None and after > now:
            speeds.append(target.step_m / (after - now) * 3.6)
        elif now is not None and before is not None and now > before:
            speeds.append(target.step_m / (now - before) * 3.6)
        else:
            speeds.append(None)
    lap_ms = None
    if best.context.lap_time_ms and target.context.lap_time_ms:
        lap_ms = round((best.context.lap_time_ms + target.context.lap_time_ms) / 2)
    return replace(
        target,
        time_s=tuple(times),
        speed_kph=tuple(speeds),
        context=replace(target.context, lap_time_ms=lap_ms),
    )


def full_data(trace: LapTrace) -> bool:
    """Clean, with throttle and brake at every point: an AI lap or the player's. Not an
    online car with its telemetry kept private (position and speed only)."""
    return clean(trace) and None not in trace.throttle and None not in trace.brake


def _fastest(lap: LapTrace, candidates: Sequence[LapTrace]) -> LapTrace | None:
    """The fastest of the session's laps with full data, or None when it is ``lap``."""
    usable = [lap] if full_data(lap) else []
    usable += [c for c in candidates if full_data(c) and _comparable_own(lap, c)]
    timed = [c for c in usable if c.time_s[-1] is not None]
    if not timed:
        return None
    fastest = min(timed, key=lambda c: c.time_s[-1])  # type: ignore[arg-type,return-value]
    return None if same_lap(fastest.context, lap.context) else fastest


def _comparable_own(lap: LapTrace, other: LapTrace) -> bool:
    """Laps used for the fastest, the ideal and the best: same grid, same session
    (fuel and track change from one to the next; time trials are alike, so any time
    trial will do), same weather. Tyres may differ: the ideal shows what is possible."""
    if len(other) != len(lap) or other.step_m != lap.step_m:
        return False
    a, b = lap.context, other.context
    trials = a.session_type is SessionType.TIME_TRIAL and b.session_type is SessionType.TIME_TRIAL
    if a.session_uid != b.session_uid and not trials:
        return False
    found = differences(a, b)
    return TRACK not in found and WEATHER not in found
