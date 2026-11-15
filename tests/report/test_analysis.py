from pathlib import Path

import pytest

from muretto.report import analysis
from muretto.report.session import SessionData

PLAYER = 5


def lap(n, time=82_000, *, car=PLAYER, sectors=(27_000, 30_000, 25_000), **extra):
    row = {
        "car": car,
        "lap": n,
        "lap_time_ms": time,
        "sector_times_ms": list(sectors),
        "position": 6,
        "pit": False,
        "safety_car": "none",
        "compound_visual": "medium",
        "tyre_age_laps": None,
        "wear_pct": None,
    }
    row.update(extra)
    return row


def session(laps=(), meta=None, game_events=()):
    base = {"status": "complete", "player": {"index": PLAYER}}
    return SessionData(
        path=Path("x"),
        meta={**base, **(meta or {})},
        laps=tuple(laps),
        game_events=tuple(game_events),
    )


# ---------------------------------------------------------------- clean laps


def test_clean_laps_leave_out_what_says_nothing_about_pace():
    rows = [
        lap(1),  # standing start
        lap(2, pit=True),
        lap(3, safety_car="full"),
        lap(4, safety_car="virtual"),
        lap(5, None),  # no time
        lap(6, 95_000),  # a spin
        lap(7),
        lap(8, 82_300),
        lap(9, safety_car=None, pit=None),  # unknown is not a reason to drop it
    ]
    assert [row["lap"] for row in analysis.clean_laps(rows)] == [7, 8, 9]


def test_clean_laps_of_nothing():
    assert analysis.clean_laps([]) == ()
    assert analysis.clean_laps([lap(1)]) == ()


def test_lap_points_mark_each_lap():
    data = session([lap(1), lap(2, pit=True), lap(3), lap(4), lap(5)])
    points = analysis.lap_points(data)
    assert [p.clean for p in points] == [False, False, True, True, True]
    assert points[1].pit is True


def test_neutralised_and_pit_laps():
    data = session(
        [
            lap(3, safety_car="full"),
            lap(3, car=1, safety_car="full"),
            lap(4, car=1, safety_car="virtual"),
            lap(5, safety_car="none"),
            lap(6, pit=True),
        ]
    )
    assert analysis.neutralised_laps(data) == (3, 4)
    assert analysis.pit_laps(data) == (6,)


def test_position_history_per_car():
    data = session(
        [
            lap(2, position=4),
            lap(1, position=5),
            lap(1, car=1, position=1),
            lap(2, car=1, position=None),
        ]
    )
    assert analysis.position_history(data) == {PLAYER: ((1, 5), (2, 4)), 1: ((1, 1),)}


# -------------------------------------------------------------------- stints


def test_stints_split_on_compound_change_and_age_reset():
    rows = [
        lap(1, tyre_age_laps=1),
        lap(2, tyre_age_laps=2),
        lap(3, compound_visual="hard", tyre_age_laps=0),
        lap(4, compound_visual="hard", tyre_age_laps=1),
        lap(5, compound_visual="hard", tyre_age_laps=0),  # same compound, new set
    ]
    stints = analysis.split_stints(rows)
    assert [[row["lap"] for row in stint] for stint in stints] == [[1, 2], [3, 4], [5]]


def test_unknown_tyre_age_does_not_split():
    rows = [lap(1), lap(2), lap(3)]
    assert len(analysis.split_stints(rows)) == 1


def wear(value):
    return {"front_left": value, "front_right": value - 1, "rear_left": 0.0, "rear_right": 0.0}


def test_stint_report_measures_wear_and_pace():
    rows = [
        lap(n, 82_000 + (n - 2) * 100, wear_pct=wear(10 + 2.5 * n), tyre_age_laps=n)
        for n in range(1, 9)
    ]
    (stint,) = analysis.stint_reports(session(rows))
    assert (stint.start_lap, stint.end_lap, stint.laps) == (1, 8, 8)
    assert stint.compound_visual == "medium"
    assert stint.wear_start_pct == 12.5
    assert stint.wear_end_pct == 30.0
    assert stint.wear_per_lap_pct == pytest.approx(2.5)
    assert stint.pace_trend_ms_per_lap == pytest.approx(100)
    assert stint.best_lap_ms == 81_900
    assert stint.clean_laps == 7  # lap 1 is a standing start


def test_stint_with_nothing_to_measure_gives_none():
    (stint,) = analysis.stint_reports(session([lap(1, None), lap(2, None)]))
    assert stint.best_lap_ms is None
    assert stint.average_lap_ms is None
    assert stint.wear_per_lap_pct is None
    assert stint.pace_trend_ms_per_lap is None


def test_no_laps_no_stints():
    assert analysis.stint_reports(session([])) == ()


