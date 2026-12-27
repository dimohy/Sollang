"""An HTTP/3 client in which every octet can be chosen, on the QUIC client of ../quic-server/wire.py.

By default it follows RFC 9114 and RFC 9204: `Client(address).handshake()` opens the control stream and the two
QPACK streams, and `fetch` makes a complete request. The functions of the first half encode frames, instructions
and field lines one by one, so that a test can also send wrong ones. Everything that the server sends is
checked: its streams, frames, settings, field sections with the dynamic table, and the form of its responses.

Limits: no server push and no 0-RTT. Only `upload` respects the credit that the server gives.
"""
import re
import wire
from wire import APPLICATION, Failure, Reader, number

DATA, HEADERS, CANCEL_PUSH, SETTINGS, PUSH_PROMISE, GOAWAY, MAX_PUSH_ID = 0, 1, 3, 4, 5, 7, 13
CONTROL, PUSH, ENCODER, DECODER = range(4)
# Settings (RFC 9114 7.2.4.1, RFC 9204 5).
CAPACITY, FIELD_SIZE, BLOCKED = 1, 6, 7
# Error codes (RFC 9114 8.1, RFC 9204 6).
NO_ERROR, PROTOCOL_ERROR, INTERNAL_ERROR, STREAM_CREATION, CLOSED_CRITICAL, UNEXPECTED, FRAME_ERROR, EXCESSIVE, ID_ERROR, \
    SETTINGS_ERROR, MISSING_SETTINGS, REJECTED, CANCELLED, INCOMPLETE, MESSAGE_ERROR = range(0x100, 0x10F)
DECOMPRESSION, ENCODER_ERROR, DECODER_ERROR = range(0x200, 0x203)
# Types that RFC 9114 reserves so that they have to be ignored, and those of HTTP/2 that are forbidden.
IGNORED = (0x21, 0x40, 0x1F * 1000 + 0x21, 0x1F * ((1 << 57) - 2) + 0x21)
FORBIDDEN_FRAMES, FORBIDDEN_SETTINGS = (2, 6, 8, 9), (0, 2, 3, 4, 5)

# RFC 9204 appendix A.
STATIC = [tuple(line.split("|")) for line in """\
:authority|
:path|/
age|0
content-disposition|
content-length|0
cookie|
date|
etag|
if-modified-since|
if-none-match|
last-modified|
link|
location|
referer|
set-cookie|
:method|CONNECT
:method|DELETE
:method|GET
:method|HEAD
:method|OPTIONS
:method|POST
:method|PUT
:scheme|http
:scheme|https
:status|103
:status|200
:status|304
:status|404
:status|503
accept|*/*
accept|application/dns-message
accept-encoding|gzip, deflate, br
accept-ranges|bytes
access-control-allow-headers|cache-control
access-control-allow-headers|content-type
access-control-allow-origin|*
cache-control|max-age=0
cache-control|max-age=2592000
cache-control|max-age=604800
cache-control|no-cache
cache-control|no-store
cache-control|public, max-age=31536000
content-encoding|br
content-encoding|gzip
content-type|application/dns-message
content-type|application/javascript
content-type|application/json
content-type|application/x-www-form-urlencoded
content-type|image/gif
content-type|image/jpeg
content-type|image/png
content-type|text/css
content-type|text/html; charset=utf-8
content-type|text/plain
content-type|text/plain;charset=utf-8
range|bytes=0-
strict-transport-security|max-age=31536000
strict-transport-security|max-age=31536000; includesubdomains
strict-transport-security|max-age=31536000; includesubdomains; preload
vary|accept-encoding
vary|origin
x-content-type-options|nosniff
x-xss-protection|1; mode=block
:status|100
:status|204
:status|206
:status|302
:status|400
:status|403
:status|421
:status|425
:status|500
accept-language|
access-control-allow-credentials|FALSE
access-control-allow-credentials|TRUE
access-control-allow-headers|*
access-control-allow-methods|get
access-control-allow-methods|get, post, options
access-control-allow-methods|options
access-control-expose-headers|content-length
access-control-request-headers|content-type
access-control-request-method|get
access-control-request-method|post
alt-svc|clear
authorization|
content-security-policy|script-src 'none'; object-src 'none'; base-uri 'none'
early-data|1
expect-ct|
forwarded|
if-range|
origin|
purpose|prefetch
server|
timing-allow-origin|*
upgrade-insecure-requests|1
user-agent|
x-forwarded-for|
x-frame-options|deny
x-frame-options|sameorigin""".split("\n")]

