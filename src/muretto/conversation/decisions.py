"""The numbers behind a decision of the driver: another tyre, an earlier stop, no stop.

The engineer never accepts or rejects what the driver decides: it says what each
alternative costs. All figures come from the strategy area's own model
(``strategy.rules.pits.all_plans`` and ``rejoin``); a figure the model does not have
is ``None`` or missing, never a guess. No sentences here, the model words the answer.
"""

from __future__ import annotations

from typing import Any

from muretto.core.types import CarState, RaceState, SafetyCarStatus

DRY = {"soft", "medium", "hard"}


def _name(state: RaceState, car: CarState | None) -> str | None:
    if car is None:
        return None
    try:
        from muretto.strategy.rules.common import display_name

        return display_name(state, car) or f"P{car.position}"
    except ImportError:
        return car.driver_name


def _view(plan: Any, lap: int) -> dict[str, Any]:
    return {
        "stops": [
            {"end_of_lap": lap + s.after_laps - 1, "compound": s.compound.value} for s in plan.stops
        ],
        "finish_wear_pct": round(plan.finish_wear_pct),
    }


def _neighbour(state: RaceState, offset: int) -> dict[str, Any] | None:
    player = state.player
    if player.position is None:
        return None
    car = state.car_at(player.position + offset)
    if car is None:
        return None
    gap_ms = player.gap_to_ahead_ms if offset < 0 else car.gap_to_ahead_ms
    return {
        "name": _name(state, car),
        "position": car.position,
        "gap_s": None if gap_ms is None else round(gap_ms / 1000, 1),
        "tyres": getattr(car.compound_visual, "value", None),
        "tyre_age_laps": car.tyre_age_laps,
        "stops": car.pit_stops,
    }


_VERDICTS = {
    "due": "box now: the compulsory stop is still to make and this is the cheap moment",
    "worn": "box now: the tyres are worn enough to take the cheap stop",
    "not_needed": "stay out: no stop is needed",
    "too_late": "stay out: too close to the flag",
    "just_stopped": "stay out: the stop was just made",
    "in_pits": "already in the pits",
    "unknown": "cannot say: the laps to go are not known",
}


def _verdict_words(state: RaceState, verdict: str) -> str:
    # The rules call the first laps of the first set "just stopped" too: nobody stopped.
    if verdict == "just_stopped" and len(state.player.stints) <= 1:
        return "stay out: the tyres are new, the race has just started"
    return _VERDICTS.get(verdict, verdict)


def stop_now_under_neutralisation(state: RaceState) -> dict[str, Any] | None:
    """What a stop now costs behind a safety car or a virtual one, and whether the rules
    would make it; None under green."""
    try:
        from muretto.strategy.pitloss import pit_loss_s
        from muretto.strategy.scadvice import neutralised_stop_advice
    except ImportError:
        return None
    advice = neutralised_stop_advice(state)
    if advice is None:
        return None
    full = advice.status is SafetyCarStatus.FULL
    track = state.session.track_id
    return {
        "flag": "safety car" if full else "virtual safety car",
        "pit_loss_now_s": round(pit_loss_s(track, advice.status)),
        "pit_loss_under_green_s": round(pit_loss_s(track)),
        "pit_loss_is": "an estimate: say 'about' or 'stimo'",
        "verdict": _verdict_words(state, advice.verdict),
        "rejoin_position_estimate": advice.rejoin_position,
        "note": "answer with this cost and verdict: the plan assumes a stop under green",
    }


def compare(state: RaceState, args: dict[str, Any]) -> dict[str, Any]:
    """The plan of the rules, the alternative the driver names, and the context of a stop now.

    ``args``: ``compound`` at the next stop, ``stop_end_of_lap`` (race lap at the end of
    which the stop is made), ``stops`` (number of stops from here, 0 = to the flag).
    """
    try:
        from muretto.strategy import pitmodel
        from muretto.strategy.options import missing_reason
        from muretto.strategy.pitloss import pit_loss_s
        from muretto.strategy.rules.common import laps_to_go
        from muretto.strategy.rules.pits import all_plans, rejoin
        from muretto.strategy.rules.tyres import stint_laps, wear_rate, worst_wheel
    except ImportError:
        return {"note": "the strategy calculation is not available"}
    player, session = state.player, state.session
    lap = player.current_lap
    left = laps_to_go(session, player)
    plans = all_plans(state)
    out: dict[str, Any] = {
        "lap": lap,
        "laps_left": left,
        "tyres_now": getattr(player.compound_visual, "value", None),
        "tyre_age_laps": player.tyre_age_laps,
        "car_ahead": _neighbour(state, -1),
        "car_behind": _neighbour(state, 1),
    }
    neutral = stop_now_under_neutralisation(state)
    loss = pit_loss_s(session.track_id, session.safety_car)
    out["pit_loss_s"] = round(loss, 1)
    if neutral is not None:
        out["neutralisation_now"] = neutral
    if session.pit_window_ideal_lap is not None or session.pit_window_latest_lap is not None:
        out["game_pit_window"] = {
            "ideal_lap": session.pit_window_ideal_lap,
            "latest_lap": session.pit_window_latest_lap,
        }
    where = rejoin(state, loss)
    if where is not None:
        position, car, gap_s = where
        out["if_stop_now"] = {
            "rejoin_position": position,
            "rejoin_behind": _name(state, car),
            "gap_behind_that_car_s": gap_s if car is not None else None,
        }
    if not plans or lap is None:
        out["note"] = "no plan to compare: " + (
            missing_reason(state) or "the data is not enough yet"
        )
        return out
    best = plans[0]
    out["plan"] = _view(best, lap)
    # Behind a safety car the seconds between plans, computed for green stops, mislead.
    lost = neutral is None
    out["wear_limit_pct"] = pitmodel.WEAR_LIMIT_PCT
    wanted = _wanted(args)
    if wanted is None:
        return out
    label, keep = wanted
    found = [p for p in plans if keep(p, lap)]
    if not found:
        out["alternative"] = {"asked": label, "feasible": False}
        rate = wear_rate(stint_laps(state))
        if left and player.wear_pct is not None and rate is not None:
            projected = round(worst_wheel(player.wear_pct)[1] + rate * left)
            out["alternative"]["wear_pct_at_flag_without_a_stop"] = projected
            if projected <= pitmodel.WEAR_LIMIT_PCT:
                out["alternative"]["why"] = "the race needs two different dry compounds"
                return out
        out["alternative"]["why"] = "the tyres would pass the wear limit, or no such plan exists"
        return out
    chosen = min(found, key=lambda p: p.time_s)
    out["alternative"] = {
        "asked": label,
        "feasible": True,
        # 0 = the plan itself
        **({"seconds_lost_vs_plan": round(chosen.time_s - best.time_s, 1)} if lost else {}),
        **_view(chosen, lap),
    }
    return out


