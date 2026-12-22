"""The ``progress`` tool of the language model: "am I improving here?", "what should I
work on?", "what is my most frequent mistake?". Every figure comes from the history."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from muretto.conversation.tools import Tool, register
from muretto.core.types import RaceState
from muretto.progress import index
from muretto.progress import module as progress_module
from muretto.progress.view import Progress

MAX_CONDITIONS = 3
NOTE = (
    "Say only what is here. Trend 'unknown' means not enough sessions yet: say so. Times "
    "of a race also depend on fuel and tyres: say it if you quote them."
)


@dataclass(slots=True)
class _Sample:
    """For the evals and the tests: answer from a made-up history."""

    on: bool = False


_sample = _Sample()


def use_sample() -> None:
    _sample.on = True


def _sample_answer() -> dict[str, Any]:
    return {
        "track": "Silverstone",
        "times": [
            {
                "session_type": "time_trial",
                "sessions": 4,
                "first_best_s": 88.9,
                "last_best_s": 88.1,
                "trend": "better",
            }
        ],
        "work_on": [{"corner": "15", "advice": "frena più tardi", "average_loss_s": 0.31}],
        "most_frequent_here": {"corner": "15", "advice": "frena più tardi"},
        "habits_on_every_track": [{"cause": "late_throttle", "corners": "slow"}],
        "note": NOTE,
    }


def _error(error: dict[str, Any], fixes: dict[str, str]) -> dict[str, Any]:
    found = {
        "corner": error["corner"],
        "advice": fixes.get(error["cause"] or "", "cause not clear"),
        "average_loss_s": error["loss_s"],
        "laps_share_pct": round(100 * error["share"]),
        "trend": error["trend"],
    }
    if error.get("shape"):
        found["shape"] = error["shape"]
    return found


def answer(progress: Progress, track: str | None, fixes: dict[str, str]) -> dict[str, Any]:
    """The history of ``track`` (the last one driven if None) in a few figures."""
    tracks = progress.tracks()
    if not tracks:
        return {"note": "no saved laps yet: nothing to compare"}
    known = {row["track"]: row for row in tracks}
    if track is None:
        track = tracks[0]["track"]
    habits = [
        {
            "cause": h["cause"],
            "advice": fixes.get(h["cause"]),
            "corners": h["speed"],
            "share_pct": round(100 * h["share"]),
            "trend": h["trend"],
        }
        for h in progress.habits()[:2]
    ]
    if track not in known:
        return {
            "note": "no saved laps on this track: nothing to compare here",
            "habits_on_every_track": habits,
        }
    found = progress.track(track)
    frequent = found["most_frequent"]
    return {
        "track": known[track]["name"],
        "times": [
            {
                "session_type": row["kind"],
                "wet": row["wet"],
                "compound": row["compound"],
                "sessions": len(row["sessions"]),
                "first_best_s": row["sessions"][0]["best_ms"] / 1000,
                "last_best_s": row["sessions"][-1]["best_ms"] / 1000,
                "trend": row["trend"],
            }
            for row in found["conditions"][:MAX_CONDITIONS]
        ],
        "work_on": [_error(e, fixes) for e in found["errors"]],
        "most_frequent_here": _error(frequent, fixes) if frequent else None,
        "habits_on_every_track": habits,
        "note": NOTE,
    }


def progress_tool(state: RaceState | None, args: dict[str, Any]) -> dict[str, Any]:
    active = progress_module.active_module()
    if active is None:
        return _sample_answer() if _sample.on else {"note": "the history is not available"}
    progress = Progress(index.load(active.sources.index))
    name = state.session.track_name if state is not None else None
    track = None
    if name:
        track = next(
            (row["track"] for row in progress.tracks() if row["name"] == name), name.lower()
        )
    return answer(progress, track, active.catalog.terms(active.lang, "fix"))


TOOL = Tool(
    name="progress",
    description="My history: improving here? what to work on? my usual mistake?",
    parameters={"type": "object", "properties": {}},
    run=progress_tool,
    needs_state=False,
)

register(TOOL)