# The Huffman code of RFC 7541 appendix B by its code lengths: one letter for each octet and one for the end, where
# `a` stands for 5 bits and `z` for 30. Codes of the same length ascend with the octet.
LENGTHS = "isxxxxxxxtzxxzxxxxxxxxzxxxxxxxxxbffhibdgffdgdbbbaaabbbbbbbcdkbhfibccccccccccccccccccccccdcdioijbkababab" \
          "bbaccbbbabcbaabccccckgjixprpprrrsrssssststtrstssssqrsrsstrqprrssqsrrtqrssqqrqsrssprrrsrrsvvporsruvvvwwvtuoqvwwvwtqqvvxwwwptpqrqqsrruuttvsvwvvwwwwwxwwwwwvz"
END_OF_STRING = 256


def octets(text):
    return text.encode("latin-1") if isinstance(text, str) else bytes(text)


# Encoding

def frame(kind, payload=b"", size=None):
    """A frame; `size` is a false value for its length."""
    return number(kind) + number(len(payload) if size is None else size) + payload


def settings(values):
    """The frame for (identifier, value) pairs."""
    return frame(SETTINGS, b"".join(number(name) + number(value) for name, value in values))


def integer(value, bits, flags=0):
    """An integer with a prefix of `bits` bits, after the flags of the first octet (RFC 7541 5.1)."""
    top = (1 << bits) - 1
    if value < top:
        return bytes([flags | value])
    output, value = bytearray([flags | top]), value - top
    while value > 0x7F:
        output.append(0x80 | value & 0x7F)
        value >>= 7
    return bytes(output) + bytes([value])


def huffman_codes():
    """The code and its length for each symbol."""
    codes, code, last = {}, 0, 0
    for size, symbol in sorted((ord(letter) - 92, symbol) for symbol, letter in enumerate(LENGTHS)):
        code <<= size - last
        codes[symbol] = (code, size)
        code, last = code + 1, size
    return codes


CODES = huffman_codes()
SYMBOLS = {code: symbol for symbol, code in CODES.items()}


