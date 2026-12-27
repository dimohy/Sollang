"""An HTTP/3 server for one connection that can send any octets on any stream in any order, for tests only.

It is the QUIC server of ../quic-client/scripted.py with the octets of ../http3-server/h3.py. By default it follows
RFC 9114 and RFC 9204: `Server(identity).handshake()` opens the control stream and the two QPACK streams, `request`
waits for the head of a request, `whole` for all of it, and `reply` sends a response. `write_stream` sends any octets
instead. Everything that the client sends is checked: its streams, frames, settings and field sections, and the form
of its requests.

Limits: the dynamic table of QPACK is never permitted to the client, and only `upload` respects its credit.
"""
import re, socket
import h3, scripted, wire
from h3 import CANCELLED, CONTROL, DATA, DECODER, ENCODER, GOAWAY, HEADERS, MAX_PUSH_ID, NO_ERROR, PUSH, SETTINGS, frame, section, settings
from wire import APPLICATION, Reader, number

# A setting that RFC 9114 7.2.4.1 reserves.
RESERVED = 0x21


def head(status, *fields):
    """The HEADERS frame of a response. Fields are (name, value) pairs."""
    return frame(HEADERS, section([(":status", str(status)), *fields]))


def data(content):
    return frame(DATA, content)


def trailers(*fields):
    return frame(HEADERS, section(fields))


def message(status, content=b"", *fields):
    """The frames of a whole response with its length."""
    return head(status, ("content-length", str(len(content))), *fields) + (data(content) if content else b"")


class Request(h3.Message):
    """One request of the client, as far as it has arrived."""

    def __init__(self, server, stream):
        # `status` of the base class only tells that there is a head.
        super().__init__(server, stream, None)
        self.all = []

    def __repr__(self):
        return f"stream {self.stream}: {self.all}, {len(self.content)} octets, size {self.incoming.size}, reset {self.incoming.reset}"

    def read_fields(self, data):
        fields, _ = self.client.table.read_section(data)
        if self.status:
            assert self.trailers is None, "the client sent a third field section"
            self.trailers = fields
            h3.check_fields(fields)
            return True
        count = next((at for at, (name, _) in enumerate(fields) if not name.startswith(":")), len(fields))
        control, self.fields, self.all, self.status = dict(fields[:count]), fields[count:], fields, True
        assert len(control) == count, f"a pseudo field twice: {fields[:count]}"
        h3.check_fields(self.fields)
        assert not self.get("host"), "the client sent the field host"
        self.method, self.authority, self.path = (control.get(name) for name in (":method", ":authority", ":path"))
        if self.method == "CONNECT":
            assert control.keys() == {":method", ":authority"}, f"the head of CONNECT has {list(control)}"
        else:
            assert control.keys() == {":method", ":scheme", ":authority", ":path"}, f"the head has {list(control)}"
            assert control[":scheme"] == "https" and (self.path[0] == "/" or (self.method, self.path) == ("OPTIONS", "*")), f"the head {control}"
            assert self.authority == self.client.authority, f"the authority {self.authority}"
        return True

    def ended(self):
        """Whether the whole request is there; it must be complete then."""
        if not self.incoming.complete():
            return False
        assert self.at == self.incoming.size and not self.left, "the client ended its stream inside a frame"
        assert self.status, "the client ended its stream without a request"
        size = self.get("content-length")
        assert size in (None, str(len(self.content))), f"content-length {size} with {len(self.content)} octets"
        return True


