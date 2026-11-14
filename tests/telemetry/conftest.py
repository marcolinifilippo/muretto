from pathlib import Path

import pytest

from muretto.telemetry.recording import read_recording

SAMPLE = Path(__file__).parent / "data" / "silverstone_quali_race.murec.gz"


@pytest.fixture(scope="session")
def sample_datagrams() -> tuple[bytes, ...]:
    """The raw packets of the real session described in data/README.md."""
    return tuple(data for _, data in read_recording(SAMPLE))


@pytest.fixture(scope="session")
def button_datagrams() -> tuple[bytes, ...]:
    """The raw packets of the UDP Action recording described in data/README.md."""
    return tuple(data for _, data in read_recording(SAMPLE.parent / "udp_actions.murec.gz"))
