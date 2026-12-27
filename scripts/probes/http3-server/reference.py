"""The server of README.md with aioquic, so that run.py can be tried without a Sollang server.

usage: reference.py name=value ...

aioquic has no GOAWAY, no limit for field sections and no interim responses, so this program adds them. run.py
lists where aioquic differs from the RFCs.
"""
import asyncio, gzip, hashlib, os, sys, time
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "quic-server"))
import aioquic.asyncio.server as asyncio_server
import pylsqpack
from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.h3.connection import H3Connection, Setting, encode_frame, encode_uint_var
from aioquic.h3.events import DataReceived, HeadersReceived
from aioquic.quic import events
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.connection import QuicConnection
from aioquic.quic.packet import QuicProtocolVersion
from contract import pattern, read_identity, read_options, say

OPTIONS = read_options({"port": 0, "any": 0, "seconds": 60, "kind": 0, "window": 1 << 20, "streamwindow": 1 << 18, "bidi": 100,
                        "idle": 30_000, "retry": 0, "fields": 16_384, "table": 4096, "blocked": 16, "drain": 10_000})
HEADERS, GOAWAY = 1, 7
NO_ERROR, INTERNAL_ERROR, REJECTED, CANCELLED, INCOMPLETE = 0x100, 0x102, 0x10B, 0x10C, 0x10D


class Connection(QuicConnection):
    """aioquic's connection with the number of streams of the command line."""

    def __init__(self, **arguments):
        super().__init__(**arguments)
        self._local_max_streams_bidi.value = self._local_max_streams_bidi.sent = OPTIONS["bidi"]


class Http(H3Connection):
    """aioquic's HTTP/3 with the settings of the command line and GOAWAY."""

    def _init_connection(self):
        self._max_table_capacity, self._blocked_streams = OPTIONS["table"], OPTIONS["blocked"]
        self._decoder = pylsqpack.Decoder(self._max_table_capacity, self._blocked_streams)
        super()._init_connection()

    def _get_local_settings(self):
        return {Setting.QPACK_MAX_TABLE_CAPACITY: OPTIONS["table"], Setting.QPACK_BLOCKED_STREAMS: OPTIONS["blocked"],
                Setting.MAX_FIELD_SECTION_SIZE: OPTIONS["fields"]}

    def go_away(self, stream):
        self._quic.send_stream_data(self._local_control_stream_id, encode_frame(GOAWAY, encode_uint_var(stream)))

    def send_interim(self, stream, status):
        self._quic.send_stream_data(stream, encode_frame(HEADERS, self._encode_headers(stream, [(b":status", b"%d" % status)])))


class Request:
    """A request and its response. Every request has its own task, so none waits for another one."""

    def __init__(self, owner, stream, fields):
        self.owner, self.stream, self.parts = owner, stream, asyncio.Queue()
        fields = [(name.decode("latin-1"), value.decode("latin-1")) for name, value in fields]
        self.control = {name: value for name, value in fields if name.startswith(":")}
        self.fields = join_cookies([item for item in fields if not item[0].startswith(":")])
        self.size = sum(len(name) + len(value) + 32 for name, value in fields)
        self.method, self.path = self.control[":method"], self.control.get(":path", "")
        self.ended = self.continued = False

    def get(self, name):
        return next((value for known, value in self.fields if known == name), "")

    async def read(self):
        """The next part of the content; nothing at its end."""
        if self.get("expect") == "100-continue" and not self.continued and self.parts.empty() and not self.ended:
            self.owner.http.send_interim(self.stream, 100)
            self.owner.transmit()
        self.continued = True
        return b"" if self.ended and self.parts.empty() else await self.parts.get()

    def finish(self):
        if not self.ended:
            self.ended = True
            self.parts.put_nowait(b"")

    def begin(self, status, *fields):
        self.owner.http.send_headers(self.stream, [(b":status", b"%d" % status), *((name.encode(), value.encode()) for name, value in fields)],
                                     self.method == "HEAD" or status in (204, 304))
        self.owner.transmit()

    def write(self, data, end=False):
        if self.method != "HEAD":
            self.owner.http.send_data(self.stream, data, end)
            self.owner.transmit()

    async def sent(self):
        """Waits until at most 100,000 octets of the response are on their way."""
        await asyncio.sleep(0)
        while len(self.owner._quic._streams[self.stream].sender._buffer) > 100_000:
            await asyncio.sleep(0.001)

    def answer(self, status, content, kind="text/plain", *fields):
        """A whole response with its length."""
        length = [] if status in (204, 304) else [("content-length", str(len(content)))]
        self.begin(status, ("content-type", kind), *length, *fields)
        if status not in (204, 304):
            self.write(content, True)

    async def serve(self):
        if self.size > OPTIONS["fields"]:
            self.answer(431, b"431\n")
            self.owner.stop(self.stream, NO_ERROR)
            return
        name, *values = self.path.split("/")[1:] or [""]
        method, count, action = ROUTES.get(name, (None, 0, None))
        if action is None or len(values) != count or not all(value.isdigit() for value in values):
            self.answer(404, b"404\n")
        elif self.method not in ((method, "HEAD") if method == "GET" else (method,)):
            self.answer(405, b"405\n", "text/plain", ("allow", method))
        else:
            await action(self, *map(int, values))


