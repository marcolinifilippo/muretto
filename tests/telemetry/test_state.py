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
# Packets the state builder does not read: they are for the lap traces.
NOT_FOR_STATE = (p.PacketMotion, p.PacketMotionEx, p.PacketCarSetups, p.PacketTimeTrial)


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
    assert final.timestamp == 1000.0 + 8853  # one per parsed packet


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
    # Keep the events of interest out of it: lose half of everything else. The draw
    # runs over the packets the state reads, so packets it ignores don't move it.
    kept = [
        x
        for x in race_only(sample_packets)
        if not isinstance(x, NOT_FOR_STATE) and rng.random() < 0.5
    ]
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


# ------------------------------------------------- sessions, flashback, restart


def test_packets_of_a_session_already_left_are_dropped(sample_packets, final):
    builder = StateBuilder()
    build(sample_packets, builder)
    race_uid = sample_packets[-1].header.session_uid
    old = [x for x in sample_packets if x.header.session_uid not in (0, race_uid)]
    assert old
    assert not any(builder.feed(packet, 5.0) for packet in old)
    assert builder.stale_packets == len(old)
    assert builder.session_uid == race_uid
    assert builder.snapshot() == final


def stints_of_everyone(state):
    return {
        car.driver_name: [(s.compound_visual, s.start_lap, s.end_lap) for s in car.stints]
        for car in state.cars
    }


@pytest.mark.parametrize(
    ("from_lap", "back_to_lap"),
    [
        (4, 3),  # an ordinary flashback
        (7, 5),  # back to before the pit stop
        (7, 6),  # back into the lap of the stop
        (6, 6),  # a few seconds back within the same lap
        (8, 1),  # all the way to the start
    ],
)
def test_flashback_then_driving_on_gives_the_same_race(
    sample_packets, final, from_lap, back_to_lap
):
    """Drive to ``from_lap``, jump back to ``back_to_lap``, drive to the end again."""
    packets = race_only(sample_packets)
    laps = [
        (i, x.cars[PLAYER].current_lap_num)
        for i, x in enumerate(packets)
        if isinstance(x, p.PacketLapData)
    ]
    reached = [i for i, lap in laps if lap == from_lap][-1]
    back = [i for i, lap in laps if lap == back_to_lap][3]
    assert packets[back].header.session_time_s < packets[reached].header.session_time_s - 1
    state = build(packets[: reached + 1] + packets[back:])
    assert [lap.lap_time_ms for lap in state.lap_history] == LAP_TIMES
    assert [lap.position for lap in state.lap_history] == [
        lap.position for lap in final.lap_history
    ]
    assert stints_of_everyone(state) == stints_of_everyone(final)
    assert state.player == final.player


def test_right_after_a_flashback_the_undone_laps_are_gone(sample_packets):
    packets = race_only(sample_packets)
    lap_packets = [(i, x) for i, x in enumerate(packets) if isinstance(x, p.PacketLapData)]
    back = next(i for i, x in lap_packets if x.cars[PLAYER].current_lap_num == 5)
    builder = StateBuilder()
    build(packets, builder)
    # Enough packets after the jump for every kind to have arrived again.
    state = build(packets[back : back + 120], builder)
    assert state.player.current_lap == 5
    assert [lap.lap for lap in state.lap_history] == [1, 2, 3, 4]
    assert [(s.compound_visual, s.end_lap) for s in state.player.stints] == [
        (VisualCompound.SOFT, None)
    ]
    assert state.player.pit_stops == 0


def test_restart_forgets_the_session_but_not_which_one(sample_packets):
    builder = StateBuilder()
    build(sample_packets, builder)
    uid = builder.session_uid
    builder.restart()
    assert builder.snapshot() is None
    assert builder.session_uid == uid
    state = build(race_only(sample_packets)[:200], builder)
    assert state.player.current_lap == 1
    assert state.lap_history == ()


def test_session_info_is_available_before_the_full_state(sample_packets):
    builder = StateBuilder()
    assert builder.session_info() is None
    builder.feed(next(x for x in sample_packets if isinstance(x, p.PacketSession)), 1.0)
    assert builder.snapshot() is None
    info = builder.session_info()
    assert info.session_type is SessionType.PRACTICE
    assert info.flag is None  # no car status yet


