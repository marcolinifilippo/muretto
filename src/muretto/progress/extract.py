"""What the index keeps of one lap file and of one session folder.

Only measures, no judgement: what a lap lost is worked out later, against the other laps
of the same conditions (``analyse.py``), so a new best pass never leaves old figures behind.
Nothing here writes to disk.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any

from muretto.coach.compare import measure, tract_time
from muretto.coach.corners import CornerMap
from muretto.coach.disturbance import SAFETY_CAR, corner_reasons
from muretto.coach.reference import WET
from muretto.coach.shape import fields as shape_fields
from muretto.core.types import LapContext, LapTrace, SessionType, VisualCompound
from muretto.report.session import SessionData

Record = dict[str, Any]

TIME_TRIAL, QUALIFYING, RACE, PRACTICE = "time_trial", "qualifying", "race", "practice"
WET_TYRES = ("inter", "intermediate", "wet")
AIDS = (
    "traction_control",
    "anti_lock_brakes",
    "braking_assist",
    "steering_assist",
    "automatic_gears",
    "racing_line",
)


def session_kind(session_type: str | SessionType | None) -> str | None:
    value = session_type.value if isinstance(session_type, SessionType) else session_type
    if value == "sprint":
        return RACE
    return value if value in (TIME_TRIAL, QUALIFYING, RACE, PRACTICE) else None


def is_wet(weather: str | None, compound: str | None) -> bool | None:
    if compound in WET_TYRES:
        return True
    if weather is not None:
        return weather in {w.value for w in WET}
    return None if compound is None else False


def aids_of(context: LapContext) -> list[str] | None:
    """The driving aids as text, in the order of ``AIDS``; None if the lap has none."""
    if context.assists is None:
        return None
    found = []
    for name in AIDS:
        value = getattr(context.assists, name)
        value = getattr(value, "value", value)
        found.append("?" if value is None else str(value).lower())
    return found


def compound_of(value: VisualCompound | str | None) -> str | None:
    return getattr(value, "value", value)


def lap_record(trace: LapTrace, track: str, saved_at: float) -> Record | None:
    """The facts of one of the driver's own laps; None for a lap the history cannot use."""
    context = trace.context
    kind = session_kind(context.session_type)
    if not context.is_player or kind is None or context.session_uid is None:
        return None
    compound = compound_of(context.compound_visual)
    return {
        "uid": context.session_uid,
        "track": track,
        "track_name": context.track_name,
        "kind": kind,
        "lap": context.lap,
        "time_ms": context.lap_time_ms,
        "valid": context.valid,
        "pit": context.pit_lane,
        "safety_car": bool(trace.safety_car and any(trace.safety_car)),
        "wet": is_wet(getattr(context.weather, "value", None), compound),
        "compound": compound,
        "aids": aids_of(context),
        "saved_at": saved_at,
    }


def map_signature(corners: CornerMap) -> str:
    """Changes when the corners of a track change, so their laps are measured again."""
    data = [(c.label, c.apex_m, c.entry_m) for c in corners.corners]
    return hashlib.sha1(json.dumps(data).encode()).hexdigest()[:12]


def corner_info(corners: CornerMap) -> list[Record]:
    found = []
    for corner in corners.corners:
        shape = None
        if corner.shape is not None:
            shape = {k: v for k, v in shape_fields(corner).items() if k != "corner"}
        found.append(
            {
                "label": corner.label,
                "min_speed_kph": corner.min_speed_kph,
                "shape": shape,
            }
        )
    return found


def _time_to(trace: LapTrace, parts: Sequence[tuple[float, float]], at_m: float) -> float | None:
    """Seconds from the start of a tract to ``at_m`` inside it."""
    last = len(trace) - 1
    total = 0.0
    for start, end in parts:
        stop = at_m if start <= at_m <= end else end
        a = trace.time_s[min(max(round(start / trace.step_m), 0), last)]
        b = trace.time_s[min(max(round(stop / trace.step_m), 0), last)]
        if a is None or b is None:
            return None
        total += b - a
        if stop == at_m:
            return total
    return None


def passes(trace: LapTrace, corners: CornerMap) -> list[list[Any] | None]:
    """One entry per corner: how the lap took it, None where it cannot be told or the car
    was not alone (traffic, safety car). The order of the values is ``PASS``."""
    # The DRS is not a disturbance here: it is open on the same straights lap after lap.
    disturbed = corner_reasons(trace, corners, drs=False)
    found: list[list[Any] | None] = []
    for position, corner in enumerate(corners.corners):
        reasons = disturbed.get(corner.index, ())
        total = tract_time(trace, corners, position)
        if total is None or SAFETY_CAR in reasons or reasons:
            found.append(None)
            continue
        m = measure(trace, corners, position)
        k = min(max(round((m.min_speed_at_m or corner.apex_m) / trace.step_m), 0), len(trace) - 1)
        found.append(
            [
                _round(total, 3),
                _round(_time_to(trace, corners.tract_parts(position), corner.apex_m), 3),
                m.brake_point_m,
                _round(m.brake_peak, 2),
                _round(m.min_speed_kph, 1),
                m.min_speed_at_m,
                m.throttle_on_m,
                _round(m.exit_speed_kph, 1),
                _round(trace.x_m[k], 1),
                _round(trace.z_m[k], 1),
            ]
        )
    return found


# The values of a pass, by position.
PASS = (
    "time_s",
    "apex_s",
    "brake_m",
    "brake_peak",
    "min_kph",
    "min_at_m",
    "throttle_m",
    "exit_kph",
    "x_m",
    "z_m",
)


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def session_record(data: SessionData) -> Record | None:
    """The driver's laps of a recorded session and the fastest lap of each compound."""
    session = data.session
    kind = session_kind(session.get("session_type"))
    uid = session.get("session_uid")
    player = data.player_index
    if kind is None or uid is None or player is None:
        return None
    weather = session.get("weather_now")
    cancelled = {
        event.get("data", {}).get("lap")
        for event in data.game_events
        if event.get("type") == "penalty_issued"
        and event.get("car_index") == player
        and event.get("data", {}).get("penalty") == "lap_invalidated"
    }
    fastest: dict[str, int] = {}
    mine: list[Record] = []
    for row in data.laps:
        time_ms, compound = row.get("lap_time_ms"), row.get("compound_visual")
        neutral = row.get("safety_car") not in (None, "none")
        if time_ms and compound and not row.get("pit") and not neutral:
            fastest[compound] = min(time_ms, fastest.get(compound, time_ms))
        if row.get("car") == player and row.get("lap") is not None:
            mine.append(
                {
                    "lap": row["lap"],
                    "time_ms": time_ms,
                    "valid": row["lap"] not in cancelled,
                    "pit": bool(row.get("pit")),
                    "safety_car": neutral,
                    "compound": compound,
                    "wet": is_wet(weather, compound),
                }
            )
    track_name = session.get("track_name")
    return {
        "uid": uid,
        "kind": kind,
        "track_name": track_name,
        "started_at": data.meta.get("started_at"),
        "laps": mine,
        "fastest_ms": fastest,
    }
