"""The braking beeps: braking points, when the beeps start, and that they play in time."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import time
from pathlib import Path

import pytest

from muretto.aids.beeps import BEEPS, BeepPlanner, Sample, crossings
from muretto.aids.brakepoints import BrakeMap, BrakePoint, WorstCorners, from_lap
from muretto.aids.config import AidsConfig
from muretto.aids.module import AidsModule, braking_zone_within, request_test_beeps
from muretto.app import AppContext
from muretto.coach.analysis import track_map
from muretto.coach.compare import measure
from muretto.core.bus import RADIO_CONTROL, STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config, ConfigError, load_config
from muretto.core.interfaces import AudioClip
from muretto.core.testing import sample_race_state
from muretto.core.types import CoachFinding, CoachSummary, PitStatus, SessionType
from muretto.telemetry.laps import traces_from_recording

LENGTH_M = 3000.0
SPEED_KPH = 250.0
MPS = SPEED_KPH / 3.6
POINT = BrakePoint("7", 1200.0)


def one_point_map(*points: BrakePoint) -> BrakeMap:
    return BrakeMap("monaco", LENGTH_M, points or (POINT,), "chosen")


def drive(planner, brake_map, *, start_m, speed_kph, delay_s, hz=5.0, until_s=8.0):
    """A car at constant speed, the plan made at every state of ``hz``. Returns the beeps
    as they would be played (the last plan made before each one is due) and the car."""
    played: dict[tuple[str, int], float] = {}
    mps = speed_kph / 3.6
    step = int(until_s * hz)
    for n in range(step):
        t = n / hz
        sample = Sample(t, (start_m + mps * t) % LENGTH_M, speed_kph)
        for beep in planner.plan(brake_map, sample, delay_s=delay_s):
            if beep.at > t:  # still to come: the next plan may move it
                played[beep.key] = beep.at
        # a beep due before the next state is fixed by this plan
    return played


@pytest.mark.parametrize("delay_s", [0.0, 0.12, 0.3])
@pytest.mark.parametrize("speed_kph", [250.0, 120.0])
def test_the_third_beep_starts_one_delay_before_the_braking_point_within_a_metre(
    delay_s, speed_kph
):
    planner = BeepPlanner(0.5)
    start = POINT.distance_m - speed_kph / 3.6 * 5.0  # 5 s before the point
    played = drive(planner, one_point_map(), start_m=start, speed_kph=speed_kph, delay_s=delay_s)
    assert sorted(i for _, i in played) == [0, 1, 2]
    mps = speed_kph / 3.6
    # Where the car is when the sound reaches the driver: the beep time plus the delay.
    heard_at = played[("7", BEEPS - 1)] + delay_s
    at_m = start + mps * heard_at
    assert abs(at_m - POINT.distance_m) < 1.0


def test_the_beeps_are_half_a_second_apart_whatever_the_speed():
    for speed_kph in (300.0, 150.0):
        planner = BeepPlanner(0.5)
        start = POINT.distance_m - speed_kph / 3.6 * 5.0
        played = drive(planner, one_point_map(), start_m=start, speed_kph=speed_kph, delay_s=0.1)
        times = [played[("7", i)] for i in range(3)]
        assert times[1] - times[0] == pytest.approx(0.5, abs=0.01)
        assert times[2] - times[1] == pytest.approx(0.5, abs=0.01)


def test_the_countdown_follows_the_line_across_the_start():
    point = BrakePoint("1", 150.0)
    planner = BeepPlanner(0.5)
    played = drive(planner, one_point_map(point), start_m=LENGTH_M - 250.0,
                   speed_kph=250.0, delay_s=0.0)  # fmt: skip
    heard = played[("1", 2)]
    assert (LENGTH_M - 250.0 + MPS * heard) % LENGTH_M == pytest.approx(150.0, abs=1.0)


def test_a_point_that_was_just_passed_or_is_far_away_has_no_beeps():
    planner = BeepPlanner()
    brake_map = one_point_map()
    just_passed = Sample(0.0, POINT.distance_m + 20.0, SPEED_KPH)
    far = Sample(0.0, POINT.distance_m - 900.0, SPEED_KPH)  # 13 s away
    assert planner.plan(brake_map, just_passed, delay_s=0.1) == []
    assert planner.plan(brake_map, far, delay_s=0.1) == []


def test_a_slow_car_gets_nothing():
    sample = Sample(0.0, POINT.distance_m - 30.0, 25.0)
    assert crossings((POINT,), LENGTH_M, sample, 10.0) == []


def test_a_corner_too_close_to_the_one_before_has_no_countdown():
    first, close, later = BrakePoint("1", 1000.0), BrakePoint("2", 1060.0), BrakePoint("3", 1500.0)
    planner = BeepPlanner(0.5)
    sample = Sample(0.0, 800.0, SPEED_KPH)
    labels = {b.label for b in planner.plan(one_point_map(first, close, later), sample, delay_s=0.1,
                                            horizon_s=15.0)}  # fmt: skip
    assert labels == {"1", "3"}


def test_the_zone_covers_the_countdown_and_nothing_else():
    planner = BeepPlanner(0.5)
    brake_map = one_point_map()
    state = Sample(100.0, POINT.distance_m - MPS * 6.0, SPEED_KPH)  # 6 s before the point
    # now = state time: the countdown starts in 6 - 1 - delay = 4.9 s
    assert not planner.zone_within(brake_map, state, now=100.0, seconds=3.0, delay_s=0.1)
    assert planner.zone_within(brake_map, state, now=100.0, seconds=5.0, delay_s=0.1)
    # In the middle of the countdown, and just after the point, it is still the zone.
    assert planner.zone_within(brake_map, state, now=105.5, seconds=0.0, delay_s=0.1)
    assert not planner.zone_within(brake_map, state, now=107.0, seconds=0.5, delay_s=0.1)


# --- braking points from real laps --------------------------------------------------


@pytest.fixture(scope="module")
def monaco_lap():
    path = Path(__file__).parents[1] / "coach" / "data" / "monaco_ghost.murec.gz"
    [lap] = [t for t in traces_from_recording(path) if not t.context.is_player]
    return lap


def test_the_braking_points_are_the_ones_the_coach_measures(monaco_lap):
    corners = track_map(monaco_lap, [monaco_lap])
    brake_map = from_lap(monaco_lap, corners, "chosen")
    assert brake_map is not None and len(brake_map.points) >= 5
    assert brake_map.length_m == pytest.approx(3323.0, abs=5.0)
    expected = {
        corner.label: measure(monaco_lap, corners, i).brake_point_m
        for i, corner in enumerate(corners.corners)
    }
    for point in brake_map.points:
        assert point.distance_m == expected[point.label]
    distances = [p.distance_m for p in brake_map.points]
    assert distances == sorted(distances)  # in lap order


def test_on_a_real_lap_at_5_hz_the_last_beep_is_within_a_few_metres(monaco_lap):
    """Monaco, the 1:12.662 ghost: states every 0.2 s, the plan from the last state before the
    car reaches each braking point, compared with when the car really got there."""
    lap = monaco_lap
    brake_map = from_lap(lap, track_map(lap, [lap]), "chosen")
    assert brake_map is not None
    dist, times, speed = lap.distance_m, lap.time_s, lap.speed_kph

    def state_at(moment):
        for i in range(len(times) - 1):
            if times[i] <= moment < times[i + 1]:
                f = (moment - times[i]) / (times[i + 1] - times[i])
                return (
                    dist[i] + f * (dist[i + 1] - dist[i]),
                    speed[i] + f * (speed[i + 1] - speed[i]),
                )
        return None

    errors = []
    for point in brake_map.points:
        i = max(k for k in range(len(dist)) if dist[k] <= point.distance_m)
        reached = times[i] + (point.distance_m - dist[i]) / lap.step_m * (times[i + 1] - times[i])
        moment = reached // 0.2 * 0.2  # the last state published before the car got there
        found = state_at(moment)
        plan = (
            BeepPlanner(0.5).plan(brake_map, Sample(moment, *found), delay_s=0.0) if found else []
        )
        last = [b for b in plan if b.label == point.label and b.index == BEEPS - 1]
        if last:
            errors.append(abs(last[0].at - reached) * speed[i] / 3.6)
    assert len(errors) >= 7
    assert sorted(errors)[len(errors) // 2] < 1.5  # the median, in metres
    assert max(errors) < 6.0


def test_only_keeps_the_corners_asked_for():
    brake_map = one_point_map(
        BrakePoint("1", 100.0), BrakePoint("2", 900.0), BrakePoint("3", 1500.0)
    )
    assert [p.label for p in brake_map.only(["3", "1"]).points] == ["1", "3"]


def summary(lap: int, **losses: float) -> CoachSummary:
    findings = tuple(CoachFinding(kind="time", corner=c, loss_s=s) for c, s in losses.items())
    return CoachSummary(timestamp=0.0, session_uid=1, lap=lap, findings=findings)


def test_the_worst_corners_are_where_the_recent_laps_lost_most():
    worst = WorstCorners()
    for lap in range(1, 9):
        worst.add(summary(lap, **{"4": 0.1, "9": 0.3 if lap > 3 else 0.0, str(lap + 10): 0.05}))
    assert worst.labels(2) == ["9", "4"]  # only the last five laps count
    worst.clear()
    assert worst.labels() == []


# --- config -----------------------------------------------------------------------


def test_the_beeps_are_off_until_the_driver_turns_them_on():
    config = AidsConfig()
    assert not any(config.beeps_on(s) for s in ("time_trial", "qualifying", "race"))
    on = AidsConfig(braking_beeps={"time_trial": "auto"})
    assert on.beeps_on("time_trial") and not on.beeps_on("race")


@pytest.mark.parametrize(
    "bad",
    [
        {"braking_beeps": {"race": "normal"}},  # a sound has no levels
        {"beep_lead_s": 2.0},
        {"beep_interval_s": 0.0},
        {"beep_corners": "some"},
        {"reference_for_beeps": "ghost"},
    ],
)
def test_wrong_beep_settings_are_a_config_error(bad):
    with pytest.raises(ValueError):
        AidsConfig(**bad)


def test_beep_settings_read_from_the_file(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        '[aids]\nbeep_lead_s = 0.08\nbeep_corners = "worst"\n[aids.braking_beeps]\nrace = "auto"\n'
    )
    config = load_config(path).section("aids", AidsConfig)
    assert config.beeps_on("race") and config.beep_lead_s == 0.08 and config.beep_corners == "worst"
    path.write_text('[aids.braking_beeps]\nrace = "loud"\n')
    with pytest.raises(ConfigError):
        load_config(path).section("aids", AidsConfig)


# --- the module plays the beeps in time -------------------------------------------------


def module_for(**aids) -> tuple[AidsModule, EventBus]:
    bus = EventBus()
    ctx = AppContext(config=Config(path=None, raw={"aids": aids}), bus=bus, catalog=Catalog({}))
    return AidsModule(ctx), bus


def state_at(t: float, distance_m: float, *, speed_kph=SPEED_KPH, session=SessionType.TIME_TRIAL,
             pit=None):  # fmt: skip
    base = sample_race_state()
    player = dataclasses.replace(base.player, lap_distance_m=distance_m, speed_kph=speed_kph,
                                 pit_status=pit)  # fmt: skip
    session_info = dataclasses.replace(base.session, session_uid=7, session_type=session,
                                       track_name="Monaco", track_length_m=LENGTH_M)  # fmt: skip
    return dataclasses.replace(base, timestamp=t, player=player, session=session_info)


class Played:
    def __init__(self) -> None:
        self.at: list[tuple[float, float]] = []  # (time, duration of the clip)

    async def __call__(self, clip: AudioClip, due_at: float | None = None) -> str:
        self.at.append((time.time(), clip.duration_s))
        return "local"


async def run_approach(module: AidsModule, bus: EventBus, *, seconds=4.0, hz=5.0):
    """The car comes up to the braking point at 250 km/h, 3.5 s away, states at 5 Hz."""
    t0 = time.time()
    start = POINT.distance_m - MPS * 3.5
    for _ in range(int(seconds * hz)):
        await bus.publish(STATE_UPDATED, state_at(time.time(), start + MPS * (time.time() - t0)))
        await asyncio.sleep(1 / hz)
    return t0, start


async def test_three_beeps_play_and_the_last_is_in_time_with_the_delay():
    module, bus = module_for(braking_beeps={"time_trial": "auto"}, beep_lead_s=0.05)
    module._brake_map = one_point_map()
    module._track = "monaco"
    module._session_uid = 7
    module._planner.interval_s = 0.3
    played = Played()
    module.player, module.output_latency = played, lambda: 0.1
    await module.start()
    try:
        t0, _ = await run_approach(module, bus, seconds=4.5)
    finally:
        await module.stop()
    assert len(played.at) == 3
    third = played.at[2][0]
    crossing = t0 + 3.5  # when the car reaches the braking point
    # The sound is made 0.15 s (output + driver's correction) before the point.
    assert third == pytest.approx(crossing - 0.15, abs=0.04)
    assert played.at[1][0] - played.at[0][0] == pytest.approx(0.3, abs=0.04)
    assert played.at[0][1] < played.at[2][1]  # the last one is the long one


async def test_no_beeps_where_the_aid_is_off_or_there_is_no_map_or_the_car_is_in_the_pits():
    cases = [
        ({"braking_beeps": {"time_trial": "off"}}, one_point_map(), None),
        ({"braking_beeps": {"time_trial": "auto"}}, None, None),
        ({"braking_beeps": {"time_trial": "auto"}}, one_point_map(), PitStatus.IN_PIT_AREA),
    ]
    for aids, brake_map, pit in cases:
        module, bus = module_for(**aids)
        module._brake_map, module._track, module._session_uid = brake_map, "monaco", 7
        played = Played()
        module.player, module.output_latency = played, lambda: 0.0
        await module.start()
        try:
            t0 = time.time()
            for _ in range(12):
                now = time.time()
                await bus.publish(
                    STATE_UPDATED,
                    state_at(now, POINT.distance_m - MPS * (3.0 - (now - t0)), pit=pit),
                )
                await asyncio.sleep(0.2)
        finally:
            await module.stop()
        assert played.at == [], aids


async def test_a_map_of_another_track_is_not_used():
    module, bus = module_for(braking_beeps={"time_trial": "auto"})
    module._brake_map = dataclasses.replace(one_point_map(), track="spa")
    module._track, module._session_uid = "monaco", 7
    played = Played()
    module.player, module.output_latency = played, lambda: 0.0
    await module.start()
    try:
        await run_approach(module, bus, seconds=3.0)
    finally:
        await module.stop()
    assert played.at == []


async def test_calibration_counts_down_to_the_line_in_any_session():
    module, bus = module_for()  # every aid off
    module._session_uid = 7
    module._track = "monaco"
    module.set_calibration(True)
    played = Played()
    module.player, module.output_latency = played, lambda: 0.0
    module._planner.interval_s = 0.3
    await module.start()
    try:
        t0 = time.time()
        start = LENGTH_M - MPS * 2.5  # 2.5 s before the line
        for _ in range(15):
            now = time.time()
            await bus.publish(STATE_UPDATED, state_at(now, (start + MPS * (now - t0)) % LENGTH_M,
                                                      session=SessionType.RACE))  # fmt: skip
            await asyncio.sleep(0.2)
    finally:
        await module.stop()
    assert len(played.at) == 3
    assert played.at[2][0] == pytest.approx(t0 + 2.5, abs=0.04)


async def test_the_radio_can_ask_whether_a_countdown_is_near():
    module, bus = module_for(braking_beeps={"time_trial": "auto"})
    module._brake_map, module._track, module._session_uid = one_point_map(), "monaco", 7
    module.player, module.output_latency = Played(), lambda: 0.0
    await module.start()
    try:
        assert braking_zone_within(5.0) is False  # no state yet: nothing is known
        now = time.time()
        await bus.publish(STATE_UPDATED, state_at(now, POINT.distance_m - MPS * 3.0))
        assert braking_zone_within(2.5) is True  # countdown starts in 2 s
        assert braking_zone_within(1.0) is False
    finally:
        await module.stop()
    assert braking_zone_within(5.0) is False  # stopped: nothing


async def test_the_worst_setting_keeps_only_the_costly_corners():
    module, _bus = module_for(braking_beeps={"time_trial": "auto"}, beep_corners="worst")
    module._brake_map = one_point_map(BrakePoint("1", 500.0), BrakePoint("7", 1200.0))
    module._track, module._session_uid = "monaco", 7
    module._column = "time_trial"
    module._worst = WorstCorners()
    module._worst.add(summary(1, **{"7": 0.2}))
    assert [p.label for p in module._wanted_map().points] == ["7"]
    module._worst.clear()  # nothing learned yet: all of them, not none
    assert [p.label for p in module._wanted_map().points] == ["1", "7"]


async def test_the_test_beeps_play_three_now_and_say_where(caplog):
    caplog.set_level(logging.INFO, logger="muretto.aids.module")
    module, _bus = module_for()  # every aid off: the test plays anyway
    module._planner.interval_s = 0.2
    played = Played()
    module.player, module.output_latency = played, lambda: 0.0
    await module.start()
    try:
        assert request_test_beeps()
        await asyncio.sleep(0.9)
    finally:
        await module.stop()
    assert len(played.at) == 3
    assert played.at[1][0] - played.at[0][0] == pytest.approx(0.2, abs=0.05)
    assert "Beep test: local, local, local" in caplog.text
    assert request_test_beeps() is False  # stopped


async def test_a_beep_the_output_could_not_play_in_time_is_counted_as_dropped():
    module, _bus = module_for(braking_beeps={"time_trial": "auto"})

    async def too_late(clip, due_at=None):
        return "late"

    module.player = too_late
    await module._play_beep(0, 0.0, "1")
    assert module._counts["dropped"] == 1 and module._counts["local"] == 0


async def test_one_log_line_per_lap_with_what_played_and_where(caplog):
    caplog.set_level(logging.INFO, logger="muretto.aids.module")
    module, bus = module_for(braking_beeps={"time_trial": "auto"})
    module._column = "time_trial"
    await module.start()
    try:

        def lap(n):
            s = state_at(time.time(), 100.0)
            return dataclasses.replace(s, player=dataclasses.replace(s.player, current_lap=n))

        await bus.publish(STATE_UPDATED, lap(1))
        module._counts.update(discord=2, local=3, dropped=1)
        await bus.publish(STATE_UPDATED, lap(2))
        await bus.publish(STATE_UPDATED, lap(2))
    finally:
        await module.stop()
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Beeps of lap")]
    assert lines == ["Beeps of lap 1: 5 played (discord 2, local 3), 1 dropped late, 0 not played"]
    assert module.status()["last_lap"]["lap"] == 1


async def test_status_says_when_the_beeps_are_off_and_calibration_says_so_to_the_radio():
    module, bus = module_for()  # the beeps are off everywhere by default
    heard: list[str] = []
    bus.subscribe(RADIO_CONTROL, heard.append)
    await module.start()
    try:
        assert module.status()["on"] == {"time_trial": False, "qualifying": False, "race": False}
        module._column = "time_trial"
        module.set_calibration(True)
        await asyncio.sleep(0.05)
    finally:
        await module.stop()
    assert heard == ["say:system.beep_calibration_on", "say:system.beeps_off_here"]
