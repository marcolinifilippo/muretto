"""One-line descriptions of the state and of the events, for the log of ``muretto run``.

This is a way to see that telemetry works, not the dashboard: plain text, English,
nothing clever. A missing value is shown as "-".
"""

from __future__ import annotations

from muretto.core.types import CarState, GameEvent, GameEventType, RaceState, SessionInfo


def _seconds(milliseconds: int | None) -> str:
    return "-" if milliseconds is None else f"+{milliseconds / 1000:.1f}s"


def _neighbour(label: str, car: CarState | None, gap_ms: int | None) -> str:
    if car is None:
        return f"{label} -"
    return f"{label} {car.driver_name or f'car {car.index}'} {_seconds(gap_ms)}"


def describe_session(session: SessionInfo) -> str:
    laps = f", {session.total_laps} laps" if session.total_laps else ""
    track = session.track_name or "unknown track"
    return f"{session.session_type.value} at {track}{laps}"


def describe_state(state: RaceState) -> str:
    session, player = state.session, state.player
    behind = state.car_behind
    laps = f"lap {player.current_lap}"
    if session.total_laps:
        laps += f"/{session.total_laps}"
    position = f"P{player.position}" if player.position else "P-"
    tyres = player.compound_visual.value if player.compound_visual else "-"
    age = "-" if player.tyre_age_laps is None else str(player.tyre_age_laps)
    wear = "-" if player.wear_pct is None else f"{player.wear_pct.max:.0f}%"
    fuel = "-" if player.fuel_remaining_laps is None else f"{player.fuel_remaining_laps:+.1f} laps"
    weather = session.weather_now.value if session.weather_now else "-"
    parts = [
        f"{laps} {position}",
        _neighbour("ahead", state.car_ahead, player.gap_to_ahead_ms),
        _neighbour("behind", behind, behind.gap_to_ahead_ms if behind else None),
        f"{tyres} {age} laps, wear {wear}",
        f"fuel {fuel}",
        weather,
    ]
    if session.safety_car is not None and session.safety_car.value != "none":
        parts.append(f"safety car: {session.safety_car.value}")
    if player.pit_status is not None and player.pit_status.value != "none":
        parts.append("in the pits")
    return " | ".join(parts)


def describe_event(event: GameEvent, state: RaceState | None) -> str | None:
    """A line about an event, or None for the ones too frequent to be worth a line."""

    def name(index: object) -> str:
        if state is not None and isinstance(index, int):
            for car in state.cars:
                if car.index == index:
                    return car.driver_name or f"car {index}"
        return "-" if index is None else f"car {index}"

    def involves_player(*indexes: object) -> bool:
        return state is not None and state.player.index in indexes

    kind, data = event.type, event.data
    if kind in (GameEventType.SESSION_STARTED, GameEventType.SESSION_ENDED):
        return None  # the module already logs the session coming and going
    if kind is GameEventType.OVERTAKE:
        if not involves_player(event.car_index, data.get("overtaken_car_index")):
            return None
        return f"{name(event.car_index)} overtakes {name(data.get('overtaken_car_index'))}"
    if kind is GameEventType.UDP_ACTION:
        return f"UDP Action {data['action']} {'pressed' if data['pressed'] else 'released'}"
    if kind is GameEventType.FASTEST_LAP:
        return f"fastest lap: {name(event.car_index)} {data['lap_time_ms'] / 1000:.3f}"
    if kind is GameEventType.COLLISION:
        return f"contact: {name(event.car_index)} and {name(data.get('other_car_index'))}"
    if kind is GameEventType.RETIREMENT:
        return f"retirement: {name(event.car_index)}"
    if kind is GameEventType.PENALTY_ISSUED:
        what = (data.get("penalty") or "penalty").replace("_", " ")
        if data.get("time_s"):
            what += f" ({data['time_s']}s)"
        return f"stewards: {what} for {name(event.car_index)}"
    if kind is GameEventType.SAFETY_CAR:
        status = data["status"].value if data.get("status") else "-"
        return f"safety car ({status}): {data.get('phase') or '-'}"
    return kind.value.replace("_", " ")
