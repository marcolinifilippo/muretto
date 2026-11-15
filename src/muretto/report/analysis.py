"""What the report says about a session: plain functions from ``SessionData`` to numbers.

No HTML and no I/O here. A value that cannot be worked out from the recorded data is
``None``, never a guess. "Clean" laps are the ones that say something about pace: not
the first lap (standing start), not a lap with a pit stop or a safety car, not a lap
far slower than the rest (a spin, a damaged car).
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from muretto.report.session import Row, SessionData

OUTLIER_RATIO = 1.08  # a lap slower than this times the median is not "clean"
MIN_POINTS_FOR_TREND = 3
NEUTRALISED = ("full", "virtual")  # safety car values that slow the field down

_WHEELS = ("front_left", "front_right", "rear_left", "rear_right")


# ------------------------------------------------------------------------ laps


@dataclass(frozen=True, slots=True)
class LapPoint:
    lap: int
    lap_time_ms: int | None
    position: int | None
    compound_visual: str | None
    pit: bool | None
    safety_car: str | None
    clean: bool  # counts for pace, degradation and sector comparisons


def _is_neutralised(row: Row) -> bool:
    return row.get("safety_car") in NEUTRALISED


def _candidate(row: Row) -> bool:
    """Before the outlier test: a timed lap that is not the first, a pit or a neutralised one."""
    return (
        row.get("lap_time_ms") is not None
        and row["lap"] >= 2
        and not row.get("pit")
        and not _is_neutralised(row)
    )


def clean_laps(rows: Sequence[Row]) -> tuple[Row, ...]:
    """The laps of ``rows`` that show real pace."""
    candidates = [row for row in rows if _candidate(row)]
    if not candidates:
        return ()
    limit = statistics.median(row["lap_time_ms"] for row in candidates) * OUTLIER_RATIO
    return tuple(row for row in candidates if row["lap_time_ms"] <= limit)


def lap_points(data: SessionData) -> tuple[LapPoint, ...]:
    """The player's laps, ready to draw, with pit and safety car laps marked."""
    rows = data.player_laps
    clean = {row["lap"] for row in clean_laps(rows)}
    return tuple(
        LapPoint(
            lap=row["lap"],
            lap_time_ms=row.get("lap_time_ms"),
            position=row.get("position"),
            compound_visual=row.get("compound_visual"),
            pit=row.get("pit"),
            safety_car=row.get("safety_car"),
            clean=row["lap"] in clean,
        )
        for row in rows
    )


def neutralised_laps(data: SessionData) -> tuple[int, ...]:
    """Laps run under a safety car or virtual safety car, seen by any car."""
    return tuple(sorted({row["lap"] for row in data.laps if _is_neutralised(row)}))


def pit_laps(data: SessionData) -> tuple[int, ...]:
    """Laps where the player was in the pit lane (the way in and the way out)."""
    return tuple(row["lap"] for row in data.player_laps if row.get("pit"))


def position_history(data: SessionData) -> dict[int, tuple[tuple[int, int], ...]]:
    """For every car, ``(lap, position)`` at the end of each lap it was recorded."""
    history: dict[int, list[tuple[int, int]]] = {}
    for row in data.laps:
        if row.get("position") is None or "car" not in row:
            continue
        history.setdefault(row["car"], []).append((row["lap"], row["position"]))
    return {car: tuple(sorted(points)) for car, points in history.items()}


# ---------------------------------------------------------------------- stints


@dataclass(frozen=True, slots=True)
class StintReport:
    compound_visual: str | None
    compound_actual: str | None
    start_lap: int
    end_lap: int
    laps: int
    best_lap_ms: int | None
    average_lap_ms: float | None  # clean laps only
    clean_laps: int
    wear_start_pct: float | None  # worst wheel, at the end of the first lap of the stint
    wear_end_pct: float | None  # worst wheel, at the end of the last lap of the stint
    wear_per_lap_pct: float | None  # slope of the worst wheel's wear
    # Slope of the clean lap times. Includes the gain from burning fuel, so it understates
    # the real loss of grip: read it together with the wear.
    pace_trend_ms_per_lap: float | None


def split_stints(rows: Sequence[Row]) -> tuple[tuple[Row, ...], ...]:
    """Cut the laps where the tyres were changed.

    The tyres are read before the line, so the lap of a stop still shows the old set:
    a new stint starts at the first lap where the compound changes or the tyre age drops.
    """
    stints: list[list[Row]] = []
    for row in rows:
        if stints and _same_set(stints[-1][-1], row):
            stints[-1].append(row)
        else:
            stints.append([row])
    return tuple(tuple(stint) for stint in stints)


