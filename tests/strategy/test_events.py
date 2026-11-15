import pytest

from muretto.core.testing import SAMPLE_TIMESTAMP
from muretto.core.types import Priority
from muretto.strategy.events import ONCE, EventSpec, index_specs
from tests.strategy.helpers import race_state

SPEC = EventSpec(
    type="gap.ahead_close",
    priority=Priority.NORMAL,
    valid_for_s=20.0,
    cooldown_s=60.0,
    example={"driver": "Russell", "gap_s": 0.8},
)


def test_make_fills_the_event_from_the_spec_and_the_state():
    state = race_state(t=10.0, lap=7)
    event = SPEC.make(state, {"driver": "Hamilton", "gap_s": 0.6})
    assert event.type == "gap.ahead_close"
    assert event.priority is Priority.NORMAL
    assert event.timestamp == SAMPLE_TIMESTAMP + 10.0
    assert event.valid_for_s == 20.0
    assert event.dedupe_key == "gap.ahead_close"
    assert event.lap == 7
    assert dict(event.data) == {"driver": "Hamilton", "gap_s": 0.6}


def test_make_with_key_priority_and_timestamp():
    event = SPEC.make(
        race_state(),
        {"driver": "Hamilton", "gap_s": 0.6},
        key="car5",
        priority=Priority.HIGH,
        timestamp=123.0,
    )
    assert event.dedupe_key == "gap.ahead_close:car5"
    assert event.priority is Priority.HIGH
    assert event.timestamp == 123.0


def test_the_data_is_read_only():
    event = SPEC.make(race_state(), {"driver": "Hamilton", "gap_s": 0.6})
    with pytest.raises(TypeError):
        event.data["gap_s"] = 0.0  # type: ignore[index]


@pytest.mark.parametrize(
    "data",
    [
        {"driver": "Hamilton"},  # missing key
        {"driver": "Hamilton", "gap_s": 0.6, "lap": 3},  # extra key
        {"driver": None, "gap_s": 0.6},  # None would be spoken as "None"
    ],
)
def test_make_refuses_data_that_does_not_match_the_example(data):
    with pytest.raises(ValueError, match=r"gap\.ahead_close"):
        SPEC.make(race_state(), data)


def test_a_missing_player_lap_gives_an_event_without_lap():
    assert SPEC.make(race_state(lap=None), {"driver": "X", "gap_s": 1.0}).lap is None


@pytest.mark.parametrize(
    "fields",
    [{"valid_for_s": 0.0}, {"cooldown_s": -1.0}, {"example": {"driver": None}}],
)
def test_bad_specs_are_refused(fields):
    values = {"type": "x", "priority": Priority.LOW, "valid_for_s": 1.0, "cooldown_s": ONCE}
    with pytest.raises(ValueError):
        EventSpec(**(values | fields))


def test_a_type_declared_twice_is_refused():
    with pytest.raises(ValueError, match="declared twice"):
        index_specs((SPEC, SPEC))
