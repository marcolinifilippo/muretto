import asyncio
import socket
from dataclasses import replace
from pathlib import Path

from muretto.app import AppContext
from muretto.core.bus import (
    GAME_EVENT,
    PTT_PRESSED,
    PTT_RELEASED,
    SESSION_ENDED,
    SESSION_STARTED,
    STATE_UPDATED,
    EventBus,
)
from muretto.core.catalog import Catalog
from muretto.core.config import Config, TelemetryConfig
from muretto.core.types import GameEventType, RaceState, SessionType
from muretto.telemetry import create_module


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_module(ptt_action: int = 1, **telemetry):
    config = Config(
        path=None,
        telemetry=TelemetryConfig(
            host="127.0.0.1",
            port=free_port(),
            publish_hz=50.0,
            ptt_action=ptt_action,
            **telemetry,
        ),
    )
    ctx = AppContext(config=config, bus=EventBus(), catalog=Catalog.load())
    states: list[RaceState] = []
    ctx.bus.subscribe(STATE_UPDATED, states.append)
    return create_module(ctx), states


async def send(port: int, datagrams, receiver=None) -> None:
    """Send the datagrams in bursts of 20.

    With ``receiver`` every burst is acknowledged before the next one, so the socket
    buffer cannot overflow and no datagram is lost, however slow the machine is.
    """
    already = receiver.stats.packets if receiver is not None else 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for number, data in enumerate(datagrams):
            sock.sendto(data, ("127.0.0.1", port))
            if number % 20 != 19 and number != len(datagrams) - 1:
                continue
            if receiver is None:
                await asyncio.sleep(0.001)  # let the receiver drain its buffer
                continue
            async with asyncio.timeout(5):
                while receiver.stats.packets < already + number + 1:
                    await asyncio.sleep(0.001)


async def test_real_packets_over_udp_become_published_states(sample_datagrams):
    module, states = make_module()
    await module.start()
    try:
        await send(module.receiver.port, sample_datagrams[-1500:], module.receiver)
        async with asyncio.timeout(5):
            while not states:
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.05)
    finally:
        await module.stop()
    last = states[-1]
    assert last.session.session_type is SessionType.RACE
    assert last.session.track_name == "Silverstone"
    assert last.player.driver_name == "LECLERC"
    assert last.player.current_lap == 8
    assert len(states) > 1
    assert module.parser.stats.malformed == 0


async def test_nothing_is_published_without_news_or_from_garbage():
    module, states = make_module()
    await module.start()
    try:
        await send(module.receiver.port, [b"", b"not a packet", bytes(2000)])
        await asyncio.sleep(0.1)
    finally:
        await module.stop()
    assert states == []
    # Windows does not hand an empty datagram to asyncio (the CI run received 2 of 3).
    assert module.receiver.stats.packets >= 2
    assert module.parser.stats.parsed == 0


async def test_stop_frees_the_port_and_can_be_called_twice():
    module, _ = make_module()
    await module.start()
    port = module.receiver.port
    await module.stop()
    await module.stop()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", port))


def test_publish_rate_comes_from_the_config():
    assert replace(TelemetryConfig(), publish_hz=10.0).publish_hz == 10.0


async def run_button_sample(button_datagrams, ptt_action: int, expected: int) -> list[str]:
    """Replay the buttons and return what the bus saw, once ``expected`` entries arrived."""
    module, _ = make_module(ptt_action)
    log: list[str] = []
    bus = module._bus
    bus.subscribe(PTT_PRESSED, lambda _: log.append("pressed"))
    bus.subscribe(PTT_RELEASED, lambda _: log.append("released"))
    bus.subscribe(
        GAME_EVENT,
        lambda e: (
            log.append(f"action{e.data['action']}") if e.type is GameEventType.UDP_ACTION else None
        ),
    )
    await module.start()
    try:
        await send(module.receiver.port, button_datagrams, module.receiver)
        # The events are published a little after the datagrams arrive: wait for them
        # instead of for a fixed time.
        async with asyncio.timeout(5):
            while len(log) < expected:
                await asyncio.sleep(0.005)
        await asyncio.sleep(0.02)  # and let anything unexpected show up too
    finally:
        await module.stop()
    return log


