import json
from dataclasses import replace
from pathlib import Path

from muretto.core.testing import SAMPLE_TIMESTAMP, sample_race_state
from muretto.core.types import (
    GameEvent,
    GameEventType,
    PitStatus,
    RaceState,
    ResultStatus,
    SafetyCarStatus,
    VisualCompound,
)
from muretto.report.recorder import STATUS_COMPLETE, SessionRecorder
from muretto.report.store import SessionWriter


def make_recorder(tmp_path: Path) -> SessionRecorder:
    writer = SessionWriter.create(tmp_path, "s")
    info = sample_race_state().session
    return SessionRecorder(writer, info, SAMPLE_TIMESTAMP, "Fil")


def lap_state(lap: int, t: float, **player) -> RaceState:
    """The sample race with every car on ``lap``; ``player`` changes the player only."""
    base = sample_race_state(current_lap=lap)
    cars = tuple(
        replace(car, **player) if car.is_player else replace(car, sector_times_ms=())
        for car in base.cars
    )
    return replace(
        base,
        timestamp=SAMPLE_TIMESTAMP + t,
        cars=cars,
        player=next(car for car in cars if car.is_player),
    )


def rows(recorder: SessionRecorder, stream: str = "laps") -> list[dict]:
    text = (recorder.directory / f"{stream}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def player_rows(recorder: SessionRecorder) -> list[dict]:
    return [row for row in rows(recorder) if row["car"] == 5]


def test_a_lap_is_recorded_when_the_counter_goes_up(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0, sector_times_ms=()))
    recorder.on_state(lap_state(5, 30, sector_times_ms=(28_000,)))
    recorder.on_state(lap_state(5, 60, sector_times_ms=(28_000, 31_000)))
    assert player_rows(recorder) == []
    recorder.on_state(lap_state(6, 85, last_lap_ms=82_500, sector_times_ms=()))
    (row,) = player_rows(recorder)
    assert row["lap"] == 5
    assert row["lap_time_ms"] == 82_500
    assert row["sector_times_ms"] == [28_000, 31_000, 23_500]
    assert row["position"] == 6


def test_all_cars_are_recorded(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0))
    recorder.on_state(lap_state(6, 85))
    assert len(rows(recorder)) == 20


def test_missed_sectors_are_not_invented(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0, sector_times_ms=()))
    recorder.on_state(lap_state(6, 85, last_lap_ms=82_500))
    (row,) = player_rows(recorder)
    assert row["sector_times_ms"] == []


def test_a_gap_in_the_lap_counter_records_nothing(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0))
    recorder.on_state(lap_state(7, 170))
    assert rows(recorder) == []
    recorder.on_state(lap_state(8, 250))  # tracking resumed from lap 7
    assert [row["lap"] for row in player_rows(recorder)] == [7]


def test_a_restart_with_a_lower_lap_records_nothing(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0))
    recorder.on_state(lap_state(1, 10))
    assert rows(recorder) == []


def test_unknown_lap_is_skipped(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0, current_lap=None))
    recorder.on_state(lap_state(6, 85, current_lap=None))
    assert player_rows(recorder) == []


def test_tyres_are_read_before_the_line(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0, compound_visual=VisualCompound.SOFT, tyre_age_laps=18))
    recorder.on_state(lap_state(6, 85, compound_visual=VisualCompound.HARD, tyre_age_laps=0))
    (row,) = player_rows(recorder)
    assert row["compound_visual"] == "soft"
    assert row["tyre_age_laps"] == 18


def test_pit_lane_and_safety_car_are_flagged(tmp_path):
    recorder = make_recorder(tmp_path)

    def with_sc(state: RaceState, status: SafetyCarStatus | None) -> RaceState:
        return replace(state, session=replace(state.session, safety_car=status))

    recorder.on_state(with_sc(lap_state(5, 0, pit_status=PitStatus.NONE), SafetyCarStatus.NONE))
    recorder.on_state(
        with_sc(lap_state(5, 40, pit_status=PitStatus.IN_PIT_AREA), SafetyCarStatus.FULL)
    )
    recorder.on_state(with_sc(lap_state(6, 85, pit_status=PitStatus.NONE), SafetyCarStatus.NONE))
    (row,) = player_rows(recorder)
    assert row["pit"] is True
    assert row["safety_car"] == "full"
    # Next lap, nothing special.
    recorder.on_state(with_sc(lap_state(7, 170, pit_status=PitStatus.NONE), SafetyCarStatus.NONE))
    second = player_rows(recorder)[1]
    assert second["pit"] is False
    assert second["safety_car"] == "none"