class Server(scripted.Server):
    """One connection. `pairs` are the settings, and `opening` lists what the server writes at once on its first
    streams, which are those that the RFCs demand unless a case wants something else."""

    def __init__(self, identity, listen="127.0.0.1", pairs=((RESERVED, 7),), opening=None, name="peer.test", **options):
        super().__init__(identity, listen, **{"alpn": "h3", **options})
        self.opening = [number(CONTROL) + settings(pairs), number(ENCODER), number(DECODER)] if opening is None else opening
        self.authority = f"{name}:{self.address[1]}"
        self.table, self.asked, self.family = h3.Table(0), {}, self.socket.family
        # This side's critical streams by type, and those of the client by stream: [type, position].
        self.critical, self.remote = {}, {}
        # Credit of the connection that `upload` leaves for other streams.
        self.reserve = 0
        # The streams of the client for which this side has sent STOP_SENDING although they never end.
        self.halted = set()
        # What the client has sent on its control stream.
        self.settings, self.goaways, self.pushes = None, [], []

    def complete(self, timeout=10.0):
        """Ends the handshake and opens the first streams."""
        super().complete(timeout)
        for octets in self.opening:
            stream = self.open_stream()
            self.critical[octets[0] if octets else None] = stream
            self.write_stream(stream, octets)
        return self

    # What the client sends

    def advance(self):
        """Reads what has arrived on all streams."""
        for stream in sorted(self.streams):
            if stream % 4 == 2:
                self.follow(stream)
            elif stream % 4 == 0:
                request = self.asked.setdefault(stream, Request(self, stream))
                try:
                    request.advance()
                except AssertionError as error:
                    raise AssertionError(str(error).replace("the server", "the client")) from None

    def follow(self, stream):
        """Reads a unidirectional stream of the client (RFC 9114 6.2)."""
        incoming = self.incoming(stream)
        if stream not in self.remote:
            try:
                reader = Reader(incoming.data)
                kind = reader.number()
            except IndexError:
                return
            assert kind != PUSH and (kind > DECODER or kind not in [known for known, _ in self.remote.values()]), f"a wrong stream of the type {kind}"
            self.remote[stream] = [kind, reader.at]
        state = self.remote[stream]
        kind, at = state
        if kind > DECODER:
            return
        # After STOP_SENDING QUIC has to reset it (RFC 9000 3.5).
        assert incoming.size is None and (incoming.reset is None or stream in self.halted), "the client ended a critical stream"
        rest = bytes(incoming.data[at:])
        if kind == CONTROL:
            state[1] += self.receive_control(rest)
        elif kind == ENCODER:
            assert not rest.strip(h3.set_capacity(0)), "an instruction for a dynamic table that was not permitted"

    def receive_control(self, octets):
        at = 0
        while (found := h3.read_frame(octets, at)) and len(octets) >= found[1] + found[2]:
            kind, size, start = found
            at, reader = start + size, Reader(octets[start:start + size])
            assert (self.settings is None) == (kind == SETTINGS), "SETTINGS must be the first frame and the only one"
            if kind == SETTINGS:
                self.settings = {}
                while reader.left():
                    name, value = reader.number(), reader.number()
                    assert name not in self.settings and name not in h3.FORBIDDEN_SETTINGS, f"the client sent the setting {name}"
                    self.settings[name] = value
            elif kind in (GOAWAY, MAX_PUSH_ID):
                (self.goaways if kind == GOAWAY else self.pushes).append(reader.number())
                assert not reader.left(), "the size of a control frame"
                assert self.goaways == sorted(self.goaways, reverse=True), f"GOAWAY {self.goaways}"
            else:
                assert kind not in (*range(10), 13), f"the client sent a frame of the type {kind:#x} on its control stream"
        return at

    def until(self, test, timeout=10.0):
        """Handles datagrams until the test holds, the connection ends or the time is over; returns the test."""
        def holds():
            self.advance()
            return test()
        self.wait(lambda: holds() or self.closes, timeout)
        return test()

    def request(self, index=0, timeout=10.0):
        """Waits for the head of the client's request with this index, counted from 0."""
        found = self.until(lambda: (request := self.asked.get(4 * index)) and request.status and request, timeout)
        assert found, f"no request {index}: {self.asked}, {self.closes[:1]}"
        return found

    def whole(self, index=0, timeout=10.0):
        """Waits for the whole request."""
        request = self.request(index, timeout)
        assert self.until(request.ended, timeout), f"the request {index} did not end: {request}, {self.closes[:1]}"
        return request

    def give_up(self, index, code=CANCELLED, timeout=10.0, sending=True, receiving=True):
        """The client must give up its request in both directions with this code. `sending` is false when its
        request was complete, because nothing can be reset then."""
        incoming = self.incoming(4 * index)
        done = lambda: (incoming.reset is not None or not sending) and (incoming.stopped is not None or not receiving)
        self.until(done, timeout)
        found = (incoming.reset, incoming.stopped)
        expected = (code if sending else found[0], code if receiving else found[1])
        assert found == expected, f"the client gave up with {found}, expected {expected}; {self.closes[:1]}"

    def ends(self, code=NO_ERROR, kind="application", timeout=10.0):
        """The client must close the connection with this code, or one of them."""
        self.until(lambda: self.closes, timeout)
        found = self.closes[0] if self.closes else None
        expected = code if isinstance(code, tuple) else (code,)
        assert found and found.kind == kind and found.code in expected, \
            f"the end of the connection: {found}, expected {kind} {' or '.join(map(hex, expected))}"

    # What this side sends

    def reply(self, index, status=200, content=b"", *fields, trailer=()):
        """Sends a whole response with its length."""
        self.write_stream(4 * index, message(status, content, *fields) + (trailers(*trailer) if trailer else b""), True)

    def control(self, octets, end=False):
        self.write_stream(self.critical[CONTROL], octets, end)

    def go_away(self, index):
        """GOAWAY with the ID of the request with this index: it and all later ones are not processed."""
        self.control(frame(GOAWAY, number(4 * index)))

    def reset(self, index, code):
        stream = 4 * index
        self.send(APPLICATION, wire.reset(stream, code, self.offsets.get(stream, 0)))

    def stop(self, index, code):
        self.send(APPLICATION, wire.stop(4 * index, code))

    def close(self, code=NO_ERROR, application=True):
        self.send(APPLICATION, wire.close(code, application=application), repeat=False)

    def room(self, stream):
        """The octets that the client's credit still permits on a stream."""
        first = wire.DATA_LOCAL if stream % 4 == 0 else wire.DATA_UNI
        granted = self.credit.get((0x11, stream), self.offer.parameter(first)) - self.offsets.get(stream, 0)
        return min(granted, self.credit.get(0x10, self.offer.parameter(wire.MAX_DATA)) - sum(self.offsets.values()) - self.reserve)

    def upload(self, stream, octets, end=False, timeout=20.0):
        """Sends octets of any number as fast as the client gives credit and acknowledges them. Returns how many
        were sent when no more credit came in time."""
        at, waiting = 0, self.spaces[APPLICATION].waiting
        while at < len(octets):
            if not self.until(lambda: self.room(stream) > 0 and len(waiting) < 64, timeout):
                return at
            part = octets[at:at + min(self.room(stream), 11_000)]
            at += len(part)
            self.write_stream(stream, part, end and at == len(octets))
        return at

    def listen_again(self, address):
        """Opens the port again after the socket was closed."""
        self.socket = socket.socket(self.family, socket.SOCK_DGRAM)
        self.socket.bind(address)
        self.socket.connect(self.client)

    def settled(self, timeout=10.0):
        """Waits until the client has acknowledged everything."""
        assert self.until(lambda: not self.spaces[APPLICATION].waiting, timeout), f"not acknowledged: {self.closes[:1]}"
