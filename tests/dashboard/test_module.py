import pytest

from muretto.app import AppContext
from muretto.core.bus import EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config, ConfigError, parse_section
from muretto.dashboard import create_module
from muretto.dashboard.config import DashboardConfig


def make_ctx(raw: dict) -> AppContext:
    return AppContext(config=Config(path=None, raw=raw), bus=EventBus(), catalog=Catalog.load())


def test_defaults_keep_the_dashboard_off():
    assert DashboardConfig().enabled is False


@pytest.mark.parametrize("key,value", [("port", 0), ("port", 70000), ("update_hz", 0.5)])
def test_bad_values_are_rejected(key, value):
    with pytest.raises(ConfigError):
        parse_section("dashboard", DashboardConfig, {key: value}, None)


def test_unknown_key_is_rejected():
    with pytest.raises(ConfigError):
        parse_section("dashboard", DashboardConfig, {"prot": 1}, None)


async def test_disabled_module_starts_and_stops():
    module = create_module(make_ctx({}))
    await module.start()
    await module.stop()
