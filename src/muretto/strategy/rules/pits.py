"""Pit stops: the plan, the window, the rivals stopping, and the traffic at the exit.

The plan comes from ``pitmodel`` with the wear measured in the race. It is made
at the line, only in the dry, on dry tyres, under green flag, and once the stint
has three laps to measure the wear on: before that there is nothing to go on.
Under a safety car the box calls come from ``safety``.
"""

from __future__ import annotations

from collections.abc import Iterator

from muretto.core.types import CarState, EngineerEvent, GameEventType, Priority, RaceState
from muretto.strategy import pitmodel
from muretto.strategy.engine import Rule, RuleContext
from muretto.strategy.events import ONCE, EventSpec
from muretto.strategy.pitloss import pit_loss_s
from muretto.strategy.pitmodel import Plan
from muretto.strategy.planning import keeper
from muretto.strategy.rules.common import (
    RAIN,
    car_by_index,
    display_name,
    green_flag,
    in_pits,
    is_racing,
    laps_to_go,
    race_minutes_left,
    rain_expected_in,
)
from muretto.strategy.rules.penalties import BOX_MIN_LAPS_TO_GO, WING_BOX_PCT, wing_damage
from muretto.strategy.rules.tyres import stint_laps, wear_rate, worst_wheel
from muretto.strategy.rules.weather import WET_TYRES

WINDOW_LAPS = 3  # the window opens this many laps before the planned stop
UNDERCUT_GAP_S = 5.0  # a rival this close that stops can jump us
UNDERCUT_MIN_STINT_LAPS = 5  # on tyres this old a stop of ours is due soon too
UNDERCUT_MIN_LAPS_TO_GO = 4
TRAFFIC_GAP_S = 1.5  # rejoining this close behind a car is traffic
MIN_GAIN_S = 1.0  # a smaller edge over the other plan is not worth mentioning

_ONE = {"lap": 18, "compound": "hard"}
_TWO = {"lap": 12, "compound": "medium", "second_lap": 28, "second_compound": "soft"}
_VS = {"alt_stops": 2, "gain_s": 4.5}

PLAN_NONE = EventSpec(
    type="pit.plan_none",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=300,
    example={"finish_pct": 68},
)
PLAN_ONE = EventSpec(
    type="pit.plan_one", priority=Priority.NORMAL, valid_for_s=60, cooldown_s=300, example=_ONE
)
PLAN_TWO = EventSpec(
    type="pit.plan_two", priority=Priority.NORMAL, valid_for_s=60, cooldown_s=300, example=_TWO
)
PLAN_NONE_VS = EventSpec(  # with how much better it is than the best other number of stops
    type="pit.plan_none_vs",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=300,
    example={"finish_pct": 68, "alt_stops": 1, "gain_s": 6.0},
)
PLAN_ONE_VS = EventSpec(
    type="pit.plan_one_vs",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=300,
    example=_ONE | _VS,
)
PLAN_TWO_VS = EventSpec(
    type="pit.plan_two_vs",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=300,
    example=_TWO | _VS | {"alt_stops": 1},
)
PLAN_WHY = EventSpec(  # the plan changed: why, said just before the new plan
    type="pit.plan_why",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=0,
    example={"why": "tyres"},
)
PLAN_ESTIMATE = EventSpec(  # the first guess, from the wear of the first laps
    type="pit.plan_estimate",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=600,
    example={"lap": 12, "compound": "medium"},
)
PLAN_ESTIMATE_NONE = EventSpec(
    type="pit.plan_estimate_none",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=600,
    example={"finish_pct": 68},
)
PLAN_RAIN = EventSpec(  # rain is forecast: no dry plan, tyres for the rain instead
    type="pit.plan_rain",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=600,
    example={"minutes": 8},
)
PLAN_INTERS = EventSpec(  # it rains and the player is on slicks
    type="pit.plan_inters",
    priority=Priority.HIGH,
    valid_for_s=45,
    cooldown_s=180,
)
WINDOW_OPEN = EventSpec(
    type="pit.window_open",
    priority=Priority.NORMAL,
    valid_for_s=60,
    cooldown_s=ONCE,
    example={"lap": 18, "compound": "hard"},
)
BOX_NOW = EventSpec(
    type="pit.box_now",
    priority=Priority.HIGH,
    valid_for_s=40,
    cooldown_s=240,
    example={"compound": "hard"},
)
BOX_NOW_REJOIN = EventSpec(
    type="pit.box_now_rejoin",
    priority=Priority.HIGH,
    valid_for_s=40,
    cooldown_s=240,
    example={"compound": "hard", "position": 9},
)
EXIT_TRAFFIC = EventSpec(
    type="pit.exit_traffic",
    priority=Priority.NORMAL,
    valid_for_s=40,
    cooldown_s=240,
    example={"driver": "Russell"},
)
UNDERCUT_RISK = EventSpec(  # the car behind stops
    type="pit.undercut_risk",
    priority=Priority.HIGH,
    valid_for_s=30,
    cooldown_s=120,
    example={"driver": "Russell"},
)
RIVAL_AHEAD_PITTED = EventSpec(  # the car ahead stops
    type="pit.rival_ahead_pitted",
    priority=Priority.NORMAL,
    valid_for_s=30,
    cooldown_s=120,
    example={"driver": "Russell"},
)

