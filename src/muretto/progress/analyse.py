"""The history worked out from the index: times per session, recurring errors, habits.

Pure functions over plain data. The rules and their thresholds are written in
``docs/areas/14-progressi.md``. A figure that cannot be told is None.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import mean, median
from typing import Any

from muretto.coach.compare import CornerMeasures, Thresholds, causes_of
from muretto.coach.shape import FAST_MAX_KPH, SLOW_MAX_KPH
from muretto.progress.extract import PASS, RACE, TIME_TRIAL, Record

BETTER, STABLE, WORSE, UNKNOWN = "better", "stable", "worse", "unknown"
SLOW, MEDIUM, FAST = "slow", "medium", "fast"

MIN_ERROR_S = 0.10  # a pass that lost less than this is not an error
MIN_GROUP_PASSES = 3  # fewer passes have no best worth comparing with
PRESENT_SHARE = 0.25  # an error "is in a session" if this share of its passes has it
RECURRENT_SESSIONS = 3
RECURRENT_SHARE = 0.40
MIN_SHARE_PASSES = 5  # the share of the laps means nothing on a handful
TREND_SESSIONS = 3
HABIT_TRACKS = 3
OUTLIER = 1.07  # a clean lap slower than this times the best is a spin or a slow lap
LOSS_STEP_S = 0.05  # changes smaller than these are "stable"
SHARE_STEP = 0.10
TIME_STEP = 0.003  # of the lap time


@dataclass(frozen=True, slots=True)
class Session:
    """One session of the game on one track: the laps of every source, merged."""

    uid: int
    track: str
    kind: str
    at: float  # when it was driven, Unix seconds
    laps: tuple[Record, ...]
    fastest_ms: dict[str, int]  # of any car, by compound


def sessions(index: dict[str, Any]) -> list[Session]:
    """Every session the files tell of, oldest first. A lap saved in the library has all
    its facts; one only in the session record takes the aids of the same session."""
    saved: dict[tuple[str, int], dict[int, Record]] = defaultdict(dict)
    for entry in index["laps"].values():
        if record := entry.get("lap"):
            saved[record["track"], record["uid"]][record["lap"]] = record
    tracks = {uid: track for track, uid in saved}
    names = {
        record["track_name"]: record["track"]
        for laps in saved.values()
        for record in laps.values()
        if record["track_name"]
    }
    recorded: dict[tuple[str, int], list[Record]] = defaultdict(list)
    for name in sorted(index["sessions"]):
        if record := index["sessions"][name].get("session"):
            track = tracks.get(record["uid"]) or names.get(record["track_name"])
            track = track or _slug(record["track_name"])
            recorded[track, record["uid"]].append(record)
    found = []
    for key in set(saved) | set(recorded):
        track, uid = key
        laps = dict(saved.get(key, {}))
        fastest: dict[str, int] = {}
        kind, at = None, None
        for record in recorded.get(key, []):
            kind = record["kind"]
            if record["started_at"] is not None:
                at = record["started_at"] if at is None else min(at, record["started_at"])
            for compound, time_ms in record["fastest_ms"].items():
                fastest[compound] = min(time_ms, fastest.get(compound, time_ms))
        aids = next((lap["aids"] for lap in laps.values() if lap["aids"]), None)
        for record in recorded.get(key, []):
            for lap in record["laps"]:
                laps.setdefault(lap["lap"], {**lap, "aids": aids})
        if not laps:
            continue
        if kind is None:
            kind = next(iter(laps.values()))["kind"]
        if at is None:
            at = min(lap["saved_at"] for lap in laps.values() if "saved_at" in lap)
        ordered = tuple(laps[number] for number in sorted(laps))
        found.append(Session(uid, track, kind, at, ordered, fastest))
    return sorted(found, key=lambda s: (s.at, s.uid))


def _slug(name: str | None) -> str:
    return "".join(c if c.isalnum() else "-" for c in (name or "unknown").lower()).strip("-")


Condition = tuple[str, bool | None, str | None, tuple[str, ...] | None]


def condition(kind: str, lap: Record) -> Condition:
    aids = lap.get("aids")
    return (kind, lap.get("wet"), lap.get("compound"), None if aids is None else tuple(aids))


def clean_laps(session: Session) -> list[Record]:
    """The laps that say how quick the driver was: valid, no pits, no safety car, in a
    race not the first, and not far off the best of the same conditions."""
    usable = [
        lap
        for lap in session.laps
        if lap.get("time_ms")
        and lap.get("valid") is True
        and lap.get("pit") is False
        and not lap.get("safety_car")
        and not (session.kind == RACE and lap["lap"] <= 1)
    ]
    best: dict[Condition, int] = {}
    for lap in usable:
        key = condition(session.kind, lap)
        best[key] = min(lap["time_ms"], best.get(key, lap["time_ms"]))
    return [lap for lap in usable if lap["time_ms"] <= OUTLIER * best[condition(session.kind, lap)]]


# ------------------------------------------------------------------------- times


def history(all_sessions: Sequence[Session], track: str, reference: Record | None) -> list[Record]:
    """The times of a track: one row per set of conditions, with a point per session."""
    found: dict[Condition, list[Record]] = defaultdict(list)
    for session in all_sessions:
        if session.track != track:
            continue
        by_condition: dict[Condition, list[int]] = defaultdict(list)
        for lap in clean_laps(session):
            by_condition[condition(session.kind, lap)].append(lap["time_ms"])
        for key, times in by_condition.items():
            typical = median(times)
            spread = mean(abs(t - typical) for t in times) if len(times) >= 3 else None
            found[key].append(
                {
                    "uid": session.uid,
                    "at": session.at,
                    "laps": len(times),
                    "best_ms": min(times),
                    "typical_ms": round(typical),
                    "spread_s": None if spread is None else round(spread / 1000, 3),
                    "gap_s": _gap(key, min(times), session, reference),
                }
            )
    rows = []
    for (kind, wet, compound, aids), points in found.items():
        best = [p["best_ms"] / 1000 for p in points]
        rows.append(
            {
                "kind": kind,
                "wet": wet,
                "compound": compound,
                "aids": None if aids is None else list(aids),
                "sessions": points,
                "best_ms": min(p["best_ms"] for p in points),
                "trend": trend(best, TIME_STEP * mean(best)),
                "fuel_and_tyres_matter": kind == RACE,
            }
        )
    # The conditions driven most first, then the most recently.
    return sorted(rows, key=lambda r: (len(r["sessions"]), r["sessions"][-1]["at"]), reverse=True)


def _gap(key: Condition, best_ms: int, session: Session, reference: Record | None) -> float | None:
    """Time trial: to the reference chosen for the track, in the same conditions.
    Otherwise: to the fastest lap of any car in the session on the same compound."""
    kind, wet, compound, _ = key
    if kind == TIME_TRIAL:
        if (
            not reference
            or not reference.get("time_ms")
            or reference.get("compound") != compound
            or reference.get("wet") != wet
        ):
            return None
        return round((best_ms - reference["time_ms"]) / 1000, 3)
    fastest = session.fastest_ms.get(compound or "")
    return None if fastest is None else round(max(0, best_ms - fastest) / 1000, 3)


def trend(values: Sequence[float], step: float) -> str:
    """Whether a figure that is better when lower went down, up or stayed, session after
    session. Needs ``TREND_SESSIONS``: the first half against the second."""
    if len(values) < TREND_SESSIONS:
        return UNKNOWN
    half = len(values) // 2
    before, after = mean(values[:half]), mean(values[half:])
    if after < before - step:
        return BETTER
    if after > before + step:
        return WORSE
    return STABLE


# ------------------------------------------------------------------------ errors


@dataclass(frozen=True, slots=True)
class Pass:
    """One clean pass through a corner, measured against the best of its conditions."""

    track: str
    corner: int  # position in the map of the track
    uid: int
    at: float
    kind: str
    loss_s: float
    cause: str | None  # why it lost time, None under MIN_ERROR_S or with no rule fitting


def corner_passes(all_sessions: Sequence[Session]) -> list[Pass]:
    groups: dict[tuple[str, Condition, int], list[tuple[Session, list[Any]]]] = defaultdict(list)
    for session in all_sessions:
        for lap in clean_laps(session):
            for position, values in enumerate(lap.get("passes") or ()):
                if values is not None:
                    groups[session.track, condition(session.kind, lap), position].append(
                        (session, values)
                    )
    found = []
    for (track, _, position), members in groups.items():
        if len(members) < MIN_GROUP_PASSES:
            continue
        best = dict(zip(PASS, min(members, key=lambda m: m[1][0])[1], strict=True))
        for session, values in members:
            mine = dict(zip(PASS, values, strict=True))
            loss = mine["time_s"] - best["time_s"]
            cause = _cause(mine, best) if loss >= MIN_ERROR_S else None
            found.append(
                Pass(
                    track,
                    position,
                    session.uid,
                    session.at,
                    session.kind,
                    round(loss, 3),
                    cause,
                )
            )
    return found


def _cause(mine: Record, best: Record) -> str | None:
    """The coach's rules, the best pass as the reference. The corner is split at its apex."""
    entry = exit_ = None
    if mine["apex_s"] is not None and best["apex_s"] is not None:
        entry = mine["apex_s"] - best["apex_s"]
        exit_ = (mine["time_s"] - mine["apex_s"]) - (best["time_s"] - best["apex_s"])
    offset = None
    points = (mine["x_m"], mine["z_m"], best["x_m"], best["z_m"])
    if None not in points:
        offset = math.hypot(points[0] - points[2], points[1] - points[3])
    causes = causes_of(_measures(mine), _measures(best), entry, exit_, offset, Thresholds())
    return causes[0] if causes else None


