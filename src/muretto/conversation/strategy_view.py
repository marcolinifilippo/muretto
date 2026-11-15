"""The strategy rules' current plan, written as lines for the race brief.

The numbers come from the strategy area (``strategy.rules.pits.plan_for`` and
``pitloss``): this module only writes them out, so the language model can
explain a plan it did not compute.
"""

from __future__ import annotations

import logging

from muretto.core.types import RaceState

log = logging.getLogger(__name__)


def _stops(state: RaceState, plan) -> str:
    lap = state.player.current_lap
    if not plan.stops:
        return "no stop"
    parts = []
    for stop in plan.stops:
        at = f"end of lap {lap + stop.after_laps - 1}" if lap is not None else "later"
        parts.append(f"box {at} for {stop.compound.value}")
    return ", then ".join(parts)


def strategy_lines(state: RaceState) -> list[str]:
    """Empty when the rules have no plan (rain, missing wear, race nearly over)."""
    try:
        from muretto.strategy.pitloss import pit_loss_s
        from muretto.strategy.rules.pits import plan_for
    except ImportError:  # strategy area not installed
        return []
    try:
        found = plan_for(state)
    except Exception:  # a bug there must not silence the engineer
        log.exception("Strategy plan not available for the brief")
        return []
    if found is None:
        return []
    best, by_stops = found
    lines = [
        f"Strategy (computed by the rules, quickest plan): {_stops(state, best)}, "
        f"tyre wear at the flag {best.finish_wear_pct:.0f}%"
    ]
    others = [
        f"{len(plan.stops)} stop{'s' if len(plan.stops) != 1 else ''} ({_stops(state, plan)}) "
        f"+{plan.time_s - best.time_s:.1f}s"
        for count, plan in sorted(by_stops.items())
        if count != len(best.stops)
    ]
    if others:
        lines.append("Slower alternatives: " + "; ".join(others))
    lines.append(f"A pit stop costs about {pit_loss_s(state.session.track_id):.0f}s here")
    return lines
