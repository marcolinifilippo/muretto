import socket

import pytest

from muretto import cli
from muretto.core.types import (
    GameEventType,
    PitStatus,
    ResultStatus,
    SafetyCarStatus,
    VisualCompound,
    Weather,
)
from muretto.sim.command import frames, run
from muretto.sim.race import PLAYER_INDEX, SimRace
from muretto.telemetry.events import EventTranslator
from muretto.telemetry.packets import PacketEvent, Parser
from muretto.telemetry.state import StateBuilder


class Watched:
    """A whole simulated race seen through the real parser, state and events."""

    def __init__(
        self, laps: int = 12, seed: int = 1, speed: float = 10.0, every_state: bool = True
    ) -> None:
        self.race = SimRace(laps, seed)
        self.parser = Parser()
        self.builder = StateBuilder()
        self.events = []
        self.states = []  # one per send instant
        self.datagrams = 0
        translator = EventTranslator()
        for datagrams, _ in frames(self.race, speed=speed):
            for data in datagrams:
                self.datagrams += 1
                packet = self.parser.parse(data)
                if isinstance(packet, PacketEvent):
                    self.events.extend(translator.translate(packet, self.race.time_s))
                elif packet is not None:
                    self.builder.feed(packet, self.race.time_s)
            if every_state and (state := self.builder.snapshot()) is not None:
                self.states.append(state)
        self.final = self.builder.snapshot()

    def kinds(self) -> list[GameEventType]:
        return [event.type for event in self.events]


@pytest.fixture(scope="module")
def watched() -> Watched:
    return Watched()


def test_every_packet_of_the_simulator_is_read(watched):
    stats = watched.parser.stats
    assert stats.parsed == watched.datagrams > 5000
    assert (stats.malformed, stats.unknown, stats.unsupported_format) == (0, 0, 0)
    assert watched.builder.stale_packets == 0


def test_the_race_is_complete(watched):
    final = watched.final
    assert final.session.track_name == "Silverstone"
    assert final.session.total_laps == 12
    assert len(final.cars) == 20
    assert [car.position for car in final.cars] == list(range(1, 21))
    assert sorted(car.grid_position for car in final.cars) == list(range(1, 21))
    statuses = [car.result_status for car in final.cars]
    assert statuses.count(ResultStatus.FINISHED) == 19
    assert statuses.count(ResultStatus.RETIRED) == 1
    assert final.cars[-1].result_status is ResultStatus.RETIRED
    assert final.player.index == PLAYER_INDEX
    assert final.player.grid_position == 6
    assert len(final.lap_history) == 12
    assert all(len(lap.sector_times_ms) == 3 for lap in final.lap_history)
    assert all(abs(sum(lap.sector_times_ms) - lap.lap_time_ms) <= 2 for lap in final.lap_history)
    assert final.player.best_lap_ms == min(lap.lap_time_ms for lap in final.lap_history)


def test_safety_car_period(watched):
    by_lap = {}
    for state in watched.states:
        by_lap.setdefault(state.cars[0].current_lap, set()).add(state.session.safety_car)
    assert by_lap[2] == {SafetyCarStatus.NONE}
    assert by_lap[4] == {SafetyCarStatus.FULL}
    assert by_lap[7] == {SafetyCarStatus.NONE}
    safety_car = [e.data for e in watched.events if e.type is GameEventType.SAFETY_CAR]
    assert [d["phase"] for d in safety_car] == ["deployed", "returning", "returned", "resume_race"]
    assert all(d["status"] is SafetyCarStatus.FULL for d in safety_car)
    # Under the safety car the field closes up and laps are slow.
    slow = [lap.lap_time_ms for lap in watched.final.lap_history[3:5]]
    assert all(time_ms > 130_000 for time_ms in slow)


def test_rain_arrives_as_forecast(watched):
    first, final = watched.states[0], watched.final
    assert first.session.weather_now is Weather.LIGHT_CLOUD
    assert final.session.weather_now is Weather.LIGHT_RAIN
    assert first.session.forecast[0].rain_probability_pct < 50
    assert first.session.forecast[-1].weather is Weather.LIGHT_RAIN  # an hour ahead
    assert final.session.track_temp_c < first.session.track_temp_c
    seen = [state.session.weather_now for state in watched.states]
    assert seen.index(Weather.OVERCAST) < seen.index(Weather.LIGHT_RAIN)
    assert all(
        car.compound_visual is VisualCompound.INTERMEDIATE
        for car in final.cars
        if car.result_status is ResultStatus.FINISHED
    )


def test_pit_stops_and_stints(watched):
    player = watched.final.player
    assert [s.compound_visual for s in player.stints] == [
        VisualCompound.MEDIUM,
        VisualCompound.HARD,  # under the safety car
        VisualCompound.INTERMEDIATE,  # for the rain
    ]
    assert player.pit_stops == 2
    for car in watched.final.cars:
        assert car.pit_stops == len(car.stints) - 1
        assert car.stints[0].start_lap == 1 and car.stints[-1].end_lap is None
        for earlier, later in zip(car.stints, car.stints[1:], strict=False):
            assert later.start_lap == earlier.end_lap + 1
    pit = {state.player.pit_status for state in watched.states}
    assert pit == {PitStatus.NONE, PitStatus.PITTING, PitStatus.IN_PIT_AREA}


