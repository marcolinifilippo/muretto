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


class _Sink:
    """A UDP socket on a free local port that keeps what it receives."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.got: list[bytes] = []

    def drain(self) -> None:
        while True:
            try:
                self.got.append(self.sock.recvfrom(65535)[0])
            except BlockingIOError:
                return

    def close(self) -> None:
        self.sock.close()


async def _until(condition, timeout_s: float = 2.0) -> None:
    async with asyncio.timeout(timeout_s):
        while not condition():
            await asyncio.sleep(0.005)


async def test_every_packet_is_forwarded_unchanged_to_every_destination():
    one, two = _Sink(), _Sink()
    seen: list[bytes] = []
    receiver = UdpReceiver(
        "127.0.0.1",
        0,
        lambda data, _: seen.append(data),
        [("127.0.0.1", one.port), ("127.0.0.1", two.port)],
    )
    await receiver.start()
    packets = [bytes([n]) * (20 + n) for n in range(50)]
    try:
        send(receiver.port, *packets)
        await wait_for(lambda: len(seen) == 50)
        await _until(lambda: (one.drain(), two.drain(), len(one.got) == 50 == len(two.got))[2])
    finally:
        await receiver.stop()
        one.close()
        two.close()
    assert one.got == packets
    assert two.got == packets
    assert seen == packets
    assert receiver.stats.forwarded == 100
    assert receiver.stats.forward_errors == 0


async def test_a_destination_that_is_not_there_does_not_stop_anything():
    gone = _Sink()
    dead_port = gone.port
    gone.close()  # nobody listens there any more: the sends get "port unreachable"
    alive = _Sink()
    seen: list[bytes] = []
    receiver = UdpReceiver(
        "127.0.0.1",
        0,
        lambda data, _: seen.append(data),
        [("127.0.0.1", dead_port), ("127.0.0.1", alive.port)],
    )
    await receiver.start()
    try:
        for round_ in range(5):
            send(receiver.port, *[bytes([round_, n]) for n in range(20)])
            await asyncio.sleep(0.02)
        await wait_for(lambda: len(seen) == 100)
        await _until(lambda: (alive.drain(), len(alive.got) == 100)[1])
    finally:
        await receiver.stop()
        alive.close()
    assert len(seen) == 100  # the receiving never noticed
    assert receiver.stats.handler_errors == 0


async def test_a_name_that_does_not_resolve_is_skipped_and_the_rest_still_goes():
    alive = _Sink()
    seen: list[bytes] = []
    receiver = UdpReceiver(
        "127.0.0.1",
        0,
        lambda data, _: seen.append(data),
        [("no-such-host.invalid", 20778), ("127.0.0.1", alive.port)],
    )
    await receiver.start()
    try:
        send(receiver.port, b"hello")
        await wait_for(lambda: seen)
        await _until(lambda: (alive.drain(), bool(alive.got))[1])
    finally:
        await receiver.stop()
        alive.close()
    assert alive.got == [b"hello"]


async def test_forwarding_happens_before_the_handler_runs():
    sink = _Sink()
    order: list[str] = []
    receiver = UdpReceiver(
        "127.0.0.1", 0, lambda data, _: order.append("handler"), [("127.0.0.1", sink.port)]
    )
    real_send = receiver._forwarder.send
    receiver._forwarder.send = lambda data: (order.append("forward"), real_send(data))[1]
    await receiver.start()
    try:
        send(receiver.port, b"x")
        await wait_for(lambda: len(order) == 2)
    finally:
        await receiver.stop()
        sink.close()
    assert order == ["forward", "handler"]


def test_a_destination_that_cannot_keep_up_is_dropped_not_queued():
    """With a lot already waiting to be sent, the packet is counted as lost and never queued."""
    from muretto.telemetry.receiver import Forwarder, ReceiverStats

    class Transport:
        def __init__(self, waiting: int) -> None:
            self.waiting = waiting
            self.sent: list[tuple[bytes, tuple]] = []

        def get_write_buffer_size(self) -> int:
            return self.waiting

        def sendto(self, data: bytes, addr: tuple) -> None:
            self.sent.append((data, addr))

    stats = ReceiverStats()
    forwarder = Forwarder([("127.0.0.1", 1), ("127.0.0.1", 2)], stats)
    forwarder._targets = [("127.0.0.1", 1), ("127.0.0.1", 2)]
    forwarder._transport = Transport(Forwarder.MAX_BUFFERED + 1)  # type: ignore[assignment]
    forwarder.send(b"x")
    assert forwarder._transport.sent == [] and stats.forward_errors == 2 and stats.forwarded == 0
    forwarder._transport = Transport(0)  # type: ignore[assignment]
    forwarder.send(b"x")
    assert len(forwarder._transport.sent) == 2 and stats.forwarded == 2