def _measures(values: Record) -> CornerMeasures:
    return CornerMeasures(
        brake_point_m=values["brake_m"],
        brake_peak=values["brake_peak"],
        brake_length_m=None,
        lift_point_m=None,
        min_speed_kph=values["min_kph"],
        min_speed_at_m=values["min_at_m"],
        throttle_on_m=values["throttle_m"],
        exit_speed_kph=values["exit_kph"],
        min_gear=None,
        tract_time_s=values["time_s"],
    )


def _by_session(passes: Iterable[Pass]) -> list[list[Pass]]:
    found: dict[tuple[float, int], list[Pass]] = defaultdict(list)
    for item in passes:
        found[item.at, item.uid].append(item)
    return [found[key] for key in sorted(found)]


def _recurrent(passes: Sequence[Pass], has: Any) -> tuple[bool, int, float]:
    """Whether an error comes back: (recurrent, sessions it is in, share of the passes)."""
    grouped = _by_session(passes)
    present = sum(
        1 for session in grouped if sum(map(has, session)) >= max(1, PRESENT_SHARE * len(session))
    )
    share = sum(map(has, passes)) / len(passes)
    often = len(passes) >= MIN_SHARE_PASSES and share >= RECURRENT_SHARE
    return present >= RECURRENT_SESSIONS or often, present, share


