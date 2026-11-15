"""A made-up but plausible race for the report tests: 30 laps, one stop, a safety car."""

from __future__ import annotations

import random
from pathlib import Path

from muretto.core.testing import SAMPLE_TIMESTAMP
from muretto.report.session import SessionData

PLAYER = 5
LAPS = 30
STOP_LAP = 14
SC_LAPS = (8, 9)


def sample_session(*, partial: bool = False, radio: bool = True, suggestions: bool = True):
    rng = random.Random(7)
    laps = []
    for car in range(6):
        position = car + 1
        for lap in range(1, LAPS + 1):
            second_stint = lap > STOP_LAP
            age = lap - STOP_LAP if second_stint else lap
            base = 82_000 + car * 120 + age * 45
            time = base + rng.randint(-120, 120)
            sc = "full" if lap in SC_LAPS else "none"
            if sc == "full":
                time += 16_000
            pit = lap in (STOP_LAP, STOP_LAP + 1)
            if lap == STOP_LAP:
                time += 21_000
            if car == PLAYER and lap == 20:
                position = 5
            sectors = [27_000 + rng.randint(0, 300), 30_000 + rng.randint(0, 500)]
            sectors.append(time - sum(sectors))
            laps.append(
                {
                    "car": car,
                    "driver": f"Driver {car}",
                    "lap": lap,
                    "lap_time_ms": time,
                    "sector_times_ms": sectors,
                    "position": position,
                    "gap_to_leader_ms": car * 1500,
                    "compound_visual": "hard" if second_stint else "medium",
                    "compound_actual": "c3" if second_stint else "c4",
                    "tyre_age_laps": age,
                    "wear_pct": {
                        w: 3.0 * age + i
                        for i, w in enumerate(
                            ("front_left", "front_right", "rear_left", "rear_right")
                        )
                    },
                    "fuel_kg": 100 - lap * 1.6,
                    "pit_stops": 1 if second_stint else 0,
                    "penalties_s": 0,
                    "pit": pit,
                    "safety_car": sc,
                    "timestamp": SAMPLE_TIMESTAMP + lap * 90,
                }
            )
    standings = [
        {"index": car, "driver_name": f"Driver {car}", "team": f"Team {car // 2}",
         "is_player": car == PLAYER, "position": car + 1,
         "grid_position": car + 2 if car == PLAYER else car + 1,
         "result_status": "finished", "best_lap_ms": 81_900 + car * 100, "pit_stops": 1,
         "penalties_s": 5 if car == PLAYER else 0}
        for car in range(6)
    ]  # fmt: skip
    meta = {
        "format_version": 1,
        "status": "partial" if partial else "complete",
        "started_at": SAMPLE_TIMESTAMP,
        "driver_name": "Fil",
        "session": {"track_name": "Monza", "session_type": "race", "total_laps": LAPS},
        "player": {"index": PLAYER, "driver_name": "Driver 5", "team": "Team 2"},
        "standings": standings,
    }
    radio_rows = (
        [
            {"timestamp": SAMPLE_TIMESTAMP + 900, "text": "Box this lap <b>now</b>.", "lang": "it",
             "priority": "HIGH", "source": "rule", "valid_for_s": 20, "interrupts": False},
            {"timestamp": SAMPLE_TIMESTAMP + 1400, "text": "Gap to Driver 4 is 1.2 seconds.",
             "lang": "it", "priority": "LOW", "source": "rule", "valid_for_s": 20,
             "interrupts": False},
        ]
        if radio
        else []
    )  # fmt: skip
    engineer = (
        [
            {"type": "pit.window_open", "priority": "HIGH", "timestamp": SAMPLE_TIMESTAMP + 800,
             "lap": 11, "data": {"from_lap": 12, "to_lap": 16, "compound": "hard"}},
            {"type": "tyre.wear_high", "priority": "NORMAL", "timestamp": SAMPLE_TIMESTAMP + 850,
             "lap": 12, "data": {}},
        ]
        if suggestions
        else []
    )  # fmt: skip
    game_events = [
        {"type": "fastest_lap", "timestamp": SAMPLE_TIMESTAMP + 2000, "car_index": 1,
         "data": {"lap_time_ms": 81_800}},
        {"type": "collision", "timestamp": SAMPLE_TIMESTAMP + 500, "car_index": PLAYER,
         "data": {"other_car_index": 2}},
    ]  # fmt: skip
    return SessionData(
        path=Path("x"),
        meta=meta,
        laps=tuple(laps),
        game_events=tuple(game_events),
        engineer_events=tuple(engineer),
        radio=tuple(radio_rows),
    )
