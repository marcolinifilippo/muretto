"""Settings of the report area, read from ``[report]`` in config.toml."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ReportConfig:
    # Folder for recorded sessions, relative to where muretto is started.
    directory: str = "sessions"
    # Write the report as soon as a session ends (or muretto stops mid-session).
    auto_report: bool = True
    # Open the finished report in the default browser.
    open_report: bool = False
    # Upper limit for the space taken by recorded sessions, in megabytes.
    # The oldest sessions are removed first. 0 means no limit.
    max_size_mb: int = 500

    def __post_init__(self) -> None:
        if not self.directory.strip():
            raise ValueError("directory must not be empty")
        if self.max_size_mb < 0:
            raise ValueError(f"max_size_mb must be 0 or more, got {self.max_size_mb}")
