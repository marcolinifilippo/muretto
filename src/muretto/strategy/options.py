"""The strategy options from here, as data for whoever has to explain them.

Built on the same plans as the pit rules (``rules.pits.all_plans``): the quickest
plan, the quickest for each number of stops, and the quickest for each compound
fitted at the next stop, each with the time it loses against the quickest.
No sentences here: the conversation area turns these numbers into words.
"""

from __future__ import annotations

from dataclasses import dataclass

from muretto.core.types import RaceState, VisualCompound
from muretto.strategy.pitmodel import Plan
from muretto.strategy.rules.pits import all_plans, is_estimate, rain_soon, wing_needs_stop


@dataclass(frozen=True, slots=True)
class PlanOption:
    stop_laps: tuple[int, ...]  # race lap at the end of which each stop is made
    compounds: tuple[VisualCompound, ...]  # compound fitted at each stop, same order
    delta_s: float  # seconds lost against the quickest plan; 0.0 for the quickest

    @property
    def stops(self) -> int:
        return len(self.stop_laps)


@dataclass(frozen=True, slots=True)
class StrategyOptions:
    fastest: PlanOption
    by_stops: dict[int, PlanOption]  # 0, 1, 2 stops; a count with no legal plan is missing
    by_next_compound: dict[VisualCompound, PlanOption]  # compound at the next stop; same rule
    estimate: bool = False  # true while the wear rate is only from the first laps of the set
    wing_stop: bool = False  # true when a damaged wing makes the first stop due this lap


def _option(lap: int, plan: Plan, best_s: float) -> PlanOption:
    return PlanOption(
        stop_laps=tuple(lap + stop.after_laps - 1 for stop in plan.stops),
        compounds=tuple(stop.compound for stop in plan.stops),
        delta_s=round(plan.time_s - best_s, 1),
    )


def strategy_options(state: RaceState) -> StrategyOptions | None:
    """The options from here, or None when the data is not enough (rain, wet
    tyres, wear unknown, fewer than two laps to go)."""
    found = all_plans(state)
    lap = state.player.current_lap
    if not found or lap is None:
        return None
    best_s = found[0].time_s
    by_stops: dict[int, PlanOption] = {}
    by_next: dict[VisualCompound, PlanOption] = {}
    for plan in found:  # quickest first, so the first seen wins
        option = _option(lap, plan, best_s)
        by_stops.setdefault(option.stops, option)
        if option.compounds:
            by_next.setdefault(option.compounds[0], option)
    return StrategyOptions(
        _option(lap, found[0], best_s),
        by_stops,
        by_next,
        estimate=is_estimate(state),
        wing_stop=wing_needs_stop(state),
    )


def missing_reason(state: RaceState) -> str | None:
    """Why ``strategy_options`` has nothing, as a code; None when it has something.

    ``no_lap``, ``rain``, ``rain_soon`` (rain forecast before the end), ``tyres`` (not dry
    tyres), ``wear`` (wear unknown),
    ``few_laps`` (not enough laps on this set to measure the wear), ``race_over``
    (fewer than two laps to go).
    """
    from muretto.strategy import pitmodel
    from muretto.strategy.rules.common import RAIN, laps_to_go
    from muretto.strategy.rules.tyres import stint_laps, wear_rate

    player, session = state.player, state.session
    if player.current_lap is None:
        return "no_lap"
    if session.weather_now in RAIN:
        return "rain"
    if rain_soon(state) is not None:
        return "rain_soon"
    if player.compound_visual not in pitmodel.DRY:
        return "tyres"
    if player.wear_pct is None:
        return "wear"
    if wear_rate(stint_laps(state)) is None:
        return "few_laps"
    left = laps_to_go(session, player)
    if left is not None and left < 2:
        return "race_over"
    return None if strategy_options(state) is not None else "no_lap"
