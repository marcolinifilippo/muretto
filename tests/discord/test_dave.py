from __future__ import annotations

from types import SimpleNamespace

import pytest

discord = pytest.importorskip("discord")
from discord.voice_state import VoiceConnectionState  # noqa: E402

from muretto.discord import dave  # noqa: E402


class FakeSession:
    def __init__(self, fail: bool = False) -> None:
        self.calls: list[tuple] = []
        self.fail = fail

    def prepare_transition(self, transition_id: int, version: int) -> None:
        self.calls.append(("prepare", transition_id, version))
        if self.fail:
            raise RuntimeError("boom")

    def execute_transition(self, transition_id: int) -> bool:
        self.calls.append(("execute", transition_id))
        return True


def state(session) -> SimpleNamespace:
    return SimpleNamespace(
        dave_pending_transitions={5: 1},
        dave_protocol_version=0,
        dave_downgraded=False,
        dave_session=session,
    )


@pytest.fixture
def restore_discord(monkeypatch):
    monkeypatch.setattr(
        VoiceConnectionState, "_execute_transition", VoiceConnectionState._execute_transition
    )


async def test_the_fix_signals_davey_then_runs_discord_py(restore_discord, monkeypatch) -> None:
    monkeypatch.setattr(discord, "version_info", discord.version_info._replace(major=2, minor=7))
    assert dave.apply_dave_fix()
    assert dave.apply_dave_fix()  # twice is the same as once
    session = FakeSession()
    connection = state(session)
    await VoiceConnectionState._execute_transition(connection, 5)
    assert session.calls == [("prepare", 5, 1), ("execute", 5)]
    assert connection.dave_protocol_version == 1  # discord.py's own bookkeeping still ran


async def test_a_davey_error_does_not_stop_discord_py(restore_discord, monkeypatch) -> None:
    monkeypatch.setattr(discord, "version_info", discord.version_info._replace(major=2, minor=7))
    dave.apply_dave_fix()
    connection = state(FakeSession(fail=True))
    await VoiceConnectionState._execute_transition(connection, 5)
    assert connection.dave_protocol_version == 1


def test_another_discord_py_version_is_left_alone(restore_discord, monkeypatch) -> None:
    monkeypatch.setattr(discord, "version_info", discord.version_info._replace(minor=9))
    before = VoiceConnectionState._execute_transition
    assert dave.apply_dave_fix() is False
    assert VoiceConnectionState._execute_transition is before


def test_encryption_ready() -> None:
    assert dave.encryption_ready(None)
    assert dave.encryption_ready(SimpleNamespace(dave_protocol_version=0, can_encrypt=False))
    assert not dave.encryption_ready(SimpleNamespace(dave_protocol_version=1, can_encrypt=False))
    assert dave.encryption_ready(SimpleNamespace(dave_protocol_version=1, can_encrypt=True))
