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


class TransitionZeroSession(FakeSession):
    def __init__(self, ready: bool = False) -> None:
        super().__init__()
        self.ready = ready
        self.status = SimpleNamespace(name="active")
        self.epoch = 1

    def get_user_ids(self) -> list[int]:
        return [1, 2]


@pytest.fixture
def restore_gateway(monkeypatch):
    from discord.gateway import DiscordVoiceWebSocket

    async def original(self, msg: bytes) -> None:  # discord.py's own handling, not under test
        return None

    monkeypatch.setattr(DiscordVoiceWebSocket, "received_binary_message", original)
    monkeypatch.setattr(
        VoiceConnectionState, "_execute_transition", VoiceConnectionState._execute_transition
    )
    return DiscordVoiceWebSocket


def commit(transition_id: int) -> bytes:
    return b"\x00\x01" + bytes([29]) + transition_id.to_bytes(2, "big") + b"payload"


async def test_a_commit_with_transition_zero_is_applied_at_once(
    restore_gateway, monkeypatch
) -> None:
    monkeypatch.setattr(discord, "version_info", discord.version_info._replace(major=2, minor=7))
    dave.apply_dave_fix()
    session = TransitionZeroSession()
    ws = SimpleNamespace(_connection=SimpleNamespace(dave_session=session, dave_protocol_version=1))
    await restore_gateway.received_binary_message(ws, commit(0))
    assert session.calls == [("prepare", 0, 1), ("execute", 0)]


async def test_other_transitions_and_ready_sessions_are_left_alone(
    restore_gateway, monkeypatch
) -> None:
    monkeypatch.setattr(discord, "version_info", discord.version_info._replace(major=2, minor=7))
    dave.apply_dave_fix()
    waiting = TransitionZeroSession()
    ws = SimpleNamespace(_connection=SimpleNamespace(dave_session=waiting, dave_protocol_version=1))
    await restore_gateway.received_binary_message(ws, commit(7))  # the server will say execute
    ready = TransitionZeroSession(ready=True)
    ws = SimpleNamespace(_connection=SimpleNamespace(dave_session=ready, dave_protocol_version=1))
    await restore_gateway.received_binary_message(ws, commit(0))
    assert waiting.calls == [] and ready.calls == []


def test_describe_never_raises() -> None:
    assert "no voice connection" in dave.describe(None)
    connection = SimpleNamespace(
        dave_session=TransitionZeroSession(), dave_protocol_version=1, dave_pending_transitions={}
    )
    text = dave.describe(connection, members=2)
    assert "ready=False" in text and "group_members=2" in text and "channel_members=2" in text
