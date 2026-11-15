"""Pit strategy: the stops that were made against what the engineer said about them.

What was done comes from the tyre changes in the player's laps. What was said comes from
the engineer events of the strategy area (``docs/areas/02-strategia.md``):

- ``pit.plan_none``, ``pit.plan_one``, ``pit.plan_two`` (and their ``_vs`` versions): the
  best plan. ``lap`` is the lap at the end of which to stop, ``second_lap`` the second stop.
- ``pit.window_open``: the planned stop is within 3 laps (``lap``, ``compound``).
- ``pit.box_now``, ``pit.box_now_rejoin``, ``sc.box``, ``vsc.box``: stop at the end of this
  lap. The planned lap is the lap the event was said on.

A stop is judged against the latest plan said on or before its lap. A missing key is
``None``, never a guess; with no plan on record the stop is simply "unknown".
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

from muretto.report.analysis import NEUTRALISED, split_stints
from muretto.report.session import SessionData

KIND_PLAN = "plan"  # pit.plan_*: where the stops should be, or that none is needed
KIND_WINDOW = "window"  # pit.window_open
KIND_BOX_NOW = "box_now"  # pit.box_now*, sc.box, vsc.box: stop this lap
KIND_OTHER = "other"  # exit traffic, undercut risk, rival pitted

PLAN_CALLED = "called"  # the engineer told the driver to box on this lap
PLAN_FOLLOWED = "followed"  # within one lap of the latest plan
PLAN_EARLIER = "earlier"  # more than one lap before the plan
PLAN_LATER = "later"  # more than one lap after the plan
PLAN_UNPLANNED = "unplanned"  # the latest plan said no stop was needed
PLAN_UNKNOWN = "unknown"  # no plan was said before the stop

FOLLOWED_TOLERANCE_LAPS = 1
_SAFETY_CAR_BOX = ("sc.box", "vsc.box")


@dataclass(frozen=True, slots=True)
class PitSuggestion:
    type: str
    kind: str
    timestamp: float | None
    lap: int | None  # the lap the player was on when the engineer said it
    planned_laps: tuple[int, ...]  # laps at the end of which a stop is suggested
    compounds: tuple[str, ...]  # the tyres to fit, one per planned stop
    priority: str | None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DoneStop:
    lap: int  # the lap that ended in the pit lane
    from_compound: str | None
    to_compound: str | None
    under_safety_car: bool  # a safety car or virtual safety car was out during that lap
    plan: str  # one of the PLAN_* values
    planned_lap: int | None  # the lap of the plan this stop is compared with
    offset_laps: int | None  # the stop's lap minus the planned lap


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
    stints = split_stints(data.player_laps)
    stops = []
    for before, after in itertools.pairwise(stints):
        last = before[-1]
        plan, planned_lap, offset = _judge(last["lap"], suggestions)
        stops.append(
            DoneStop(
                lap=last["lap"],
                from_compound=last.get("compound_visual"),
                to_compound=after[0].get("compound_visual"),
                under_safety_car=last.get("safety_car") in NEUTRALISED,
                plan=plan,
                planned_lap=planned_lap,
                offset_laps=offset,
            )
        )
    return PitComparison(stops=tuple(stops), suggestions=suggestions)


def suggested_stops(data: SessionData) -> tuple[PitSuggestion, ...]:
    found = []
    for event in data.engineer_events:
        kind_type = event.get("type")
        if not isinstance(kind_type, str):
            continue
        kind = _kind(kind_type)
        if kind is None:
            continue
        payload = event.get("data") if isinstance(event.get("data"), dict) else {}
        lap = _as_lap(event.get("lap"))
        if kind == KIND_BOX_NOW:
            planned = (lap,) if lap is not None else ()
        else:
            planned = tuple(
                value
                for value in (_as_lap(payload.get("lap")), _as_lap(payload.get("second_lap")))
                if value is not None
            )
        compounds = tuple(
            value
            for value in (payload.get("compound"), payload.get("second_compound"))
            if isinstance(value, str)
        )
        found.append(
            PitSuggestion(
                type=kind_type,
                kind=kind,
                timestamp=event.get("timestamp"),
                lap=lap,
                planned_laps=planned,
                compounds=compounds,
                priority=event.get("priority"),
                data=payload,
            )
        )
    return tuple(sorted(found, key=lambda s: (s.timestamp is None, s.timestamp or 0.0)))


def _kind(event_type: str) -> str | None:
    if event_type.startswith("pit.plan_"):
        return KIND_PLAN
    if event_type == "pit.window_open":
        return KIND_WINDOW
    if event_type.startswith("pit.box_now") or event_type in _SAFETY_CAR_BOX:
        return KIND_BOX_NOW
    if event_type.startswith("pit."):
        return KIND_OTHER
    return None


def _as_lap(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(value)


def _judge(
    stop_lap: int, suggestions: tuple[PitSuggestion, ...]
) -> tuple[str, int | None, int | None]:
    """How a stop on ``stop_lap`` compares with what was said: (plan, planned lap, offset)."""
    # A call to box on the stop's own lap (a safety car call may come a lap earlier).
    for s in suggestions:
        if s.kind == KIND_BOX_NOW and s.lap is not None:
            earliest = stop_lap - 1 if s.type in _SAFETY_CAR_BOX else stop_lap
            if earliest <= s.lap <= stop_lap:
                return PLAN_CALLED, stop_lap, 0
    plans = [
        s
        for s in suggestions
        if s.kind in (KIND_PLAN, KIND_WINDOW)
        and s.lap is not None
        and s.lap <= stop_lap
        and (s.planned_laps or s.type.startswith("pit.plan_none"))  # unreadable plans are skipped
    ]
    if not plans:
        return PLAN_UNKNOWN, None, None
    latest = plans[-1]  # suggestions are in time order
    if not latest.planned_laps:
        return PLAN_UNPLANNED, None, None
    nearest = min(latest.planned_laps, key=lambda lap: abs(stop_lap - lap))
    offset = stop_lap - nearest
    if abs(offset) <= FOLLOWED_TOLERANCE_LAPS:
        return PLAN_FOLLOWED, nearest, offset
    return (PLAN_EARLIER if offset < 0 else PLAN_LATER), nearest, offset
