"""Clients that break a rule on purpose, and the error that has to follow.

Numbers in the comments are sections of RFC 9114 unless another RFC is named. Where an RFC leaves the choice, all
permitted ends are listed; None means that the connection may go on.
"""
import random
import h3
from h3 import CANCEL_PUSH, CONTROL, DATA, DECODER, ENCODER, GOAWAY, HEADERS, MAX_PUSH_ID, PUSH, PUSH_PROMISE, SETTINGS
from h3 import CLOSED_CRITICAL, DECODER_ERROR, DECOMPRESSION, ENCODER_ERROR, EXCESSIVE, FRAME_ERROR, ID_ERROR, INCOMPLETE, MESSAGE_ERROR, \
    MISSING_SETTINGS, NO_ERROR, SETTINGS_ERROR, STREAM_CREATION, UNEXPECTED
from h3 import frame, indexed, integer, line, literal, named, prefix, section, settings
from protocol import check, instruct, settled
from support import case
from wire import APPLICATION, number

TOP = (1 << 62) - 1
# The fields of a request for /echo; the port does not matter here.
POST = [(":method", "POST"), (":scheme", "https"), (":authority", "peer.test"), (":path", "/echo")]
HEAD = frame(HEADERS, section(POST))
TRAILERS = frame(HEADERS, section([("x-end", "1")]))


def error_case(group, name, expected, act):
    """`act` gets a client whose connection the server then has to close with one of the codes."""
    @case(f"{group}: {name}", hostile=True)
    def action(world):
        client = settled(world)
        act(client)
        world.expect(client, *expected)


# The control stream after SETTINGS.
CONTROL_FRAMES = {
    # 7.2.1, 7.2.2, 7.2.4, 7.2.5
    "a second SETTINGS frame": ([UNEXPECTED], settings([])),
    "DATA": ([UNEXPECTED], frame(DATA, b"x")),
    "HEADERS": ([UNEXPECTED], HEAD),
    "PUSH_PROMISE": ([UNEXPECTED], frame(PUSH_PROMISE, number(0) + section(POST))),
    # 7.2.7
    "MAX_PUSH_ID that grows": ([None], b"".join(frame(MAX_PUSH_ID, number(value)) for value in (0, 0, 5, TOP))),
    "MAX_PUSH_ID with a smaller value": ([ID_ERROR], frame(MAX_PUSH_ID, number(5)) + frame(MAX_PUSH_ID, number(4))),
    # 7.2.3
    "CANCEL_PUSH above the permitted pushes": ([ID_ERROR], frame(CANCEL_PUSH, number(0))),
    "CANCEL_PUSH for a push that was never promised": ([ID_ERROR], frame(MAX_PUSH_ID, number(5)) + frame(CANCEL_PUSH, number(3))),
    # 5.2, 7.2.6: the identifier is that of a push here. The server may take it as the wish to end the connection.
    "GOAWAY that falls": ([None, NO_ERROR], b"".join(frame(GOAWAY, number(value)) for value in (TOP, 7, 7, 0))),
    "GOAWAY with a larger value": ([ID_ERROR], frame(GOAWAY, number(5)) + frame(GOAWAY, number(6))),
    # 7.1
    "MAX_PUSH_ID with one more octet": ([FRAME_ERROR], frame(MAX_PUSH_ID, b"\x01\x00")),
    "MAX_PUSH_ID without a value": ([FRAME_ERROR], frame(MAX_PUSH_ID)),
    "GOAWAY with half a value": ([FRAME_ERROR], frame(GOAWAY, b"\x40")),
    "CANCEL_PUSH with one more octet": ([FRAME_ERROR], frame(MAX_PUSH_ID, number(5)) + frame(CANCEL_PUSH, b"\x01\x00")),
    "GOAWAY of a gigabyte": ([FRAME_ERROR, EXCESSIVE], frame(GOAWAY, bytes(100), 1 << 30)),
}
for name, (expected, data) in CONTROL_FRAMES.items():
    error_case("control", name, expected, lambda client, data=data: client.write_stream(client.critical[CONTROL], data))

# 7.2.8 and 11.2.1
for kind in h3.FORBIDDEN_FRAMES:
    error_case("control", f"the frame type {kind} of HTTP/2", [UNEXPECTED], lambda client, kind=kind: client.write_stream(client.critical[CONTROL], frame(kind, b"xyz")))
    error_case("request", f"the frame type {kind} of HTTP/2", [UNEXPECTED], lambda client, kind=kind: client.send_message(HEAD + frame(kind, b"xyz")))


