"""The scenarios of clients.py with aioquic. `run_client` in ../quic-server/contract.py describes the command
line. The program closes its connections with H3_NO_ERROR."""
import asyncio, gzip, hashlib, os, sys
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "quic-server"))
from aioquic.h3.connection import H3Connection
from aioquic.h3.events import DataReceived, HeadersReceived
from aioquic.quic import events
from contract import Peer, pattern, run_client

NO_ERROR, INTERNAL_ERROR, CANCELLED = 0x100, 0x102, 0x10C


class Response:
    """What the server has sent for one request."""

    def __init__(self):
        self.fields, self.data, self.ended, self.reset, self.stopped = {}, bytearray(), False, None, None

    @property
    def status(self):
        return int(self.fields.get(b":status", 0))


class Client(Peer):
    def __init__(self, *arguments, **others):
        super().__init__(*arguments, **others)
        self.http, self.responses = None, {}

    def quic_event_received(self, event):
        response = self.responses.get(getattr(event, "stream_id", None))
        if isinstance(event, events.ProtocolNegotiated):
            self.http = H3Connection(self._quic)
        elif isinstance(event, events.ConnectionTerminated):
            self.end = event
        elif isinstance(event, events.StreamReset) and response:
            response.reset = event.error_code
        elif isinstance(event, events.StopSendingReceived) and response:
            response.stopped = event.error_code
        elif isinstance(event, events.StreamDataReceived):
            for item in self.http.handle_event(event):
                self.receive(self.responses[item.stream_id], item)
        self.changed.set()

    def receive(self, response, item):
        if isinstance(item, HeadersReceived):
            response.fields = dict(item.headers)
        elif isinstance(item, DataReceived):
            response.data += item.data
        response.ended = response.ended or item.stream_ended

    def start(self, path, method="GET", content=None, end=True, **fields):
        """Sends a request, or its beginning when `end` is not set; returns its stream."""
        stream = self._quic.get_next_available_stream_id()
        self.responses[stream] = Response()
        head = [(b":method", method.encode()), (b":scheme", b"https"), (b":authority", b"peer.test"), (b":path", path.encode()),
                *((name.replace("_", "-").encode(), value.encode()) for name, value in fields.items())]
        self.http.send_headers(stream, head, end and content is None)
        if content is not None:
            self.send(stream, content, end)
        self.transmit()
        return stream

    def send(self, stream, content, end=False):
        self.http.send_data(stream, content, end)
        self.transmit()

    async def finish(self, stream):
        """The whole response on one stream."""
        response = self.responses[stream]
        await self.until(lambda: response.ended or response.reset is not None)
        assert response.reset is None, f"stream {stream} was reset with {response.reset:#x}"
        return response

    async def fetch(self, path, method="GET", content=None, **fields):
        return await self.finish(self.start(path, method, content, **fields))


def digest(data):
    return f"{len(data)} {hashlib.sha256(data).hexdigest()}\n".encode()


async def expect(client, path, content, method="GET", sent=None, status=200, **fields):
    """A request whose response must have this status and content."""
    response = await client.fetch(path, method, sent, **fields)
    assert (response.status, bytes(response.data)) == (status, content), f"{method} {path} gave {response.status} with {len(response.data)} octets"
    return response


