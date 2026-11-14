import random
from dataclasses import replace

import pytest

from muretto.core.types import (
    ActualCompound,
    ErsMode,
    Flag,
    PitStatus,
    RaceState,
    ResultStatus,
    SafetyCarStatus,
    SessionType,
    VisualCompound,
    Weather,
)
from muretto.telemetry import packets as p
from muretto.telemetry.state import StateBuilder

PLAYER = 19  # Leclerc, see data/README.md
LAP_TIMES = [95478, 92245, 92934, 93244, 92422, 117185, 91844]


@pytest.fixture(scope="module")
def sample_packets(sample_datagrams):
    parser = p.Parser()
    return [packet for data in sample_datagrams if (packet := parser.parse(data))]


def build(packets, builder: StateBuilder | None = None) -> RaceState | None:
    builder = builder or StateBuilder()
    for number, packet in enumerate(packets):
        builder.feed(packet, 1000.0 + number)
    return builder.snapshot()


def race_only(packets):
    uid = packets[-1].header.session_uid
    return [packet for packet in packets if packet.header.session_uid == uid]


@pytest.fixture(scope="module")
def final(sample_packets) -> RaceState:
    state = build(sample_packets)
    assert state is not None
    return state


# ------------------------------------------------------------- the real session


def test_session(final):
    session = final.session
    assert session.session_type is SessionType.RACE
    assert (session.track_id, session.track_name, session.track_length_m) == (
        7,
        "Silverstone",
        5890.0,
    )
    assert session.total_laps == 13
    assert session.weather_now is Weather.CLEAR
    assert (session.track_temp_c, session.air_temp_c) == (35.0, 24.0)
    assert session.safety_car is SafetyCarStatus.NONE
    assert session.flag in (Flag.NONE, Flag.GREEN)
    assert session.pit_speed_limit_kph == 60.0
    assert session.is_online is False
    assert session.packet_format == 2025
    assert [sample.minutes_ahead for sample in session.forecast] == [0, 5, 10, 15, 30]
    assert all(sample.weather is Weather.CLEAR for sample in session.forecast)
    assert final.timestamp == 1000.0 + 8789


def test_player(final):
    player = final.player
    assert player.is_player and player.index == PLAYER
    assert (player.driver_name, player.team, player.is_ai) == ("LECLERC", "Ferrari", False)
    assert player.position == 7
    assert player.grid_position == 2  # the game says 1: it counts from 0
    assert player.current_lap == 8
    assert player.sector == 1
    assert player.result_status is ResultStatus.ACTIVE
    assert player.last_lap_ms == 91844
    assert player.best_lap_ms == 91844
    assert player.sector_times_ms == ()
    assert 0 < player.gap_to_ahead_ms < player.gap_to_leader_ms
    assert (player.compound_visual, player.compound_actual) == (
        VisualCompound.MEDIUM,
        ActualCompound.C3,
    )
    assert player.tyre_age_laps == 2
    assert player.wear_pct.max == player.wear_pct.front_left  # Silverstone eats the front left
    assert 10 < player.wear_pct.front_left < 20
    assert player.pit_status is PitStatus.NONE
    assert player.pit_stops == 1
    assert 15 < player.fuel_kg < 16
    assert 2 < player.fuel_remaining_laps < 2.5
    assert 0 <= player.ers_store_pct <= 100
    assert player.ers_mode is ErsMode.HOTLAP
    assert player.front_right_wing_damage_pct == 1.0
    assert player.penalties_s == 0
    assert player.speed_kph > 200 and player.gear >= 6


def test_player_stints(final):
    soft, medium = final.player.stints
    assert (soft.compound_visual, soft.start_lap, soft.end_lap, soft.laps) == (
        VisualCompound.SOFT,
        1,
        5,
        5,
    )
    assert (medium.compound_visual, medium.start_lap, medium.end_lap) == (
        VisualCompound.MEDIUM,
        6,
        None,
    )
    # The age the game reports is the lap count since the stint began.
    assert final.player.tyre_age_laps == final.player.current_lap - medium.start_lap


