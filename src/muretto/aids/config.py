"""The ``[aids]`` section: which driving aids speak, and how much, in each kind of session."""

from __future__ import annotations

from dataclasses import dataclass, field

# Columns: the kinds of session an aid can be set for.
SESSIONS = ("time_trial", "qualifying", "race")
# "auto" follows [radio] verbosity; the others cap what the aid says: "off" nothing,
# "essential", "normal" and "full" like the radio levels. Critical calls always pass.
LEVELS = ("auto", "off", "essential", "normal", "full")
# Aids with a table in [aids] today.
KINDS = (
    "coach",
    "strategy",
    "gaps",
    "briefing",
    "debrief",
    "quali",
    "undercut",
    "braking_beeps",
    "landmarks",
    "ers",
)
# Aids that are a sound and not a sentence: they have no levels, only on ("auto") and "off".
SWITCH_KINDS = ("braking_beeps", "landmarks")
BEEP_CORNERS = ("all", "worst")
BEEP_REFERENCES = ("session", "best")
# What an aid does in a session when its table has no value: the three of the first
# version follow the radio everywhere, the race-engineer ones (area 12) are off where they
# make no sense.
DEFAULT_LEVELS: dict[str, dict[str, str]] = {
    "briefing": {"time_trial": "off"},
    "debrief": {"time_trial": "off"},
    "quali": {"time_trial": "off", "race": "off"},
    "undercut": {"time_trial": "off", "qualifying": "off"},
    # The energy of a time trial is not always simulated: nothing to say there by default.
    "ers": {"time_trial": "off"},
    # A sound that is wrong until the output delay is set: off until the driver turns it on.
    "braking_beeps": {"time_trial": "off", "qualifying": "off", "race": "off"},
}


def _table() -> dict[str, str]:
    return {}


def _check(kind: str, table: dict[str, str]) -> None:
    levels = ("auto", "off") if kind in SWITCH_KINDS else LEVELS
    for session, level in table.items():
        if session not in SESSIONS:
            raise ValueError(
                f"[aids.{kind}] unknown session {session!r}, use {', '.join(SESSIONS)}"
            )
        if level not in levels:
            raise ValueError(
                f"[aids.{kind}] {session} must be one of {', '.join(levels)}, not {level!r}"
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
    # The countdown of beeps before each braking point: "auto" is on, "off" is off.
    braking_beeps: dict[str, str] = field(default_factory=_table)
    # The battery: the plan once at the start of a session, a reminder when far under it, and
    # the cars next to you with much more battery.
    ers: dict[str, str] = field(default_factory=_table)
    # The braking advice told against the boards (150, 100, 50) the driver has marked:
    # "auto" is on, "off" is off. Marking them is always possible.
    landmarks: dict[str, str] = field(default_factory=_table)
    # The UDP Action that marks a board during the landmark calibration.
    landmark_action: int = 5
    # Braking beeps: how much earlier than the delay the output is known to have they play
    # (seconds, the driver's own correction from the calibration; negative = later).
    beep_lead_s: float = 0.0
    # Time between two beeps; the third is at the braking point.
    beep_interval_s: float = 0.5
    # "all" the corners, or the "worst" ones: where the last laps lost most (at most 5).
    beep_corners: str = "all"
    # Where the braking point is taken from in qualifying and race: the other cars of the
    # session corner by corner ("session"), or the driver's own best lap ("best").
    reference_for_beeps: str = "session"

    def __post_init__(self) -> None:
        for kind in KINDS:
            _check(kind, getattr(self, kind))
        if not 1 <= self.landmark_action <= 12:
            raise ValueError(
                f"landmark_action must be between 1 and 12, got {self.landmark_action}"
            )
        if not -0.5 <= self.beep_lead_s <= 0.5:
            raise ValueError(f"beep_lead_s must be between -0.5 and 0.5, got {self.beep_lead_s}")
        if not 0.2 <= self.beep_interval_s <= 1.5:
            raise ValueError(
                f"beep_interval_s must be between 0.2 and 1.5, got {self.beep_interval_s}"
            )
        if self.beep_corners not in BEEP_CORNERS:
            raise ValueError(f"beep_corners must be one of {', '.join(BEEP_CORNERS)}")
        if self.reference_for_beeps not in BEEP_REFERENCES:
            raise ValueError(f"reference_for_beeps must be one of {', '.join(BEEP_REFERENCES)}")

    def beeps_on(self, session: str) -> bool:
        """True if the braking beeps are on in this column."""
        return self.level("braking_beeps", session) != "off"

    def level(self, kind: str, session: str) -> str:
        """The level of ``kind`` in ``session`` (``time_trial``, ``qualifying``, ``race``)."""
        found = getattr(self, kind, {}).get(session)
        return found or DEFAULT_LEVELS.get(kind, {}).get(session, "auto")
