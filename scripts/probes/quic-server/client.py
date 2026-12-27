"""The scenarios of clients.py with aioquic. `run_client` in contract.py describes the command line. The program
closes the connection with the code 7."""
import asyncio, collections, hashlib, os
from aioquic.quic import events
from aioquic.tls import Epoch
from contract import Peer, pattern, run_client, say


class Stream:
    """What the server has sent on one stream."""

    def __init__(self):
        self.data, self.ended, self.reset, self.stopped = bytearray(), False, None, None


class Client(Peer):
    def __init__(self, *arguments, **others):
        super().__init__(*arguments, **others)
        self.streams, self.updates, self.updated_at = collections.defaultdict(Stream), 0, 0

    def quic_event_received(self, event):
        if isinstance(event, events.StreamDataReceived):
            stream = self.streams[event.stream_id]
            stream.data += event.data
            stream.ended = stream.ended or event.end_stream
        elif isinstance(event, events.StreamReset):
            self.streams[event.stream_id].reset = event.error_code
        elif isinstance(event, events.StopSendingReceived):
            self.streams[event.stream_id].stopped = event.error_code
        elif isinstance(event, events.ConnectionTerminated):
            self.end = event
        self.changed.set()

    def send(self, known, data, end=False):
        self._quic.send_stream_data(known, data, end)
        self.transmit()

    def open(self, data, end=False, one_way=False):
        known = self._quic.get_next_available_stream_id(is_unidirectional=one_way)
        self.send(known, data, end)
        return known

    async def answer(self, known):
        """The whole answer of the server on one stream."""
        stream = self.streams[known]
        await self.until(lambda: stream.ended or stream.reset is not None)
        assert stream.reset is None, f"stream {known} was reset with {stream.reset}"
        return bytes(stream.data)

    async def request(self, data):
        return await self.answer(self.open(data, True))

    def update(self):
        """Starts a key update if a packet of the last one was acknowledged (RFC 9001 6.1)."""
        if self._quic._spaces[Epoch.ONE_RTT].largest_acked_packet >= self.updated_at:
            self.updates, self.updated_at = self.updates + 1, self._quic._packet_number
            self.request_key_update()
            # aioquic forgets its old keys at once, so it reads nothing until the server has seen a packet under
            # the new ones. Without data to send it would wait for ever.
            self._quic.send_ping(self.updates)
            self.transmit()


async def echo(client, size=100):
    data = os.urandom(size)
    assert await client.request(b"echo\n" + data) == data, f"the echo of {size} octets"


async def concurrent(client, count, size):
    """All streams are open before the first one ends."""
    contents = {client.open(b"echo\n" + str(at).encode()): str(at).encode() for at in range(count)}
    for known, start in contents.items():
        await client.until(lambda: client.streams[known].data == start)
    for known in contents:
        rest = os.urandom(size)
        contents[known] += rest
        client.send(known, rest, True)
    for known, content in contents.items():
        assert await client.answer(known) == content, f"the echo on stream {known}"


async def sequential(client, count):
    for at in range(count):
        assert await client.request(b"echo\n%d" % at) == b"%d" % at, f"the echo on stream {at}"


async def upload(client, size):
    data = os.urandom(size)
    expected = b"%d %s\n" % (size, hashlib.sha256(data).hexdigest().encode())
    assert await client.request(b"sink\n" + data) == expected, f"the digest of {size} octets"


async def download(client, size):
    assert await client.request(b"send %d\n" % size) == pattern(size), f"{size} octets of the pattern"


async def both(client, size):
    await asyncio.gather(upload(client, size), download(client, size))


async def one_way(client, count, size):
    known = client.open(b"open %d %d\n" % (count, size), True)
    for at in range(count):
        assert await client.answer(4 * at + 3) == pattern(size), f"stream {at} of the server"
    assert await client.answer(known) == b"opened %d\n" % count
    data = os.urandom(size)
    say("sent", size, hashlib.sha256(data).hexdigest())
    known = client.open(data, True, one_way=True)
    # The close must not overtake the data.
    while known in client._quic._streams and not client._quic._streams[known].sender.is_finished:
        await asyncio.sleep(0.01)


async def codes(client):
    """Resets and stops in both directions keep their codes."""
    known = client.open(b"reset 1000 77\n")
    await client.until(lambda: client.streams[known].reset == 77)
    known = client.open(b"stop 55\n")
    await client.until(lambda: client.streams[known].stopped == 55)
    assert await client.answer(known) == b"stopped\n"
    known = client.open(b"echo\nsome octets")
    await client.until(lambda: client.streams[known].data == b"some octets")
    client._quic.reset_stream(known, 99)
    client.transmit()
    await client.until(lambda: client.streams[known].reset == 99)
    known = client.open(b"send 100000000\n")
    await client.until(lambda: client.streams[known].data)
    client._quic.stop_stream(known, 1234)
    client.transmit()
    await client.until(lambda: client.streams[known].reset == 1234)
    await echo(client)


async def closed(client, code):
    """The server closes the connection with a code."""
    client.open(b"close %d\n" % code)
    await client.wait_closed()
    assert (client.end.error_code, client.end.frame_type) == (code, None), f"the end was {client.end}"


async def updates(client, count):
    """Key updates between requests, and others while data flows in both directions."""
    for _ in range(count):
        client.update()
        await echo(client, 5000)
    before, transfer = client.updates, asyncio.create_task(both(client, 4 << 20))
    while not transfer.done():
        await asyncio.sleep(0.05)
        client.update()
    await transfer
    assert before > 1 and client.updates > before + 1, f"{before} and {client.updates - before} key updates"


async def pause(client, milliseconds):
    """Silence, then the connection must still work."""
    await echo(client)
    await asyncio.sleep(milliseconds / 1000)
    await echo(client)


SCENARIOS = {item.__name__: item for item in (echo, concurrent, sequential, upload, download, both, one_way, codes, closed, updates, pause)}


if __name__ == "__main__":
    asyncio.run(run_client(Client, "echo", SCENARIOS, 7))
