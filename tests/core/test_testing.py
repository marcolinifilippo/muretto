import pytest

from muretto.core.testing import fake_engineer_events, fake_game_events, sample_race_state
from muretto.core.types import GameEventType, Priority, SessionType


def test_sample_state_is_coherent():
    state = sample_race_state()
    assert state.session.session_type is SessionType.RACE
    assert len(state.cars) == 20
    assert [car.position for car in state.cars] == list(range(1, 21))
    assert state.player.is_player and state.player.position == 6
    assert sum(car.is_player for car in state.cars) == 1
    assert state.car_ahead is not None and state.car_ahead.position == 5
    assert state.car_behind is not None and state.car_behind.position == 7
    assert len(state.lap_history) == 11
    assert all(sum(lap.sector_times_ms) == lap.lap_time_ms for lap in state.lap_history)


def test_sample_state_has_realistic_gaps_in_the_data():
    state = sample_race_state()
    assert state.player.wear_pct is not None and state.player.speed_kph is not None
    assert state.cars[-1].wear_pct is None and state.cars[-1].fuel_kg is None
    assert all(car.speed_kph is None for car in state.cars if not car.is_player)


def test_sample_state_is_deterministic_and_adjustable():
    assert sample_race_state() == sample_race_state()
    leader = sample_race_state(player_position=1)
    assert leader.car_ahead is None and leader.player.gap_to_ahead_ms is None
    assert sample_race_state(player_position=20).car_behind is None
    with pytest.raises(ValueError):
        sample_race_state(player_position=21)


def test_fake_game_events_tell_a_race_in_order():
    events = list(fake_game_events())
    assert events[0].type is GameEventType.SESSION_STARTED
    assert events[-1].type is GameEventType.SESSION_ENDED
    assert [e.timestamp for e in events] == sorted(e.timestamp for e in events)
    presses = [e.data["pressed"] for e in events if e.type is GameEventType.UDP_ACTION]
    assert presses == [True, False]


def test_fake_engineer_events_cover_every_priority():
    events = list(fake_engineer_events())
    assert {e.priority for e in events} == set(Priority)
    keys = [e.dedupe_key for e in events]
    assert len(keys) > len(set(keys))  # one repeat, to exercise deduplication


def test_sample_lap_trace_is_coherent():
    from muretto.core.testing import sample_lap_trace

    trace = sample_lap_trace()
    assert len(trace) == 201 and trace.distance_m[-1] == 1000.0
    assert trace.complete
    assert all(b > a for a, b in zip(trace.time_s, trace.time_s[1:], strict=False))
    assert min(trace.speed_kph) == 120.0
    assert trace.context.lap_time_ms == round(trace.time_s[-1] * 1000)


def test_sample_lap_trace_braking_later_is_faster():
    from muretto.core.testing import sample_lap_trace

    assert sample_lap_trace() == sample_lap_trace()
    early = sample_lap_trace(brake_at_m=380.0)
    assert early.time_s[-1] > sample_lap_trace().time_s[-1]


def test_sample_coach_summary_puts_the_costliest_first():
    from muretto.core.testing import sample_coach_summary

    summary = sample_coach_summary()
    losses = [f.loss_s for f in summary.findings]
    assert losses == sorted(losses, reverse=True)
    assert summary.findings[1].cause is None
    assert len(summary.text) < 400 * 4  # about 400 tokens at most