SPECS = (
    PLAN_WHY,
    PLAN_ESTIMATE,
    PLAN_ESTIMATE_NONE,
    PLAN_RAIN,
    PLAN_INTERS,
    PLAN_NONE,
    PLAN_ONE,
    PLAN_TWO,
    PLAN_NONE_VS,
    PLAN_ONE_VS,
    PLAN_TWO_VS,
    WINDOW_OPEN,
    BOX_NOW,
    BOX_NOW_REJOIN,
    EXIT_TRAFFIC,
    UNDERCUT_RISK,
    RIVAL_AHEAD_PITTED,
)

_WITH_ALTERNATIVE = {PLAN_NONE.type: PLAN_NONE_VS, PLAN_ONE.type: PLAN_ONE_VS,
                     PLAN_TWO.type: PLAN_TWO_VS}  # fmt: skip


# --------------------------------------------------------------------------- plan


RAIN_PLAN_WITHIN_MIN = 15  # rain forecast this soon: the dry plan is not worth saying
ESTIMATE_MIN_LAPS = 0.5  # laps on the set before its wear says anything about the rate


def wing_needs_stop(state: RaceState) -> bool:
    """A front or rear wing damaged enough to be changed, with laps enough to make it count."""
    player = state.player
    left = laps_to_go(state.session, player)
    if left is None or left <= BOX_MIN_LAPS_TO_GO:
        return False
    return any((wing_damage(player, wing) or 0) >= WING_BOX_PCT for wing in ("front", "rear"))


def rain_soon(state: RaceState) -> int | None:
    """Minutes to the first rain in the forecast, if it comes before the race ends."""
    session = state.session
    left = race_minutes_left(session, state.player)
    within = RAIN_PLAN_WITHIN_MIN if left is None else min(RAIN_PLAN_WITHIN_MIN, left)
    return rain_expected_in(session, within)


def estimated_rate(state: RaceState) -> float | None:
    """Wear per lap from the set as it is now, for the first laps of a stint.

    The wear so far over the laps run on the set, the lap in progress counted by how far
    along the track the car is. None until half a lap has been run."""
    player, session = state.player, state.session
    if player.wear_pct is None or player.current_lap is None or not player.stints:
        return None
    start = player.stints[-1].start_lap
    length, distance = session.track_length_m, player.lap_distance_m
    if start is None or not length or distance is None or distance < 0:
        return None
    run = (player.current_lap - start) + min(distance / length, 1.0)
    wear = worst_wheel(player.wear_pct)[1]
    return wear / run if run >= ESTIMATE_MIN_LAPS and wear > 0 else None


def is_estimate(state: RaceState) -> bool:
    """True when the plan rests on the first laps of the set, not on a measured rate."""
    return wear_rate(stint_laps(state)) is None


def _short_race(total_laps: int | None) -> bool:
    return total_laps is not None and total_laps <= pitmodel.SHORT_RACE_LAPS