def join_cookies(fields):
    """RFC 9114 4.2.1: the lines of cookie become one."""
    cookies = [value for name, value in fields if name == "cookie"]
    return [item for item in fields if item[0] != "cookie"] + ([("cookie", "; ".join(cookies))] if cookies else [])


OCTETS = "application/octet-stream"


async def send_bytes(request, size):
    request.answer(200, pattern(size), OCTETS)


async def send_pieces(request, size):
    request.begin(200, ("content-type", OCTETS), ("content-length", str(size)))
    await in_pieces(request, size)


async def send_unsized(request, size):
    request.begin(200, ("content-type", OCTETS))
    await in_pieces(request, size)


async def in_pieces(request, size):
    for at in range(0, size, 10_000):
        request.write(pattern(min(10_000, size - at), at))
        await request.sent()
    request.write(b"", True)


async def send_gzip(request, size):
    if "gzip" not in request.get("accept-encoding"):
        request.answer(406, b"406\n")
        return
    request.answer(200, gzip.compress(pattern(size)), OCTETS, ("content-encoding", "gzip"), ("vary", "accept-encoding"))


async def send_slowly(request, count, milliseconds):
    data = pattern(100 * count)
    request.begin(200, ("content-type", OCTETS))
    for at in range(count):
        await asyncio.sleep(milliseconds / 1000 if at else 0)
        request.write(data[100 * at:100 * at + 100])
    request.write(b"", True)


async def send_status(request, status):
    request.answer(status, b"%d\n" % status)


async def send_fields(request):
    lines = [" ".join([request.method, request.control[":scheme"], request.control.get(":authority", ""), request.path])]
    request.answer(200, "".join(line + "\n" for line in lines + [f"{name}: {value}" for name, value in request.fields]).encode("latin-1"))


async def abort(request, size):
    request.begin(200, ("content-type", OCTETS))
    request.write(pattern(size))
    # The octets should have a chance to arrive before the reset.
    await asyncio.sleep(0.1)
    request.owner.reset(request.stream, INTERNAL_ERROR)


async def echo(request):
    begun = False
    while data := await request.read():
        if not begun:
            request.begin(200, ("content-type", OCTETS))
            begun = True
        request.write(data)
    if not begun:
        request.begin(200, ("content-type", OCTETS))
    request.write(b"", True)


async def digest(request):
    count, state = 0, hashlib.sha256()
    while data := await request.read():
        count += len(data)
        state.update(data)
    request.answer(200, f"{count} {state.hexdigest()}\n".encode())


async def answer_early(request):
    request.answer(200, b"early\n")
    while await request.read():
        pass


async def leave_unread(request):
    request.answer(200, b"unread\n")
    request.owner.stop(request.stream, NO_ERROR)


async def shut_down(request):
    request.answer(200, b"shutdown\n")
    Protocol.leave("shutdown")


async def close(request):
    Protocol.leave("close")


ROUTES = {"bytes": ("GET", 1, send_bytes), "pieces": ("GET", 1, send_pieces), "unsized": ("GET", 1, send_unsized), "gzip": ("GET", 1, send_gzip),
          "slow": ("GET", 2, send_slowly), "status": ("GET", 1, send_status), "headers": ("GET", 0, send_fields), "abort": ("GET", 1, abort),
          "echo": ("POST", 0, echo), "sha256": ("POST", 0, digest), "early": ("POST", 0, answer_early), "unread": ("POST", 0, leave_unread),
          "shutdown": ("GET", 0, shut_down), "close": ("GET", 0, close)}