def test_lap_history(final):
    laps = final.lap_history
    assert [lap.lap for lap in laps] == [1, 2, 3, 4, 5, 6, 7]
    assert [lap.lap_time_ms for lap in laps] == LAP_TIMES
    assert laps[0].sector_times_ms == (32245, 37853, 25378)
    assert [lap.compound_visual for lap in laps] == [VisualCompound.SOFT] * 5 + [
        VisualCompound.MEDIUM
    ] * 2
    # Position as the line is crossed (lap 5 ends in the pit lane, losing a place).
    assert [lap.position for lap in laps] == [2, 2, 3, 3, 3, 20, 10]
    wear = [lap.wear_pct.front_left for lap in laps]
    assert wear[:5] == sorted(wear[:5]) and wear[4] > 50  # grows until the stop
    assert wear[5] < 10  # fresh tyres
    fuel = [lap.fuel_kg for lap in laps]
    assert fuel == sorted(fuel, reverse=True)


def test_cars(final):
    assert len(final.cars) == 20  # the two empty slots are left out
    assert [car.position for car in final.cars] == list(range(1, 21))
    assert final.player in final.cars
    assert sum(car.is_player for car in final.cars) == 1
    leader = final.cars[0]
    assert (leader.driver_name, leader.team, leader.is_ai) == ("NORRIS", "McLaren", True)
    assert leader.grid_position == 1
    assert (leader.gap_to_leader_ms, leader.gap_to_ahead_ms) == (0, None)
    assert sorted(car.grid_position for car in final.cars) == list(range(1, 21))
    assert final.car_ahead.position == 6
    assert final.car_behind.position == 8
    tsunoda = next(car for car in final.cars if car.driver_name == "TSUNODA")
    assert tsunoda.result_status is ResultStatus.RETIRED
    assert tsunoda.team == "Red Bull Racing"
    # Opponents have car data offline, but never the driving inputs.
    assert all(car.speed_kph is None and car.gear is None for car in final.cars[:6])
    assert all(car.wear_pct is not None and car.fuel_kg is not None for car in final.cars)
    assert all(car.best_lap_ms for car in final.cars)


def test_opponent_stints_follow_their_stops(final):
    for car in final.cars:
        if car.result_status is not ResultStatus.ACTIVE:
            continue
        assert car.stints[0].start_lap == 1
        assert car.stints[-1].end_lap is None
        for earlier, later in zip(car.stints, car.stints[1:], strict=False):
            assert later.start_lap == earlier.end_lap + 1
        assert car.tyre_age_laps == car.current_lap - car.stints[-1].start_lap
    assert max(len(car.stints) for car in final.cars) == 2


def test_qualifying_has_no_gaps_grid_or_lap_count(sample_packets):
    qualifying = [p_ for p_ in sample_packets if p_.header.session_uid != 0]
    race_uid = sample_packets[-1].header.session_uid
    state = build([p_ for p_ in qualifying if p_.header.session_uid != race_uid])
    assert state.session.session_type is SessionType.QUALIFYING
    assert state.session.weather_now is Weather.LIGHT_CLOUD
    assert state.session.total_laps is None
    assert state.player.best_lap_ms == 89905
    assert all(car.gap_to_leader_ms is None and car.gap_to_ahead_ms is None for car in state.cars)
    assert all(car.grid_position is None for car in state.cars)
    # Only this session's forecast, not the race that follows.
    assert state.session.forecast
    assert all(sample.minutes_ahead <= 30 for sample in state.session.forecast)


# ------------------------------------------------------------------ robustness


def test_nothing_to_describe_gives_none(sample_packets):
    builder = StateBuilder()
    assert builder.snapshot() is None
    builder.feed(next(x for x in sample_packets if isinstance(x, p.PacketSession)), 1.0)
    assert builder.snapshot() is None  # no lap data yet


def test_a_new_session_starts_clean(sample_packets):
    builder = StateBuilder()
    race_uid = sample_packets[-1].header.session_uid
    states = []
    for number, packet in enumerate(sample_packets):
        builder.feed(packet, float(number))
        if packet.header.session_uid == race_uid and isinstance(packet, p.PacketLapData):
            states.append(builder.snapshot())
            if len(states) == 3:
                break
    first = next(state for state in states if state is not None)
    assert first.session.session_type is SessionType.RACE
    assert first.lap_history == ()  # the qualifying lap is not carried over
    assert first.player.current_lap == 1
    assert first.player.pit_stops == 0