def all_plans(state: RaceState) -> list[Plan]:
    """Every plan from here; empty when the data is not enough. The first is the plan the
    engineer is committed to (see ``planning``): the quickest unless it is not clearly so."""
    player, session = state.player, state.session
    compound = player.compound_visual
    if session.weather_now in RAIN or compound not in pitmodel.DRY:
        return []
    if player.wear_pct is None or rain_soon(state) is not None:
        return []
    rate = wear_rate(stint_laps(state))
    estimated = rate is None
    if rate is None:
        rate = estimated_rate(state)
    left = laps_to_go(session, player)
    if rate is None or left is None or left < 2:
        return []
    used = {stint.compound_visual for stint in player.stints if stint.compound_visual}
    found = pitmodel.plans(
        left,
        compound,  # type: ignore[arg-type]
        worst_wheel(player.wear_pct)[1],
        pitmodel.wear_rates(compound, rate),  # type: ignore[arg-type]
        pit_loss_s(session.track_id),
        used,  # type: ignore[arg-type]
        compound_rule=not (used & WET_TYRES) and not _short_race(session.total_laps),
    )
    wing = wing_needs_stop(state)
    if wing:
        # A wing to change is a stop at the end of this lap, whatever the tyres say.
        now = [p for p in found if p.stops and p.stops[0].after_laps == 1]
        found = now or [p for p in found if p.stops]
    return keeper.choose(state, found, estimate=estimated, wing=wing)


def plan_for(state: RaceState) -> tuple[Plan, dict[int, Plan]] | None:
    """The quickest plan from here, and the quickest for each number of stops."""
    found = all_plans(state)
    if not found:
        return None
    return found[0], pitmodel.best_by_stops(found)


def _stop_lap(state: RaceState, plan: Plan, n: int = 0) -> int:
    """The lap at the end of which the n-th stop of the plan is made."""
    lap = state.player.current_lap
    assert lap is not None  # a plan exists only with a lap
    return lap + plan.stops[n].after_laps - 1


def _usable(ctx: RuleContext) -> bool:
    player = ctx.state.player
    return (
        ctx.new_lap
        and green_flag(ctx.state.session)
        and not in_pits(player)
        and is_racing(player)
        and (player.current_lap or 0) >= 2
    )


def describe(
    state: RaceState, best: Plan, by_stops: dict[int, Plan], key: str | None = None
) -> EngineerEvent:
    others = [plan for stops, plan in by_stops.items() if stops != len(best.stops)]
    alternative = min(others, key=lambda plan: plan.time_s) if others else None
    if not best.stops:
        spec, data = PLAN_NONE, {"finish_pct": round(best.finish_wear_pct)}
    elif len(best.stops) == 1:
        spec = PLAN_ONE
        data = {"lap": _stop_lap(state, best), "compound": str(best.stops[0].compound)}
    else:
        spec = PLAN_TWO
        data = {
            "lap": _stop_lap(state, best),
            "compound": str(best.stops[0].compound),
            "second_lap": _stop_lap(state, best, 1),
            "second_compound": str(best.stops[1].compound),
        }
    if alternative is not None and alternative.time_s - best.time_s >= MIN_GAIN_S:
        spec = _WITH_ALTERNATIVE[spec.type]
        data |= {
            "alt_stops": len(alternative.stops),
            "gain_s": round(alternative.time_s - best.time_s, 1),
        }
    return spec.make(state, data, key=key)


def describe_estimate(state: RaceState, best: Plan) -> EngineerEvent:
    """The first plan, said as a guess: the wear of the first laps is all it rests on."""
    if not best.stops:
        return PLAN_ESTIMATE_NONE.make(state, {"finish_pct": round(best.finish_wear_pct)})
    data = {"lap": _stop_lap(state, best), "compound": str(best.stops[0].compound)}
    return PLAN_ESTIMATE.make(state, data)


def _wet_advice(state: RaceState) -> Iterator[EngineerEvent]:
    """No dry plan because of the rain: what the rain means for the tyres."""
    compound = state.player.compound_visual
    if compound not in pitmodel.DRY:
        return
    if state.session.weather_now in RAIN:
        yield PLAN_INTERS.make(state)
        return
    minutes = rain_soon(state)
    if minutes is not None:
        yield PLAN_RAIN.make(state, {"minutes": minutes})


