import json
from dataclasses import replace
from pathlib import Path

import pytest

from muretto.app import AppContext, discover_modules
from muretto.core.bus import (
    ENGINEER_EVENT,
    GAME_EVENT,
    RADIO_SPOKEN,
    SESSION_ENDED,
    SESSION_STARTED,
    STATE_UPDATED,
    EventBus,
)
from muretto.core.catalog import Catalog
from muretto.core.config import Config
from muretto.core.testing import (
    SAMPLE_TIMESTAMP,
    fake_engineer_events,
    fake_game_events,
    sample_race_state,
)
from muretto.core.types import MessageSource, Priority, RadioMessage
from muretto.report.module import ReportModule


@pytest.fixture
def bus() -> EventBus:
    return EventBus()


@pytest.fixture
def module(tmp_path: Path, bus: EventBus) -> ReportModule:
    config = Config(path=None, raw={"report": {"directory": str(tmp_path / "sessions")}})
    ctx = AppContext(config=config, bus=bus, catalog=Catalog({}))
    return ReportModule(ctx, clock=lambda: SAMPLE_TIMESTAMP + 1000)


def sessions(tmp_path: Path) -> list[Path]:
    root = tmp_path / "sessions"
    return sorted(root.iterdir()) if root.exists() else []


def read_lines(folder: Path, stream: str) -> list[dict]:
    text = (folder / f"{stream}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def meta(folder: Path) -> dict:
    return json.loads((folder / "meta.json").read_text(encoding="utf-8"))


async def play_lap(bus: EventBus, lap: int) -> None:
    state = sample_race_state(current_lap=lap)
    await bus.publish(STATE_UPDATED, replace(state, timestamp=SAMPLE_TIMESTAMP + lap * 85))


async def test_a_session_from_start_to_end(tmp_path, bus, module):
    await module.start()
    state = sample_race_state(current_lap=4)
    await bus.publish(SESSION_STARTED, state.session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    for event in fake_game_events():
        await bus.publish(GAME_EVENT, event)
    for event in fake_engineer_events():
        await bus.publish(ENGINEER_EVENT, event)
    message = RadioMessage(
        text="Box this lap.",
        lang="it",
        priority=Priority.HIGH,
        valid_for_s=20,
        source=MessageSource.RULE,
    )
    await bus.publish(RADIO_SPOKEN, message)
    await bus.publish(SESSION_ENDED, state.session)

    (folder,) = sessions(tmp_path)
    assert folder.name.endswith("-monza-race")
    assert meta(folder)["status"] == "complete"
    assert meta(folder)["ended_at"] == SAMPLE_TIMESTAMP + 1000
    assert len(read_lines(folder, "laps")) == 20
    types = [row["type"] for row in read_lines(folder, "game_events")]
    assert "udp_action" not in types
    assert "chequered_flag" in types
    assert len(read_lines(folder, "engineer_events")) == 6
    assert read_lines(folder, "engineer_events")[0]["priority"] == "LOW"
    (spoken,) = read_lines(folder, "radio")
    assert spoken["text"] == "Box this lap."
    assert spoken["priority"] == "HIGH"
    assert spoken["timestamp"] == SAMPLE_TIMESTAMP + 1000


async def test_stopping_mid_session_leaves_a_partial_recording(tmp_path, bus, module):
    await module.start()
    state = sample_race_state(current_lap=4)
    await bus.publish(SESSION_STARTED, state.session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    await module.stop()
    (folder,) = sessions(tmp_path)
    assert meta(folder)["status"] == "partial"
    assert "ended_at" not in meta(folder)
    assert len(read_lines(folder, "laps")) == 20


async def test_a_new_session_closes_the_previous_one(tmp_path, bus, module):
    await module.start()
    info = sample_race_state().session
    await bus.publish(SESSION_STARTED, info)
    await bus.publish(SESSION_STARTED, info)
    first, second = sessions(tmp_path)
    assert meta(first)["status"] == "partial"
    assert meta(second)["status"] == "partial"
    assert first.name != second.name


async def test_nothing_is_recorded_outside_a_session(tmp_path, bus, module):
    await module.start()
    await play_lap(bus, 4)
    for event in fake_engineer_events():
        await bus.publish(ENGINEER_EVENT, event)
    assert sessions(tmp_path) == []


async def test_after_stop_the_bus_is_ignored(tmp_path, bus, module):
    await module.start()
    await module.stop()
    await bus.publish(SESSION_STARTED, sample_race_state().session)
    assert sessions(tmp_path) == []


async def test_a_write_error_ends_the_recording_not_the_program(tmp_path, bus, module):
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state().session)

    def broken(stream, record):
        raise OSError("disk full")

    module.recorder.writer.append = broken  # type: ignore[union-attr]
    for event in fake_engineer_events():
        await bus.publish(ENGINEER_EVENT, event)  # must not raise
    assert module.recorder is None
    await bus.publish(SESSION_ENDED, None)  # nothing open: still fine


async def test_a_folder_that_cannot_be_made_does_not_stop_the_program(tmp_path, bus):
    blocker = tmp_path / "sessions"
    blocker.write_text("a file where the folder should go")
    config = Config(path=None, raw={"report": {"directory": str(blocker)}})
    module = ReportModule(AppContext(config=config, bus=bus, catalog=Catalog({})))
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state().session)
    assert module.recorder is None


def test_the_area_plugs_into_the_app(tmp_path, bus):
    ctx = AppContext(config=Config(path=None), bus=bus, catalog=Catalog({}))
    modules, _missing = discover_modules(ctx, areas=("report",))
    assert isinstance(modules["report"], ReportModule)


async def test_the_report_is_written_when_the_session_ends(tmp_path, bus, module):
    await module.start()
    state = sample_race_state(current_lap=4)
    await bus.publish(SESSION_STARTED, state.session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    await bus.publish(SESSION_ENDED, state.session)
    (folder,) = sessions(tmp_path)
    page = (folder / "report.html").read_text(encoding="utf-8")
    assert "<h2>Risultato</h2>" in page
    assert "Report parziale" not in page


async def test_stopping_mid_session_still_writes_a_partial_report(tmp_path, bus, module):
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state(current_lap=4).session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    await module.stop()
    (folder,) = sessions(tmp_path)
    assert "Report parziale" in (folder / "report.html").read_text(encoding="utf-8")


async def test_no_report_for_a_session_without_laps(tmp_path, bus, module):
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state().session)
    await bus.publish(SESSION_ENDED, sample_race_state().session)
    (folder,) = sessions(tmp_path)
    assert not (folder / "report.html").exists()


async def test_no_report_when_automatic_reports_are_off(tmp_path, bus):
    raw = {"report": {"directory": str(tmp_path / "sessions"), "auto_report": False}}
    ctx = AppContext(config=Config(path=None, raw=raw), bus=bus, catalog=Catalog({}))
    module = ReportModule(ctx, clock=lambda: SAMPLE_TIMESTAMP + 1000)
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state(current_lap=4).session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    await bus.publish(SESSION_ENDED, None)
    (folder,) = sessions(tmp_path)
    assert not (folder / "report.html").exists()


async def test_a_failing_report_does_not_break_the_session_end(tmp_path, bus, module, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("template bug")

    monkeypatch.setattr("muretto.report.module.write_report", broken)
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state(current_lap=4).session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    await bus.publish(SESSION_ENDED, None)  # must not raise
    (folder,) = sessions(tmp_path)
    assert meta(folder)["status"] == "complete"


async def test_old_sessions_are_removed_but_never_the_one_being_recorded(tmp_path, bus):
    root = tmp_path / "sessions"
    for index, name in enumerate(("old-1", "old-2")):
        folder = root / name
        folder.mkdir(parents=True)
        (folder / "meta.json").write_text(
            json.dumps({"format_version": 1, "started_at": 1000 + index}), encoding="utf-8"
        )
        (folder / "laps.jsonl").write_bytes(b"x" * 600 * 1024)
    raw = {"report": {"directory": str(root), "max_size_mb": 1}}
    ctx = AppContext(config=Config(path=None, raw=raw), bus=bus, catalog=Catalog({}))
    module = ReportModule(ctx, clock=lambda: SAMPLE_TIMESTAMP + 1000)
    await module.start()  # 1.2 MB over a 1 MB limit: the oldest goes
    assert sorted(p.name for p in root.iterdir()) == ["old-2"]
    await bus.publish(SESSION_STARTED, sample_race_state(current_lap=4).session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    live = module.recorder.directory
    await bus.publish(SESSION_ENDED, None)
    assert live.is_dir()  # the new session is the newest: kept


async def test_the_report_opens_in_the_browser_when_the_session_ends(
    tmp_path, bus, module, opened_urls
):
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state(current_lap=4).session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    assert opened_urls == []
    await bus.publish(SESSION_ENDED, None)
    assert len(opened_urls) == 1 and opened_urls[0].endswith("report.html")


async def test_no_browser_when_open_report_is_off(tmp_path, bus, opened_urls):
    raw = {"report": {"directory": str(tmp_path / "sessions"), "open_report": False}}
    ctx = AppContext(config=Config(path=None, raw=raw), bus=bus, catalog=Catalog({}))
    module = ReportModule(ctx, clock=lambda: SAMPLE_TIMESTAMP + 1000)
    await module.start()
    await bus.publish(SESSION_STARTED, sample_race_state(current_lap=4).session)
    await play_lap(bus, 4)
    await play_lap(bus, 5)
    await bus.publish(SESSION_ENDED, None)
    assert opened_urls == []
