"""What the panel, the voice, the command and the engineer read from the index."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from muretto.coach.reference import clean
from muretto.core.types import LapTrace
from muretto.progress import analyse, extract
from muretto.progress.analyse import BETTER, STABLE, WORSE

Record = dict[str, Any]

TOP = 3


class Progress:
    """The history worked out once from an index."""

    def __init__(self, index: Record) -> None:
        self.index = index
        self.sessions = analyse.sessions(index)
        self.passes = analyse.corner_passes(self.sessions)

    def tracks(self) -> list[Record]:
        """The tracks with something to show, the most recently driven first."""
        found: dict[str, Record] = {}
        for session in self.sessions:
            row = found.setdefault(session.track, {"track": session.track, "sessions": 0, "at": 0})
            row["sessions"] += 1
            row["at"] = max(row["at"], session.at)
            name = next((lap["track_name"] for lap in session.laps if lap.get("track_name")), None)
            if name:
                row["name"] = name
        for track, row in found.items():
            row.setdefault("name", track.replace("-", " ").title())
        return sorted(found.values(), key=lambda r: r["at"], reverse=True)

    def track(self, track: str) -> Record:
        info = self.index["tracks"].get(track) or {}
        errors = analyse.corner_errors(
            [p for p in self.passes if p.track == track], info.get("corners") or []
        )
        return {
            "track": track,
            "conditions": analyse.history(self.sessions, track, info.get("reference")),
            "errors": errors[:TOP],
            "most_frequent": analyse.most_frequent(errors),
        }

    def habits(self) -> list[Record]:
        corners = {name: info.get("corners") or [] for name, info in self.index["tracks"].items()}
        return analyse.habits(self.passes, corners)[:TOP]

    # ------------------------------------------------------ before and after

    def recurring(self, track: str, not_uid: int | None = None) -> Record | None:
        """The one error to name before a session on ``track``: the costliest recurring
        one with a known cause. ``last_time`` says whether the last session had it."""
        info = self.index["tracks"].get(track)
        if not info:
            return None
        passes = [p for p in self.passes if p.track == track and p.uid != not_uid]
        errors = analyse.corner_errors(passes, info.get("corners") or [])
        error = next((e for e in errors if e["cause"]), None)
        if error is None:
            return None
        labels = [c["label"] for c in info["corners"]]
        position = labels.index(error["corner"])
        here = [p for p in passes if p.corner == position]
        last = max(here, key=lambda p: (p.at, p.uid)).uid
        error["last_time"] = any(p.uid == last and p.cause == error["cause"] for p in here)
        return error

    def since(
        self, track: str, error: Record, laps: Sequence[LapTrace], corners: Any
    ) -> str | None:
        """How this session's laps did at the corner of ``error`` against the sessions of
        the same conditions before it: better, stable or worse. None if it cannot be told:
        fewer than two earlier sessions, or no clean pass today."""
        if not laps:
            return None
        uid = laps[0].context.session_uid
        labels = [c.label for c in corners.corners]
        if error["corner"] not in labels:
            return None
        position = labels.index(error["corner"])
        today = []
        for trace in laps:
            record = extract.lap_record(trace, track, float("inf"))
            if record is None or record["uid"] != uid or not clean(trace):
                continue
            record["passes"] = extract.passes(trace, corners)
            today.append(record)
        if not today:
            return None
        kind = today[0]["kind"]
        this = analyse.Session(uid, track, kind, float("inf"), tuple(today), {})
        before = [s for s in self.sessions if s.track == track and s.uid != uid and s.kind == kind]
        passes = [p for p in analyse.corner_passes([*before, this]) if p.corner == position]
        now = [p.loss_s for p in passes if p.uid == uid]
        then: dict[int, list[float]] = {}
        for p in passes:
            if p.uid != uid:
                then.setdefault(p.uid, []).append(p.loss_s)
        if not now or len(then) < analyse.TREND_SESSIONS - 1:
            return None
        earlier = sum(sum(v) / len(v) for v in then.values()) / len(then)
        difference = sum(now) / len(now) - earlier
        if difference < -analyse.LOSS_STEP_S:
            return BETTER
        return WORSE if difference > analyse.LOSS_STEP_S else STABLE