# What the control stream starts with instead of SETTINGS (6.2.1).
FIRST = {
    "DATA": ([MISSING_SETTINGS, UNEXPECTED], frame(DATA, b"x")),
    "HEADERS": ([MISSING_SETTINGS, UNEXPECTED], HEAD),
    "GOAWAY": ([MISSING_SETTINGS], frame(GOAWAY, number(0))),
    "MAX_PUSH_ID": ([MISSING_SETTINGS], frame(MAX_PUSH_ID, number(0))),
    "a frame of an unknown type": ([MISSING_SETTINGS], frame(0x21, b"x")),
    "a frame type of HTTP/2": ([MISSING_SETTINGS, UNEXPECTED], frame(6, b"x")),
}

# The payload of SETTINGS.
PAYLOADS = {
    # 7.2.4
    "no settings": ([None], b""),
    "unknown settings": ([None], b"".join(number(name) + number(TOP) for name in (*h3.IGNORED, 0x4D44, TOP))),
    # RFC 9220 3, RFC 9297 2.1.1
    "settings of extensions": ([None], number(8) + number(1) + number(0x33) + number(0)),
    "a setting twice": ([SETTINGS_ERROR, None], (number(h3.BLOCKED) + number(1)) * 2),
    # 7.1
    "a setting without a value": ([FRAME_ERROR], number(h3.BLOCKED)),
    "a setting with half a value": ([FRAME_ERROR], number(h3.BLOCKED) + b"\x40"),
    "3,000 settings": ([None, EXCESSIVE], b"".join(number(0x21 + 0x1F * at) + number(at) for at in range(3000))),
}
# 7.2.4.1 and 11.2.2
PAYLOADS |= {f"the setting {name} of HTTP/2": ([SETTINGS_ERROR], number(name) + number(0)) for name in h3.FORBIDDEN_SETTINGS}


def opening_case(group, name, expected, data):
    @case(f"{group}: {name}", hostile=True)
    def action(world):
        client = world.connect(opening=[number(CONTROL) + data])
        world.expect(client, *expected)


for name, (expected, data) in FIRST.items():
    opening_case("control", f"{name} before SETTINGS", expected, data)
for name, (expected, data) in PAYLOADS.items():
    opening_case("settings", name, expected, frame(SETTINGS, data))


@case("settings: the largest values", hostile=True)
def largest_settings(world):
    world.expect(world.connect(limits=dict.fromkeys((h3.CAPACITY, h3.FIELD_SIZE, h3.BLOCKED), TOP)), None)


# Unidirectional streams

def another_stream(kind, data=b""):
    return lambda client: client.write_stream(client.open_stream(False), number(kind) + data)


STREAMS = {
    # 6.2.1, 6.2.2, RFC 9204 4.2
    "a second control stream": ([STREAM_CREATION], another_stream(CONTROL, settings([]))),
    "a second encoder stream": ([STREAM_CREATION], another_stream(ENCODER)),
    "a second decoder stream": ([STREAM_CREATION], another_stream(DECODER)),
    "a push stream": ([STREAM_CREATION], another_stream(PUSH, number(0))),
    "a request to stop the control stream": ([CLOSED_CRITICAL], lambda client: client.stop_stream(next(name for name, (kind, _) in client.remote.items() if kind == CONTROL))),
}
for kind, title in ((CONTROL, "control"), (ENCODER, "encoder"), (DECODER, "decoder")):
    STREAMS[f"the end of the {title} stream"] = ([CLOSED_CRITICAL], lambda client, kind=kind: client.write_stream(client.critical[kind], b"", True))

    @case(f"stream: a reset of the {title} stream", hostile=True)
    def reset_critical(world, kind=kind):
        client = settled(world)
        # SETTINGS can cross our stream headers in flight. A reset may discard
        # unread bytes (RFC 9000 3.5), so first complete a request on this connection.
        # The separate nameless-stream case covers a reset before the type is known.
        world.echo(client)
        client.reset_stream(client.critical[kind])
        world.expect(client, CLOSED_CRITICAL)


for name, (expected, act) in STREAMS.items():
    error_case("stream", name, expected, act)


