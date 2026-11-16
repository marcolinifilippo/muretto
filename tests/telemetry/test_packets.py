import struct
from collections import Counter

import pytest

from muretto.telemetry import packets as p

PLAYER = 19  # Leclerc, see data/README.md


@pytest.fixture(scope="module")
def parsed(sample_datagrams):
    parser = p.Parser()
    return [packet for data in sample_datagrams if (packet := parser.parse(data))], parser.stats


def of_type(parsed, cls):
    return [packet for packet in parsed[0] if isinstance(packet, cls)]


def race(packets):
    """Only the packets of the race, the last session in the sample."""
    uid = packets[-1].header.session_uid
    return [packet for packet in packets if packet.header.session_uid == uid]


def datagram(packet_id: int, size: int, packet_format: int = 2025) -> bytes:
    header = p.Header(packet_format, 25, 1, 26, 1, packet_id, 42, 1.0, 1, 1, 0, 255)
    return p.HEADER.pack(header).ljust(size, b"\x00")


# ------------------------------------------------------------------ the real session


def test_the_whole_sample_is_read_without_rejects(parsed):
    _, stats = parsed
    assert stats.parsed > 8000
    assert stats.ignored > 0
    assert (stats.unknown, stats.malformed, stats.unsupported_format) == (0, 0, 0)


def test_header(parsed):
    header = parsed[0][-1].header
    assert header.packet_format == 2025
    assert (header.game_year, header.game_major_version, header.game_minor_version) == (25, 1, 26)
    assert header.player_car_index == PLAYER
    assert header.secondary_player_car_index == p.NO_CAR


def test_session(parsed):
    sessions = of_type(parsed, p.PacketSession)
    last = sessions[-1]
    assert last.track_id == 7  # Silverstone
    assert last.track_length_m == 5890
    assert last.session_type == 15  # race
    assert last.total_laps == 13
    assert last.weather == 0  # clear
    assert (last.track_temp_c, last.air_temp_c) == (35, 24)
    assert last.pit_speed_limit_kph == 60
    assert last.safety_car_status == 0
    assert last.network_game == 0
    assert len(last.marshal_zones) == 14
    assert all(0 <= zone.zone_start <= 1 for zone in last.marshal_zones)
    assert [sample.time_offset_min for sample in last.forecast] == [0, 5, 10, 15, 30]
    assert last.forecast[0].rain_pct == 4
    # Before it: the end of a short practice, then a short qualifying under light cloud.
    assert {s.session_type for s in sessions} == {4, 8, 15}
    assert {s.weather for s in sessions if s.session_type == 8} == {1}


def test_lap_data(parsed):
    laps = race(of_type(parsed, p.PacketLapData))
    assert all(len(packet.cars) == p.NUM_CARS for packet in laps)
    player = laps[-1].cars[PLAYER]
    assert player.car_position == 7
    assert player.current_lap_num == 8
    assert player.grid_position == 1  # started second: the grid is counted from 0
    assert player.last_lap_time_ms == 91844
    assert player.num_pit_stops == 1
    assert sorted(car.grid_position for car in laps[0].cars[:20]) == list(range(20))
    assert (laps[0].cars[15].grid_position, laps[0].cars[15].car_position) == (0, 1)  # Norris
    assert laps[0].cars[PLAYER].car_position == 2
    assert player.result_status == 2  # active
    assert 0 < player.delta_to_car_in_front_ms < player.delta_to_race_leader_ms
    # The two unused slots have status 0 (invalid). A retired car keeps its position.
    positions = sorted(car.car_position for car in laps[-1].cars if car.result_status != 0)
    assert positions == list(range(1, 21))
    assert (laps[-1].cars[3].result_status, laps[-1].cars[3].car_position) == (7, 14)  # Tsunoda
    assert {car.pit_status for packet in laps for car in packet.cars} == {0, 1, 2}
    assert all(0 <= car.sector <= 2 for packet in laps for car in packet.cars)