def test_events_and_talk_button(watched):
    kinds = watched.kinds()
    for kind in (
        GameEventType.SESSION_STARTED,
        GameEventType.LIGHTS_OUT,
        GameEventType.COLLISION,
        GameEventType.RETIREMENT,
        GameEventType.PENALTY_ISSUED,
        GameEventType.CHEQUERED_FLAG,
        GameEventType.SESSION_ENDED,
    ):
        assert kinds.count(kind) == 1, kind
    assert kinds.count(GameEventType.DRS_ENABLED) == 2
    assert kinds.count(GameEventType.DRS_DISABLED) == 1
    assert GameEventType.FASTEST_LAP in kinds and GameEventType.OVERTAKE in kinds
    assert kinds[0] is GameEventType.SESSION_STARTED
    assert kinds[-1] is GameEventType.SESSION_ENDED
    presses = [
        (e.data["action"], e.data["pressed"], e.timestamp)
        for e in watched.events
        if e.type is GameEventType.UDP_ACTION
    ]
    assert [(action, pressed) for action, pressed, _ in presses] == [
        (1, True),
        (1, False),
        (2, True),
        (2, False),
        (1, True),
        (1, False),
    ]
    assert presses[1][2] - presses[0][2] == pytest.approx(3.0, abs=0.6)
    assert presses[5][2] - presses[4][2] == pytest.approx(4.0, abs=0.6)
    penalty = next(e for e in watched.events if e.type is GameEventType.PENALTY_ISSUED)
    assert penalty.data["time_s"] == 5
    penalised = next(c for c in watched.final.cars if c.index == penalty.car_index)
    assert penalised.penalties_s == 5


def test_the_state_stays_sane_all_race_long(watched):
    for state in watched.states:
        racing = [c for c in state.cars if c.result_status is ResultStatus.ACTIVE]
        assert [c.position for c in state.cars] == list(range(1, 21))
        for car in racing:
            assert 0 <= car.wear_pct.max <= 100
            assert car.fuel_kg >= 0
            assert 1 <= car.sector <= 3
            assert car.tyre_age_laps >= 0
        assert 0 <= state.player.throttle <= 1 and 0 <= state.player.brake <= 1


def test_same_seed_same_race_and_other_seed_other_race():
    def result(seed: int) -> list[tuple[str, int | None]]:
        final = Watched(laps=8, seed=seed, speed=40.0, every_state=False).final
        return [(car.driver_name, car.best_lap_ms) for car in final.cars]

    assert result(1) == result(1)
    assert result(1) != result(2)


def test_step_size_does_not_change_the_story():
    """Faster replay means bigger steps: the race must still make sense."""
    for speed in (15.0, 50.0):
        final = Watched(laps=8, seed=3, speed=speed, every_state=False).final
        assert len(final.lap_history) == 8
        assert final.session.weather_now is Weather.LIGHT_RAIN
        assert sum(c.result_status is ResultStatus.FINISHED for c in final.cars) == 19


def test_too_short_a_race_is_refused():
    with pytest.raises(ValueError, match="at least 8 laps"):
        SimRace(laps=5)


def test_run_keeps_twenty_rounds_per_second_and_reports():
    now = [0.0]
    lines: list[str] = []
    sent: list[bytes] = []

    def sleep(seconds: float) -> None:
        now[0] += seconds

    race = SimRace(laps=8, seed=1)
    count = run(
        race, sent.append, speed=25.0, report=lines.append, clock=lambda: now[0], sleep=sleep
    )
    assert count == len(sent)
    assert now[0] == pytest.approx(race.time_s / 25.0, rel=0.02)  # 25 times faster than real
    text = "\n".join(lines)
    for expected in ("lights out", "safety car deployed", "weather: light rain", "lap 8/8"):
        assert expected in text
    assert "player holds UDP Action 1" in text


def test_sim_command_sends_over_udp(capsys):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.settimeout(2)
        port = listener.getsockname()[1]
        assert cli.main(["sim", "--laps", "3"]) == cli.EXIT_FAILED
        assert "--laps must be at least 8" in capsys.readouterr().err
        assert cli.main(["sim", "--speed", "0"]) == cli.EXIT_FAILED
        first = None

        def fake_run(race, send, **kwargs):
            nonlocal first
            send(b"hello")
            first = listener.recv(100)
            return 1

        import muretto.sim.command as command

        original, command.run = command.run, fake_run
        try:
            assert cli.main(["sim", "--port", str(port), "--speed", "50"]) == cli.EXIT_OK
        finally:
            command.run = original
    assert first == b"hello"
    assert "Simulated race: 12 laps" in capsys.readouterr().out