def test_slope_needs_enough_points():
    assert analysis.slope([(1, 1), (2, 2)]) is None
    assert analysis.slope([(1, 5), (1, 6), (1, 7)]) is None
    assert analysis.slope([(1, 1), (2, 3), (3, 5)]) == pytest.approx(2)


# ------------------------------------------------------------------- sectors


def test_sector_losses_against_the_players_best():
    rows = [
        lap(2, sectors=(27_000, 30_000, 25_000)),
        lap(3, sectors=(27_400, 30_000, 25_100)),
        lap(4, sectors=(27_200, 30_900, 25_000)),
        lap(5, sectors=(27_000,)),  # a missed sector: left out
    ]
    s1, s2, s3 = analysis.sector_reports(session(rows))
    assert (s1.best_ms, s1.total_loss_ms, s1.worst_lap, s1.worst_loss_ms) == (27_000, 600, 3, 400)
    assert s1.average_loss_ms == pytest.approx(200)
    assert (s2.best_ms, s2.worst_lap, s2.worst_loss_ms) == (30_000, 4, 900)
    assert (s3.total_loss_ms, s3.laps) == (100, 3)


def test_sector_loss_by_lap():
    rows = [lap(2, sectors=(27_000, 30_000, 25_000)), lap(3, sectors=(27_400, 30_100, 25_000))]
    assert analysis.sector_loss_by_lap(session(rows)) == (
        (2, (0, 0, 0)),
        (3, (400, 100, 0)),
    )


def test_no_complete_sectors_no_sector_report():
    data = session([lap(2, sectors=()), lap(3, sectors=(27_000, 30_000))])
    assert analysis.sector_reports(data) == ()
    assert analysis.sector_loss_by_lap(data) == ()


# ------------------------------------------------------------------- summary

STANDINGS = [
    {"index": 1, "driver_name": "Norris", "team": "McLaren", "position": 1, "grid_position": 2,
     "best_lap_ms": 81_800, "pit_stops": 1},
    {"index": PLAYER, "driver_name": "Hamilton", "team": "Ferrari", "is_player": True,
     "position": 3, "grid_position": 6, "result_status": "finished", "best_lap_ms": 82_100,
     "pit_stops": 2, "penalties_s": 5},
    {"index": 9, "driver_name": "Albon", "position": None},
]  # fmt: skip


def test_classification_is_sorted_with_unknown_positions_last():
    data = session(meta={"standings": list(reversed(STANDINGS))})
    assert [entry.driver for entry in analysis.classification(data)] == [
        "Norris",
        "Hamilton",
        "Albon",
    ]


def test_summary_of_a_finished_race():
    events = [
        {"type": "fastest_lap", "car_index": 4, "data": {"lap_time_ms": 82_000}},
        {"type": "fastest_lap", "car_index": 1, "data": {"lap_time_ms": 81_800}},
        {"type": "penalty_issued", "car_index": PLAYER, "data": {"penalty": "time_penalty"}},
        {"type": "penalty_issued", "car_index": 1, "data": {}},
        {"type": "collision", "car_index": 1, "data": {"other_car_index": PLAYER}},
        {"type": "collision", "car_index": PLAYER, "data": {"other_car_index": 2}},
        {"type": "collision", "car_index": 3, "data": {"other_car_index": 4}},
    ]
    data = session(
        [lap(1, 85_000), lap(2, 82_300), lap(3, 82_100)],
        meta={
            "standings": STANDINGS,
            "player": {"index": PLAYER, "driver_name": "Hamilton", "team": "Ferrari"},
            "session": {"track_name": "Monza", "session_type": "race", "total_laps": 3},
        },
        game_events=events,
    )
    summary = analysis.summarise(data)
    assert summary.track == "Monza"
    assert summary.partial is False
    assert (summary.grid_position, summary.final_position, summary.positions_gained) == (6, 3, 3)
    assert summary.result_status == "finished"
    assert summary.laps_completed == 3
    assert summary.best_lap_ms == 82_100
    assert (summary.fastest_lap_driver, summary.fastest_lap_ms) == ("Norris", 81_800)
    assert (summary.pit_stops, summary.penalties_s) == (2, 5)
    assert summary.penalty_events == 1
    assert summary.collisions == 2


def test_summary_of_a_session_cut_short_uses_the_laps():
    data = session(
        [lap(1, position=6), lap(2, position=4), lap(3, position=None)],
        meta={"status": "partial"},
    )
    summary = analysis.summarise(data)
    assert summary.partial is True
    assert summary.final_position == 4  # the last position that was recorded
    assert summary.positions_gained is None
    assert summary.pit_stops == 0
    assert summary.fastest_lap_ms is None


def test_summary_of_an_empty_session():
    summary = analysis.summarise(session([], meta={"status": "partial", "player": {}}))
    assert summary.laps_completed == 0
    assert summary.best_lap_ms is None
    assert summary.final_position is None
    assert summary.pit_stops is None
