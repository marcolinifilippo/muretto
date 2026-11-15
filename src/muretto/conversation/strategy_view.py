"""The strategy rules' options, written as lines for the race brief.

The numbers come from the strategy area (``strategy.options.strategy_options``
and ``pitloss``): this module only writes them out, so the language model can
explain a choice it did not compute.
"""

from __future__ import annotations

import logging

from muretto.core.types import RaceState

log = logging.getLogger(__name__)


def _plan(option) -> str:
    if not option.stops:
        return "no stop"
    return ", then ".join(
        f"box end of lap {lap} for {compound.value}"
        for lap, compound in zip(option.stop_laps, option.compounds, strict=True)
    )


def strategy_lines(state: RaceState) -> list[str]:
    """Empty when the rules have no options (rain, missing wear, race nearly over)."""
    try:
        from muretto.strategy.options import strategy_options
        from muretto.strategy.pitloss import pit_loss_s
    except ImportError:  # strategy area not installed
        return []
    try:
        options = strategy_options(state)
    except Exception:  # a bug there must not silence the engineer
        log.exception("Strategy options not available for the brief")
        return []
    if options is None:
        return []
    lines = [f"Strategy (computed by the rules, quickest plan): {_plan(options.fastest)}"]
    by_compound = [
        f"{compound.value} {'(the plan)' if option.delta_s == 0 else f'+{option.delta_s:.1f}s'}"
        for compound, option in sorted(options.by_next_compound.items(), key=lambda i: i[1].delta_s)
    ]
    if by_compound:
        lines.append(
            "Compound at the next stop, time lost against the plan: " + ", ".join(by_compound)
        )
    by_stops = [
        f"{count} stop{'s' if count != 1 else ''} "
        + ("(the plan)" if option.delta_s == 0 else f"+{option.delta_s:.1f}s")
        for count, option in sorted(options.by_stops.items())
    ]
    if len(by_stops) > 1:
        lines.append("By number of stops: " + ", ".join(by_stops))
    lines.append(f"A pit stop costs about {pit_loss_s(state.session.track_id):.0f}s here")
    return lines
