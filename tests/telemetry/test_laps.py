"""Lap traces: on the real qualifying laps, and on made-up streams for the rare cases."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from muretto.core.types import SessionType, TractionControl, VisualCompound
from muretto.telemetry import packets as p
from muretto.telemetry.laps import LapTraceBuilder, traces_from_recording

SAMPLE = Path(__file__).parents[1] / "coach" / "data" / "silverstone_laps.murec.gz"
TIME_TRIAL_SAMPLE = Path(__file__).parents[1] / "coach" / "data" / "monaco_time_trial.murec.gz"
FLYING_LAPS_MS = {19: 89_905, 3: 92_087, 18: 91_387}  # see tests/coach/data/README.md


# ------------------------------------------------------------------ the real session


@pytest.fixture(scope="module")
def real_traces():
    return list(traces_from_recording(SAMPLE))


def test_the_three_flying_laps_are_complete_and_timed_by_the_game(real_traces):
    complete = {trace.context.car_index: trace for trace in real_traces if trace.complete}
    assert set(complete) == set(FLYING_LAPS_MS)
    for index, lap_time_ms in FLYING_LAPS_MS.items():
        trace = complete[index]
        assert trace.context.lap == 1
        assert trace.context.lap_time_ms == lap_time_ms
        assert len(trace) == 1179 and trace.distance_m[-1] == 5890.0  # 5 m grid
        assert trace.time_s[0] == 0.0
        assert trace.time_s[-1] == lap_time_ms / 1000
        assert all(b > a for a, b in zip(trace.time_s, trace.time_s[1:], strict=False))
        assert 300 < max(trace.speed_kph) < 345 and 85 < min(trace.speed_kph) < 100


def test_the_player_lap_has_its_context(real_traces):
    trace = next(t for t in real_traces if t.context.is_player)
    context = trace.context
    assert (context.driver_name, context.team) == ("LECLERC", "Ferrari")
    assert context.session_type is SessionType.QUALIFYING
    assert (context.track_name, context.track_length_m) == ("Silverstone", 5890.0)
    assert context.compound_visual is VisualCompound.SOFT
    assert context.valid is True and context.pit_lane is False
    assert context.setup is not None and context.setup.front_brake_bias_pct == 58.0
    assert context.setup_changed is False
    # The game's energy counters: the qualifying lap spends the whole 4 MJ allowed.
    assert trace.ers_deployed_mj[0] < 0.01 and trace.ers_deployed_mj[-1] == pytest.approx(
        4.0, abs=0.01
    )
    assert 4.0 < trace.ers_harvested_mj[-1] < 5.5
    # The game's sectors, the third from the lap time.
    assert context.sector_times_ms == (28_271, 37_147, 24_487)
    assert context.time_trial_rival is None  # qualifying, not a time trial
    # The flying lap wears the front left most: 3% to 9%.
    assert context.tyre_wear_start_pct.front_left == 3.0
    assert context.tyre_wear_end_pct.front_left == 9.0
    assert context.tyre_wear_end_pct.rear_right == 4.0
    assists = context.assists
    assert assists is not None
    assert assists.traction_control is TractionControl.OFF and assists.anti_lock_brakes is False
    assert assists.automatic_gears is False


def test_only_the_player_has_wheel_slip(real_traces):
    for trace in real_traces:
        assert (trace.wheel_slip_ratio is not None) == trace.context.is_player
        assert trace.tyre_surface_temp_c is not None
    player = next(t for t in real_traces if t.context.is_player)
    ratios = [w.rear_left for w in player.wheel_slip_ratio if w is not None]
    angles = [w.front_left for w in player.wheel_slip_angle_deg if w is not None]
    assert max(ratios) > 0.05  # some wheelspin out of the slow corners
    assert 3 < max(abs(a) for a in angles) < 25  # degrees, no longer radians
    forces = [w for w in player.wheel_lat_force_n if w is not None]
    assert len(forces) == len(player)
    # Newtons: several thousand on the loaded front tyre in the fast corners.
    assert 3000 < max(abs(w.front_left) for w in forces) < 20000
    for trace in real_traces:
        assert (trace.wheel_lat_force_n is not None) == trace.context.is_player


def test_laps_joined_halfway_are_kept_in_part(real_traces):
    partial = [trace for trace in real_traces if not trace.complete]
    assert partial
    for trace in partial:
        assert trace.time_s[0] is None and trace.time_s[-1] is not None
        assert sum(v is not None for v in trace.time_s) >= 0.5 * len(trace)
    strict = list(traces_from_recording(SAMPLE, min_coverage=1.0))
    assert {trace.context.car_index for trace in strict} == set(FLYING_LAPS_MS)


# ------------------------------------------------------------------- made-up streams

TRACK_M = 1000
SPEED_MPS = 50.0  # 180 km/h, a sample every 2.5 m at 20 Hz
HZ = 20
LAP_S = TRACK_M / SPEED_MPS  # 20 s


def _zero(layout):
    return layout.unpack(bytes(layout.size))


ZERO_LAP = _zero(p._LAP_DATA)
ZERO_MOTION = _zero(p._CAR_MOTION)
ZERO_TELEMETRY = _zero(p._CAR_TELEMETRY)
ZERO_STATUS = _zero(p._CAR_STATUS)
ZERO_SETUP = _zero(p._CAR_SETUP)
ZERO_PARTICIPANT = _zero(p._PARTICIPANT)
ZERO_DAMAGE = _zero(p._CAR_DAMAGE)


@dataclasses.dataclass
class Drive:
    """One car on a made-up 1 km track, at constant speed from the line, for ``laps``
    complete laps: the last state is on the line."""

    laps: int = 3
    start_s: float = 0.0  # session time when the car crosses the line the first time
    pit: tuple[float, float] | None = None  # session times in the pit lane
    bias: int = 56

    def states(self):
        total = round(self.laps * LAP_S * HZ) + 1
        for n in range(total):
            t = n / HZ
            lap = int(t // LAP_S) + 1
            yield {
                "session_time_s": self.start_s + t,
                "lap": lap,
                "distance_m": (t % LAP_S) * SPEED_MPS,
                "lap_time_ms": round((t % LAP_S) * 1000),
                "last_lap_ms": round(LAP_S * 1000) if lap > 1 else 0,
                "pit": bool(self.pit and self.pit[0] <= self.start_s + t < self.pit[1]),
            }


def packets(states, *, session_uid=42, restricted=False, garage_car=True, frame0=0):
    """The packets the game would send for these states of car 0 (the player)."""
    out = []
    for frame, state in enumerate(states, start=frame0):
        header = p.Header(
            2025, 25, 1, 26, 1, 0, session_uid, state["session_time_s"], frame, frame, 0, 255
        )

        def h(packet_id, header=header):
            return dataclasses.replace(header, packet_id=packet_id)

        if frame % HZ == 0:
            out.append(
                p.PacketSession(
                    h(p.PacketId.SESSION),
                    0,
                    30,
                    20,
                    3,
                    TRACK_M,
                    15,
                    7,
                    0,
                    600,
                    600,
                    80,
                    0,
                    0,
                    0,
                    (),
                    0,
                    0,
                    (),
                    0,
                    0,
                    0,
                    0,
                    0,
                    gearbox_assist=1,
                )
            )
            names = [dataclasses.replace(ZERO_PARTICIPANT, name="PILOTA", team_id=1)]
            other = dataclasses.replace(ZERO_PARTICIPANT, name="OTHER", your_telemetry=0)
            out.append(
                p.PacketParticipants(
                    h(p.PacketId.PARTICIPANTS), 2, (names[0], other) + (ZERO_PARTICIPANT,) * 20
                )
            )
            setup = dataclasses.replace(
                ZERO_SETUP,
                front_wing=20,
                rear_wing=20,
                on_throttle_pct=50,
                brake_bias_pct=56,
                fuel_load_kg=10,
            )
            out.append(
                p.PacketCarSetups(h(p.PacketId.CAR_SETUPS), (setup,) * 2 + (ZERO_SETUP,) * 20, 20.0)
            )
        d = state["distance_m"]
        motion = dataclasses.replace(
            ZERO_MOTION, world_position_x_m=d, world_velocity_x_mps=SPEED_MPS
        )
        out.append(p.PacketMotion(h(p.PacketId.MOTION), (motion, motion) + (ZERO_MOTION,) * 20))
        car = dataclasses.replace(
            ZERO_LAP,
            lap_distance_m=d,
            current_lap_num=state["lap"],
            current_lap_time_ms=state["lap_time_ms"],
            last_lap_time_ms=state["last_lap_ms"],
            pit_status=1 if state["pit"] else 0,
            result_status=2,
            driver_status=4,
        )
        # Car 1 drives with car 0 but hides its telemetry; car 2 sits in its garage.
        garage = dataclasses.replace(car, driver_status=0) if garage_car else ZERO_LAP
        out.append(p.PacketLapData(h(p.PacketId.LAP_DATA), (car, car, garage) + (ZERO_LAP,) * 19))
        telemetry = dataclasses.replace(
            ZERO_TELEMETRY, speed_kph=round(SPEED_MPS * 3.6), throttle=1.0, gear=5
        )
        placeholder = ZERO_TELEMETRY if restricted else telemetry
        out.append(
            p.PacketCarTelemetry(
                h(p.PacketId.CAR_TELEMETRY), (telemetry, placeholder) + (ZERO_TELEMETRY,) * 20
            )
        )
        bias = 70 if state["pit"] else 56  # the game drives in the pit lane
        status = dataclasses.replace(ZERO_STATUS, front_brake_bias_pct=bias, ers_store_energy_j=2e6)
        out.append(
            p.PacketCarStatus(h(p.PacketId.CAR_STATUS), (status, status) + (ZERO_STATUS,) * 20)
        )
        # Each lap wears 1% of the rear left, 2% of the rear right, 3% and 4% of the
        # fronts (the game's order).
        laps_done = state["session_time_s"] / LAP_S
        damage = dataclasses.replace(
            ZERO_DAMAGE, tyres_wear_pct=tuple(laps_done * k for k in (1, 2, 3, 4))
        )
        out.append(
            p.PacketCarDamage(h(p.PacketId.CAR_DAMAGE), (damage, damage) + (ZERO_DAMAGE,) * 20)
        )
    return out


def build(stream, **options):
    builder = LapTraceBuilder(**options)
    traces = [trace for packet in stream for trace in builder.feed(packet)]
    return traces + builder.flush(), builder


def player(traces):
    return [t for t in traces if t.context.car_index == 0]


def test_made_up_laps_are_complete_and_exact():
    traces, builder = build(packets(Drive(laps=3).states()))
    laps = player(traces)
    assert [t.context.lap for t in laps] == [1, 2, 3]
    trace = laps[0]
    assert trace.complete and len(trace) == 201
    assert trace.time_s[100] == pytest.approx(10.0)  # 500 m at 50 m/s
    assert trace.time_s[-1] == LAP_S
    assert trace.speed_kph[50] == 180.0 and trace.gear[50] == 5
    assert trace.ers_store_pct[0] == 50.0
    assert trace.context.track_length_m == 1000.0
    assert builder.stats.published == len(traces)


def test_the_tyre_wear_at_the_start_and_the_end_of_each_lap():
    traces, _ = build(packets(Drive(laps=3).states()))
    for trace in player(traces):
        n = trace.context.lap
        start, end = trace.context.tyre_wear_start_pct, trace.context.tyre_wear_end_pct
        assert start.rear_left == pytest.approx(n - 1, abs=0.01)
        assert start.front_right == pytest.approx(4 * (n - 1), abs=0.05)
        assert end.rear_left == pytest.approx(n, abs=0.01)
        assert (end.front_left, end.rear_right) == (pytest.approx(3 * n, abs=0.05),
                                                    pytest.approx(2 * n, abs=0.05))  # fmt: skip


def test_hidden_telemetry_hides_the_tyre_wear():
    traces, _ = build(packets(Drive(laps=2).states(), restricted=True))
    other = next(t for t in traces if t.context.car_index == 1)
    assert other.context.tyre_wear_start_pct is None and other.context.tyre_wear_end_pct is None


def test_cars_in_the_garage_and_empty_slots_give_no_trace():
    traces, _ = build(packets(Drive(laps=2).states()))
    assert {t.context.car_index for t in traces} == {0, 1}


def test_hidden_telemetry_keeps_position_and_speed_only():
    traces, _ = build(packets(Drive(laps=2).states(), restricted=True))
    other = next(t for t in traces if t.context.car_index == 1)
    assert other.speed_kph[50] == pytest.approx(180.0)  # from the world velocity
    assert all(v is None for v in other.throttle)
    assert other.ers_store_pct is None and other.context.setup is None
    assert other.ers_deployed_mj is None and other.ers_harvested_mj is None
    assert other.context.assists is None


def test_a_hole_is_left_empty():
    states = [
        s for s in Drive(laps=2).states() if not (s["lap"] == 1 and 400 < s["distance_m"] < 500)
    ]
    trace = player(build(packets(states))[0])[0]
    assert not trace.complete
    assert trace.time_s[80] is not None and trace.time_s[90] is None  # 400 m, 450 m
    assert trace.time_s[-1] == LAP_S  # the line is still known


def test_a_short_gap_is_bridged():
    states = [
        s for s in Drive(laps=2).states() if not (s["lap"] == 1 and 400 < s["distance_m"] < 410)
    ]
    assert player(build(packets(states))[0])[0].complete


def test_a_lap_seen_too_little_is_dropped():
    states = [s for s in Drive(laps=2).states() if not (s["lap"] == 1 and s["distance_m"] < 600)]
    traces, builder = build(packets(states))
    assert [t.context.lap for t in player(traces)] == [2]
    assert builder.stats.dropped >= 1


def test_flashback_inside_a_lap_gives_the_same_trace():
    clean = player(build(packets(Drive(laps=2).states()))[0])
    states = list(Drive(laps=2).states())
    # At 600 m into lap 1 the driver goes back to 300 m and drives again.
    redo = states[:240] + states[120:]
    traces, _ = build(packets(redo))
    assert player(traces) == clean


def test_flashback_across_the_line_publishes_the_lap_again():
    states = list(Drive(laps=3).states())
    crossed = 20 * HZ + 40  # two seconds into lap 2
    redo = states[:crossed] + states[crossed - 80 :]  # back to 2 s before the line
    laps = [t.context.lap for t in player(build(packets(redo))[0])]
    assert laps == [1, 1, 2, 3]


def test_session_end_drops_the_lap_in_progress():
    stream = packets(Drive(laps=2).states())
    end = dataclasses.replace(stream[-1].header, packet_id=p.PacketId.EVENT)
    cut = len(stream) * 3 // 4  # in lap 2
    stream = [*stream[:cut], p.PacketEvent(end, "SEND", None), *stream[cut:]]
    laps = [t.context.lap for t in player(build(stream)[0])]
    assert laps == [1]  # lap 2 was cut by the end of the session


def test_a_new_session_starts_from_scratch():
    first = packets(Drive(laps=2).states(), session_uid=1)
    second = packets(Drive(laps=2).states(), session_uid=2, frame0=10_000)
    traces, _ = build(first[: len(first) // 2] + second)
    assert [(t.context.session_uid, t.context.lap) for t in player(traces)] == [(2, 1), (2, 2)]


def test_out_lap_with_negative_distance_starts_at_the_line():
    # The out-lap is "lap 1" with a negative distance; the flying lap keeps number 1.
    out_lap = [
        {
            "session_time_s": n / HZ,
            "lap": 1,
            "distance_m": -300 + n * SPEED_MPS / HZ,
            "lap_time_ms": 0,
            "last_lap_ms": 0,
            "pit": False,
        }
        for n in range(120)
    ]
    flying = list(Drive(laps=2, start_s=6.0).states())
    trace = player(build(packets(out_lap + flying))[0])[0]
    assert trace.context.lap == 1 and trace.complete and trace.time_s[0] == 0.0


def test_pit_lane_samples_do_not_count_as_a_setting_change():
    drive = Drive(laps=2, pit=(15.0, 25.0))  # pit lane across the line of lap 1
    traces = player(build(packets(drive.states()))[0])
    assert traces[0].context.pit_lane is True
    assert traces[0].context.setup_changed is False


def test_packets_of_an_older_frame_are_ignored():
    stream = packets(Drive(laps=2).states())
    builder = LapTraceBuilder()
    for packet in stream[:600]:
        builder.feed(packet)
    old = stream[100]
    assert builder.feed(old) == []
    assert builder.stats.stale_frames == 1


def test_the_time_trial_rival_is_taken_from_the_time_trial_packet():
    zero = _zero(p._TIME_TRIAL_SET)
    rival = dataclasses.replace(
        zero, car_index=11, team_id=3, lap_time_ms=105_337, sector1_ms=31_190,
        sector2_ms=45_279, sector3_ms=28_866, traction_control=1, valid=1,
    )  # fmt: skip
    header = p.Header(2025, 25, 1, 26, 1, 0, 42, 1.0, 1, 1, 0, 255)
    builder = LapTraceBuilder()
    builder.feed(p.PacketTimeTrial(dataclasses.replace(header, packet_id=14), zero, zero, rival))
    builder._player_index = 0
    found = builder._rival(0, SessionType.TIME_TRIAL)
    assert found.lap_time_ms == 105_337 and found.sector_times_ms == (31_190, 45_279, 28_866)
    assert found.traction_control is True and found.anti_lock_brakes is False
    assert builder._rival(0, SessionType.RACE) is None
    assert builder._rival(5, SessionType.TIME_TRIAL) is None  # only the player's laps


# ------------------------------------------------------- restarts in a time trial


def test_a_restarted_lap_of_the_real_time_trial_is_whole():
    """Monaco, 1 December 2026. Lap 3 was restarted twice, once at 2855 m and once at
    270 m: each time the timer went to zero with the same lap number and the car was
    put on a run-up of 543 m before the line (distance 2780 to 3323, timer at zero)."""
    traces = list(traces_from_recording(TIME_TRIAL_SAMPLE))
    laps = [t for t in traces if t.context.is_player]
    assert [(t.context.lap, t.context.lap_time_ms) for t in laps] == [(3, 74_158)]
    # The time trial ghost (car 4) drives a lap of its own in the same window.
    assert [t.context.lap_time_ms for t in traces if not t.context.is_player] == [72_662]
    trace = laps[0]
    assert trace.context.session_type is SessionType.TIME_TRIAL
    assert trace.complete and len(trace) == 665 and trace.distance_m[-1] == 3320.0
    assert trace.time_s[0] == 0.0 and 74.0 < trace.time_s[-1] <= 74.158
    # Time only goes forward: nothing of the run-up (timer at zero) is left at the end.
    assert all(b > a for a, b in zip(trace.time_s, trace.time_s[1:], strict=False))
    assert 25 < min(trace.speed_kph) < 60 and max(trace.speed_kph) > 250  # the hairpin


def _restart(states, at, *, run_up_from, again_after=None):
    """The states of ``Drive`` with a restart after the ``at``-th: the timer goes to
    zero, the car sits on a run-up (distance ``run_up_from`` to the line, timer at
    zero) and the lap begins again, with the same number. ``again_after`` is the
    number of run-up samples after which the driver restarts a second time."""
    before = states[:at]
    first = states[0]
    shift = before[-1]["session_time_s"] + 1 / HZ
    run_up_samples = round((TRACK_M - run_up_from) / SPEED_MPS * HZ)

    def run_up(n):
        return [
            {
                **first,
                "session_time_s": 0,
                "distance_m": run_up_from + i * SPEED_MPS / HZ,
                "lap_time_ms": 0,
            }
            for i in range(n)
        ]

    out = list(before)
    if again_after is not None:
        out += run_up(again_after)
    out += run_up(run_up_samples)
    out += [dict(state) for state in states]  # the lap again, from the line
    time = shift
    for state in out[len(before) :]:
        state["session_time_s"] = time
        time += 1 / HZ
    return out


def test_a_restart_gives_the_same_lap_as_a_clean_one():
    clean = player(build(packets(Drive(laps=2).states()))[0])
    states = list(Drive(laps=1).states())
    redo = _restart(states, 240, run_up_from=800.0)  # restart at 600 m
    traces, _ = build(packets(redo + _after(redo, states)))
    _assert_same_drive(player(traces)[0], clean[0])


def test_a_second_restart_on_the_run_up_changes_nothing():
    clean = player(build(packets(Drive(laps=2).states()))[0])
    states = list(Drive(laps=1).states())
    redo = _restart(states, 240, run_up_from=800.0, again_after=15)
    traces, _ = build(packets(redo + _after(redo, states)))
    _assert_same_drive(player(traces)[0], clean[0])


def _assert_same_drive(trace, clean):
    assert trace.complete and trace.context.lap == 1 and trace.context.lap_time_ms == 20_000
    assert trace.distance_m == clean.distance_m
    assert trace.time_s == pytest.approx(clean.time_s)
    assert trace.speed_kph == clean.speed_kph


def _after(redo, states):
    """The first seconds of lap 2, so that lap 1 is published."""
    time = redo[-1]["session_time_s"]
    nxt = []
    for n in range(1, 21):
        nxt.append(
            {
                **states[-1],
                "session_time_s": time + n / HZ,
                "lap": 2,
                "distance_m": n * SPEED_MPS / HZ,
                "lap_time_ms": round(n / HZ * 1000),
                "last_lap_ms": round(LAP_S * 1000),
            }
        )
    return nxt