@case("stream: streams that end before their type", hostile=True)
def nameless_streams(world):
    # 6.2: a receiver must tolerate that.
    client = world.connect()
    for data, end in ((b"", True), (b"\x40", True), (b"\xc0\0\0", True), (b"", False), (b"\x40", False)):
        stream = client.open_stream(False)
        client.write_stream(stream, data, end)
        if not end:
            client.reset_stream(stream)
    world.expect(client, None)


@case("stream: many streams of unknown types", hostile=True)
def many_unknown_streams(world):
    # 6.2: the data is discarded or refused, and the credit for streams returns in both cases.
    client = world.connect()
    for at in range(300):
        assert client.until(lambda: client.credit[0x13] > client.opened[1]), f"no credit for another stream after {at}"
        client.write_stream(client.open_stream(False), number(0x21 + 0x1F * at) + bytes(at), True)
    world.expect(client, None)


# Frames on a request stream, with its end.
REQUESTS = {
    # 4.1, 7.2.1
    "DATA before HEADERS": ([UNEXPECTED], frame(DATA, b"x") + HEAD),
    "DATA after the trailers": ([UNEXPECTED], HEAD + TRAILERS + frame(DATA, b"x")),
    "HEADERS after the trailers": ([UNEXPECTED], HEAD + TRAILERS + TRAILERS),
    # 7.2.3 to 7.2.7
    "CANCEL_PUSH": ([UNEXPECTED], HEAD + frame(CANCEL_PUSH, number(0))),
    "SETTINGS": ([UNEXPECTED], settings([]) + HEAD),
    "PUSH_PROMISE": ([UNEXPECTED], HEAD + frame(PUSH_PROMISE, number(0) + section(POST))),
    "GOAWAY": ([UNEXPECTED], HEAD + frame(GOAWAY, number(0))),
    "MAX_PUSH_ID": ([UNEXPECTED], HEAD + frame(MAX_PUSH_ID, number(0))),
    # 7.1
    "an end inside the type": ([FRAME_ERROR], HEAD + b"\x40"),
    "an end before the length": ([FRAME_ERROR], HEAD + b"\x00"),
    "an end inside HEADERS": ([FRAME_ERROR], HEAD[:-1]),
    "an end inside DATA": ([FRAME_ERROR], HEAD + frame(DATA, b"xyz")[:-1]),
    "an end inside a frame of an unknown type": ([FRAME_ERROR], HEAD + frame(0x21, b"xyz")[:-1]),
}
for name, (expected, data) in REQUESTS.items():
    error_case("request", name, expected, lambda client, data=data: client.send_message(data))


@case("request: an end without a request", hostile=True)
def no_request(world):
    # 4.1
    client = world.connect()
    for data in (b"", frame(0x21, b"xyz")):
        world.refused(client, client.send_message(data), INCOMPLETE, statuses=(400,))


@case("request: many empty frames", hostile=True, cost=2)
def empty_frames(world):
    # 10.5
    client = world.connect()
    message, data = client.send_message(HEAD, False), (frame(DATA) + frame(0x21)) * 100_000
    while data and client.until(lambda: client.room(message.stream) > 0, 20):
        count = min(client.room(message.stream), 11_000)
        client.write_stream(message.stream, data[:count])
        data = data[count:]
    if client.closes:
        assert client.closes[0][:2] == ("application", EXCESSIVE), f"closed with {client.closes[0]}"
        return
    assert not data, f"no credit for the last {len(data)} octets"
    client.write_stream(message.stream, frame(DATA, b"abc"), True)
    check(client.response(message, 30), 200, b"abc")


@case("request: content between many empty frames", hostile=True)
def frames_between_content(world):
    # A server may have a limit for them, but not when content goes on to arrive.
    client = world.connect()
    message = client.send_message(HEAD, False)
    for at in range(5):
        client.upload(message, (frame(DATA) + frame(0x21)) * 2000 + frame(DATA, b"abc"), at == 4)
    check(client.response(message), 200, b"abc" * 5)


@case("request: a large frame of an unknown type", hostile=True)
def large_unknown_frame(world):
    client = world.connect()
    message = client.send_message(HEAD, False)
    client.upload(message, frame(0x21, bytes(3_000_000)) + frame(DATA, b"abc"))
    check(client.response(message, 30), 200, b"abc")


