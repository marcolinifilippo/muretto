"""The strategy rules' options, written as lines for the race brief.

The numbers come from the strategy area (``strategy.options.strategy_options``
and ``pitloss``): this module only writes them out, so the language model can
explain a choice it did not compute.
"""

from __future__ import annotations

import logging

from muretto.core.types import RaceState, SafetyCarStatus

log = logging.getLogger(__name__)


def _plan(option) -> str:
    if not option.stops:
        return "no stop"
    return ", then ".join(
        f"box end of lap {lap} for {compound.value}"
        for lap, compound in zip(option.stop_laps, option.compounds, strict=True)
    )


REASONS = {
    "no_lap": "the current lap is not known yet",
    "rain": "it is raining and plans are only worked out on dry tyres",
    "rain_soon": "rain is forecast soon, so there is no plan on dry tyres: the stop is for "
    "intermediates when the track gets wet",
    "tyres": "wet tyres are fitted and plans are only worked out on dry tyres",
    "wear": "the tyre wear is not known",
    "few_laps": "there are not enough laps on this set of tyres to measure the wear",
    "race_over": "the race is almost over",
}


WHY = {
    "wing": "the damaged wing means a stop now",
    "tyres": "the tyres no longer last for the old plan",
    "faster": "another plan became clearly quicker",
}


def plan_change(state: RaceState) -> dict[str, object] | None:
    """When and why the plan of this stint last changed, for "why did you change it?"."""
    try:
        from muretto.strategy.planning import keeper

        last = keeper.last_change()
    except Exception:
        return None
    if last is None:
        return None
    reason, lap, gain_s = last
    out: dict[str, object] = {"since_lap": lap, "why": WHY.get(reason, reason)}
    if reason == "faster" and gain_s:
        out["seconds_quicker"] = gain_s
    return out


def no_plan_line(state: RaceState) -> str:
    """Said when the rules have no plan: the reason in plain words, for the driver."""
    try:
        from muretto.strategy.options import missing_reason

        reason = REASONS.get(missing_reason(state) or "", "the data is not enough yet")
    except Exception:
        reason = "the data is not enough yet"
    return (
        f"Pit plan: there is none yet, because {reason}. If asked about the strategy, "
        "tell the driver in simple words that there is no plan yet and why."
    )


def strategy_lines(state: RaceState) -> list[str]:
    """The plan lines, or one line saying there is no plan and why."""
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
        return [no_plan_line(state)]
    label = "Pit plan (computed by the rules)"
    if options.estimate:
        label = "Pit plan (only an ESTIMATE from the first laps on this set: say it is provisional)"
    lines = [f"{label}: {_plan(options.fastest)}"]
    changed = plan_change(state)
    if changed:
        lines.append(f"The plan changed at lap {changed['since_lap']}: {changed['why']}")
    if options.wing_stop:
        lines.append("A damaged wing makes the first stop due at the end of this lap")
    by_compound = [
        f"{compound.value} {'(the plan)' if option.delta_s == 0 else f'{option.delta_s:+.1f}s'}"
        for compound, option in sorted(options.by_next_compound.items(), key=lambda i: i[1].delta_s)
    ]
    if by_compound:
        lines.append(
            "Compound at the next stop, time lost against the plan: " + ", ".join(by_compound)
        )
    by_stops = [
        f"{count} stop{'s' if count != 1 else ''} "
        + ("(the plan)" if option.delta_s == 0 else f"{option.delta_s:+.1f}s")
        for count, option in sorted(options.by_stops.items())
    ]
    if len(by_stops) > 1:
        lines.append("By number of stops: " + ", ".join(by_stops))
    track, flag = state.session.track_id, state.session.safety_car
    if flag in (SafetyCarStatus.FULL, SafetyCarStatus.VIRTUAL):
        lines.append(
            f"Neutralised now: a stop costs about {pit_loss_s(track, flag):.0f}s (an estimate), "
            f"{pit_loss_s(track):.0f}s under green"
        )
    else:
        lines.append(f"A pit stop costs about {pit_loss_s(track):.0f}s here")
    return lines
