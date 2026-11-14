import asyncio
import socket

from muretto.telemetry.receiver import UdpReceiver


def send(port: int, *packets: bytes) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        for packet in packets:
            sock.sendto(packet, ("127.0.0.1", port))


async def wait_for(condition, timeout_s: float = 2.0) -> None:
    async with asyncio.timeout(timeout_s):
        while not condition():
            await asyncio.sleep(0.005)


async def test_packets_reach_the_handler_with_a_timestamp():
    received: list[tuple[bytes, float]] = []
    receiver = UdpReceiver("127.0.0.1", 0, lambda data, ts: received.append((data, ts)))
    await receiver.start()
    try:
        assert receiver.port != 0
        send(receiver.port, b"one", b"two")
        await wait_for(lambda: len(received) == 2)
    finally:
        await receiver.stop()
    assert [data for data, _ in received] == [b"one", b"two"]
    assert all(ts > 1_600_000_000 for _, ts in received)
    assert receiver.stats.packets == 2
    assert receiver.stats.bytes == 6
    assert receiver.stats.last_sender == "127.0.0.1"


async def test_a_failing_handler_does_not_stop_the_stream():
    seen: list[bytes] = []

    def handler(data: bytes, _: float) -> None:
        seen.append(data)
        if data == b"bad":
            raise RuntimeError("boom")

    receiver = UdpReceiver("127.0.0.1", 0, handler)
    await receiver.start()
    try:
        send(receiver.port, b"bad", b"good")
        await wait_for(lambda: len(seen) == 2)
    finally:
        await receiver.stop()
    assert receiver.stats.handler_errors == 1
    assert seen == [b"bad", b"good"]


async def test_stop_frees_the_port():
    receiver = UdpReceiver("127.0.0.1", 0, lambda *_: None)
    await receiver.start()
    port = receiver.port
    await receiver.stop()
    again = UdpReceiver("127.0.0.1", port, lambda *_: None)
    await again.start()
    await again.stop()