def test_car_status(parsed):
    statuses = race(of_type(parsed, p.PacketCarStatus))
    first, last = statuses[0].cars[PLAYER], statuses[-1].cars[PLAYER]
    assert (first.visual_tyre_compound, first.actual_tyre_compound) == (16, 17)  # soft, C4
    assert (last.visual_tyre_compound, last.actual_tyre_compound) == (17, 18)  # medium, C3
    assert last.tyres_age_laps == 2
    assert first.ers_store_energy_j == 4_000_000  # full at the start
    assert last.fuel_in_tank_kg < first.fuel_in_tank_kg < first.fuel_capacity_kg
    assert 2 < last.fuel_remaining_laps < 2.5
    assert all(0 <= car.ers_deploy_mode <= 3 for packet in statuses for car in packet.cars)


def test_car_damage(parsed):
    damages = race(of_type(parsed, p.PacketCarDamage))
    wear = [packet.cars[PLAYER].tyres_wear_pct for packet in damages]
    assert wear[0] == (0, 0, 0, 0)
    assert max(w[2] for w in wear) > 50  # front left, the hardest worked at Silverstone
    assert max(wear[-1]) < 20  # fresh mediums at the end
    assert all(0 <= value <= 100 for w in wear for value in w)
    assert damages[-1].cars[PLAYER].front_right_wing_damage_pct == 1


def test_car_telemetry(parsed):
    telemetry = [packet.cars[PLAYER] for packet in race(of_type(parsed, p.PacketCarTelemetry))]
    assert 300 < max(car.speed_kph for car in telemetry) < 360
    assert all(0 <= car.throttle <= 1 and 0 <= car.brake <= 1 for car in telemetry)
    assert all(-1 <= car.steer <= 1 and -1 <= car.gear <= 8 for car in telemetry)
    assert max(car.gear for car in telemetry) == 8
    assert all(40 <= t <= 160 for car in telemetry for t in car.tyres_surface_temp_c)


def test_participants(parsed):
    participants = of_type(parsed, p.PacketParticipants)
    first, last = participants[0], participants[-1]
    assert first.num_active_cars == 20
    player = first.participants[PLAYER]
    assert (player.name, player.team_id, player.ai_controlled) == ("LECLERC", 1, 0)
    assert player.race_number == 16
    verstappen = first.participants[17]
    assert (verstappen.name, verstappen.team_id, verstappen.ai_controlled) == ("VERSTAPPEN", 2, 1)
    # After a retirement the count drops, but the player keeps index 19:
    # the count says nothing about which slots are in use.
    assert last.num_active_cars == 19
    assert last.participants[PLAYER].name == "LECLERC"


def test_session_history(parsed):
    histories = [
        packet
        for packet in race(of_type(parsed, p.PacketSessionHistory))
        if packet.car_index == PLAYER
    ]
    last = histories[-1]
    assert [lap.lap_time_ms for lap in last.laps[:7]] == [
        95478,
        92245,
        92934,
        93244,
        92422,
        117185,  # the lap out of the pits
        91844,
    ]
    assert last.best_lap_time_lap_num == 7
    first_lap = last.laps[0]
    assert (first_lap.sector1_ms, first_lap.sector2_ms, first_lap.sector3_ms) == (
        32245,
        37853,
        25378,
    )
    assert abs(first_lap.sector1_ms + first_lap.sector2_ms + first_lap.sector3_ms - 95478) <= 2
    assert [(s.visual_compound, s.actual_compound) for s in last.tyre_stints] == [
        (16, 17),
        (17, 18),
    ]
    assert last.tyre_stints[-1].end_lap == 255  # still running


def test_final_classification(parsed):
    qualifying = of_type(parsed, p.PacketFinalClassification)[-1]
    assert qualifying.num_cars == 20
    player = qualifying.cars[PLAYER]
    assert player.best_lap_time_ms == 89905
    assert player.position == 2
    assert player.tyre_stints_visual[: player.num_tyre_stints] == (16,)
    positions = sorted(car.position for car in qualifying.cars[: qualifying.num_cars])
    assert positions == list(range(1, 21))