def huffman(symbols, padding=None):
    """The coded symbols, filled up with the first bits of the end symbol or with other bits."""
    bits = "".join(f"{CODES[symbol][0]:0{CODES[symbol][1]}b}" for symbol in symbols)
    bits += "1" * (-len(bits) % 8) if padding is None else padding
    return int("0" + bits, 2).to_bytes(len(bits) // 8, "big")


def read_huffman(data):
    output, code, size = bytearray(), 0, 0
    for bit in "".join(f"{octet:08b}" for octet in data):
        code, size = code << 1 | int(bit), size + 1
        if (code, size) in SYMBOLS:
            assert SYMBOLS[code, size] != END_OF_STRING, "the server coded the end symbol"
            output.append(SYMBOLS[code, size])
            code = size = 0
    assert size < 8 and code == (1 << size) - 1, "the server filled up a string wrongly"
    return bytes(output)


def text(value, bits=8, flags=0, coded=False):
    """A string literal with a prefix of `bits` bits (RFC 9204 4.1.2), with the Huffman code if `coded` is set."""
    data = huffman(octets(value)) if coded else octets(value)
    return integer(len(data), bits - 1, flags | coded << bits - 1) + data


# Instructions for the encoder stream (RFC 9204 4.3)

def set_capacity(value):
    return integer(value, 5, 0x20)


def insert(name, value, coded=False):
    return text(name, 6, 0x40, coded) + text(value, coded=coded)


def insert_named(index, value, static=False):
    return integer(index, 6, 0xC0 if static else 0x80) + text(value)


def duplicate(index):
    return integer(index, 5)


# Instructions for the decoder stream (RFC 9204 4.4)

def acknowledge(stream):
    return integer(stream, 7, 0x80)


def cancel(stream):
    return integer(stream, 6, 0x40)


def increment(count):
    return integer(count, 6)


# Field lines (RFC 9204 4.5)

def prefix(required=0, base=None, capacity=4096):
    """The start of a field section. `capacity` is the limit that the server has announced."""
    base = required if base is None else base
    coded = required % (2 * (capacity // 32)) + 1 if required else 0
    return integer(coded, 8) + (integer(base - required, 7) if base >= required else integer(required - base - 1, 7, 0x80))


def indexed(index, static=False):
    return integer(index, 6, 0xC0 if static else 0x80)


def indexed_later(index):
    """An entry after the base."""
    return integer(index, 4, 0x10)


def named(index, value, static=False, coded=False):
    return integer(index, 4, 0x50 if static else 0x40) + text(value, coded=coded)


def named_later(index, value):
    return integer(index, 3) + text(value)


def literal(name, value, coded=False, never=False):
    """`never` forbids that the line enters a dynamic table on its further way."""
    return text(name, 4, 0x20 | never << 4, coded) + text(value, coded=coded)


def line(name, value, coded=False):
    """The shortest form of a field line without the dynamic table."""
    names = [entry[0] for entry in STATIC]
    if (name, value) in STATIC:
        return indexed(STATIC.index((name, value)), True)
    return named(names.index(name), value, True, coded) if name in names else literal(name, value, coded)


def section(fields, coded=False):
    return prefix() + b"".join(line(name, value, coded) for name, value in fields)


# Decoding

class Coded(Reader):
    """Reads QPACK integers and strings. The flags are read with `peek` before."""

    def peek(self):
        return self.data[self.at]

    def prefixed(self, bits):
        top = (1 << bits) - 1
        value, shift = self.integer(1) & top, 0
        if value < top:
            return value
        while True:
            octet = self.integer(1)
            value += (octet & 0x7F) << shift
            shift += 7
            if octet < 0x80:
                return value

    def text(self, bits=8):
        coded = self.peek() >> bits - 1 & 1
        data = self.take(self.prefixed(bits - 1))
        return (read_huffman(data) if coded else data).decode("latin-1")


class Table:
    """The dynamic table that the server fills, and the field sections that refer to it."""

    def __init__(self, limit):
        self.limit, self.capacity, self.size, self.entries, self.inserted = limit, 0, 0, [], 0

    def make_room(self, size):
        while self.size + size > self.capacity:
            name, value = self.entries.pop(0)
            self.size -= len(name) + len(value) + 32

    def add(self, name, value):
        size = len(name) + len(value) + 32
        assert size <= self.capacity, "the server inserted an entry above the capacity"
        self.make_room(size)
        self.entries.append((name, value))
        self.size, self.inserted = self.size + size, self.inserted + 1

    def entry(self, index):
        """The entry with an absolute index."""
        at = index - self.inserted + len(self.entries)
        assert 0 <= at < len(self.entries), "the server refers to a missing entry"
        return self.entries[at]

    def receive(self, data):
        """Carries out the complete instructions; returns the octets that they took."""
        reader, done = Coded(data), 0
        try:
            while reader.left():
                first = reader.peek()
                if first & 0x80:
                    index = reader.prefixed(6)
                    name = STATIC[index][0] if first & 0x40 else self.entry(self.inserted - 1 - index)[0]
                    self.add(name, reader.text())
                elif first & 0x40:
                    self.add(reader.text(6), reader.text())
                elif first & 0x20:
                    self.capacity = reader.prefixed(5)
                    assert self.capacity <= self.limit, "the server set a capacity above the limit"
                    self.make_room(0)
                else:
                    self.add(*self.entry(self.inserted - 1 - reader.prefixed(5)))
                done = reader.at
        except IndexError:
            pass
        return done

    def required(self, coded):
        """The insert count that a section needs (RFC 9204 4.5.1.1)."""
        if not coded:
            return 0
        entries = self.limit // 32
        assert coded <= 2 * entries, "the server's required insert count"
        most = self.inserted + entries
        count = most // (2 * entries) * 2 * entries + coded - 1
        count -= 2 * entries if count > most else 0
        assert count > 0, "the server's required insert count"
        return count

    def read_section(self, data):
        """Returns the fields and the required insert count, or None as long as entries are missing."""
        reader, fields, used = Coded(data), [], [0]
        required = self.required(reader.prefixed(8))
        if required > self.inserted:
            return None
        below = reader.peek() & 0x80
        delta = reader.prefixed(7)
        base = required - delta - 1 if below else required + delta
        assert base >= 0, "the server's base is negative"

        def entry(index):
            used.append(index + 1)
            return self.entry(index)

        while reader.left():
            first = reader.peek()
            if first & 0x80:
                index = reader.prefixed(6)
                fields.append(STATIC[index] if first & 0x40 else entry(base - 1 - index))
            elif first & 0x40:
                index = reader.prefixed(4)
                fields.append(((STATIC[index] if first & 0x10 else entry(base - 1 - index))[0], reader.text()))
            elif first & 0x20:
                fields.append((reader.text(4), reader.text()))
            elif first & 0x10:
                fields.append(entry(base + reader.prefixed(4)))
            else:
                fields.append((entry(base + reader.prefixed(3))[0], reader.text()))
        assert max(used) == required, "the server's required insert count is not the lowest possible one"
        return fields, required


def read_frame(data, at):
    """The type and size of the frame at a position and the start of its payload, or None when more is needed."""
    reader = Reader(data[at:at + 16])
    try:
        return reader.number(), reader.number(), at + reader.at
    except IndexError:
        return None


CONNECTION_FIELDS = {"connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade", "te"}


def check_fields(fields):
    """RFC 9114 4.2 and 10.3, RFC 9110 5.5."""
    for name, value in fields:
        assert re.fullmatch(r"[!#$%&'*+\-.^_`|~0-9a-z]+", name), f"the server sent the field name {name!r}"
        assert name not in CONNECTION_FIELDS, f"the server sent the field {name}"
        assert re.fullmatch(r"([!-~\x80-\xff]([\t -~\x80-\xff]*[!-~\x80-\xff])?)?", value), f"the server sent {name}: {value!r}"


class Message:
    """The response to one request, as far as it has arrived."""

    def __init__(self, client, stream, method):
        self.client, self.stream, self.method, self.incoming = client, stream, method, client.incoming(stream)
        self.interim, self.status, self.fields, self.trailers, self.content = [], None, [], None, bytearray()
        self.at = self.left = 0

    def get(self, name):
        """The value of a field that occurs once, or None."""
        values = [value for known, value in self.fields if known == name]
        assert len(values) < 2, f"the server sent {name} {len(values)} times"
        return values[0] if values else None

    def advance(self):
        """Reads the frames that have arrived."""
        data = self.incoming.data
        while True:
            if self.left:
                part = data[self.at:self.at + self.left]
                self.content += part
                self.at, self.left = self.at + len(part), self.left - len(part)
                if not part:
                    return
            head = read_frame(data, self.at)
            if not head or head[0] != DATA and len(data) < head[1] + head[2]:
                return
            kind, size, start = head
            if kind == DATA:
                assert self.status and self.trailers is None, "the server sent DATA at a wrong place"
                self.at, self.left = start, size
                continue
            assert kind == HEADERS or kind not in (*range(10), 13), f"the server sent a frame of the type {kind:#x} in a response"
            if kind == HEADERS and not self.read_fields(bytes(data[start:start + size])):
                return
            self.at = start + size

    def read_fields(self, data):
        """Takes a field section; returns False as long as it waits for the dynamic table."""
        found = self.client.table.read_section(data)
        if not found:
            return False
        fields, required = found
        if required:
            self.client.write_stream(self.client.critical[DECODER], acknowledge(self.stream))
        if self.status:
            assert self.trailers is None, "the server sent a third field section"
            self.trailers = fields
            check_fields(fields)
            return True
        assert fields and fields[0][0] == ":status" and re.fullmatch("[1-9][0-9][0-9]", fields[0][1]), f"the server sent {fields[:1]}"
        check_fields(fields[1:])
        if fields[0][1][0] == "1":
            self.interim.append((int(fields[0][1]), fields[1:]))
        else:
            self.status, self.fields = int(fields[0][1]), fields[1:]
        return True

    def ended(self):
        """Whether the whole response is there; it must be complete then."""
        if not self.incoming.complete():
            return False
        assert self.at == self.incoming.size and not self.left, "the server ended its stream inside a frame"
        assert self.status, "the server ended its stream without a response"
        size, without = self.get("content-length"), self.method == "HEAD" or self.status in (204, 304)
        assert not (without and self.content), "the server sent content with a response that has none"
        assert without or size in (None, str(len(self.content))), f"content-length {size} with {len(self.content)} octets"
        assert size is None or self.status != 204, "content-length with the status 204"
        return True


class Client(wire.Client):
    """One connection. `opening` lists what it writes at once on its first streams, which are those that RFC 9114
    and RFC 9204 demand unless a test wants something else."""

    def __init__(self, address, limits=None, opening=None, alpn=("h3",), **options):
        super().__init__(address, alpn=alpn, **options)
        limits = {CAPACITY: 4096, BLOCKED: 16} if limits is None else limits
        self.opening = opening or [number(CONTROL) + settings([*limits.items(), (0x21, 7)]), number(ENCODER), number(DECODER)]
        self.table, self.messages = Table(limits.get(CAPACITY, 0)), {}
        # This side's critical streams by type, and those of the server by stream: [type, position].
        self.critical, self.remote = {}, {}
        # What the server has sent: its settings, the identifiers of GOAWAY and the instructions of its decoder.
        self.settings, self.goaways, self.acknowledged, self.cancelled, self.increments = None, [], [], [], 0
        # An identifier in GOAWAY that is accepted although it does not belong to a request.
        self.excused = None

    def complete(self, timeout=10.0):
        """Ends the handshake and opens the first streams."""
        super().complete(timeout)
        for data in self.opening:
            stream = self.open_stream(False)
            self.critical[data[0]] = stream
            self.write_stream(stream, data)
        return self

    def until(self, test, timeout=10.0):
        """Handles datagrams until the test holds, the connection ends or the time is over; returns the test."""
        def holds():
            self.advance()
            return test()
        self.wait(lambda: holds() or self.closes, timeout)
        return test()

    def advance(self):
        """Reads what has arrived on all streams."""
        for stream in sorted(self.streams):
            assert stream % 4 != 1, "the server opened a bidirectional stream"
            if stream % 4 == 3:
                self.follow(stream)
        for message in self.messages.values():
            message.advance()

    def follow(self, stream):
        """Reads a unidirectional stream of the server (RFC 9114 6.2)."""
        incoming = self.incoming(stream)
        if stream not in self.remote:
            if not incoming.data or len(incoming.data) < 1 << (incoming.data[0] >> 6):
                return
            reader = Reader(incoming.data)
            kind = reader.number()
            assert kind != PUSH and (kind > DECODER or kind not in [known for known, _ in self.remote.values()]), f"a wrong stream of the type {kind}"
            self.remote[stream] = [kind, reader.at]
        state = self.remote[stream]
        kind, at = state
        if kind > DECODER:
            return
        assert incoming.size is None and incoming.reset is None, "the server ended a critical stream"
        take = {CONTROL: self.receive_control, ENCODER: self.table.receive, DECODER: self.receive_decoder}[kind]
        state[1] += take(bytes(incoming.data[at:]))

    def receive_control(self, data):
        at = 0
        while (head := read_frame(data, at)) and len(data) >= head[1] + head[2]:
            kind, size, start = head
            at, reader = start + size, Reader(data[start:start + size])
            assert (self.settings is None) == (kind == SETTINGS), "SETTINGS must be the first frame and the only one"
            if kind == SETTINGS:
                self.settings = {}
                while reader.left():
                    name, value = reader.number(), reader.number()
                    assert name not in self.settings and name not in FORBIDDEN_SETTINGS, f"the server sent the setting {name}"
                    self.settings[name] = value
            elif kind == GOAWAY:
                self.goaways.append(last := reader.number())
                assert not reader.left() and (last % 4 == 0 or last == self.excused) and last == min(self.goaways), f"GOAWAY {self.goaways}"
            else:
                assert kind not in (*range(10), 13), f"the server sent a frame of the type {kind:#x} on its control stream"
        return at

    def receive_decoder(self, data):
        reader, done = Coded(data), 0
        try:
            while reader.left():
                first = reader.peek()
                if first & 0x80:
                    self.acknowledged.append(reader.prefixed(7))
                elif first & 0x40:
                    self.cancelled.append(reader.prefixed(6))
                else:
                    self.increments += reader.prefixed(6)
                done = reader.at
        except IndexError:
            pass
        return done

    # Requests

    def head(self, path, method="GET", fields=()):
        return [(":method", method), (":scheme", "https"), (":authority", "peer.test:%d" % self.address[1]), (":path", path), *fields]

    def send_message(self, data, end=True, method="GET"):
        """Opens a request stream with these octets; returns the message that will hold the response."""
        stream = self.open_stream()
        self.messages[stream] = Message(self, stream, method)
        self.write_stream(stream, data, end)
        return self.messages[stream]

    def start(self, path, method="GET", fields=(), content=None, end=True, coded=False):
        """Sends a request, or its beginning when `end` is not set."""
        data = frame(HEADERS, section(self.head(path, method, fields), coded))
        return self.send_message(data + (frame(DATA, content) if content is not None else b""), end, method)

    def response(self, message, timeout=10.0):
        """Waits for the whole response."""
        self.until(lambda: message.ended() or message.incoming.reset is not None, timeout)
        if not message.ended():
            incoming = message.incoming
            raise Failure(f"stream {message.stream}: status {message.status}, {len(message.content)} octets, reset {incoming.reset}, {self.closes[:1]}")
        return message

    def fetch(self, path, method="GET", fields=(), content=None, coded=False, timeout=10.0):
        """A complete request; returns the response."""
        return self.response(self.start(path, method, fields, content, coded=coded), timeout)

    def room(self, stream):
        """The octets that the server's credit still permits on a request stream."""
        granted = self.credit.get((0x11, stream), self.limit(wire.DATA_REMOTE)) - self.offsets.get(stream, 0)
        return min(granted, self.credit[0x10] - sum(self.offsets.values()))

    def upload(self, message, data, end=True, timeout=20.0):
        """Sends octets of any number on a request stream, as fast as the server gives credit."""
        at = 0
        while at < len(data):
            assert self.until(lambda: self.room(message.stream) > 0, timeout), f"no credit after {at} octets: {self.closes[:1]}"
            part = data[at:at + min(self.room(message.stream), 11_000)]
            at += len(part)
            self.write_stream(message.stream, part, end and at == len(data))

    def reset_stream(self, stream, code=CANCELLED):
        self.send(APPLICATION, wire.reset(stream, code, self.offsets.get(stream, 0)))

    def stop_stream(self, stream, code=CANCELLED):
        self.send(APPLICATION, wire.stop(stream, code))
