"""The race events of this session, for the ``events`` tool.

The game sends contacts, penalties, retirements, overtakes and safety cars once, as they
happen; ``RaceState`` has no history of them. The conversation keeps the latest ones here
(it listens to ``game.event``) so the model can answer "who did Verstappen hit?".
Events from before muretto started are not known.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from muretto.core.types import GameEvent, GameEventType

MAX_EVENTS = 80

# What the model can filter on.
KINDS = ("contact", "penalty", "warning", "retirement", "overtake", "safety_car", "fastest_lap")
_KIND_OF = {
    GameEventType.COLLISION: "contact",
    GameEventType.PENALTY_ISSUED: "penalty",
    GameEventType.RETIREMENT: "retirement",
    GameEventType.OVERTAKE: "overtake",
    GameEventType.SAFETY_CAR: "safety_car",
    GameEventType.RED_FLAG: "safety_car",
    GameEventType.FASTEST_LAP: "fastest_lap",
    GameEventType.CHEQUERED_FLAG: "chequered_flag",
}


@dataclass(frozen=True, slots=True)
class Record:
    kind: str
    lap: int | None
    car_index: int | None
    other_index: int | None
    detail: dict[str, Any] = field(default_factory=dict)

    def involves(self, indexes: set[int]) -> bool:
        return self.car_index in indexes or self.other_index in indexes


class EventLog:
    def __init__(self) -> None:
        self._records: deque[Record] = deque(maxlen=MAX_EVENTS)

    def clear(self) -> None:
        self._records.clear()

    def add(self, event: GameEvent, lap: int | None) -> None:
        """Keep ``event`` if it is one a driver would ask about."""
        kind = _KIND_OF.get(event.type)
        if kind is None:
            return
        data = event.data
        detail: dict[str, Any] = {}
        other = data.get("other_car_index")
        if event.type is GameEventType.OVERTAKE:
            other = data.get("overtaken_car_index")
        elif event.type is GameEventType.PENALTY_ISSUED:
            if data.get("penalty") == "warning":
                kind = "warning"
            detail = {
                "penalty": data.get("penalty"),
                "time_s": data.get("time_s"),
                "lap": data.get("lap"),
                "also_involved": None,
            }
            detail["also_involved"] = other if isinstance(other, int) else None
            other = None
        elif event.type is GameEventType.SAFETY_CAR:
            status = data.get("status")
            detail = {"status": getattr(status, "value", status), "phase": data.get("phase")}
        elif event.type is GameEventType.RED_FLAG:
            detail = {"status": "red_flag"}
        elif event.type is GameEventType.FASTEST_LAP:
            detail = {"lap_time_ms": data.get("lap_time_ms")}
        elif event.type is GameEventType.RETIREMENT:
            detail = {"reason_code": data.get("reason_code")}
        self._records.append(Record(kind, lap, event.car_index, other, detail))

    def find(self, indexes: set[int] | None, kind: str | None, limit: int) -> list[Record]:
        """The latest records, newest first, of ``kind`` and involving any of ``indexes``."""
        found = []
        for record in reversed(self._records):
            if indexes is not None and not record.involves(indexes):
                continue
            if kind == "penalty" and record.kind not in ("penalty", "warning"):
                continue
            if kind not in (None, "penalty") and record.kind != kind:
                continue
            found.append(record)
            if len(found) >= limit:
                break
        return found

    def __len__(self) -> int:
        return len(self._records)


recent = EventLog()