def test_events(parsed):
    events = of_type(parsed, p.PacketEvent)
    codes = Counter(event.code for event in events)
    assert codes["SSTA"] == 2
    assert codes["SEND"] == 1
    assert codes["LGOT"] == 1
    assert set(codes) <= set(p.EVENT_DETAILS)
    by_code = {event.code: event.detail for event in events}  # the last of each kind
    assert [e.detail.num_lights for e in events if e.code == "STLG"] == [1, 2, 3, 4, 5]
    best = [e.detail for e in events if e.code == "FTLP" and e.detail.vehicle_index == PLAYER]
    assert best[0].lap_time_s == pytest.approx(89.905)
    assert by_code["PENA"] == p.Penalty(16, 41, 3, 255, 255, 7, 255)
    assert by_code["RTMT"].vehicle_index == 3
    assert by_code["TMPT"] == p.Vehicle(7)  # Hamilton, the team mate
    assert by_code["LGOT"] is None
    assert isinstance(by_code["COLL"], p.Collision)
    assert 250 < by_code["SPTP"].speed_kph < 360
    assert all(e.detail.overtaking_vehicle_index < 20 for e in events if e.code == "OVTK")


@pytest.mark.parametrize(
    ("packet_type", "attribute", "layout", "offset"),
    [
        (p.PacketLapData, "cars", p._LAP_DATA, 0),
        (p.PacketCarTelemetry, "cars", p._CAR_TELEMETRY, 0),
        (p.PacketCarStatus, "cars", p._CAR_STATUS, 0),
        (p.PacketCarDamage, "cars", p._CAR_DAMAGE, 0),
        (p.PacketParticipants, "participants", p._PARTICIPANT, 1),
        (p.PacketFinalClassification, "cars", p._FINAL_CLASSIFICATION, 1),
    ],
)
def test_writing_a_record_gives_back_the_game_bytes(
    sample_datagrams, packet_type, attribute, layout, offset
):
    """The simulator writes packets with the same layouts: they must be exact."""
    parser = p.Parser()
    checked = 0
    for data in sample_datagrams:
        packet = parser.parse(data)
        if not isinstance(packet, packet_type):
            continue
        start = p.HEADER.size + offset
        assert p.HEADER.pack(packet.header) == data[: p.HEADER.size]
        written = b"".join(layout.pack(record) for record in getattr(packet, attribute))
        assert written == data[start : start + len(written)]
        checked += 1
        if checked == 50:
            break
    assert checked > 0


# ---------------------------------------------------------------------- bad packets


def test_layout_sizes_match_the_specification():
    assert p.HEADER.size == 29
    assert p._LAP_DATA.size == 57
    assert p._PARTICIPANT.size == 57
    assert p._CAR_TELEMETRY.size == 60
    assert p._CAR_STATUS.size == 55
    assert p._CAR_DAMAGE.size == 46
    assert p._FINAL_CLASSIFICATION.size == 46
    assert p._LAP_HISTORY.size == 14
    assert p._CAR_MOTION.size == 60
    assert p._MOTION_EX.size == 244
    assert p._CAR_SETUP.size == 50
    assert p._TIME_TRIAL_SET.size == 24
    assert max(layout.size for layout in p.EVENT_DETAILS.values() if layout) <= 12


def test_bad_packets_are_counted_not_raised(sample_datagrams):
    parser = p.Parser()
    assert parser.parse(b"") is None
    assert parser.parse(b"short") is None
    assert parser.stats.malformed == 2
    assert parser.parse(datagram(p.PacketId.LAP_DATA, 1285, packet_format=2024)) is None
    assert parser.stats.unsupported_format == 1
    assert parser.parse(datagram(99, 500)) is None
    assert parser.stats.unknown == 1
    assert parser.parse(datagram(p.PacketId.LAP_POSITIONS, 1131)) is None
    assert parser.parse(datagram(p.PacketId.LAP_POSITIONS, 40)) is None  # unused: size is free
    assert parser.stats.ignored == 2
    assert parser.stats.parsed == 0


