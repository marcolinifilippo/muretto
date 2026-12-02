"""RaceBrief: a compact text summary of the race for the language model.

Built only from ``RaceState`` and recent radio messages, never raw telemetry.
At most about 600 tokens: the optional parts (more rivals, lap times, radio)
are dropped first when the text grows too long. Missing values are left out
or written as "unknown", never guessed.
"""

from __future__ import annotations

from collections.abc import Sequence

from muretto.core.types import CarState, RaceState

MAX_TOKENS = 600
# A rough estimate good enough for a limit: about four characters per token.
CHARS_PER_TOKEN = 4
UNKNOWN = "unknown"


def estimate_tokens(text: str) -> int:
    return -(-len(text) // CHARS_PER_TOKEN)


def _s(ms: int | None) -> str:
    return UNKNOWN if ms is None else f"{ms / 1000:.1f}s"


def _laptime(ms: int | None) -> str:
    if ms is None:
        return UNKNOWN
    minutes, rest = divmod(ms / 1000, 60)
    return f"{int(minutes)}:{rest:06.3f}"


def _value(value: object) -> str:
    if value is None:
        return UNKNOWN
    return str(getattr(value, "value", value))


def _tyres(car: CarState, wear: bool = True) -> str:
    parts = [_value(car.compound_visual)]
    if car.tyre_age_laps is not None:
        parts.append(f"{car.tyre_age_laps} laps old")
    if wear and car.wear_pct is not None:
        w = car.wear_pct
        parts.append(
            f"wear FL {w.front_left:.0f}% FR {w.front_right:.0f}% "
            f"RL {w.rear_left:.0f}% RR {w.rear_right:.0f}%"
        )
    return ", ".join(parts)


def _display(car: CarState) -> str:
    """The game writes names in capitals; the model should not copy them."""
    name = car.driver_name
    if not name:
        return f"car {car.index}"
    return name.title() if name.isupper() else name


def _rival(label: str, car: CarState, gap: str) -> str:
    name = _display(car)
    stops = UNKNOWN if car.pit_stops is None else str(car.pit_stops)
    tyres = _tyres(car, wear=False)
    line = f"{label}: P{car.position} {name}, gap {gap}, tyres {tyres}, stops {stops}"
    if car.pit_status is not None and car.pit_status.value != "none":
        line += f", now {car.pit_status.value}"
    return line


def _session(state: RaceState) -> list[str]:
    s = state.session
    lines = []
    lap = state.player.current_lap
    laps = f"lap {_value(lap)} of {_value(s.total_laps)}"
    lines.append(f"Session: {_value(s.session_type)} at {_value(s.track_name)}, {laps}")
    weather = f"Weather: {_value(s.weather_now)}"
    if s.track_temp_c is not None:
        weather += f", track {s.track_temp_c:.0f}C"
    if s.air_temp_c is not None:
        weather += f", air {s.air_temp_c:.0f}C"
    lines.append(weather)
    forecast = [
        f"+{f.minutes_ahead}min {_value(f.weather)} rain {_value(f.rain_probability_pct)}%"
        for f in s.forecast[:4]
    ]
    if forecast:
        lines.append("Forecast: " + "; ".join(forecast))
    track = []
    if s.safety_car is not None and s.safety_car.value != "none":
        track.append(f"safety car {s.safety_car.value}")
    if s.flag is not None and s.flag.value not in ("none", "green"):
        track.append(f"{s.flag.value} flag")
    if track:
        lines.append("Track status: " + ", ".join(track))
    return lines


def _player(state: RaceState) -> list[str]:
    p = state.player
    total = len([c for c in state.cars if c.position is not None])
    lines = [
        f"You: P{_value(p.position)} of {total}, started P{_value(p.grid_position)}, "
        f"gap to leader {_s(p.gap_to_leader_ms)}",
        f"Laps: last {_laptime(p.last_lap_ms)}, best {_laptime(p.best_lap_ms)}",
        f"Tyres: {_tyres(p)}",
    ]
    stints = [
        f"{_value(st.compound_visual)} from lap {_value(st.start_lap)}"
        + (f" to {st.end_lap}" if st.end_lap is not None else "")
        for st in p.stints
    ]
    stops = _value(p.pit_stops)
    lines.append(f"Pit stops: {stops}" + (f" ({'; '.join(stints)})" if stints else ""))
    if p.fuel_remaining_laps is not None:
        lines.append(f"Fuel: margin {p.fuel_remaining_laps:+.1f} laps over the race distance")
    else:
        lines.append("Fuel: unknown")
    if p.ers_store_pct is not None:
        lines.append(f"ERS: {p.ers_store_pct:.0f}% stored, mode {_value(p.ers_mode)}")
    damage = {
        "front left wing": p.front_left_wing_damage_pct,
        "front right wing": p.front_right_wing_damage_pct,
        "rear wing": p.rear_wing_damage_pct,
        "floor": p.floor_damage_pct,
    }
    hurt = [f"{name} {pct:.0f}%" for name, pct in damage.items() if pct]
    lines.append("Bodywork damage: " + (", ".join(hurt) if hurt else "none reported"))
    if p.engine_damage_pct is not None or p.gearbox_damage_pct is not None:
        # The game's engine and gearbox percentages grow with use and carry over between
        # races: they are wear of the components, not damage from a crash.
        lines.append(
            f"Component wear (not crash damage): engine {_value(p.engine_damage_pct)}%, "
            f"gearbox {_value(p.gearbox_damage_pct)}%"
        )
    penalties = []
    if p.penalties_s:
        penalties.append(f"{p.penalties_s}s time penalty")
    if p.warnings:
        penalties.append(f"{p.warnings} warnings")
    if p.unserved_drive_through:
        penalties.append("drive-through to serve")
    if p.unserved_stop_go:
        penalties.append("stop-go to serve")
    if penalties:
        lines.append("Penalties: " + ", ".join(penalties))
    return lines


def _rivals(state: RaceState, each_side: int) -> list[str]:
    position = state.player.position
    if position is None:
        return []
    lines = []
    for offset in range(each_side, 0, -1):
        car = state.car_at(position - offset)
        if car is None:
            continue
        # Gap to the player: sum of gaps from that car down to the player.
        gaps = [state.player.gap_to_ahead_ms]
        gaps += [
            c.gap_to_ahead_ms if c else None
            for c in (state.car_at(position - k) for k in range(1, offset))
        ]
        gap = None if None in gaps else sum(g for g in gaps if g is not None)
        lines.append(_rival(f"Ahead {offset}", car, _s(gap)))
    for offset in range(1, each_side + 1):
        car = state.car_at(position + offset)
        if car is None:
            continue
        gaps = [c.gap_to_ahead_ms if c else None for c in
                (state.car_at(position + k) for k in range(1, offset + 1))]  # fmt: skip
        gap = None if None in gaps else sum(g for g in gaps if g is not None)
        lines.append(_rival(f"Behind {offset}", car, _s(gap)))
    leader = state.car_at(1)
    if leader is not None and position > each_side + 1:
        lines.append(_rival("Leader", leader, _s(state.player.gap_to_leader_ms)))
    return lines


def _recent_laps(state: RaceState, count: int) -> list[str]:
    laps = state.lap_history[-count:]
    if not laps:
        return []
    return ["Recent laps: " + ", ".join(f"L{r.lap} {_laptime(r.lap_time_ms)}" for r in laps)]


def build_brief(
    state: RaceState,
    radio: Sequence[str] = (),
    max_tokens: int = MAX_TOKENS,
    strategy: Sequence[str] = (),
    extra: Sequence[str] = (),
) -> str:
    """The brief, shrunk until it fits ``max_tokens``.

    ``strategy``: the rules' plan. ``extra``: facts the question asked for (a driver,
    the fastest lap), kept to the end of the shrinking.
    """
    for each_side, laps, calls in ((2, 5, 5), (1, 3, 3), (1, 0, 2), (1, 0, 0), (0, 0, 0)):
        lines = _session(state) + _player(state) + list(strategy) + list(extra)
        lines += _rivals(state, each_side)
        lines += _recent_laps(state, laps)
        if calls and radio:
            lines.append("Recent radio: " + " | ".join(radio[-calls:]))
        text = "\n".join(lines)
        if estimate_tokens(text) <= max_tokens:
            return text
    return text[: max_tokens * CHARS_PER_TOKEN]
