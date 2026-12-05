"""What the page shows, as plain JSON-ready dictionaries.

Pure code: no sockets, no clock of its own (the caller passes ``now``). A value the
game did not give stays ``None`` here and becomes ``null`` in JSON; the page draws a
dash for it. Nothing is ever turned into a made-up zero.
"""

from __future__ import annotations

import dataclasses
from collections import deque
from enum import Enum
from typing import Any

from muretto.coach.minimap import cars as map_cars
from muretto.core.types import (
    CarState,
    EngineerEvent,
    RaceState,
    RadioMessage,
    SessionInfo,
    Wheels,
)

# A gap is compared with the one from at least this long ago to tell the trend.
TREND_WINDOW_S = 8.0
# Smaller changes than this are noise: "steady".
TREND_DEADBAND_MS = 150
RADIO_LOG_SIZE = 20
# Telemetry counts as connected if a state arrived this recently.
TELEMETRY_STALE_S = 3.0
# The audio link shows as active for this long after a spoken message.
AUDIO_ACTIVE_S = 120.0


def jsonable(value: Any) -> Any:
    """Convert core types into dicts, lists and scalars that ``json.dumps`` accepts."""
    if isinstance(value, Wheels):
        return {
            "front_left": value.front_left,
            "front_right": value.front_right,
            "rear_left": value.rear_left,
            "rear_right": value.rear_right,
            "max": value.max,
        }
    if isinstance(value, Enum):
        return value.value
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (tuple, list)):
        return [jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    return value


def _standing(car: CarState) -> dict[str, Any]:
    """The compact row of the standings: only what the table needs."""
    return {
        "index": car.index,
        "is_player": car.is_player,
        "position": car.position,
        "driver_name": car.driver_name,
        "team": car.team,
        "compound_visual": jsonable(car.compound_visual),
        "tyre_age_laps": car.tyre_age_laps,
        "gap_to_leader_ms": car.gap_to_leader_ms,
        "gap_to_ahead_ms": car.gap_to_ahead_ms,
        "pit_status": jsonable(car.pit_status),
        "pit_stops": car.pit_stops,
        "result_status": jsonable(car.result_status),
    }


def _session(session: SessionInfo) -> dict[str, Any]:
    return jsonable(session)


class GapTrend:
    """Tells whether a gap is closing or opening, from the last few seconds of samples."""

    def __init__(self) -> None:
        self._samples: deque[tuple[float, int | None]] = deque()

    def update(self, now: float, gap_ms: int | None) -> str | None:
        """``"closing"``, ``"opening"``, ``"steady"`` or ``None`` when it cannot be said."""
        if gap_ms is None:
            self._samples.clear()  # a hole breaks the series: do not compare across it
            return None
        self._samples.append((now, gap_ms))
        while len(self._samples) > 1 and now - self._samples[1][0] >= TREND_WINDOW_S:
            self._samples.popleft()
        then, old = self._samples[0]
        if old is None or now - then < TREND_WINDOW_S:
            return None
        change = gap_ms - old
        if abs(change) < TREND_DEADBAND_MS:
            return "steady"
        return "closing" if change < 0 else "opening"

    def reset(self) -> None:
        self._samples.clear()


class DashboardData:
    """Collects what arrives from the bus and builds the payload the page receives."""

    def __init__(self) -> None:
        self._state: RaceState | None = None
        self._state_at: float | None = None
        self._ahead = GapTrend()
        self._behind = GapTrend()
        self._ahead_trend: str | None = None
        self._behind_trend: str | None = None
        self._radio: deque[dict[str, Any]] = deque(maxlen=RADIO_LOG_SIZE)
        self._last_spoken_at: float | None = None
        self._pit_events: dict[str, tuple[EngineerEvent, float]] = {}
        self._session_uid: int | None = None

    @property
    def state(self) -> RaceState | None:
        return self._state

    def on_state(self, state: RaceState, now: float) -> None:
        uid = state.session.session_uid
        if uid != self._session_uid:
            # A new session: the old trends and the old plan mean nothing.
            self._session_uid = uid
            self._ahead.reset()
            self._behind.reset()
            self._pit_events.clear()
        self._state = state
        self._state_at = now
        behind = state.car_behind
        self._ahead_trend = self._ahead.update(now, state.player.gap_to_ahead_ms)
        self._behind_trend = self._behind.update(
            now, None if behind is None else behind.gap_to_ahead_ms
        )

    def on_radio(self, message: RadioMessage, now: float) -> None:
        """A message the radio actually said."""
        self._last_spoken_at = now
        self._radio.append(
            {
                "at": now,
                "text": message.text,
                "priority": message.priority.name,
                "source": message.source.value,
            }
        )

    def on_engineer_event(self, event: EngineerEvent, now: float) -> None:
        """Keep the latest pit-related event of each type: the page shows it as the plan."""
        if event.type.startswith("pit."):
            self._pit_events[event.type] = (event, now)

    def payload(self, now: float) -> dict[str, Any]:
        state = self._state
        telemetry_ok = self._state_at is not None and now - self._state_at <= TELEMETRY_STALE_S
        audio_ok = self._last_spoken_at is not None and now - self._last_spoken_at <= AUDIO_ACTIVE_S
        out: dict[str, Any] = {
            "now": now,
            "state": None,
            "radio": list(self._radio),
            "pit_plan": [
                {"type": e.type, "lap": e.lap, "data": jsonable(dict(e.data)), "at": at}
                for e, at in self._pit_events.values()
                if now - at <= e.valid_for_s
            ],
            # None means "no way to know yet", not "down": the page draws a dash.
            "links": {"telemetry": telemetry_ok, "model": None, "audio": audio_ok or None},
        }
        if state is not None:
            behind = state.car_behind
            ahead = state.car_ahead
            out["state"] = {
                "timestamp": state.timestamp,
                "session": _session(state.session),
                "player": jsonable(state.player),
                "standings": [_standing(car) for car in state.cars],
                # Where the cars are, for the minimap (the outline comes from /api/map).
                "map_cars": map_cars(state),
                "ahead": {
                    "driver_name": None if ahead is None else ahead.driver_name,
                    "gap_ms": state.player.gap_to_ahead_ms,
                    "trend": self._ahead_trend,
                },
                "behind": {
                    "driver_name": None if behind is None else behind.driver_name,
                    "gap_ms": None if behind is None else behind.gap_to_ahead_ms,
                    "trend": self._behind_trend,
                },
            }
        return out