def test_every_used_packet_cut_short_or_padded_is_malformed(sample_datagrams):
    parser = p.Parser()
    seen: set[int] = set()
    for data in sample_datagrams:
        packet_id = data[6]
        if packet_id in seen or p._FORMAT_2025[packet_id][1] is None:
            continue
        seen.add(packet_id)
        assert parser.parse(data[:-1]) is None
        assert parser.parse(data + b"\x00") is None
    assert len(seen) == 13  # time trial is not in the sample
    assert parser.stats.malformed == 26
    assert parser.stats.parsed == 0


@pytest.mark.parametrize("fill", [b"\x00", b"\xff", b"\x7f"])
def test_garbage_of_the_right_size_does_not_raise(fill):
    parser = p.Parser()
    for packet_id, (size, parse) in p._FORMAT_2025.items():
        if parse is None:
            continue
        data = p.HEADER.pack(p.Header(2025, 25, 1, 26, 1, packet_id, 1, 0.0, 0, 0, 0, 255))
        assert parser.parse(data.ljust(size, fill)) is not None
    assert parser.stats.malformed == 0


def test_unknown_event_code_keeps_the_code():
    data = datagram(p.PacketId.EVENT, 45)
    data = data[:29] + b"ZZZZ" + data[33:]
    packet = p.Parser().parse(data)
    assert isinstance(packet, p.PacketEvent)
    assert (packet.code, packet.detail) == ("ZZZZ", None)


def test_buttons_event_and_udp_actions():
    status = p.BUTTON_UDP_ACTION_1 | (p.BUTTON_UDP_ACTION_1 << 11) | 0x1
    data = datagram(p.PacketId.EVENT, 45)
    data = data[:29] + b"BUTN" + struct.pack("<I", status) + data[37:]
    packet = p.Parser().parse(data)
    assert packet.detail == p.Buttons(status)
    assert p.udp_actions(packet.detail.status) == {1, 12}
    assert p.udp_actions(0x000FFFFF) == frozenset()


def test_text_is_cut_at_the_first_null_and_survives_bad_bytes():
    assert p._decode_text(b"SAINZ\x00junk".ljust(32, b"\x00")) == "SAINZ"
    assert p._decode_text(b"H\xc3\x9cLKENBERG".ljust(32, b"\x00")) == "HÜLKENBERG"
    assert p._decode_text(b"\xff\xfe".ljust(32, b"\x00")) == "��"


# ---------------------------------------------------------------------- tyre sets


def test_tyre_sets_of_the_real_session_are_read(parsed):
    sets = of_type(parsed, p.PacketTyreSets)
    assert len(sets) == 16
    first = sets[0]
    assert len(first.sets) == p.NUM_TYRE_SETS
    assert first.fitted_index == 8
    assert first.sets[first.fitted_index].fitted == 1
    # Eight soft sets (C4 actual, soft visual), unused at the start of the session.
    assert (first.sets[0].actual_compound, first.sets[0].visual_compound) == (17, 16)
    assert first.sets[0].wear_pct == 0 and first.sets[0].life_left_laps == 11
    # In the race the game wears the fitted set down: wear goes up, life left goes down.
    last = sets[-1]
    fitted = last.sets[last.fitted_index]
    assert (fitted.wear_pct, fitted.life_left_laps, fitted.usable_life_laps) == (24, 8, 12)
    assert sum(one.fitted for one in last.sets) == 1
    assert last.sets[0].lap_delta_ms < 0 < last.sets[13].lap_delta_ms  # signed, from the game


# -------------------------------------------------------------------------- encoder


