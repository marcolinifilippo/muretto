"""The ``[aids]`` section: which driving aids speak, and how much, in each kind of session."""

from __future__ import annotations

from dataclasses import dataclass, field

# Columns: the kinds of session an aid can be set for.
SESSIONS = ("time_trial", "qualifying", "race")
# "auto" follows [radio] verbosity; the others cap what the aid says: "off" nothing,
# "essential", "normal" and "full" like the radio levels. Critical calls always pass.
LEVELS = ("auto", "off", "essential", "normal", "full")
# Aids with a table in [aids] today.
KINDS = ("coach", "strategy", "gaps", "briefing", "debrief", "quali", "undercut")
# What an aid does in a session when its table has no value: the three of the first
# version follow the radio everywhere, the race-engineer ones (area 12) are off where they
# make no sense.
DEFAULT_LEVELS: dict[str, dict[str, str]] = {
    "briefing": {"time_trial": "off"},
    "debrief": {"time_trial": "off"},
    "quali": {"time_trial": "off", "race": "off"},
    "undercut": {"time_trial": "off", "qualifying": "off"},
}


def _table() -> dict[str, str]:
    return {}


def _check(kind: str, table: dict[str, str]) -> None:
    for session, level in table.items():
        if session not in SESSIONS:
            raise ValueError(
                f"[aids.{kind}] unknown session {session!r}, use {', '.join(SESSIONS)}"
            )
        if level not in LEVELS:
            raise ValueError(
                f"[aids.{kind}] {session} must be one of {', '.join(LEVELS)}, not {level!r}"
            )


@dataclass(frozen=True, slots=True)
class AidsConfig:
    # Coach advice at the end of a lap.
    coach: dict[str, str] = field(default_factory=_table)
    # Strategy calls: tyres, fuel, pit stops, weather, safety car, penalties, damage, pace.
    strategy: dict[str, str] = field(default_factory=_table)
    # Gaps to the cars around you, overtakes and traffic.
    gaps: dict[str, str] = field(default_factory=_table)
    # The talk before a qualifying or a race: worst corners here, the plan, the weather.
    briefing: dict[str, str] = field(default_factory=_table)
    # The talk when a session is over: result, best lap, where time went, tyres and stops.
    debrief: dict[str, str] = field(default_factory=_table)
    # Qualifying: the elimination cut, clear air and battery for the flying lap.
    quali: dict[str, str] = field(default_factory=_table)
    # The undercut radar: what a stop of a car close to you means for yours. Races only.
    undercut: dict[str, str] = field(default_factory=_table)

    def __post_init__(self) -> None:
        for kind in KINDS:
            _check(kind, getattr(self, kind))

    def level(self, kind: str, session: str) -> str:
        """The level of ``kind`` in ``session`` (``time_trial``, ``qualifying``, ``race``)."""
        found = getattr(self, kind, {}).get(session)
        return found or DEFAULT_LEVELS.get(kind, {}).get(session, "auto")