def _dominant(passes: Sequence[Pass]) -> list[list[Pass]]:
    """The sessions of the kind driven most: a trend compares like with like."""
    kinds = Counter(session[0].kind for session in _by_session(passes))
    if not kinds:
        return []
    kind = kinds.most_common(1)[0][0]
    return _by_session(p for p in passes if p.kind == kind)


def corner_errors(passes: Sequence[Pass], corners: Sequence[Record]) -> list[Record]:
    """The recurring errors of one track, the costliest first."""
    by_corner: dict[int, list[Pass]] = defaultdict(list)
    for item in passes:
        by_corner[item.corner].append(item)
    found = []
    for position, items in by_corner.items():
        if position >= len(corners):
            continue
        causes = Counter(p.cause for p in items if p.cause)
        cause = causes.most_common(1)[0][0] if causes else None
        recurrent = False
        if cause:
            recurrent, present, share = _recurrent(items, lambda p, c=cause: p.cause == c)
        if not recurrent:  # it keeps losing time there, but not for one reason
            cause = None
            recurrent, present, share = _recurrent(items, lambda p: p.loss_s >= MIN_ERROR_S)
        if not recurrent:
            continue
        by_kind = _dominant(items)
        found.append(
            {
                "corner": corners[position]["label"],
                "shape": corners[position].get("shape"),
                "cause": cause,
                "loss_s": round(mean(p.loss_s for p in items), 3),
                "share": round(share, 2),
                "sessions": present,
                "laps": len(items),
                "trend": trend([mean(p.loss_s for p in s) for s in by_kind], LOSS_STEP_S),
            }
        )
    return sorted(found, key=lambda e: (e["loss_s"], e["share"]), reverse=True)


def speed_class(min_speed_kph: float) -> str:
    if min_speed_kph < SLOW_MAX_KPH:
        return SLOW
    return MEDIUM if min_speed_kph < FAST_MAX_KPH else FAST


def habits(passes: Sequence[Pass], corners: dict[str, Sequence[Record]]) -> list[Record]:
    """The same error in the same kind of corner, on several tracks."""
    by_class: dict[str, list[Pass]] = defaultdict(list)
    for item in passes:
        known = corners.get(item.track, ())
        if item.corner < len(known):
            by_class[speed_class(known[item.corner]["min_speed_kph"])].append(item)
    found = []
    for name, items in by_class.items():
        for cause in {p.cause for p in items if p.cause}:
            having = [p for p in items if p.cause == cause]
            tracks = {t for t, n in Counter(p.track for p in having).items() if n >= 2}
            if len(tracks) < HABIT_TRACKS or len({p.uid for p in having}) < RECURRENT_SESSIONS:
                continue
            by_kind = _dominant(items)
            shares = [sum(p.cause == cause for p in s) / len(s) for s in by_kind]
            found.append(
                {
                    "cause": cause,
                    "speed": name,
                    "share": round(len(having) / len(items), 3),
                    "loss_s": round(mean(p.loss_s for p in having), 3),
                    "lost_per_pass_s": round(sum(p.loss_s for p in having) / len(items), 4),
                    "tracks": len(tracks),
                    "trend": trend(shares, SHARE_STEP),
                }
            )
    return sorted(found, key=lambda h: h["lost_per_pass_s"], reverse=True)


def most_frequent(errors: Sequence[Record]) -> Record | None:
    """The error that comes back on the largest share of the laps."""
    known = [e for e in errors if e["cause"]] or list(errors)
    return max(known, key=lambda e: (e["share"], e["loss_s"]), default=None)