async def requests(client):
    """Every request of README.md."""
    for size in (0, 1, 10_000, 100_001):
        for kind in ("bytes", "pieces", "unsized"):
            response = await expect(client, f"/{kind}/{size}", pattern(size))
            length = response.fields.get(b"content-length")
            assert length == (None if kind == "unsized" else b"%d" % size), f"content-length {length} for /{kind}/{size}"
        data = os.urandom(size)
        await expect(client, "/echo", data, "POST", data)
        await expect(client, "/sha256", digest(data), "POST", data)
        await expect(client, "/early", b"early\n", "POST", data)
        await expect(client, "/unread", b"unread\n", "POST", data)
    coded = await client.fetch("/gzip/50000", accept_encoding="gzip")
    assert coded.fields[b"content-encoding"] == b"gzip" and gzip.decompress(coded.data) == pattern(50_000), "the coded response"
    await expect(client, "/slow/5/20", pattern(500))
    for status in (204, 304, 404, 418, 503):
        await expect(client, f"/status/{status}", b"" if status in (204, 304) else b"%d\n" % status, status=status)
    # There is no HEAD here, because aioquic then expects as many octets as content-length says.
    await expect(client, "/headers", b"GET https peer.test /headers\nuser-agent: peer\nx-first: 1\n", user_agent="peer", x_first="1")
    await expect(client, "/nothing", b"404\n", status=404)
    await expect(client, "/echo", b"405\n", status=405)
    aborted = client.responses[client.start("/abort/1000")]
    await client.until(lambda: aborted.reset is not None or aborted.ended)
    assert aborted.reset == INTERNAL_ERROR and pattern(1000).startswith(aborted.data), f"the aborted response: reset {aborted.reset}"


async def sequential(client, count):
    for at in range(count):
        await expect(client, f"/bytes/{at}", pattern(at))


async def concurrent(client, count, size):
    """All requests are open before the first one ends."""
    contents = {client.start("/echo", "POST", b"%d" % at, False): b"%d" % at for at in range(count)}
    for stream, content in contents.items():
        await client.until(lambda: client.responses[stream].data == content)
    for stream in contents:
        rest = os.urandom(size)
        contents[stream] += rest
        client.send(stream, rest, True)
    for stream, content in contents.items():
        assert (await client.finish(stream)).data == content, f"the echo on stream {stream}"


async def both(client, size):
    """Transfers in both directions at the same time."""
    data = os.urandom(size)
    await asyncio.gather(expect(client, "/sha256", digest(data), "POST", data), expect(client, f"/bytes/{size}", pattern(size)))


async def stalled(client, size):
    """An upload that stops in the middle delays neither its own connection nor another one."""
    data = os.urandom(size)
    async with client.connect() as other:
        stream = client.start("/sha256", "POST", data[:size // 2], False)
        for each in (other, client):
            await sequential(each, 20)
            await both(each, 200_000)
        client.send(stream, data[size // 2:], True)
        assert (await client.finish(stream)).data == digest(data), "the upload that waited"
        other.close(NO_ERROR)


async def cancelled(client):
    """Requests that are given up while the server answers and while it reads."""
    stream = client.start("/slow/1001/20")
    await client.until(lambda: client.responses[stream].data)
    client._quic.stop_stream(stream, CANCELLED)
    client.transmit()
    await client.until(lambda: client.responses[stream].reset is not None)
    stream = client.start("/sha256", "POST", b"some octets", False)
    await expect(client, "/bytes/10", pattern(10))
    client._quic.reset_stream(stream, CANCELLED)
    client._quic.stop_stream(stream, CANCELLED)
    client.transmit()
    await client.until(lambda: client.responses[stream].reset is not None)
    await both(client, 100_000)


async def shutdown(client):
    """A response that is open when the server begins its shutdown arrives completely, then the connection ends."""
    async with client.connect() as other:
        stream = client.start("/slow/20/50")
        await client.until(lambda: client.responses[stream].data)
        await expect(other, "/shutdown", b"shutdown\n")
        assert (await client.finish(stream)).data == pattern(2000), "the slow response"
        for each in (client, other):
            await each.wait_closed()
            assert (each.end.error_code, each.end.frame_type) == (NO_ERROR, None), f"the end was {each.end}"


SCENARIOS = {item.__name__: item for item in (requests, sequential, concurrent, both, stalled, cancelled, shutdown)}

if __name__ == "__main__":
    asyncio.run(run_client(Client, "h3", SCENARIOS, NO_ERROR))