# Malformed requests (4.1.2). A list of fields replaces the whole request, a string of octets the field section.

def without(name):
    return [item for item in POST if item[0] != name]


def replaced(name, value):
    return [(known, value if known == name else old) for known, old in POST]


MALFORMED = {
    # 4.2 and 10.3, RFC 9110 5.1 and 5.5
    "an uppercase letter in a name": POST + [("X-a", "1")],
    "an empty name": POST + [("", "1")],
    "a space in a name": POST + [("x a", "1")],
    "a colon in a name": POST + [("x:a", "1")],
    "a control character in a name": POST + [("x\x01", "1")],
    "an octet above 127 in a name": POST + [("x\xe4", "1")],
    "a line break in a value": POST + [("x", "a\nb: c")],
    "a carriage return in a value": POST + [("x", "a\rb")],
    "a zero octet in a value": POST + [("x", "a\0b")],
    # 4.2
    "connection": POST + [("connection", "close")],
    "keep-alive": POST + [("keep-alive", "timeout=5")],
    "proxy-connection": POST + [("proxy-connection", "keep-alive")],
    "transfer-encoding": POST + [("transfer-encoding", "chunked")],
    "upgrade": POST + [("upgrade", "websocket")],
    "te with another value than trailers": POST + [("te", "gzip")],
    # 4.3
    "an unknown pseudo-header field": POST + [(":version", "3")],
    "a pseudo-header field of responses": POST + [(":status", "200")],
    "a pseudo-header field after another field": POST[:3] + [("x", "1"), POST[3]],
    "an uppercase pseudo-header field": without(":path") + [(":Path", "/echo")],
    # 4.3.1
    "no :method": without(":method"),
    "no :scheme": without(":scheme"),
    "no :path": without(":path"),
    "no fields": [],
    ":method twice": POST + [(":method", "POST")],
    ":scheme twice": POST + [(":scheme", "https")],
    ":path twice": POST + [(":path", "/echo")],
    ":authority twice": POST + [(":authority", "peer.test")],
    "an empty :method": replaced(":method", ""),
    "an empty :path": replaced(":path", ""),
    "a :path without a slash": replaced(":path", "echo"),
    "a space in :path": replaced(":path", "/echo x"),
    "a line break in :path": replaced(":path", "/echo\r\nx: y"),
    "a space in :method": replaced(":method", "GET /"),
    "an empty :authority": replaced(":authority", ""),
    "user information in :authority": replaced(":authority", "user@peer.test"),
    "neither :authority nor host": without(":authority"),
    "an empty host": without(":authority") + [("host", "")],
    "a host that differs from :authority": POST + [("host", "other.test")],
    # 4.4
    "CONNECT with :path": replaced(":method", "CONNECT"),
    "CONNECT without :authority": [(":method", "CONNECT")],
    # RFC 9110 8.6
    "content-length without a number": POST + [("content-length", "x")],
    "an empty content-length": POST + [("content-length", "")],
    "a negative content-length": POST + [("content-length", "-1")],
    "a content-length with a sign": POST + [("content-length", "+3")],
    "a content-length above 2^64": POST + [("content-length", "3" + "0" * 30)],
    "two different values of content-length": POST + [("content-length", "3"), ("content-length", "4")],
}


def malformed_case(name, fields):
    @case(f"malformed: {name}", hostile=True)
    def action(world):
        client = world.connect()
        for coded in (False, True):
            lines = prefix() + b"".join(literal(known, value, coded) for known, value in fields)
            world.refused(client, client.send_message(frame(HEADERS, lines) + frame(DATA, b"abc")), MESSAGE_ERROR, statuses=(400,))


for name, fields in MALFORMED.items():
    malformed_case(name, fields)


@case("malformed: trailers with a pseudo-header field", hostile=True)
def pseudo_trailers(world):
    # 4.3. The program may have begun its response before.
    client = world.connect()
    for fields in ([(":path", "/")], [(":status", "200")], [("x", "1"), (":method", "GET")], [("X-a", "1")], [("connection", "close")]):
        message = client.send_message(frame(HEADERS, section([*POST[:3], (":path", "/sha256")])) + frame(DATA, b"abc") + frame(HEADERS, section(fields)))
        world.refused(client, message, MESSAGE_ERROR, statuses=(400,))


