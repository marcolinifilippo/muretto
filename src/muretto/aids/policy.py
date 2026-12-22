"""Decides whether an engineer event is an aid that is on for this kind of session."""

from __future__ import annotations

from muretto.core.types import EngineerEvent, Priority, SessionType
from muretto.radio.config import VERBOSITY_LEVELS

from .config import AidsConfig

_COLUMN = {
    SessionType.TIME_TRIAL: "time_trial",
    SessionType.QUALIFYING: "qualifying",
    SessionType.PRACTICE: "qualifying",
}


def column_of(session_type: SessionType | None) -> str:
    """The column of [aids] for a kind of session: sprint, race and unknown count as race."""
    return _COLUMN.get(session_type, "race") if session_type else "race"


def kind_of(event_type: str) -> str:
    """The aid an event belongs to, from its ``type``. Anything not listed is strategy."""
    head = event_type.split(".", 1)[0]
    if head in (
        "coach",
        "briefing",
        "debrief",
        "quali",
        "undercut",
        "braking_beeps",
        "landmarks",
        "ers",
    ):
        return head
    if head in ("gap", "overtake") or event_type == "session.traffic":
        return "gaps"
    return "strategy"


class AidsPolicy:
    def __init__(self, config: AidsConfig | None = None) -> None:
        self.config = config or AidsConfig()
        self.session_type: SessionType | None = None

    def limit(self, event: EngineerEvent) -> Priority | None:
        """The least urgent priority said for this event when its aid has a level of its
        own, which then counts instead of ``[radio] verbosity``; None to follow the radio."""
        level = self.config.level(kind_of(event.type), column_of(self.session_type))
        return VERBOSITY_LEVELS.get(level)

    def allows(self, event: EngineerEvent) -> bool:
        """False if the aid is off for this session, or the event is below its level."""
        if event.priority is Priority.CRITICAL:
            return True  # safety car, red flag, tyres at the limit: never an aid
        level = self.config.level(kind_of(event.type), column_of(self.session_type))
        if level == "off":
            return False
        if level == "auto":
            return True
        return event.priority <= VERBOSITY_LEVELS[level]
