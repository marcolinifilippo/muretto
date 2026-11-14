from dataclasses import replace

from muretto.core.testing import sample_race_state
from muretto.core.types import GameEvent, GameEventType, PitStatus, SafetyCarStatus
from muretto.telemetry import monitor
from muretto.telemetry.packets import Parser
from muretto.telemetry.state import StateBuilder


def real_state(sample_datagrams):
    parser, builder = Parser(), StateBuilder()
    for data in sample_datagrams:
        packet = parser.parse(data)
        if packet is not None and not hasattr(packet, "code"):
            builder.feed(packet, 1.0)
    return builder.snapshot()


def test_state_line_of_the_real_race(sample_datagrams):
    state = real_state(sample_datagrams)
    line = monitor.describe_state(state)
    assert line.startswith("lap 8/13 P7 | ahead COLAPINTO +")
    assert "| medium 2 laps, wear 16% | fuel +2.2 laps | clear" in line
    assert "safety car" not in line and "pits" not in line
    assert monitor.describe_session(state.session) == "race at Silverstone, 13 laps"


def test_state_line_with_safety_car_pits_and_missing_values():
    state = sample_race_state()
    state = replace(
        state,
        session=replace(state.session, safety_car=SafetyCarStatus.VIRTUAL, total_laps=None),
        player=replace(
            state.player,
            position=None,
            compound_visual=None,
            tyre_age_laps=None,
            wear_pct=None,
            fuel_remaining_laps=None,
            pit_status=PitStatus.PITTING,
        ),
    )
    line = monitor.describe_state(state)
    assert line.startswith("lap 12 P- | ahead - | behind - | - - laps, wear - | fuel -")
    assert line.endswith("safety car: virtual | in the pits")


def event(kind, car_index=None, **data):
    return GameEvent(type=kind, timestamp=1.0, car_index=car_index, data=data)


def test_event_lines(sample_datagrams):
    state = real_state(sample_datagrams)
    describe = monitor.describe_event
    assert describe(event(GameEventType.LIGHTS_OUT), state) == "lights out"
    assert (
        describe(event(GameEventType.FASTEST_LAP, 15, lap_time_ms=91534), state)
        == "fastest lap: NORRIS 91.534"
    )
    assert (
        describe(event(GameEventType.COLLISION, 15, other_car_index=19), state)
        == "contact: NORRIS and LECLERC"
    )
    assert describe(event(GameEventType.RETIREMENT, 3, reason_code=0), state) == (
        "retirement: TSUNODA"
    )
    assert (
        describe(event(GameEventType.PENALTY_ISSUED, 3, penalty="time_penalty", time_s=5), state)
        == "stewards: time penalty (5s) for TSUNODA"
    )
    assert (
        describe(event(GameEventType.PENALTY_ISSUED, 3, penalty="warning", time_s=None), state)
        == "stewards: warning for TSUNODA"
    )
    assert (
        describe(
            event(GameEventType.SAFETY_CAR, status=SafetyCarStatus.FULL, phase="deployed"), state
        )
        == "safety car (full): deployed"
    )
    assert (
        describe(event(GameEventType.UDP_ACTION, action=1, pressed=True), state)
        == "UDP Action 1 pressed"
    )
    # Overtakes are told only when the player is in them.
    assert describe(event(GameEventType.OVERTAKE, 15, overtaken_car_index=7), state) is None
    assert (
        describe(event(GameEventType.OVERTAKE, 19, overtaken_car_index=7), state)
        == "LECLERC overtakes HAMILTON"
    )
    # Before there is a state, cars are numbers.
    assert describe(event(GameEventType.RETIREMENT, 3), None) == "retirement: car 3"
