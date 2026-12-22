import asyncio
import sys
from pathlib import Path

import pytest

from muretto.app import App, AppContext, discover_modules
from muretto.core.bus import EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config

GOOD_AREA = """
class Probe:
    def __init__(self, ctx):
        self.ctx = ctx
        self.log = []

    async def start(self):
        self.log.append("start")

    async def stop(self):
        self.log.append("stop")


def create_module(ctx):
    return Probe(ctx)
"""


@pytest.fixture
def ctx() -> AppContext:
    return AppContext(config=Config(path=None), bus=EventBus(), catalog=Catalog({}))


@pytest.fixture
def fake_package(tmp_path: Path, monkeypatch) -> str:
    """A throwaway package with one working area, one empty, one broken, one failing."""
    name = "fakemuretto"
    root = tmp_path / name
    for area, source in {
        "good": GOOD_AREA,
        "empty": "",
        "broken": "import a_library_that_is_not_installed\n",
        "failing": "def create_module(ctx):\n    raise RuntimeError('no device')\n",
    }.items():
        (root / area).mkdir(parents=True)
        (root / area / "__init__.py").write_text(source, encoding="utf-8")
    (root / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield name
    for module in [m for m in sys.modules if m == name or m.startswith(f"{name}.")]:
        del sys.modules[module]


def test_discovery_keeps_what_works_and_reports_the_rest(ctx, fake_package):
    areas = ("good", "empty", "broken", "failing", "absent")
    modules, missing = discover_modules(ctx, areas, package=fake_package)
    assert list(modules) == ["good"]
    assert missing == ["empty", "broken", "failing", "absent"]


def test_real_areas_are_importable(ctx):
    modules, missing = discover_modules(ctx)
    assert set(modules) | set(missing) == {
        "telemetry",
        "strategy",
        "aids",
        "radio",
        "conversation",
        "dashboard",
        "report",
        "coach",
        "engineer",
        "progress",
        "panel",
    }


async def test_app_starts_and_stops_modules(ctx, fake_package):
    modules, _ = discover_modules(ctx, ("good",), package=fake_package)
    app = App(ctx, modules)
    task = asyncio.create_task(app.run())
    await asyncio.sleep(0)
    assert modules["good"].log == ["start"]
    app.request_stop()
    await task
    assert modules["good"].log == ["start", "stop"]


async def test_app_stops_modules_when_cancelled(ctx, fake_package):
    modules, _ = discover_modules(ctx, ("good",), package=fake_package)
    task = asyncio.create_task(App(ctx, modules).run())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert modules["good"].log == ["start", "stop"]
