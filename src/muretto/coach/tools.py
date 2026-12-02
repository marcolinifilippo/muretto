"""The coach's tools for the language model (see ``muretto.conversation.tools``).

The model picks a tool, the coach gives the measured figures, the model words the
answer. Four tools:
- ``coach_lap_losses``: where the last lap lost time, the costliest corners first;
- ``coach_energy``: where the battery went, and where it was used badly;
- ``coach_setup``: brake bias and differential, advice and the effect of a change;
- ``coach_corner_detail``: everything measured in one corner of the last lap.

They read the last comparison the coach made (``latest``), which ``CoachModule``
sets after each lap of the player. Importing this module offers the tools to every
conversation started afterwards: the app creates the coach before the conversation.
Results are plain data in English; a missing value is None, never a made-up number.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from muretto.coach.compare import LIFT, CornerResult, LapComparison
from muretto.coach.rootcause import Mistake, mistakes
from muretto.coach.summary import (
    CAUSE_TEXT,
    ENERGY,
    IMPACT_TEXT,
    ISSUE_TEXT,
    MIN_EVENT_M,
    REFERENCE_TEXT,
    SETUP,
    SETUP_EFFECT,
    WHEEL_TEXT,
    corner_reference,
    energy_findings,
    rival_finding,
    setup_findings,
    whose_lap,
)
from muretto.coach.tyres import WHEELS
from muretto.conversation.tools import Tool, register
from muretto.core.types import RaceState


@dataclass(slots=True)
class Latest:
    """The comparison the tools answer from. One per process: the last lap compared."""

    comparison: LapComparison | None = None
    why: str | None = None  # why the last lap was not compared, if it was not


latest = Latest()


def _no_lap_note() -> str:
    """What the model is told when there is nothing to answer from: the real reason."""
    if latest.why:
        return f"no lap compared yet: {latest.why}"
    return "no lap compared yet: the coach has not seen a lap of the driver end"


def lap_losses(_state: RaceState, _args: dict[str, Any]) -> dict[str, Any]:
    """The one mistake of the last lap, in three steps: problem, impact, cost."""
    comparison = latest.comparison
    if comparison is None:
        return {"note": _no_lap_note()}
    found = mistakes(comparison)
    if not found:
        return {**_head(comparison), "mistake": None, "note": "no mistake worth telling"}
    return {
        **_head(comparison),
        "mistake": _mistake(comparison, found[0]),
        "other_mistakes": len(found) - 1,
    }


def _mistake(comparison: LapComparison, mistake: Mistake) -> dict[str, Any]:
    """A mistake in three steps; it is followed until the lap was back on pace."""
    problem: dict[str, Any] = {"cause": _cause_text(mistake.cause)}
    if mistake.cause == LIFT and mistake.result.lift is not None:
        problem.update(_measures(mistake.result, lift=True))
    else:
        problem.update(_measures(mistake.result, lift=False))
        problem.update(_item_events_at(comparison, mistake.result))
    return {
        "corner": mistake.corner,
        "compared_with": _compared_with(comparison, mistake.result),
        "problem": problem,
        "impact": {
            "speed_lost_kph": _round(mistake.impact_kph, 0),
            "where": IMPACT_TEXT.get(mistake.impact_at or ""),
        },
        "consequence": {
            "time_lost_s": round(mistake.cost_s, 2),
            "from_m": mistake.start_m,
            "back_on_pace_at_m": mistake.end_m,
            "carried_through_corners": list(mistake.corners[1:]),
        },
    }


def _compared_with(comparison: LapComparison, result: CornerResult) -> dict[str, Any]:
    """Whose lap the corner is measured against: another car's, or the driver's own."""
    found = corner_reference(comparison, comparison.corners.index(result))
    if not found:
        return {"note": "nobody was faster here: the driver's own lap"}
    return {
        "driver": "the driver's own lap"
        if found["reference_is_player"]
        else found["reference_driver"],
        "lap": found["reference_lap"],
    }


def _item_events_at(comparison: LapComparison, result: CornerResult) -> dict[str, list[str]]:
    if comparison.tyres is None:
        return {}
    events = _events(comparison, comparison.corners.index(result))
    return {"tyre_events": events} if events else {}


def corner_detail(_state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    comparison = latest.comparison
    if comparison is None:
        return {"note": _no_lap_note()}
    asked = str(args.get("corner", "")).strip()
    labels = [r.corner.label for r in comparison.corners]
    found = _find(comparison, asked)
    if found is None:
        return {"note": f"no corner {asked!r} on the coach's map", "corners": labels}
    result, lift = found
    position = comparison.corners.index(result)
    detail: dict[str, Any] = {
        **_head(comparison),
        "corner": result.corner.label,
        "compared_with": _compared_with(comparison, result),
    }
    if lift:
        detail["lift"] = {
            "label": result.lift.label if result.lift else None,
            "loss_s": round(result.lift.loss_s, 2) if result.lift else None,
            **_measures(result, lift=True),
        }
        return detail
    detail.update(
        {
            "loss_s": _round(result.own_delta_s, 2),
            "entry_loss_s": _round(result.entry_delta_s, 2),
            "exit_loss_s": _round(result.exit_delta_s, 2),
            "causes": [_cause_text(c) for c in result.causes],
            "lap": _corner_measures(result.lap),
            "reference": _corner_measures(result.reference),
            "line_offset_m": _round(result.line_offset_m, 1),
        }
    )
    if result.lift is not None:
        detail["lift_after"] = {"label": result.lift.label, "loss_s": round(result.lift.loss_s, 2)}
    if comparison.tyres is not None:
        detail["tyres"] = _tyres(comparison, position)
        events = _events(comparison, position)
        if events:
            detail["tyre_events"] = events
    return detail


def _events(comparison: LapComparison, position: int) -> list[str]:
    """Lockups and wheelspin in a corner, spelled out: "front right locked 30 m"."""
    corner = comparison.tyres[position]  # type: ignore[index]
    found = []
    for name in WHEELS:
        wheel = corner.wheel(name)
        if (wheel.lock_m or 0.0) >= MIN_EVENT_M:
            found.append(f"{WHEEL_TEXT[name]} tyre locked {wheel.lock_m:.0f} m under braking")
        if (wheel.spin_m or 0.0) >= MIN_EVENT_M:
            found.append(f"{WHEEL_TEXT[name]} tyre spinning {wheel.spin_m:.0f} m on the throttle")
    return found


def _head(comparison: LapComparison) -> dict[str, Any]:
    context = comparison.lap.context
    reference = comparison.reference
    driver = reference_lap = None
    whose = whose_lap(comparison)
    if whose is not None:
        driver, reference_lap = whose.driver_name, whose.lap
    left_out = [
        {"corner": label, "because": list(reasons)} for label, reasons in reference.left_out
    ]
    return {
        "lap": context.lap,
        "track": context.track_name,
        "reference": REFERENCE_TEXT.get(reference.kind, reference.kind),
        "reference_driver": driver,
        "reference_lap": reference_lap,
        "lap_delta_s": _round(comparison.lap_delta_s, 2),
        "not_alike_in": list(comparison.differences),
        **({"corners_left_out_of_the_comparison": left_out} if left_out else {}),
        **_rival(context),
    }


def _rival(context: Any) -> dict[str, Any]:
    finding = rival_finding(context)
    if finding is None:
        return {}
    return {"time_trial_ghost": {"times_only": True, **finding.data}}


def _measures(result: CornerResult, *, lift: bool) -> dict[str, Any]:
    if lift and result.lift is not None:
        return {"off_throttle_from_m": result.lift.start_m, "for_m": result.lift.length_m}
    lap, ref = result.lap, result.reference
    pairs = {
        "braking_point_m": (lap.brake_point_m, ref.brake_point_m),
        "slowest_speed_kph": (lap.min_speed_kph, ref.min_speed_kph),
        "full_throttle_m": (lap.throttle_on_m, ref.throttle_on_m),
        "exit_speed_kph": (lap.exit_speed_kph, ref.exit_speed_kph),
    }
    return {
        f"{key}_vs_reference": round(a - b, 1)
        for key, (a, b) in pairs.items()
        if a is not None and b is not None
    }


def _corner_measures(measures: Any) -> dict[str, Any]:
    return {
        "braking_point_m": measures.brake_point_m,
        "brake_peak_pct": _round(
            None if measures.brake_peak is None else measures.brake_peak * 100, 0
        ),
        "slowest_speed_kph": _round(measures.min_speed_kph, 0),
        "slowest_at_m": measures.min_speed_at_m,
        "full_throttle_m": measures.throttle_on_m,
        "exit_speed_kph": _round(measures.exit_speed_kph, 0),
        "lowest_gear": measures.min_gear,
        "tract_time_s": _round(measures.tract_time_s, 3),
    }


def _tyres(comparison: LapComparison, position: int) -> dict[str, Any]:
    corner = comparison.tyres[position]  # type: ignore[index]
    out = {}
    for name in WHEELS:
        wheel = corner.wheel(name)
        out[WHEEL_TEXT[name]] = {
            "work_kj": _round(wheel.work_kj, 0),
            "locked_m": wheel.lock_m,
            "spinning_m": wheel.spin_m,
            "sliding_m": wheel.slide_m,
            "surface_peak_c": _round(wheel.temp_peak_c, 0),
        }
    return out


def _find(comparison: LapComparison, asked: str) -> tuple[CornerResult, bool] | None:
    """The corner (or the lift) a driver means by "15", "turn 12", "curva 13b"."""
    text = re.sub(r"^(turn|corner|curva|la|alla)\s+", "", asked.casefold()).strip()
    for result in comparison.corners:
        if result.corner.label.casefold() == text:
            return result, False
    for result in comparison.corners:
        if result.lift is not None and (result.lift.label or "").casefold() == text:
            return result, True
    number = re.fullmatch(r"\d+", text)
    if number:
        wanted = int(text)
        for result in comparison.corners:
            ends = [int(n) for n in re.findall(r"\d+", result.corner.label)]
            if len(ends) == 2 and ends[0] <= wanted <= ends[1]:
                return result, False
    return None


def _cause_text(cause: str | None) -> str | None:
    if cause == LIFT:
        return CAUSE_TEXT[LIFT]
    return CAUSE_TEXT.get(cause) if cause else None


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def use_sample() -> LapComparison:
    """Answer from a made-up comparison (for the evals and the tests): lap 4 of the
    sample circuit brakes 20 m early for turn 1 and locks the front right, against
    lap 3, the best."""
    from dataclasses import replace

    from muretto.coach.analysis import review
    from muretto.coach.compare import Reference
    from muretto.coach.corners import corner_map
    from muretto.core.testing import sample_lap_trace

    reference = sample_lap_trace()
    lap = sample_lap_trace(brake_at_m=380.0, lap=4)
    ratios = [
        replace(w, front_right=-0.7) if w is not None and 420 <= d < 450 else w
        for d, w in zip(lap.distance_m, lap.wheel_slip_ratio or (), strict=True)
    ]
    lap = replace(lap, wheel_slip_ratio=tuple(ratios))
    corners = corner_map([reference])
    comparison = review(
        lap, [], reference=Reference.of(reference, corners, "best"), corners=corners
    )
    latest.comparison = comparison
    return comparison  # type: ignore[return-value]


def lap_energy(_state: RaceState, _args: dict[str, Any]) -> dict[str, Any]:
    """Where the battery went in the last lap, and what the coach's rules found."""
    comparison = latest.comparison
    if comparison is None:
        return {"note": _no_lap_note()}
    energy = comparison.energy
    if energy is None or not energy.simulated:
        return {
            **_head(comparison),
            "note": "no energy data: the game does not simulate the battery in this session",
        }
    found = [f for f in energy_findings(comparison) if f.kind == ENERGY]
    spending = sorted(energy.corners, key=lambda c: c.deployed_mj or 0.0, reverse=True)
    return {
        **_head(comparison),
        "lap": dict(found[0].data) if found else None,
        "issues": [
            {
                "corner": f.corner,
                "issue": ISSUE_TEXT[f.cause].format(**f.data) if f.cause else None,
                **f.data,
            }
            for f in found[1:]
        ],
        "most_deployed": [
            {
                "corner": c.corner.label,
                "deployed_mj": _round(c.deployed_mj, 2),
                "harvested_mj": _round(c.harvested_mj, 2),
                "overtake_mode_m": c.mode_m.get("overtake", 0.0),
            }
            for c in spending[:MAX_ENERGY_CORNERS]
        ],
    }


