"""Counts of what became of the messages of a session, for the log."""

from __future__ import annotations

from collections import Counter

# Outcomes, in the order they are logged.
SPOKEN = "spoken"
OUTCOMES = (
    SPOKEN,
    "filtered",  # below the verbosity (or the level of the aid)
    "expired",  # stale before it could be said
    "duplicate",  # said too recently
    "aid_off",
    "muted",
    "replaced",  # by a fresher message about the same thing
    "trimmed",  # the queue was full
    "cleared",  # still waiting when the session ended
)


class RadioStats:
    def __init__(self) -> None:
        self.counts: Counter[tuple[str, str]] = Counter()

    def add(self, kind: str, outcome: str) -> None:
        self.counts[outcome, kind] += 1

    def take(self) -> str:
        """One line with every count by outcome and type, empty if there is nothing; then
        start again."""
        parts = []
        for outcome in OUTCOMES:
            found = sorted((k, n) for (o, k), n in self.counts.items() if o == outcome)
            if found:
                total = sum(n for _, n in found)
                parts.append(f"{outcome} {total} ({', '.join(f'{k} {n}' for k, n in found)})")
        self.counts.clear()
        return "; ".join(parts)