# ----------------------------------------------------------------- tyre stints


def stint_log(tracker):
    return [(s.compound_visual, s.start_lap, s.end_lap) for s in tracker.stints]


SOFT, MEDIUM, HARD = VisualCompound.SOFT, VisualCompound.MEDIUM, VisualCompound.HARD


def test_stint_changes_after_and_before_the_line():
    from muretto.telemetry.state import _StintTracker

    tracker = _StintTracker()
    tracker.update(SOFT, None, 0, lap=1, lap_distance_m=100, track_length_m=5000)
    tracker.update(SOFT, None, 9, lap=10, lap_distance_m=4000, track_length_m=5000)
    # Pit box after the line: the new tyres go on at the start of lap 11.
    tracker.update(MEDIUM, None, 0, lap=11, lap_distance_m=80, track_length_m=5000)
    assert stint_log(tracker) == [(SOFT, 1, 10), (MEDIUM, 11, None)]
    # Pit box before the line: fitted at the end of lap 20, they start with lap 21.
    tracker.update(HARD, None, 0, lap=20, lap_distance_m=4900, track_length_m=5000)
    assert stint_log(tracker) == [(SOFT, 1, 10), (MEDIUM, 11, 20), (HARD, 21, None)]
    # A new set of the same compound shows as the age going down.
    tracker.update(HARD, None, 9, lap=30, lap_distance_m=2000, track_length_m=5000)
    tracker.update(HARD, None, 0, lap=31, lap_distance_m=80, track_length_m=5000)
    assert stint_log(tracker)[-2:] == [(HARD, 21, 30), (HARD, 31, None)]


def test_tyres_swapped_before_completing_a_lap_are_not_a_stint():
    from muretto.telemetry.state import _StintTracker

    tracker = _StintTracker()
    tracker.update(SOFT, None, 0, lap=1, lap_distance_m=-50, track_length_m=5000)
    tracker.update(MEDIUM, None, 0, lap=1, lap_distance_m=-50, track_length_m=5000)
    assert stint_log(tracker) == [(MEDIUM, 1, None)]


def test_used_tyres_and_missing_data():
    from muretto.telemetry.state import _StintTracker

    tracker = _StintTracker()
    tracker.update(None, None, 0, lap=3, lap_distance_m=0, track_length_m=5000)
    assert tracker.stints == []  # no tyre data: nothing to follow
    # A used set in qualifying: it started before lap 1, so the start is unknown.
    tracker.update(SOFT, None, 4, lap=1, lap_distance_m=0, track_length_m=5000)
    assert stint_log(tracker) == [(SOFT, None, None)]


# ------------------------------------------------------------------- tyre damage and sets


def test_tyre_damage_comes_from_the_car_damage_packet(final):
    damage = final.player.tyre_damage_pct
    assert damage is not None
    assert (damage.front_left, damage.front_right) == (16, 7)  # game order: rear left first
    assert (damage.rear_left, damage.rear_right) == (8, 5)
    # The game sends damage for every car, not only the player.
    assert all(car.tyre_damage_pct is not None for car in final.cars)


def test_the_game_tyre_damage_follows_the_wear_in_the_real_session(sample_packets):
    """What the recording shows: on a clean race the two are the same number.

    A rule that reads ``tyre_damage_pct`` as "punctured" must not fire on the wear.
    """
    damages = [pk for pk in sample_packets if isinstance(pk, p.PacketCarDamage)]
    for packet in damages:
        car = packet.cars[PLAYER]
        assert tuple(round(x) for x in car.tyres_wear_pct) == tuple(car.tyres_damage_pct)


def test_the_player_has_no_tyre_sets_until_the_game_sends_them(final):
    # The game sends the sets of one car at a time; this short sample has none of the player's.
    assert final.player.tyre_sets is None
    assert all(car.tyre_sets is None for car in final.cars)