async def test_the_talk_button_becomes_ptt_pressed_and_released(button_datagrams):
    # Six presses of action 1 with one of action 2 in between, see data/README.md.
    press = ["action1", "pressed", "action1", "released"]
    expected = press * 4 + ["action2", "action2"] + press * 2
    log = await run_button_sample(button_datagrams, ptt_action=1, expected=len(expected))
    assert log == expected


async def test_the_talk_button_follows_the_config(button_datagrams):
    log = await run_button_sample(button_datagrams, ptt_action=2, expected=16)
    assert [entry for entry in log if not entry.startswith("action")] == ["pressed", "released"]
    assert log.count("action1") == 12


# --------------------------------------------------------------------- sessions


def drain(module) -> list[tuple[str, object]]:
    out = []
    while not module._pending.empty():
        out.append(module._pending.get_nowait())
    return out


def feed_all(module, datagrams, start: float = 0.0) -> list[tuple[str, object]]:
    for number, data in enumerate(datagrams):
        module._on_packet(data, start + number)
    return drain(module)


def session_log(published) -> list[tuple[str, str]]:
    return [
        (topic, payload.session_type.value)
        for topic, payload in published
        if topic in (SESSION_STARTED, SESSION_ENDED)
    ]


def test_sessions_of_the_real_recording_start_and_end_once(sample_datagrams):
    module, _ = make_module()
    published = feed_all(module, sample_datagrams)
    assert session_log(published) == [
        (SESSION_STARTED, "practice"),
        (SESSION_ENDED, "practice"),  # no goodbye from the game: closed by the next one
        (SESSION_STARTED, "qualifying"),
        (SESSION_ENDED, "qualifying"),  # the game's own "session ended"
        (SESSION_STARTED, "race"),
    ]
    started = [payload for topic, payload in published if topic == SESSION_STARTED]
    assert started[-1].track_name == "Silverstone"
    assert started[-1].total_laps == 13
    assert module.builder.snapshot().session.session_type is SessionType.RACE


def event_datagram(sample_datagrams, code: bytes, like: bytes, detail: bytes = b"") -> bytes:
    """An event packet with the header (session, clock) of the packet ``like``."""
    template = next(d for d in sample_datagrams if d[6] == 3)
    body = code + detail.ljust(len(template) - 33, b"\x00")
    return like[:6] + bytes([3]) + like[7:29] + body


def test_session_end_releases_a_held_talk_button(sample_datagrams):
    module, _ = make_module()
    feed_all(module, sample_datagrams)
    last = sample_datagrams[-1]
    held = (0x00100000).to_bytes(4, "little")
    published = feed_all(module, [event_datagram(sample_datagrams, b"BUTN", last, held)])
    assert [(t, p_.data["pressed"]) for t, p_ in published] == [(GAME_EVENT, True)]
    published = feed_all(module, [event_datagram(sample_datagrams, b"SEND", last)])
    topics = [topic for topic, _ in published]
    assert topics == [GAME_EVENT, GAME_EVENT, SESSION_ENDED]
    assert published[0][1].type is GameEventType.SESSION_ENDED
    assert published[1][1].data == {"action": 1, "pressed": False}
    # A second goodbye changes nothing.
    assert session_log(feed_all(module, [event_datagram(sample_datagrams, b"SEND", last)])) == []


def test_the_same_session_starting_again_is_a_restart(sample_datagrams):
    module, _ = make_module()
    feed_all(module, sample_datagrams)
    assert len(module.builder.snapshot().lap_history) == 7
    race_uid = sample_datagrams[-1][7:15]
    race = [d for d in sample_datagrams if d[7:15] == race_uid]
    # "Restart session" from the pause menu: the race begins again under the same id.
    published = feed_all(module, race[:300])
    assert session_log(published) == [(SESSION_ENDED, "race"), (SESSION_STARTED, "race")]
    state = module.builder.snapshot()
    assert state.player.current_lap == 1
    assert state.lap_history == ()
    assert len(state.player.stints) == 1


def test_overtakes_are_only_published_in_a_race(sample_datagrams):
    """Seen online: a qualifying session floods "overtakes" as lap times change."""
    module, _ = make_module()
    race_uid = sample_datagrams[-1][7:15]
    before_race = [d for d in sample_datagrams if d[7:15] != race_uid]

    def overtakes(published) -> int:
        return sum(
            1
            for topic, payload in published
            if topic == GAME_EVENT and payload.type is GameEventType.OVERTAKE
        )

    feed_all(module, before_race)
    fake = event_datagram(sample_datagrams, b"OVTK", before_race[-1], bytes([3, 4]))
    assert overtakes(feed_all(module, [fake])) == 0
    published = feed_all(module, [d for d in sample_datagrams if d[7:15] == race_uid])
    # 289 in the whole recording: the other 88 were "overtakes" of the qualifying.
    assert overtakes(published) == 201