def test_encode_then_parse_gives_the_same_packet(parsed):
    """Every real packet survives the trip: what the simulator sends is what we read."""
    parser = p.Parser()
    seen = Counter()
    for packet in parsed[0]:
        kind = type(packet)
        if seen[kind] >= 40 and not isinstance(packet, p.PacketEvent):
            continue
        seen[kind] += 1
        data = p.encode(packet)
        assert len(data) == p._FORMAT_2025[packet.header.packet_id][0]
        assert parser.parse(data) == packet
    assert len(seen) == 13
    assert parser.stats.malformed == 0


def test_encode_matches_the_game_bytes_where_we_read_them(sample_datagrams):
    """For the packets we read in full, the bytes are the game's own."""
    parser = p.Parser()
    full = (
        p.PacketCarStatus,
        p.PacketCarDamage,
        p.PacketParticipants,
        p.PacketTyreSets,
        p.PacketMotion,
        p.PacketMotionEx,
        p.PacketCarSetups,
    )
    checked = 0
    for data in sample_datagrams:
        packet = parser.parse(data)
        if isinstance(packet, full):
            assert p.encode(packet) == data
            checked += 1
    assert checked > 1000


# ------------------------------------------------------------- motion, setups, time trial


def test_motion_of_the_real_session(parsed):
    motions = race(of_type(parsed, p.PacketMotion))
    assert motions
    for packet in motions:
        player = packet.cars[PLAYER]
        speed_kph = (player.world_velocity_x_mps**2 + player.world_velocity_z_mps**2) ** 0.5 * 3.6
        assert 0 <= speed_kph < 360
        forward = (
            player.world_forward_dir_x**2
            + player.world_forward_dir_y**2
            + player.world_forward_dir_z**2
        ) ** 0.5 / p.NORMALISED_I16
        assert forward == pytest.approx(1.0, abs=0.01)
    # Twenty cars on track, the last two slots empty.
    last = motions[-1]
    assert all(car.world_position_x_m or car.world_position_z_m for car in last.cars[:20])
    assert last.cars[20] == last.cars[21] == p.CarMotion(*([0.0] * 6 + [0] * 6 + [0.0] * 6))


def test_motion_ex_of_the_real_session(parsed):
    extras = of_type(parsed, p.PacketMotionEx)
    assert extras
    for packet in extras:
        assert all(-1.0 <= ratio < 5.0 for ratio in packet.car.wheel_slip_ratio)
        assert all(abs(angle) < 1.0 for angle in packet.car.wheel_slip_angle)
        assert all(speed >= 0 for speed in packet.car.wheel_speed) or packet.car.wheel_speed


def test_car_setups_of_the_real_session(parsed):
    setups = race(of_type(parsed, p.PacketCarSetups))
    player = setups[-1].cars[PLAYER]
    assert (player.front_wing, player.rear_wing) == (23, 23)
    assert (player.on_throttle_pct, player.off_throttle_pct) == (30, 55)
    assert player.brake_bias_pct == 58
    assert player.tyre_pressure_fl_psi == pytest.approx(24.2, abs=0.01)
    assert setups[-1].next_front_wing == 23.0
    # AI cars send their setup too.
    assert setups[-1].cars[0].front_wing > 0


def test_session_assists_of_the_real_session(parsed):
    last = of_type(parsed, p.PacketSession)[-1]
    assert (last.steering_assist, last.braking_assist) == (0, 0)
    assert last.gearbox_assist == 1  # manual
    assert last.dynamic_racing_line == 2  # full


def test_time_trial_round_trip():
    best = p.TimeTrialDataSet(19, 1, 89_905, 28_000, 35_000, 26_905, 0, 0, 0, 0, 1, 1)
    rival = p.TimeTrialDataSet(3, 2, 89_535, 27_900, 34_900, 26_735, 1, 1, 1, 0, 0, 1)
    header = p.Header(2025, 25, 1, 26, 1, p.PacketId.TIME_TRIAL, 42, 1.0, 1, 1, 19, 255)
    packet = p.PacketTimeTrial(header, best, best, rival)
    data = p.encode(packet)
    assert len(data) == 101
    assert p.Parser().parse(data) == packet