@case("malformed: another number of octets than content-length", hostile=True)
def wrong_length(world):
    client = world.connect()
    for path in ("/sha256", "/echo"):
        for length, content in ((3, b""), (3, frame(DATA, b"ab")), (3, frame(DATA, b"abcd")), (0, frame(DATA, b"a")), (3, frame(DATA, b"ab") * 2),
                                (3, frame(DATA, b"ab") + TRAILERS), (100_000, frame(DATA, bytes(50_000)))):
            # A response to /echo may have begun before the error is known, but it must not end well.
            message = client.send_message(frame(HEADERS, section([*POST[:3], (":path", path), ("content-length", str(length))])) + content)
            world.refused(client, message, MESSAGE_ERROR, statuses=(400,))


@case("malformed: more content than content-length without an end", hostile=True)
def early_excess(world):
    # The error is clear before the request ends.
    client = world.connect()
    message = client.send_message(frame(HEADERS, section([*POST[:3], (":path", "/sha256"), ("content-length", "3")])) + frame(DATA, b"abcd"), False)
    world.refused(client, message, MESSAGE_ERROR, statuses=(400,))


# Field sections that cannot be decoded. The dynamic table holds two entries; for a server without one, every insert
# count but zero is wrong.
LINES = b"".join(line(name, value) for name, value in POST)


def filled_up(padding, *symbols):
    """A request with a value in the Huffman code that ends with these bits."""
    coded = h3.huffman(symbols, padding)
    return prefix() + LINES + b"\x21x" + integer(len(coded), 7, 0x80) + coded


# RFC 9204 2.2.3, 3.1 and 4.5.1.1 demand an error of the connection for these.
SECTIONS = {
    "a static index of 99": prefix() + LINES + indexed(99, True),
    "a static name of 99": prefix() + LINES + named(99, "x", True),
    "a huge static index": prefix() + LINES + indexed(TOP, True),
    "a reference without an insert count": prefix() + LINES + indexed(0),
    "a reference to a missing entry": prefix(2, 2) + LINES + indexed(2),
    "a reference beyond the insert count": prefix(1, 1) + LINES + indexed(0) + h3.indexed_later(0),
    "a name beyond the insert count": prefix(1, 1) + LINES + indexed(0) + h3.named_later(0, "x"),
    "an insert count that is too large": integer(257, 8) + b"\0" + LINES,
    "an insert count that no encoder produces": integer(200, 8) + b"\0" + LINES,
    "the insert count zero in another form": integer(1, 8) + b"\0" + LINES,
}
# For these it names the code only (4.5.1.2, 6, and RFC 7541 5.2), or demands an error of the stream (7.4).
STREAM_SECTIONS = {
    "nothing": b"",
    "half a prefix": b"\0",
    "a negative base": integer(2, 8) + integer(1, 7, 0x80) + LINES + h3.indexed_later(1),
    "a base far above": integer(3, 8) + integer(TOP, 7) + LINES + indexed(0),
    "a line that is cut": prefix() + LINES + literal("name", "value")[:-1],
    "a name that is longer than the section": prefix() + LINES + integer(1 << 40, 3, 0x20),
    "a value that is longer than the section": prefix() + LINES + named(29, b"", True)[:-1] + integer(TOP, 7),
    "an integer without end": prefix() + LINES + b"\xff" * 30,
    "an integer above 2^62": prefix() + LINES + b"\xff" + b"\xff" * 9 + b"\x7f",
    "the end symbol in a string": filled_up(None, 97, h3.END_OF_STRING, 97),
    "eight bits of padding": filled_up("1" * 8, *b"aaaaaaaa"),
    "padding with zeros": filled_up("000", 97),
}


def section_case(name, data):
    @case(f"section: {name}", hostile=True)
    def action(world):
        client = settled(world)
        if client.settings.get(h3.CAPACITY):
            instruct(client, h3.set_capacity(4096), h3.insert("a", "1"), h3.insert("b", "2"))
            client.until(lambda: not client.spaces[APPLICATION].waiting)
        message = client.send_message(frame(HEADERS, data))
        client.until(lambda: message.incoming.reset is not None)
        if client.closes or name in SECTIONS:
            world.expect(client, DECOMPRESSION)
        else:
            world.refused(client, message, DECOMPRESSION)