def test_events_of_finished_sessions_are_dropped(sample_datagrams):
    module, _ = make_module()
    feed_all(module, sample_datagrams)
    first = sample_datagrams[0]  # belongs to the practice session, long gone
    assert feed_all(module, [event_datagram(sample_datagrams, b"CHQF", first)]) == []
    # Buttons are the exception: they also arrive from the menus.
    held = (0x00100000).to_bytes(4, "little")
    published = feed_all(module, [event_datagram(sample_datagrams, b"BUTN", first, held)])
    assert len(published) == 1


# --------------------------------------------------------------------- lap traces

LAP_SAMPLE = Path(__file__).parents[1] / "coach" / "data" / "silverstone_laps.murec.gz"


def test_lap_traces_are_published_as_laps_end():
    from muretto.core.bus import LAP_COMPLETED
    from muretto.telemetry.recording import read_recording

    module, _ = make_module()
    published = feed_all(module, [data for _, data in read_recording(LAP_SAMPLE)])
    traces = [payload for topic, payload in published if topic == LAP_COMPLETED]
    complete = {
        trace.context.car_index: trace.context.lap_time_ms for trace in traces if trace.complete
    }
    assert complete == {19: 89_905, 3: 92_087, 18: 91_387}
    # The state goes on as before next to the traces.
    assert module.builder.snapshot() is not None


def test_a_failing_lap_builder_does_not_stop_the_state(sample_datagrams, caplog):
    module, _ = make_module()

    def broken(packet):
        raise RuntimeError("boom")

    module.laps.feed = broken
    published = feed_all(module, sample_datagrams[-500:])
    assert module.builder.snapshot() is not None
    assert module._lap_failures == module.parser.stats.parsed
    assert sum("Cannot build the lap traces" in r.message for r in caplog.records) == 1
    assert all(topic != "lap.completed" for topic, _ in published)


async def test_the_raw_packets_are_saved_when_asked(sample_datagrams, tmp_path):
    from muretto.telemetry.recording import read_recording

    module, _ = make_module(save_recording=True, recordings_directory=str(tmp_path / "rec"))
    await module.start()
    try:
        await send(module.receiver.port, sample_datagrams[:300], module.receiver)
    finally:
        await module.stop()
    [path] = list((tmp_path / "rec").iterdir())
    assert path.name.endswith(".murec.gz")
    saved = [data for _, data in read_recording(path)]
    assert saved == list(sample_datagrams[:300])


async def test_nothing_is_saved_by_default(sample_datagrams, tmp_path):
    module, _ = make_module(recordings_directory=str(tmp_path / "rec"))
    await module.start()
    try:
        await send(module.receiver.port, sample_datagrams[:50], module.receiver)
    finally:
        await module.stop()
    assert module.recording is None and not (tmp_path / "rec").exists()


async def test_a_recording_that_cannot_be_written_does_not_stop_the_race(
    sample_datagrams, tmp_path, caplog
):
    blocked = tmp_path / "file"
    blocked.write_text("a file where the folder should be")
    module, states = make_module(save_recording=True, recordings_directory=str(blocked))
    await module.start()
    try:
        await send(module.receiver.port, sample_datagrams[-300:], module.receiver)
        async with asyncio.timeout(5):
            while not states:
                await asyncio.sleep(0.02)
    finally:
        await module.stop()
    assert any("Recording not saved" in r.message for r in caplog.records)


async def test_forward_in_the_config_sends_every_packet_on():
    import socket

    sink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sink.bind(("127.0.0.1", 0))
    sink.setblocking(False)
    try:
        module, _ = make_module(forward=[f"127.0.0.1:{sink.getsockname()[1]}"])
        await module.start()
        try:
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.sendto(b"not a game packet", ("127.0.0.1", module.receiver.port))
            probe.close()
            async with asyncio.timeout(2):
                while True:
                    try:
                        got = sink.recv(100)
                        break
                    except BlockingIOError:
                        await asyncio.sleep(0.01)
            assert got == b"not a game packet"  # forwarded before it is parsed
        finally:
            await module.stop()
    finally:
        sink.close()