def plan(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The plan, when it is first known and when it changes."""
    if not _usable(ctx):
        return
    state = ctx.state
    found = plan_for(state)
    if found is None:
        yield from _wet_advice(state)
        return
    if is_estimate(state):
        yield describe_estimate(state, found[0])
        return
    change = keeper.take_change()
    if change is None:
        return
    best = found[0]
    if best.stops and best.stops[0].after_laps == 1 and not wing_needs_stop(state):
        return  # "box this lap" says it: no announcement of the plan on top
    if change.reason is not None:
        yield PLAN_WHY.make(state, {"why": change.reason}, key=str(state.player.pit_stops or 0))
    # A change is said even if the plan was said a minute ago: its own dedupe key.
    key = None if change.reason is None else str(state.player.current_lap)
    yield describe(state, *found, key=key)


def estimate(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The first lap of the race: a plan from the wear so far, said as an estimate."""
    state = ctx.state
    player = state.player
    if GameEventType.LIGHTS_OUT not in ctx.seen or player.current_lap != 1:
        return
    if not green_flag(state.session) or in_pits(player) or not is_racing(player):
        return
    found = plan_for(state)
    if found is not None:
        yield describe_estimate(state, found[0])


def rejoin(state: RaceState, loss_s: float) -> tuple[int, CarState | None, float] | None:
    """Where the player would be after a stop now: position, the car just ahead then,
    and how far behind it. None without the gaps to work it out."""
    player = state.player
    if player.position is None:
        return None
    mine = 0 if player.position == 1 else player.gap_to_leader_ms
    if mine is None:
        return None
    passing: list[tuple[float, CarState]] = []
    for car in state.cars:
        if car.is_player or car.position is None or car.position < player.position:
            continue
        if not is_racing(car) or in_pits(car):
            continue
        if car.gap_to_leader_ms is None:
            return None
        behind_s = (car.gap_to_leader_ms - mine) / 1000
        if 0 <= behind_s < loss_s:
            passing.append((behind_s, car))
    if not passing:
        return player.position, None, 0.0
    behind_s, car = max(passing, key=lambda item: item[0])
    return player.position + len(passing), car, round(loss_s - behind_s, 1)


def window(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The planned stop gets close: the window opens, then box this lap."""
    if not _usable(ctx):
        return
    state = ctx.state
    found = plan_for(state)
    if found is None or not found[0].stops:
        return
    best = found[0]
    stop = best.stops[0]
    compound = str(stop.compound)
    stint = str(state.player.pit_stops or 0)
    if 1 < stop.after_laps <= WINDOW_LAPS:
        data = {"lap": _stop_lap(state, best), "compound": compound}
        yield WINDOW_OPEN.make(state, data, key=stint)
        return
    if stop.after_laps != 1:
        return
    where = rejoin(state, pit_loss_s(state.session.track_id))
    if where is None:
        yield BOX_NOW.make(state, {"compound": compound})
        return
    position, car, gap_s = where
    yield BOX_NOW_REJOIN.make(state, {"compound": compound, "position": position})
    if car is not None and gap_s < TRAFFIC_GAP_S:
        name = display_name(state, car)
        if name is not None:
            yield EXIT_TRAFFIC.make(state, {"driver": name})


# ------------------------------------------------------------------------- rivals


def rivals(ctx: RuleContext) -> Iterator[EngineerEvent]:
    """The car just ahead or just behind turns into the pit lane."""
    previous, state = ctx.previous, ctx.state
    if previous is None or not (green_flag(previous.session) and green_flag(state.session)):
        return
    player = state.player
    lap = player.current_lap
    left = laps_to_go(state.session, player)
    if lap is None or left is None or left < UNDERCUT_MIN_LAPS_TO_GO:
        return
    if in_pits(player) or not is_racing(player):
        return
    start = player.stints[-1].start_lap if player.stints else None
    if start is None or lap - start < UNDERCUT_MIN_STINT_LAPS:
        return  # our own tyres are fresh: their stop does not threaten us
    sides = (
        (previous.car_ahead, previous.player.gap_to_ahead_ms, RIVAL_AHEAD_PITTED),
        (
            previous.car_behind,
            previous.car_behind.gap_to_ahead_ms if previous.car_behind else None,
            UNDERCUT_RISK,
        ),
    )
    for before, gap_ms, spec in sides:
        if before is None or gap_ms is None or gap_ms / 1000 >= UNDERCUT_GAP_S:
            continue
        if in_pits(before):
            continue
        now = car_by_index(state, before.index)
        if now is None or not in_pits(now):
            continue
        name = display_name(state, now)
        if name is not None:
            yield spec.make(state, {"driver": name}, key=str(now.index))


RULES = (
    Rule(name="pits.plan", on_state=plan),
    Rule(name="pits.estimate", on_state=estimate),
    Rule(name="pits.window", on_state=window),
    Rule(name="pits.rivals", on_state=rivals),
)
