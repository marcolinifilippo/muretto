"""Pit strategy: the stops that were made against the stops the engineer suggested.

What was done comes from the tyre changes in the player's laps. What was suggested
comes from the engineer events whose ``type`` starts with ``pit.``. The strategy area
decides their data keys, so this module only reads the ones it recognises
(``from_lap`` and ``to_lap`` for a window, ``compound``) and keeps the rest as it came.
When no window is known the comparison says so instead of judging the stop.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

from muretto.report.analysis import NEUTRALISED, split_stints
from muretto.report.session import Row, SessionData

PIT_PREFIX = "pit."

WINDOW_INSIDE = "inside"  # the stop fell in a window the engineer had announced
WINDOW_OUTSIDE = "outside"  # windows were announced, none covered this stop
WINDOW_UNKNOWN = "unknown"  # no window was announced (or none with laps)


@dataclass(frozen=True, slots=True)
class PitSuggestion:
    type: str
    timestamp: float | None
    lap: int | None  # the lap the player was on when the engineer said it
    from_lap: int | None
    to_lap: int | None
    compound: str | None
    priority: str | None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DoneStop:
    lap: int  # the lap that ended in the pit lane
    from_compound: str | None
    to_compound: str | None
    under_safety_car: bool  # a safety car or virtual safety car was out during that lap
    window: str  # WINDOW_INSIDE, WINDOW_OUTSIDE or WINDOW_UNKNOWN


@dataclass(frozen=True, slots=True)
class PitComparison:
    stops: tuple[DoneStop, ...]
    suggestions: tuple[PitSuggestion, ...]

    @property
    def has_suggestions(self) -> bool:
        """False when the engineer said nothing about the stops (or was not running)."""
        return bool(self.suggestions)


def compare_pits(data: SessionData) -> PitComparison:
    suggestions = suggested_stops(data)
    windows = [(s.from_lap, s.to_lap) for s in suggestions if _is_window(s)]
    return PitComparison(stops=_done_stops(data, windows), suggestions=suggestions)


def suggested_stops(data: SessionData) -> tuple[PitSuggestion, ...]:
    found = []
    for event in data.engineer_events:
        kind = event.get("type")
        if not isinstance(kind, str) or not kind.startswith(PIT_PREFIX):
            continue
        payload = event.get("data") if isinstance(event.get("data"), dict) else {}
        found.append(
            PitSuggestion(
                type=kind,
                timestamp=event.get("timestamp"),
                lap=_as_lap(event.get("lap")),
                from_lap=_as_lap(payload.get("from_lap")),
                to_lap=_as_lap(payload.get("to_lap")),
                compound=payload.get("compound")
                if isinstance(payload.get("compound"), str)
                else None,
                priority=event.get("priority"),
                data=payload,
            )
        )
    return tuple(sorted(found, key=lambda s: (s.timestamp is None, s.timestamp or 0.0)))


def _as_lap(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _is_window(suggestion: PitSuggestion) -> bool:
    return (
        suggestion.from_lap is not None
        and suggestion.to_lap is not None
        and suggestion.from_lap <= suggestion.to_lap
    )


def _done_stops(
    data: SessionData, windows: list[tuple[int | None, int | None]]
) -> tuple[DoneStop, ...]:
    stints = split_stints(data.player_laps)
    stops = []
    for before, after in itertools.pairwise(stints):
        last: Row = before[-1]
        lap = last["lap"]
        if not windows:
            window = WINDOW_UNKNOWN
        elif any(start <= lap <= end for start, end in windows):  # type: ignore[operator]
            window = WINDOW_INSIDE
        else:
            window = WINDOW_OUTSIDE
        stops.append(
            DoneStop(
                lap=lap,
                from_compound=last.get("compound_visual"),
                to_compound=after[0].get("compound_visual"),
                under_safety_car=last.get("safety_car") in NEUTRALISED,
                window=window,
            )
        )
    return tuple(stops)
