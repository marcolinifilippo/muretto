"""What the coach's test sample contains. Later tests rely on these facts."""

from itertools import pairwise

from muretto.telemetry import packets as p

PLAYER = 19  # Leclerc
QUALIFYING = 8  # the game's session type number for a one-shot qualifying
RACE = 15
# Flying laps completed inside the qualifying window: car index -> game lap time.
FLYING_LAPS_MS = {19: 89_905, 3: 92_087, 18: 91_387}


def of_type(sample, cls):
    return [(timestamp, packet) for timestamp, packet in sample if isinstance(packet, cls)]


def test_sample_reads_without_rejects(lap_sample):
    kinds = {type(packet) for _, packet in lap_sample}
    assert {p.PacketMotion, p.PacketMotionEx, p.PacketCarSetups, p.PacketLapData} <= kinds
    assert len(lap_sample) == 12_679


def test_qualifying_has_three_full_flying_laps(lap_sample):
    laps = of_type(lap_sample, p.PacketLapData)
    sessions = {packet.header.session_uid for _, packet in laps}
    assert len(sessions) == 2
    quali_uid = laps[0][1].header.session_uid
    quali = [packet for _, packet in laps if packet.header.session_uid == quali_uid]
    for index, lap_time_ms in FLYING_LAPS_MS.items():
        lap_one = [
            packet.cars[index] for packet in quali if packet.cars[index].current_lap_num == 1
        ]
        # The flying lap is seen from (almost) the line to (almost) the line.
        positive = [car.lap_distance_m for car in lap_one if car.lap_distance_m >= 0]
        assert min(positive) < 50 and max(positive) > 5840
        after = next(
            packet.cars[index] for packet in quali if packet.cars[index].current_lap_num == 2
        )
        assert after.last_lap_time_ms == lap_time_ms


def test_motion_comes_at_the_game_rate(lap_sample):
    motion = of_type(lap_sample, p.PacketMotion)
    first, last = motion[0][1].header.session_time_s, motion[99][1].header.session_time_s
    assert 15 < 99 / (last - first) < 25  # packets per second of game time


def test_race_window_has_a_hole_and_a_burst(lap_sample):
    race = [
        (timestamp, packet)
        for timestamp, packet in of_type(lap_sample, p.PacketLapData)
        if packet.header.session_uid
        != of_type(lap_sample, p.PacketLapData)[0][1].header.session_uid
    ]
    arrivals = [timestamp for timestamp, _ in race]
    gaps = [later - earlier for earlier, later in pairwise(arrivals)]
    assert max(gaps) > 3.5
    # Across the line of lap 3, frames jump: the game's clock, not arrival, says when.
    crossing = next(
        i for i, (_, packet) in enumerate(race) if packet.cars[PLAYER].current_lap_num == 3
    )
    before, after = race[crossing - 1][1], race[crossing][1]
    assert after.header.frame - before.header.frame > 50
    assert before.cars[PLAYER].lap_distance_m > 5700 and after.cars[PLAYER].lap_distance_m > 100
    assert abs(race[crossing][0] - race[crossing - 1][0]) < 0.1  # arrived together