def _same_set(previous: Row, current: Row) -> bool:
    if previous.get("compound_visual") != current.get("compound_visual"):
        return False
    before, after = previous.get("tyre_age_laps"), current.get("tyre_age_laps")
    return not (before is not None and after is not None and after < before)


def stint_reports(data: SessionData) -> tuple[StintReport, ...]:
    return tuple(_report_stint(stint) for stint in split_stints(data.player_laps))


def _report_stint(stint: Sequence[Row]) -> StintReport:
    clean = clean_laps(stint)
    times = [row["lap_time_ms"] for row in stint if row.get("lap_time_ms") is not None]
    clean_times = [row["lap_time_ms"] for row in clean]
    wear = [(row["lap"], _worst_wheel(row.get("wear_pct"))) for row in stint]
    wear = [(lap, value) for lap, value in wear if value is not None]
    return StintReport(
        compound_visual=stint[0].get("compound_visual"),
        compound_actual=stint[0].get("compound_actual"),
        start_lap=stint[0]["lap"],
        end_lap=stint[-1]["lap"],
        laps=len(stint),
        best_lap_ms=min(times) if times else None,
        average_lap_ms=statistics.fmean(clean_times) if clean_times else None,
        clean_laps=len(clean),
        wear_start_pct=wear[0][1] if wear else None,
        wear_end_pct=wear[-1][1] if wear else None,
        wear_per_lap_pct=slope(wear),
        pace_trend_ms_per_lap=slope([(row["lap"], row["lap_time_ms"]) for row in clean]),
    )


def _worst_wheel(wear: Any) -> float | None:
    if not isinstance(wear, dict):
        return None
    values = [wear[name] for name in _WHEELS if wear.get(name) is not None]
    return max(values) if values else None


def slope(points: Iterable[tuple[float, float]]) -> float | None:
    """Least-squares slope of y against x, or ``None`` with too few points to trust."""
    pts = list(points)
    if len(pts) < MIN_POINTS_FOR_TREND:
        return None
    mean_x = statistics.fmean(x for x, _ in pts)
    mean_y = statistics.fmean(y for _, y in pts)
    spread = sum((x - mean_x) ** 2 for x, _ in pts)
    if spread == 0:
        return None
    return sum((x - mean_x) * (y - mean_y) for x, y in pts) / spread


# --------------------------------------------------------------------- sectors


@dataclass(frozen=True, slots=True)
class SectorReport:
    sector: int  # 1, 2 or 3
    best_ms: int  # the player's own reference: the best clean time in this sector
    average_loss_ms: float  # mean time over the reference on clean laps
    total_loss_ms: int  # the same, summed over the clean laps
    worst_lap: int
    worst_loss_ms: int
    laps: int  # clean laps with all three sectors


def sector_reports(data: SessionData) -> tuple[SectorReport, ...]:
    """Where time was lost against the player's own best sectors. Empty without data."""
    rows = [row for row in clean_laps(data.player_laps) if _complete_sectors(row)]
    if not rows:
        return ()
    reports = []
    for index in range(3):
        times = [(row["lap"], row["sector_times_ms"][index]) for row in rows]
        best = min(time for _, time in times)
        losses = [(lap, time - best) for lap, time in times]
        worst_lap, worst = max(losses, key=lambda item: item[1])
        reports.append(
            SectorReport(
                sector=index + 1,
                best_ms=best,
                average_loss_ms=statistics.fmean(loss for _, loss in losses),
                total_loss_ms=sum(loss for _, loss in losses),
                worst_lap=worst_lap,
                worst_loss_ms=worst,
                laps=len(rows),
            )
        )
    return tuple(reports)


def sector_loss_by_lap(data: SessionData) -> tuple[tuple[int, tuple[int, int, int]], ...]:
    """For each clean lap, the time lost in each sector against the player's best."""
    rows = [row for row in clean_laps(data.player_laps) if _complete_sectors(row)]
    if not rows:
        return ()
    best = [min(row["sector_times_ms"][i] for row in rows) for i in range(3)]
    return tuple(
        (row["lap"], tuple(row["sector_times_ms"][i] - best[i] for i in range(3)))  # type: ignore[misc]
        for row in rows
    )


def _complete_sectors(row: Row) -> bool:
    sectors = row.get("sector_times_ms")
    return isinstance(sectors, list) and len(sectors) == 3 and all(s is not None for s in sectors)


