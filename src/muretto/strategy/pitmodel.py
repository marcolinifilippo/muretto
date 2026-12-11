"""A small model of the race to compare no stop, one stop and two stops.

The idea and the starting numbers are engenheiro's (MIT); the code is our own:

- a lap costs a fixed amount by compound (soft quicker than medium, hard slower)
  plus 0.018 s for every point of tyre wear;
- each compound wears at its own rate: the one measured now for the current
  compound, the others in proportion (soft 1.45, medium 1, hard 0.72);
- a stop costs the pit loss of the track (see ``pitloss``) and gives a new set;
- no tyre goes past the wear limit;
- in the dry, two different dry compounds must be used, except in a short race
  (``SHORT_RACE_LAPS``).

Left out on purpose, for now: the tyres wearing less as the fuel burns off (it
makes the model a little pessimistic late in the race), the sets actually left
(the game sends them, the state does not carry them: every compound is assumed
to have a new set), traffic and safety cars.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from muretto.core.types import VisualCompound

SOFT, MEDIUM, HARD = VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD
DRY = (SOFT, MEDIUM, HARD)

LOSS_PER_WEAR_POINT_S = 0.018
PACE_DELTA_S = {SOFT: -0.45, MEDIUM: 0.0, HARD: 0.40}  # a lap on new tyres, against the medium
WEAR_RATIO = {SOFT: 1.45, MEDIUM: 1.0, HARD: 0.72}  # wear per lap, against the medium
WEAR_LIMIT_PCT = 75.0
# A race this short or shorter has no two-compound rule: a stop would only lose time. The game
# can switch the rule off and the telemetry does not say (docs/areas/02-strategia.md).
SHORT_RACE_LAPS = 10


@dataclass(frozen=True, slots=True)
class Stop:
    after_laps: int  # laps from now, counting the one being driven: 1 = box at the end of it
    compound: VisualCompound


@dataclass(frozen=True, slots=True)
class Plan:
    stops: tuple[Stop, ...]
    time_s: float  # time lost against a perfect car, only good for comparing plans
    finish_wear_pct: float  # wear of the last set at the flag


def wear_rates(compound: VisualCompound, rate: float) -> dict[VisualCompound, float]:
    """Wear per lap of every dry compound, from the one measured on ``compound``."""
    if compound not in WEAR_RATIO or rate <= 0:
        return {}
    medium = rate / WEAR_RATIO[compound]
    return {c: medium * WEAR_RATIO[c] for c in DRY}


def stint_cost_s(laps: int, compound: VisualCompound, start_wear: float, rate: float) -> float:
    """Time lost over ``laps`` laps on a set starting at ``start_wear``."""
    average_wear = start_wear + rate * laps / 2
    return laps * (PACE_DELTA_S[compound] + LOSS_PER_WEAR_POINT_S * average_wear)


def _fits(start_wear: float, rate: float, laps: int, limit: float) -> bool:
    return start_wear + rate * laps <= limit


def plans(
    laps_left: int,
    compound: VisualCompound,
    wear: float,
    rates: dict[VisualCompound, float],
    pit_loss_s: float,
    used: Iterable[VisualCompound] = (),
    *,
    compound_rule: bool = True,
    limit: float = WEAR_LIMIT_PCT,
    max_stops: int = 2,
) -> list[Plan]:
    """Every plan that keeps the tyres within the limit, quickest first.

    ``laps_left`` counts the lap being driven. ``used`` are the compounds run so far;
    with ``compound_rule`` the plan must end up with two different dry compounds.
    """
    if laps_left <= 0 or compound not in rates:
        return []
    run = set(used) | {compound}

    def legal(extra: set[VisualCompound]) -> bool:
        return not compound_rule or len({c for c in run | extra if c in DRY}) >= 2

    found: list[Plan] = []
    rate_now = rates[compound]
    if _fits(wear, rate_now, laps_left, limit) and legal(set()):
        cost = stint_cost_s(laps_left, compound, wear, rate_now)
        found.append(Plan((), cost, wear + rate_now * laps_left))
    if max_stops < 1:
        return sorted(found, key=lambda plan: plan.time_s)
    for first in range(1, laps_left):
        if not _fits(wear, rate_now, first, limit):
            break
        before = stint_cost_s(first, compound, wear, rate_now)
        rest = laps_left - first
        for second_compound in DRY:
            rate2 = rates[second_compound]
            if _fits(0.0, rate2, rest, limit) and legal({second_compound}):
                cost = before + pit_loss_s + stint_cost_s(rest, second_compound, 0.0, rate2)
                found.append(Plan((Stop(first, second_compound),), cost, rate2 * rest))
            if max_stops < 2:
                continue
            for second in range(first + 1, laps_left):
                middle = second - first
                if not _fits(0.0, rate2, middle, limit):
                    break
                cost_middle = stint_cost_s(middle, second_compound, 0.0, rate2)
                last = laps_left - second
                for third_compound in DRY:
                    rate3 = rates[third_compound]
                    if not _fits(0.0, rate3, last, limit):
                        continue
                    if not legal({second_compound, third_compound}):
                        continue
                    cost = (before + 2 * pit_loss_s + cost_middle
                            + stint_cost_s(last, third_compound, 0.0, rate3))  # fmt: skip
                    stops = (Stop(first, second_compound), Stop(second, third_compound))
                    found.append(Plan(stops, cost, rate3 * last))
    return sorted(found, key=lambda plan: plan.time_s)


def best_by_stops(found: list[Plan]) -> dict[int, Plan]:
    """The quickest plan for each number of stops."""
    best: dict[int, Plan] = {}
    for plan in found:  # already quickest first
        best.setdefault(len(plan.stops), plan)
    return best
