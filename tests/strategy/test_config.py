import pytest

from muretto.core.config import Config, ConfigError
from muretto.strategy.config import StrategyConfig


def test_defaults_when_the_section_is_missing():
    config = Config(path=None).section("strategy", StrategyConfig)
    assert config == StrategyConfig(max_events_per_lap=4, low_priority_reserve=2)


def test_values_from_the_file():
    raw = {"strategy": {"max_events_per_lap": 6, "low_priority_reserve": 1}}
    config = Config(path=None, raw=raw).section("strategy", StrategyConfig)
    assert (config.max_events_per_lap, config.low_priority_reserve) == (6, 1)


@pytest.mark.parametrize(
    "values",
    [
        {"max_events_per_lap": -1},
        {"max_events_per_lap": 2, "low_priority_reserve": 3},
        {"low_priority_reserve": -1},
        {"max_events_per_lap": "4"},
        {"max_event_per_lap": 4},  # typo
    ],
)
def test_bad_values_are_config_errors(values):
    with pytest.raises(ConfigError, match=r"\[strategy\]"):
        Config(path=None, raw={"strategy": values}).section("strategy", StrategyConfig)