# --------------------------------------------------------------------- summary


@dataclass(frozen=True, slots=True)
class ClassificationEntry:
    position: int | None
    car: int
    driver: str | None
    team: str | None
    is_player: bool
    grid_position: int | None
    result_status: str | None
    best_lap_ms: int | None
    pit_stops: int | None
    penalties_s: int | None


@dataclass(frozen=True, slots=True)
class Summary:
    track: str | None
    session_type: str | None
    total_laps: int | None
    partial: bool
    player_name: str | None
    team: str | None
    grid_position: int | None
    final_position: int | None
    positions_gained: int | None  # grid minus final: positive means places won
    result_status: str | None
    laps_completed: int
    best_lap_ms: int | None
    fastest_lap_driver: str | None  # holder of the fastest lap of the session
    fastest_lap_ms: int | None
    pit_stops: int | None
    penalties_s: int | None
    penalty_events: int  # penalties and warnings the game gave to the player
    collisions: int  # collisions the player was part of


def classification(data: SessionData) -> tuple[ClassificationEntry, ...]:
    """The standings as of the last checkpoint, by position (cars without one last)."""
    entries = [
        ClassificationEntry(
            position=item.get("position"),
            car=item.get("index"),
            driver=item.get("driver_name"),
            team=item.get("team"),
            is_player=bool(item.get("is_player")),
            grid_position=item.get("grid_position"),
            result_status=item.get("result_status"),
            best_lap_ms=item.get("best_lap_ms"),
            pit_stops=item.get("pit_stops"),
            penalties_s=item.get("penalties_s"),
        )
        for item in data.meta.get("standings") or ()
    ]
    return tuple(sorted(entries, key=lambda entry: (entry.position is None, entry.position or 0)))


def summarise(data: SessionData) -> Summary:
    session = data.session
    rows = data.player_laps
    player = next((entry for entry in classification(data) if entry.is_player), None)
    timed = [row["lap_time_ms"] for row in rows if row.get("lap_time_ms") is not None]
    best = min(timed) if timed else None
    if player is not None and player.best_lap_ms:
        best = min(best, player.best_lap_ms) if best is not None else player.best_lap_ms

    final = player.position if player is not None else None
    if final is None:
        known = [row["position"] for row in rows if row.get("position") is not None]
        final = known[-1] if known else None
    grid = player.grid_position if player is not None else None
    gained = grid - final if grid and final else None  # a grid of 0 means unknown

    fastest = [
        event
        for event in data.game_events
        if event.get("type") == "fastest_lap" and (event.get("data") or {}).get("lap_time_ms")
    ]
    holder = fastest[-1] if fastest else None  # each new one beats the last

    pit_stops = player.pit_stops if player is not None else None
    if pit_stops is None and rows:
        pit_stops = len(split_stints(rows)) - 1
    penalties = player.penalties_s if player is not None else None

    index = data.player_index
    return Summary(
        track=session.get("track_name"),
        session_type=session.get("session_type"),
        total_laps=session.get("total_laps"),
        partial=data.partial,
        player_name=data.player.get("driver_name") or data.meta.get("driver_name"),
        team=data.player.get("team"),
        grid_position=grid or None,
        final_position=final,
        positions_gained=gained,
        result_status=player.result_status if player is not None else None,
        laps_completed=max((row["lap"] for row in rows), default=0),
        best_lap_ms=best,
        fastest_lap_driver=data.driver_name(holder.get("car_index")) if holder else None,
        fastest_lap_ms=holder["data"]["lap_time_ms"] if holder else None,
        pit_stops=pit_stops,
        penalties_s=penalties,
        penalty_events=sum(
            1
            for event in data.game_events
            if event.get("type") == "penalty_issued" and event.get("car_index") == index
        ),
        collisions=sum(
            1
            for event in data.game_events
            if event.get("type") == "collision"
            and index is not None
            and index in (event.get("car_index"), (event.get("data") or {}).get("other_car_index"))
        ),
    )


def lap_at(data: SessionData, timestamp: float | None) -> int | None:
    """The lap the player was on at ``timestamp``, from when each lap was completed."""
    if timestamp is None:
        return None
    rows = [row for row in data.player_laps if row.get("timestamp") is not None]
    if not rows:
        return None
    for row in rows:
        if timestamp <= row["timestamp"]:
            return row["lap"]
    return rows[-1]["lap"] + 1
