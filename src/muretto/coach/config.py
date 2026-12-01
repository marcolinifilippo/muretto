"""Settings of the coach area, read from ``[coach]`` in config.toml."""

from __future__ import annotations

from dataclasses import dataclass

SAVE_OTHER_CARS = ("best", "all", "none")


@dataclass(frozen=True, slots=True)
class CoachConfig:
    # Folder for the saved laps, relative to where muretto is started.
    library_directory: str = "laps"
    # Upper limit for the space taken by saved laps, in megabytes. The oldest laps
    # are removed first; reference laps never. 0 means no limit.
    max_library_mb: int = 200
    # Laps of the other cars: "best" keeps each car's best clean lap of a session,
    # "all" every lap, "none" nothing. The player's laps are always kept.
    save_other_cars: str = "best"
    # Speak at the end of a lap in races too (always at low priority).
    speak_in_race: bool = True
    # Say nothing at the end of a lap unless the costliest corner is worth this much.
    min_loss_s: float = 0.15
    # Compare with a lap halfway between your best and the reference (or the session's
    # fastest lap): a nearer target, to close the gap a step at a time.
    progressive: bool = False

    def __post_init__(self) -> None:
        if not self.library_directory.strip():
            raise ValueError("library_directory must not be empty")
        if self.max_library_mb < 0:
            raise ValueError(f"max_library_mb must be 0 or more, got {self.max_library_mb}")
        if self.min_loss_s < 0:
            raise ValueError(f"min_loss_s must be 0 or more, got {self.min_loss_s}")
        if self.save_other_cars not in SAVE_OTHER_CARS:
            raise ValueError(
                f"save_other_cars must be one of {', '.join(SAVE_OTHER_CARS)}, "
                f"got {self.save_other_cars!r}"
            )