def test_tyre_sets_of_the_player(sample_packets):
    real = [pk for pk in sample_packets if isinstance(pk, p.PacketTyreSets)][-1]
    mine = replace(real, car_index=PLAYER)  # a real packet, addressed to the player
    others = replace(real, car_index=3)
    builder = StateBuilder()
    for number, packet in enumerate([*sample_packets, mine, others]):
        builder.feed(packet, 1000.0 + number)
    state = builder.snapshot()
    sets = state.player.tyre_sets
    assert sets is not None and len(sets) == 20
    fitted = [one for one in sets if one.fitted]
    assert len(fitted) == 1
    assert (fitted[0].compound_visual, fitted[0].compound_actual) == (
        VisualCompound.SOFT,
        ActualCompound.C4,
    )
    assert (fitted[0].wear_pct, fitted[0].life_left_laps, fitted[0].usable_laps) == (24, 8, 12)
    assert sum(one.available for one in sets) == 13
    wet = [one for one in sets if one.compound_actual is ActualCompound.WET]
    assert len(wet) == 3 and all(one.wear_pct == 0 for one in wet)
    # Only the player's own sets are published.
    assert state.cars[3].tyre_sets is None


def test_every_car_has_its_lap_history(final):
    """The history of any car (not only the player's) reaches the state: times, sectors,
    validity and the best of each sector."""
    mine = final.player
    assert [lap.lap_time_ms for lap in mine.laps] == LAP_TIMES
    first = mine.laps[0]
    assert first.lap == 1 and first.sector_times_ms == (32245, 37853, 25378)
    assert first.valid is not None and len(first.sectors_valid) == 3
    assert len(mine.best_sectors_ms) == 3 and all(mine.best_sectors_ms)
    # No sector of a lap is better than the session best.
    for index, best in enumerate(mine.best_sectors_ms):
        assert best <= min(t for lap in mine.laps if (t := lap.sector_times_ms[index]))
    others = [car for car in final.cars if not car.is_player and car.laps]
    assert others, "the other cars have a history too"
    assert all(lap.lap_time_ms for car in others for lap in car.laps)


def _session_info_after(packets, packet):
    builder = StateBuilder()
    builder.feed(packet, 1000.0)
    return builder.session_info()


def test_the_game_pit_window_reaches_the_session(sample_packets):
    # In the Session packets of the real race the window is 0 (none) until the race is on.
    sessions = [pk for pk in sample_packets if isinstance(pk, p.PacketSession)]
    some = sessions[-1]
    windowed = replace(
        some, pit_window_ideal_lap=6, pit_window_latest_lap=12, pit_rejoin_position=9
    )
    info = _session_info_after(sample_packets, windowed)
    assert (info.pit_window_ideal_lap, info.pit_window_latest_lap) == (6, 12)
    assert info.pit_rejoin_position == 9
    none = replace(some, pit_window_ideal_lap=0, pit_window_latest_lap=0, pit_rejoin_position=0)
    info = _session_info_after(sample_packets, none)
    assert info.pit_window_ideal_lap is None and info.pit_rejoin_position is None


def test_sets_recommended_by_the_game_for_this_session_are_marked(sample_packets):
    real = [pk for pk in sample_packets if isinstance(pk, p.PacketTyreSets)][-1]
    race_code = [pk for pk in sample_packets if isinstance(pk, p.PacketSession)][-1].session_type
    marked = tuple(replace(one, recommended_session=race_code) for one in real.sets[:2]) + tuple(
        replace(one, recommended_session=0) for one in real.sets[2:]
    )
    mine = replace(real, car_index=PLAYER, sets=marked)
    builder = StateBuilder()
    for number, packet in enumerate([*sample_packets, mine]):
        builder.feed(packet, 1000.0 + number)
    sets = builder.snapshot().player.tyre_sets
    assert [one.recommended for one in sets][:2] == [True, True]
    assert not any(one.recommended for one in sets[2:])


def test_every_car_has_its_place_on_the_track(final, sample_packets):
    motion = [x for x in race_only(sample_packets) if isinstance(x, p.PacketMotion)][-1]
    for car in final.cars:
        world = motion.cars[car.index]
        assert (car.world_x_m, car.world_z_m) == (
            world.world_position_x_m,
            world.world_position_z_m,
        )
    assert final.player.world_x_m is not None


def test_without_motion_the_place_is_unknown(sample_packets):
    packets = [x for x in race_only(sample_packets) if not isinstance(x, p.PacketMotion)]
    state = build(packets)
    assert state is not None
    assert all(car.world_x_m is None and car.world_z_m is None for car in state.cars)