for name, data in (SECTIONS | STREAM_SECTIONS).items():
    section_case(name, data)


# The encoder stream (RFC 9204 3.1, 3.2.2, 4.3): the capacity that the client sets first if the server permits a
# dynamic table, and the instructions. Without a table every one of them is wrong.
INSTRUCTIONS = {
    "a capacity above the limit": (0, h3.set_capacity(4097)),
    "a capacity of 2^62 - 1": (0, h3.set_capacity(TOP)),
    "an entry without a capacity": (0, h3.insert("a", "1")),
    "an entry above the capacity": (100, h3.insert("a", "v" * 68)),
    "a static index of 99": (4096, h3.insert_named(99, "x", True)),
    "a name of a missing entry": (4096, h3.insert("a", "1") + h3.insert_named(1, "x")),
    "a copy of a missing entry": (4096, h3.duplicate(0)),
    "a copy of an entry that was evicted": (80, h3.insert("a", "1") * 3 + h3.duplicate(2)),
    "an integer without end": (0, b"\x3f" + b"\xff" * 30),
    "padding with zeros": (4096, b"\x41x\x81" + h3.huffman([97], "000")),
    "a name of a gigabyte": (4096, integer(1 << 30, 5, 0x40) + bytes(5000)),
}


def encoder_case(name, capacity, data):
    def act(client):
        if capacity and client.settings.get(h3.CAPACITY):
            instruct(client, h3.set_capacity(capacity))
        instruct(client, data)
    # The rest of a very long name never arrives, so the server may also wait for it.
    error_case("encoder", name, [ENCODER_ERROR, EXCESSIVE, None] if "gigabyte" in name else [ENCODER_ERROR], act)


for name, (capacity, data) in INSTRUCTIONS.items():
    encoder_case(name, capacity, data)


@case("encoder: the capacity zero", hostile=True)
def no_capacity(world):
    # RFC 9204 4.3.1: it is always within the limit. 3.2.3: a client whose limit is zero must not send it, so a server
    # without a table may refuse it.
    client = settled(world)
    instruct(client, h3.set_capacity(0))
    world.expect(client, None, *([] if client.settings.get(h3.CAPACITY) else [ENCODER_ERROR]))


# The decoder stream (RFC 9204 4.4). This client permits no dynamic table, so the server cannot have used one.
ANSWERS = {
    "an acknowledgment for a stream without references": ([DECODER_ERROR], h3.acknowledge(0)),
    "an acknowledgment for the largest stream": ([DECODER_ERROR], h3.acknowledge(TOP)),
    "an increment of zero": ([DECODER_ERROR], h3.increment(0)),
    "an increment without entries": ([DECODER_ERROR], h3.increment(1)),
    "the largest increment": ([DECODER_ERROR], h3.increment(TOP)),
    "an integer without end": ([DECODER_ERROR], b"\xff" * 30),
    "cancellations of any streams": ([None], h3.cancel(0) + h3.cancel(4000) + h3.cancel(TOP)),
}


def answer_case(name, expected, data):
    @case(f"decoder: {name}", hostile=True)
    def action(world):
        client = world.connect(limits={})
        world.echo(client)
        client.write_stream(client.critical[DECODER], data)
        world.expect(client, *expected)


for name, (expected, data) in ANSWERS.items():
    answer_case(name, expected, data)


# Anything

@case("noise: random octets on every kind of stream", hostile=True, cost=3)
def noise(world):
    source = random.Random(9114)
    for at in range(150):
        client = world.connect()
        data = source.randbytes(source.randrange(1, 400))
        if at % 5 < 2:
            client.send_message(HEAD * (at % 2) + data)
        else:
            client.write_stream(client.critical[(CONTROL, ENCODER, DECODER)[at % 5 - 2]], data)
        client.rest(0.005)
        client.leave()


@case("noise: damaged requests", hostile=True, cost=3)
def damaged_requests(world):
    source = random.Random(9204)
    whole = HEAD + frame(DATA, b"some content") + frame(0x21, b"x") + TRAILERS
    for _ in range(150):
        client = world.connect()
        for _ in range(5):
            data = bytearray(whole)
            for _ in range(source.randrange(1, 4)):
                data[source.randrange(len(data))] = source.randrange(256)
            client.send_message(bytes(data), source.random() < 0.8)
        client.rest(0.005)
        client.leave()
