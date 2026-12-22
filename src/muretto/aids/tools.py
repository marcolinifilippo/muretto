"""Tools for the model about the battery: the other cars' ERS and the plan for a lap.

The figures come from ``aids.ers``; the model only says them.
"""

from __future__ import annotations

from typing import Any

from muretto.aids import ers
from muretto.aids.module import track_key
from muretto.aids.policy import column_of
from muretto.conversation.tools import NAME, Tool, _name, _unknown, register, resolve
from muretto.core.types import RaceState


def ers_of(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    who = args.get("who")
    if not who:  # me against the cars next to me
        found = {"me": state.player, "ahead": state.car_ahead, "behind": state.car_behind}
        cars = {role: car for role, car in found.items() if car is not None}
        out: dict[str, Any] = {
            role: {"driver": _name(state, car), **ers.car_energy(car)} for role, car in cars.items()
        }
        known = {r: c.ers_store_pct for r, c in cars.items() if c.ers_store_pct is not None}
        if known:
            top = max(known, key=lambda role: known[role])
            out["most_battery"] = out[top]["driver"]
        if len(known) < len(cars):
            out["note"] = "the battery of some cars is not available (hidden telemetry)"
        return out
    cars_found, kind = resolve(state, who)
    if not cars_found:
        return _unknown(who, state)
    return {
        "match": kind,
        "cars": [{"driver": _name(state, c), **ers.car_energy(c)} for c in cars_found],
    }


ERS_OF = Tool(
    "ers_of",
    "Battery, mode, MJ this lap of a driver, team or me; no who: me vs neighbours.",
    {"type": "object", "properties": {"who": NAME}},
    ers_of,
)

NOTES = {
    "few_laps": "fewer than 3 clean laps with battery data on this track: not enough for a plan",
    "not_simulated": "the game does not simulate the energy in the saved laps of this track "
    "(a time trial): no plan, no figures",
    "no_data": "no saved clean lap with battery data on this track yet",
}


_sample: ers.EnergyPlan | None = None


def use_sample() -> None:
    """Answer the plan from three made-up laps of the sample circuit (evals and tests)."""
    from muretto.coach.corners import corner_map
    from muretto.core.testing import sample_lap_trace

    global _sample
    import dataclasses

    laps = [
        dataclasses.replace(
            sample_lap_trace(lap=n),  # 1.2 MJ spent; 2.0 MJ recovered leaves room in a race
            ers_harvested_mj=tuple(2.0 * d / 1000.0 for d in sample_lap_trace().distance_m),
        )
        for n in (1, 2, 3)
    ]
    plan = ers.make_plan(laps, corner_map(laps[:1]), ers.RACE)
    _sample = plan if isinstance(plan, ers.EnergyPlan) else None


def energy_plan(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    from muretto.coach.shape import short_form
    from muretto.coach.tools import latest

    mode = args.get("mode")
    if mode not in (ers.QUALIFYING, ers.RACE):
        mode = ers.RACE if column_of(state.session.session_type) == "race" else ers.QUALIFYING
    plan: ers.EnergyPlan | ers.NoPlan
    if _sample is not None:
        plan = _sample
    else:
        track = track_key(state.session)
        if track is None or latest.library is None:
            return {"note": "no track or lap library: no plan"}
        plan, _ = ers.plan_from_library(latest.library, track, mode)
    if isinstance(plan, ers.NoPlan):
        return {"note": NOTES[plan.reason], "clean_laps": plan.laps}
    out = ers.plan_data(plan, short_form)
    out["how"] = (
        "qualifying: spend everything where it pays most"
        if mode == ers.QUALIFYING
        else "race: a balance over the lap with a reserve for attack and defence"
    )
    return out


ENERGY_PLAN = Tool(
    "coach_energy_plan",
    "Battery plan of this track by straight. For 'how do I use the ERS here'.",
    {
        "type": "object",
        "properties": {"mode": {"type": "string", "enum": [ers.QUALIFYING, ers.RACE]}},
    },
    energy_plan,
)

register(ERS_OF)
register(ENERGY_PLAN)
