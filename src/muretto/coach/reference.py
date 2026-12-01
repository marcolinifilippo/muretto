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
from muretto.coach.fit import unfit
from muretto.core.types import LapContext, LapTrace, SessionType, Weather

CHOSEN, FASTEST, IDEAL, BEST = "chosen", "fastest", "ideal", "best"
PROGRESSIVE = "progressive"
ORDER = (CHOSEN, FASTEST, IDEAL, BEST)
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


def choose(
    lap: LapTrace,
    own_laps: Iterable[LapTrace],
    corner_map: CornerMap,
    *,
    chosen: LapTrace | None = None,
    order: Sequence[str] = ORDER,
    others: Iterable[LapTrace] = (),
    progressive: bool = False,
) -> Reference | None:
    """The first reference of ``order`` that can be made, or None.

    ``own_laps`` are the driver's laps of the track; ``lap`` may be among them.
    ``others``: laps of the other cars (and saved laps), for the fastest lap.
    """
    own = [other for other in own_laps if clean(other) and _comparable_own(lap, other)]
    progressive = progressive or PROGRESSIVE in order  # "progressive" in the order: a flag
    for kind in order:
        if kind == CHOSEN and chosen is not None and not same_lap(chosen.context, lap.context):
            return _maybe_halfway(
                Reference.of(chosen, corner_map, CHOSEN), lap, own, corner_map, progressive
            )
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
