"""The time trial ghost as a reference lap.

The game sends the whole telemetry of the ghost car, so its lap is saved like any
other (``telemetry/laps.py``). Here we decide when a saved ghost lap is worth
proposing as the reference of its track: complete, valid, with throttle and brake
at every point, and faster than the reference there now. A proposal never replaces
anything by itself: the driver says yes with ``muretto coach reference accept``.
"""

from __future__ import annotations

import time
from pathlib import Path

from muretto.coach.lapfile import LapFileError
from muretto.coach.library import LapLibrary, track_folder
from muretto.coach.reference import full_data
from muretto.core.types import EngineerEvent, LapTrace, Priority, SessionType

GHOST_FASTER_TYPE = "coach.ghost_faster"
VALID_FOR_S = 120.0


def is_ghost(trace: LapTrace) -> bool:
    """A lap of the time trial ghost: another car, with the rival's description."""
    context = trace.context
    return (
        not context.is_player
        and context.session_type is SessionType.TIME_TRIAL
        and context.time_trial_rival is not None
    )


def propose(library: LapLibrary, trace: LapTrace, path: Path) -> EngineerEvent | None:
    """Put a saved ghost lap forward as the track's reference, if it deserves it.
    Returns the event that tells the driver, or None."""
    if not is_ghost(trace) or not full_data(trace) or trace.context.lap_time_ms is None:
        return None
    track = track_folder(trace.context)
    path = path.resolve()
    current = library.reference(track)
    if current == path or library.was_declined(path) or library.proposals().get(track) == path:
        return None
    if current is not None:
        try:
            held = library.load(current).context.lap_time_ms
        except (OSError, LapFileError):
            held = None
        if held is not None and trace.context.lap_time_ms >= held:
            return None
    library.propose(path)
    context = trace.context
    return EngineerEvent(
        type=GHOST_FASTER_TYPE,
        priority=Priority.NORMAL,
        timestamp=time.time(),
        valid_for_s=VALID_FOR_S,
        dedupe_key=f"coach.ghost.{path.name}",
        data={
            "driver": context.driver_name or "?",
            "lap_time": _lap_time(context.lap_time_ms),
            "track": track,
        },
        lap=context.lap,
    )


def _lap_time(milliseconds: int) -> str:
    minutes, rest = divmod(milliseconds / 1000, 60)
    return f"{int(minutes)}:{rest:06.3f}" if minutes else f"{rest:.3f}"