def test_unknown_pit_and_safety_car_stay_none(tmp_path):
    recorder = make_recorder(tmp_path)
    state = lap_state(5, 0, pit_status=None)
    recorder.on_state(replace(state, session=replace(state.session, safety_car=None)))
    state = lap_state(6, 85, pit_status=None)
    recorder.on_state(replace(state, session=replace(state.session, safety_car=None)))
    (row,) = player_rows(recorder)
    assert row["pit"] is None
    assert row["safety_car"] is None


def test_button_presses_are_not_recorded(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_game_event(
        GameEvent(type=GameEventType.UDP_ACTION, timestamp=1.0, data={"action": 1, "pressed": True})
    )
    recorder.on_game_event(GameEvent(type=GameEventType.CHEQUERED_FLAG, timestamp=2.0))
    assert [row["type"] for row in rows(recorder, "game_events")] == ["chequered_flag"]


def test_meta_is_partial_from_the_start_and_complete_at_the_end(tmp_path):
    recorder = make_recorder(tmp_path)
    meta = json.loads((recorder.directory / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "partial"
    assert meta["driver_name"] == "Fil"
    assert "ended_at" not in meta
    recorder.on_state(lap_state(5, 0))
    recorder.finish(STATUS_COMPLETE, SAMPLE_TIMESTAMP + 100)
    meta = json.loads((recorder.directory / "meta.json").read_text(encoding="utf-8"))
    assert meta["status"] == "complete"
    assert meta["ended_at"] == SAMPLE_TIMESTAMP + 100
    assert meta["session"]["track_name"] == "Monza"
    assert meta["player"]["driver_name"] == "Hamilton"
    assert len(meta["standings"]) == 20


def test_meta_is_refreshed_every_half_minute(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(lap_state(5, 0))
    first = json.loads((recorder.directory / "meta.json").read_text(encoding="utf-8"))
    recorder.on_state(lap_state(5, 10))
    assert json.loads((recorder.directory / "meta.json").read_text(encoding="utf-8")) == first
    recorder.on_state(lap_state(5, 31))
    later = json.loads((recorder.directory / "meta.json").read_text(encoding="utf-8"))
    assert later["updated_at"] == SAMPLE_TIMESTAMP + 31


def finishing(
    lap: int, t: float, last_lap_ms, *, status=ResultStatus.FINISHED, **player
) -> RaceState:
    return lap_state(lap, t, result_status=status, last_lap_ms=last_lap_ms, **player)


def test_the_final_lap_is_recorded_when_the_flag_closes_it(tmp_path):
    recorder = make_recorder(tmp_path)
    ready = ResultStatus.ACTIVE
    recorder.on_state(finishing(8, 0, 82_000, status=ready, sector_times_ms=(27_000, 30_000)))
    recorder.on_state(finishing(8, 80, 82_000, status=ready))
    assert player_rows(recorder) == []
    recorder.on_state(finishing(8, 85, 81_500, position=3))  # the counter did not go up
    (row,) = player_rows(recorder)
    assert (row["lap"], row["lap_time_ms"], row["position"]) == (8, 81_500, 3)
    assert row["sector_times_ms"] == [27_000, 30_000, 24_500]
    recorder.on_state(finishing(8, 90, 81_500))  # later states of the finished car
    assert len(player_rows(recorder)) == 1


def test_the_final_lap_is_not_recorded_twice_when_the_counter_goes_up(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(finishing(8, 0, 82_000, status=ResultStatus.ACTIVE))
    recorder.on_state(finishing(9, 85, 81_500))  # the counter went up: the normal way
    recorder.on_state(finishing(9, 90, 81_500))
    recorder.on_state(finishing(9, 95, 81_500))
    assert [row["lap"] for row in player_rows(recorder)] == [8]


def test_a_finished_car_with_a_stale_lap_time_gets_no_final_row(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(finishing(8, 0, 82_000, status=ResultStatus.ACTIVE))
    recorder.on_state(finishing(8, 85, 82_000))  # finished, time not updated yet
    assert player_rows(recorder) == []
    recorder.on_state(finishing(8, 86, 81_500))  # now it is
    assert [row["lap_time_ms"] for row in player_rows(recorder)] == [81_500]


def test_a_recording_that_starts_after_the_finish_invents_no_lap(tmp_path):
    recorder = make_recorder(tmp_path)
    recorder.on_state(finishing(8, 0, 81_500))
    recorder.on_state(finishing(8, 5, 81_500))
    assert rows(recorder) == []