def _wanted(args: dict[str, Any]) -> tuple[str, Any] | None:
    compound = str(args.get("compound") or "").casefold() or None
    if compound is not None and compound not in DRY:
        compound = None
    stop_lap = args.get("stop_end_of_lap")
    stops = args.get("stops")
    stop_lap = stop_lap if isinstance(stop_lap, int) else None
    stops = stops if isinstance(stops, int) else None
    if compound is None and stop_lap is None and stops is None:
        return None
    label = ", ".join(
        part
        for part in (
            f"{compound} at the next stop" if compound else "",
            f"stop at the end of lap {stop_lap}" if stop_lap is not None else "",
            f"{stops} stops from here" if stops is not None else "",
        )
        if part
    )

    def keep(plan: Any, lap: int) -> bool:
        if stops is not None and len(plan.stops) != stops:
            return False
        if not plan.stops:
            # No stop: it matches only when nothing about a stop was asked.
            return compound is None and stop_lap is None
        first = plan.stops[0]
        if compound is not None and first.compound.value != compound:
            return False
        return stop_lap is None or lap + first.after_laps - 1 == stop_lap

    return label, keep


def game_strategy(state: RaceState, args: dict[str, Any] | None = None) -> dict[str, Any]:
    """What the game itself says about the strategy, next to the plan of the rules.

    From the Session packet: the ideal and latest lap of the pit window and where the
    player rejoins. From the TyreSets packet: the sets the game recommends for this
    session, with the laps it expects from them. ``None`` where the game sends nothing
    (it sends 0 when it has no window: none planned, already stopped, a time trial).
    """
    session, player = state.session, state.player
    out: dict[str, Any] = {"game_pit_window": None}
    ideal, latest = session.pit_window_ideal_lap, session.pit_window_latest_lap
    if ideal is not None or latest is not None:
        out["game_pit_window"] = {
            "ideal_lap": ideal,
            "latest_lap": latest,
            "rejoin_position": session.pit_rejoin_position,
        }
    else:
        out["note"] = (
            "the game gives no pit window now (none planned, or already stopped): "
            "anything in muretto_plan is the plan of the rules, not the game's"
        )
    sets = player.tyre_sets
    if sets is None:
        out["recommended_sets"] = None
    else:
        grouped: dict[str, dict[str, Any]] = {}
        for one in sets:
            if not one.recommended or one.available is False:
                continue
            name = getattr(one.compound_visual, "value", None) or "?"
            entry = grouped.setdefault(
                name,
                {
                    "compound": name,
                    "sets": 0,
                    "usable_laps": one.usable_laps,
                    "lap_delta_s": None if one.lap_delta_ms is None else one.lap_delta_ms / 1000,
                },
            )
            entry["sets"] += 1
        out["recommended_sets"] = list(grouped.values())
    out["muretto_plan"] = _muretto_stop(state)
    mine = out["muretto_plan"]
    if mine and mine.get("end_of_lap") is not None and ideal is not None and latest is not None:
        out["comparison"] = {
            "muretto_stop_minus_game_ideal_laps": mine["end_of_lap"] - ideal,
            "muretto_stop_inside_game_window": ideal <= mine["end_of_lap"] <= latest,
        }
    return out


def _muretto_stop(state: RaceState) -> dict[str, Any] | None:
    """The first stop of the plan of the rules; ``end_of_lap`` None when it needs no stop."""
    try:
        from muretto.strategy.rules.pits import all_plans
    except ImportError:
        return None
    lap = state.player.current_lap
    plans = all_plans(state)
    if not plans or lap is None:
        return None
    first = plans[0].stops[0] if plans[0].stops else None
    if first is None:
        return {"end_of_lap": None, "note": "the plan needs no more stops"}
    return {"end_of_lap": lap + first.after_laps - 1, "compound": first.compound.value}