def test_packets_between_sessions_are_ignored(sample_packets):
    state_before = build(sample_packets)
    builder = StateBuilder()
    stray = [x for x in sample_packets if x.header.session_uid == 0]
    assert stray  # the real sample has some
    build(sample_packets, builder)
    for packet in stray:
        builder.feed(packet, 99999.0)
    assert builder.snapshot() == state_before


def test_spectating_gives_none(sample_packets):
    builder = StateBuilder()
    build(sample_packets, builder)
    session = [x for x in sample_packets if isinstance(x, p.PacketSession)][-1]
    builder.feed(replace(session, is_spectating=1), 1.0)
    assert builder.snapshot() is None


def test_no_player_car_gives_none(sample_packets):
    packets = [
        replace(x, header=replace(x.header, player_car_index=p.NO_CAR))
        for x in race_only(sample_packets)
    ]
    assert build(packets) is None


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_heavy_packet_loss_still_gives_the_same_race(sample_packets, final, seed):
    rng = random.Random(seed)
    # Keep the events of interest out of it: lose half of everything else.
    kept = [x for x in race_only(sample_packets) if rng.random() < 0.5]
    state = build(kept)
    assert state is not None
    assert [lap.lap_time_ms for lap in state.lap_history] == LAP_TIMES
    assert [(s.compound_visual, s.start_lap, s.end_lap) for s in state.player.stints] == [
        (s.compound_visual, s.start_lap, s.end_lap) for s in final.player.stints
    ]
    assert state.player.pit_stops == 1
    assert len(state.cars) == 20


def test_started_in_the_middle_of_the_race(sample_packets):
    """muretto launched during lap 7: earlier laps and stints come from the game."""
    packets = race_only(sample_packets)
    start = next(
        i
        for i, x in enumerate(packets)
        if isinstance(x, p.PacketLapData) and x.cars[PLAYER].current_lap_num == 7
    )
    state = build(packets[start:])
    assert [lap.lap_time_ms for lap in state.lap_history] == LAP_TIMES
    assert state.lap_history[0].sector_times_ms == (32245, 37853, 25378)
    assert state.lap_history[0].wear_pct is None  # not seen, not invented
    assert state.lap_history[0].fuel_kg is None
    assert state.lap_history[-1].wear_pct is not None  # lap 7 was seen
    assert [(s.compound_visual, s.start_lap, s.end_lap) for s in state.player.stints] == [
        (VisualCompound.SOFT, 1, 5),
        (VisualCompound.MEDIUM, 6, None),
    ]


def test_restricted_telemetry_hides_car_data(sample_packets):
    """Online, a driver may keep their car data private."""
    builder = StateBuilder()
    build(sample_packets, builder)
    participants = [x for x in sample_packets if isinstance(x, p.PacketParticipants)][-1]
    hidden = tuple(
        replace(one, your_telemetry=0) if index == 15 else one
        for index, one in enumerate(participants.participants)
    )
    builder.feed(replace(participants, participants=hidden), 1.0)
    state = builder.snapshot()
    norris = next(car for car in state.cars if car.driver_name == "NORRIS")
    assert norris.position == 1  # timing stays public
    assert norris.pit_stops == 1
    for value in (
        norris.fuel_kg,
        norris.wear_pct,
        norris.ers_store_pct,
        norris.surface_temp_c,
        norris.engine_damage_pct,
        norris.compound_visual,
    ):
        assert value is None
    # Tyre age falls back to the laps since the last stop that was seen.
    assert norris.tyre_age_laps == norris.current_lap - norris.stints[-1].start_lap
    # The player's own data is never hidden, whatever the flag says.
    assert state.player.fuel_kg is not None


def test_going_back_a_lap_forgets_the_undone_laps(sample_packets):
    builder = StateBuilder()
    packets = race_only(sample_packets)
    build(packets, builder)
    lap_packets = [x for x in packets if isinstance(x, p.PacketLapData)]
    earlier = next(x for x in lap_packets if x.cars[PLAYER].current_lap_num == 4)
    builder.feed(earlier, 1.0)
    assert sorted(builder._laps) == [1, 2, 3]