class Protocol(QuicConnectionProtocol):
    """One connection."""

    end, connections = None, set()

    def __init__(self, *arguments, **others):
        super().__init__(*arguments, **others)
        self.http, self.requests, self.tasks, self.limit, self.next = None, {}, {}, None, 0

    @classmethod
    def leave(cls, way):
        if not cls.end.done():
            cls.end.set_result(way)

    def quic_event_received(self, event):
        if isinstance(event, events.ProtocolNegotiated):
            self.http = Http(self._quic)
            self.connections.add(self)
        elif isinstance(event, events.ConnectionTerminated):
            self.connections.discard(self)
            for task in self.tasks.values():
                task.cancel()
        elif isinstance(event, events.StreamReset) and event.stream_id % 4 == 0:
            self.cancel(event.stream_id, event.error_code, CANCELLED)
        elif isinstance(event, events.StopSendingReceived) and event.stream_id % 4 == 0:
            # aioquic has reset its side with the code 0; the frame has not been sent yet.
            self._quic._streams[event.stream_id].sender._reset_error_code = event.error_code
            self.cancel(event.stream_id, event.error_code, None)
        elif isinstance(event, events.StreamDataReceived) and self.http:
            self.receive(event)

    def receive(self, event):
        for item in self.http.handle_event(event):
            if isinstance(item, HeadersReceived) and item.stream_id not in self.requests:
                self.accept(item)
            request = self.requests.get(item.stream_id)
            if request and isinstance(item, DataReceived) and item.data:
                request.parts.put_nowait(item.data)
            if request and item.stream_ended:
                request.finish()
        if event.end_stream and event.stream_id % 4 == 0:
            self.finish(event.stream_id)

    def finish(self, stream):
        """The client has ended a request; aioquic does not report that after a frame of an unknown type."""
        waiting = self.http._stream.get(stream)
        if waiting and waiting.blocked:
            return
        if stream in self.requests:
            self.requests[stream].finish()
        else:
            self.reset(stream, INCOMPLETE)

    def accept(self, item):
        if self.limit is not None and item.stream_id >= self.limit:
            self.reset(item.stream_id, REJECTED)
            self.stop(item.stream_id, REJECTED)
            return
        self.next = max(self.next, item.stream_id + 4)
        request = self.requests[item.stream_id] = Request(self, item.stream_id, item.headers)
        self.tasks[item.stream_id] = asyncio.create_task(request.serve())

    def cancel(self, stream, code, answer):
        """The client gave up a request; `answer` is the code with which the response is reset, if it is not yet."""
        task = self.tasks.pop(stream, None)
        if task and not task.done():
            say("cancelled", self.requests[stream].path, code)
            task.cancel()
        if answer is not None:
            self.reset(stream, answer)
        self.stop(stream, CANCELLED)

    def reset(self, stream, code):
        known = self._quic._streams.get(stream)
        if known and known.sender._reset_error_code is None and not known.sender.is_finished:
            self._quic.reset_stream(stream, code)
            self.transmit()

    def stop(self, stream, code):
        known = self._quic._streams.get(stream)
        if known and not known.receiver.is_finished:
            self._quic.stop_stream(stream, code)
            self.transmit()

    async def drain(self):
        """Ends the connection after the requests that were accepted (RFC 9114 5.2)."""
        self.limit, end = self.next, time.monotonic() + OPTIONS["drain"] / 1000
        self.http.go_away(self.limit)
        self.transmit()
        while self.is_busy() and self._quic._close_event is None and time.monotonic() < end:
            await asyncio.sleep(0.01)
        self.close(NO_ERROR)

    def is_busy(self):
        """Whether the program or the client still waits for the rest of a response."""
        return any(not stream.sender.is_finished for name, stream in self._quic._streams.items() if name % 4 == 0 and name < self.limit) \
            or any(not task.done() for task in self.tasks.values())


async def main():
    key, chain = read_identity(OPTIONS["kind"])
    configuration = QuicConfiguration(is_client=False, alpn_protocols=["h3"], idle_timeout=OPTIONS["idle"] / 1000, max_data=OPTIONS["window"],
                                      max_stream_data=OPTIONS["streamwindow"], certificate=chain[0], certificate_chain=chain[1:], private_key=key)
    configuration.supported_versions = [QuicProtocolVersion.VERSION_1, QuicProtocolVersion.VERSION_2]
    Protocol.end = asyncio.get_running_loop().create_future()
    asyncio_server.QuicConnection = Connection
    await asyncio_server.serve("0.0.0.0" if OPTIONS["any"] else "127.0.0.1", OPTIONS["port"], configuration=configuration,
                               create_protocol=Protocol, retry=bool(OPTIONS["retry"]))
    say("listening", OPTIONS["port"])
    way = "shutdown"
    try:
        way = await asyncio.wait_for(Protocol.end, OPTIONS["seconds"])
    except asyncio.TimeoutError:
        pass
    say(way)
    connections = list(Protocol.connections)
    if way == "shutdown":
        await asyncio.gather(*(connection.drain() for connection in connections))
    for connection in connections:
        connection.close(NO_ERROR)
    if connections:
        # A client whose close packet is lost gets another one in this time.
        await asyncio.wait([asyncio.create_task(connection.wait_closed()) for connection in connections], timeout=1)
    say("done")


if __name__ == "__main__":
    asyncio.run(main())
