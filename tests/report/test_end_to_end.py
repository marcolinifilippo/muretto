"""The report area with the real telemetry area and the simulated race, no mocks.

The simulator's packets go through the real parser and state builder, so these tests also
guard against the report drifting away from what ``telemetry`` really publishes.
"""

import asyncio
import socket
from pathlib import Path

from muretto import cli
from muretto.app import AppContext
from muretto.core.bus import STATE_UPDATED, EventBus
from muretto.core.catalog import Catalog
from muretto.core.config import Config, TelemetryConfig
from muretto.report import analysis, archive, library
from muretto.report.module import ReportModule
from muretto.report.session import load_session
from muretto.sim.command import frames
from muretto.sim.race import SimRace
from muretto.telemetry.module import TelemetryModule

LAPS = 8
SPEED = 10.0  # simulated seconds per send round: laps still count, the test is quick
START = 1_800_000_000.0


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def run_simulated_race(root: Path, *, stop_after_s: float | None = None) -> None:
    """Play the simulated race through telemetry into the report module."""
    config = Config(
        path=None,
        telemetry=TelemetryConfig(host="127.0.0.1", port=free_port(), publish_hz=60.0),
        raw={"report": {"directory": str(root)}},
    )
    bus = EventBus()
    ctx = AppContext(config=config, bus=bus, catalog=Catalog({}))
    telemetry, report = TelemetryModule(ctx), ReportModule(ctx)
    await report.start()
    await telemetry.start()
    try:
        for number, (datagrams, _events) in enumerate(frames(SimRace(laps=LAPS, seed=1), SPEED)):
            seconds = number * SPEED / 20
            if stop_after_s is not None and seconds > stop_after_s:
                break
            for data in datagrams:
                telemetry._on_packet(data, START + seconds)
            state = telemetry.builder.snapshot()
            if state is not None:
                await bus.publish(STATE_UPDATED, state)
            if number % 5 == 0:
                await asyncio.sleep(0)  # let the telemetry event loop publish game events
        await asyncio.sleep(0.1)
    finally:
        await telemetry.stop()
        await report.stop()


async def test_a_simulated_race_ends_in_a_complete_report(tmp_path):
    root = tmp_path / "sessions"
    await run_simulated_race(root)

    (entry,) = library.list_sessions(root)
    assert entry.status == "complete"
    data = load_session(entry.path)
    assert not data.partial
    assert len({row["car"] for row in data.laps}) == 20
    summary = analysis.summarise(data)
    assert summary.track == "Silverstone"
    assert summary.laps_completed == LAPS  # the final lap, closed by the flag, is there
    assert summary.final_position is not None
    assert summary.pit_stops is not None and summary.pit_stops >= 1
    assert analysis.neutralised_laps(data)  # the simulator sends out a safety car
    assert len(analysis.classification(data)) == 20

    page = (entry.path / "report.html").read_text(encoding="utf-8")
    for heading in ("Risultato", "Tempi sul giro", "Posizione giro per giro", "Tratti e degrado"):
        assert f"<h2>{heading}</h2>" in page
    assert "Report parziale" not in page
    assert 'class="sc-band"' in page
    assert "LECLERC" in page


async def test_a_race_cut_off_halfway_still_gives_a_partial_report(tmp_path):
    root = tmp_path / "sessions"
    await run_simulated_race(root, stop_after_s=420)  # about four laps in

    (entry,) = library.list_sessions(root)
    assert entry.status == "partial"
    data = load_session(entry.path)
    assert data.partial
    assert 2 <= analysis.summarise(data).laps_completed < LAPS
    page = (entry.path / "report.html").read_text(encoding="utf-8")
    assert "Report parziale" in page
    assert "<h2>Tempi sul giro</h2>" in page


async def test_a_simulated_session_moves_to_another_computer(tmp_path, monkeypatch):
    await run_simulated_race(tmp_path / "pc1")
    monkeypatch.chdir(tmp_path)
    one = tmp_path / "one.toml"
    one.write_text(f'[report]\ndirectory = "{(tmp_path / "pc1").as_posix()}"\n', encoding="utf-8")
    two = tmp_path / "two.toml"
    two.write_text(f'[report]\ndirectory = "{(tmp_path / "pc2").as_posix()}"\n', encoding="utf-8")
    assert cli.main(["--config", str(one), "export", "-o", "race" + archive.SUFFIX]) == 0
    assert cli.main(["--config", str(two), "import", "race" + archive.SUFFIX]) == 0
    assert cli.main(["--config", str(two), "report", "--lang", "en"]) == 0
    (entry,) = library.list_sessions(tmp_path / "pc2")
    assert "<h2>Result</h2>" in (entry.path / "report.html").read_text(encoding="utf-8")
    original = load_session(library.list_sessions(tmp_path / "pc1")[0].path)
    assert analysis.summarise(load_session(entry.path)).final_position == (
        analysis.summarise(original).final_position
    )