MAX_ENERGY_CORNERS = 3


def lap_setup(_state: RaceState, _args: dict[str, Any]) -> dict[str, Any]:
    """Brake bias and differential: what the coach advises, and what the last change did."""
    comparison = latest.comparison
    if comparison is None:
        return {"note": _no_lap_note()}
    found = setup_findings(comparison.setup)
    advice = next((f for f in found if f.kind == SETUP), None)
    effect = next((f for f in found if f.kind == SETUP_EFFECT), None)
    return {
        **_head(comparison),
        "advice": {"rule": advice.cause, **advice.data} if advice else None,
        "effect_of_last_change": {"change": effect.cause, **effect.data} if effect else None,
        "note": (
            None
            if advice or effect
            else "nothing to advise: no repeated lockups or wheelspin, and no change to judge"
        ),
        "how_to_read": (
            "indications from simple rules, not certainties; the effect compares the laps "
            "before and after the change, lockups and wheelspin in metres a lap"
        ),
    }


ENERGY_TOOL = Tool(
    name="coach_energy",
    description=(
        "Driving coach: where the battery went in the player's last lap: energy deployed "
        "and recovered, where it was used badly (flat out with it empty, overtake mode "
        "off the throttle, left unspent), the corners that used most. For 'where do I "
        "get the energy wrong'."
    ),
    parameters={"type": "object", "properties": {}},
    run=lap_energy,
)
SETUP_TOOL = Tool(
    name="coach_setup",
    description=(
        "Driving coach: the two settings the driver can change on track, brake bias and "
        "the on-throttle differential: advice from the lockups and wheelspin of the last "
        "laps, and what the last change did (laps before and after, in numbers). For "
        "'what should I change', 'did the change help'."
    ),
    parameters={"type": "object", "properties": {}},
    run=lap_setup,
)
LAP_LOSSES = Tool(
    name="coach_lap_losses",
    description=(
        "Driving coach: the one mistake of the player's last lap, in three steps: the "
        "problem, its impact, and the time it cost until the lap was back on pace (also "
        "in later corners); and what the lap is compared with. For 'where am I losing "
        "time', 'what am I doing wrong', 'who are you comparing me with'."
    ),
    parameters={"type": "object", "properties": {}},
    run=lap_losses,
)
CORNER = Tool(
    name="coach_corner_detail",
    description=(
        "Driving coach: one corner of the player's last lap against the reference: "
        "braking, slowest speed, throttle, exit, time lost, tyres."
    ),
    parameters={
        "type": "object",
        "properties": {"corner": {"type": "string", "description": "corner number, e.g. 15"}},
        "required": ["corner"],
    },
    run=corner_detail,
)

register(LAP_LOSSES)
register(CORNER)
register(ENERGY_TOOL)
register(SETUP_TOOL)
