from pathlib import Path

import pytest

from muretto.telemetry.packets import Packet, Parser
from muretto.telemetry.recording import read_recording

SAMPLE = Path(__file__).parent / "data" / "silverstone_laps.murec.gz"


@pytest.fixture(scope="session")
def lap_sample() -> tuple[tuple[float, Packet], ...]:
    """The parsed packets of data/README.md, with their arrival times."""
    parser = Parser()
    return tuple(
        (timestamp, packet)
        for timestamp, data in read_recording(SAMPLE)
        if (packet := parser.parse(data)) is not None
    )
