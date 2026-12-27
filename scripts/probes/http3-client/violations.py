"""Cases in which the server breaks a rule on purpose, with the error that has to follow.

Three things can happen: the client closes the connection with a code (`broken`), it gives up one request and
goes on with the next one (`refused`), or both are permitted. Codes come from RFC 9114 and RFC 9204. Where
they leave a choice, the code of the library's client stands here, and the case says so.
"""
import h3, wire
from h3 import CANCEL_PUSH, CLOSED_CRITICAL, CONTROL, DATA, DECODER, DECODER_ERROR, DECOMPRESSION, ENCODER, ENCODER_ERROR, EXCESSIVE, \
    FIELD_SIZE, FORBIDDEN_FRAMES, FORBIDDEN_SETTINGS, FRAME_ERROR, GOAWAY, HEADERS, ID_ERROR, MAX_PUSH_ID, MESSAGE_ERROR, MISSING_SETTINGS, \
    NO_ERROR, PROTOCOL_ERROR, PUSH, PUSH_PROMISE, SETTINGS, SETTINGS_ERROR, STREAM_CREATION, UNEXPECTED, frame, indexed, integer, literal, named, prefix, \
    section, settings
from hostile import RESERVED, data, head, message, trailers
from stage import over, whole
from support import case
from wire import APPLICATION, number

NAMES = {DATA: "DATA", HEADERS: "HEADERS", CANCEL_PUSH: "CANCEL_PUSH", SETTINGS: "SETTINGS", PUSH_PROMISE: "PUSH_PROMISE", GOAWAY: "GOAWAY",
         MAX_PUSH_ID: "MAX_PUSH_ID", RESERVED: "a reserved type"}
STREAM_LIMIT, STREAM_STATE = 0x04, 0x05
OK = head(200)
# Lines of the request that has already begun when the connection breaks.
BEGUN = ("reply", "interim", "part", "field")


def lost(client, code, cause="local-application", ignore=()):
    """The connection has ended because of this error, and with it the only request."""
    client.finish("connected 1", "cancelled 1 disconnected", over(cause, code), "done", ignore=ignore)


# Control stream and QPACK streams. The first request is there before the server opens any stream, so that every
# error meets the same state of the client.

def broken(name, code, act, group="control", kind="application", ignore=()):
    """`act` gets the server after the head of the request has arrived. `code` can list several codes."""
    @case(f"{group}: {name}", linux=True)
    def action(world):
        server, client = world.play("get /", "wait", "end", server=dict(opening=[]))
        server.request()
        act(server)
        server.ends(code, kind)
        lost(client, server.closes[0].code, "local-" + kind, ignore)


def opened(*streams):
    """Opens unidirectional streams with these first octets."""
    def act(server):
        server.opening = streams
        for octets in streams:
            server.write_stream(server.open_stream(), octets)
    return act


def controlled(*frames):
    """A control stream that begins well and goes on with these octets."""
    return opened(number(CONTROL) + settings([]) + b"".join(frames))


for kind, payload in ((DATA, b"x"), (HEADERS, section([("a", "b")])), (GOAWAY, number(0)), (CANCEL_PUSH, number(0)), (MAX_PUSH_ID, number(0)), (RESERVED, b"x")):
    broken(f"the first frame is {NAMES[kind]}", MISSING_SETTINGS, opened(number(CONTROL) + frame(kind, payload) + settings([])))
broken("a second SETTINGS frame", UNEXPECTED, controlled(settings([])))
for kind, payload in ((DATA, b"x"), (HEADERS, section([("a", "b")])), (PUSH_PROMISE, number(0) + section([(":method", "GET")])), (MAX_PUSH_ID, number(0))):
    broken(f"{NAMES[kind]} on the control stream", UNEXPECTED, controlled(frame(kind, payload)))
broken("CANCEL_PUSH for a push that cannot exist", ID_ERROR, controlled(frame(CANCEL_PUSH, number(0))))
for kind in FORBIDDEN_FRAMES:
    broken(f"the type {kind} of HTTP/2 on the control stream", UNEXPECTED, controlled(frame(kind, bytes(5))))
for name in FORBIDDEN_SETTINGS:
    broken(f"the setting {name} of HTTP/2", SETTINGS_ERROR, opened(number(CONTROL) + settings([(name, 1)])))
for name in (FIELD_SIZE, RESERVED):
    broken(f"the setting {name:#x} twice", SETTINGS_ERROR, opened(number(CONTROL) + settings([(name, 5000), (0x1F * 9 + 0x21, 0), (name, 5000)])))
broken("a setting without a value", FRAME_ERROR, opened(number(CONTROL) + frame(SETTINGS, number(FIELD_SIZE))))
broken("a setting with half a value", FRAME_ERROR, opened(number(CONTROL) + frame(SETTINGS, number(FIELD_SIZE) + b"\x80\x00")))
broken("GOAWAY without a value", FRAME_ERROR, controlled(frame(GOAWAY)))
broken("GOAWAY with half a value", FRAME_ERROR, controlled(frame(GOAWAY, b"\x40")))
broken("GOAWAY with an octet too many", FRAME_ERROR, controlled(frame(GOAWAY, number(4) + b"x")))
for value in (1, 2, 3):
    broken(f"GOAWAY with the number {value}", ID_ERROR, controlled(frame(GOAWAY, number(value))))
# The first one is right.
broken("GOAWAY with a number that grows", ID_ERROR, controlled(frame(GOAWAY, number(8)), frame(GOAWAY, number(12))), ignore=("goaway",))
# The frame can be refused for its size or for what it would cost.
broken("GOAWAY with the length of a gigabyte", (FRAME_ERROR, EXCESSIVE), controlled(frame(GOAWAY, number(4), 1 << 30)))
broken("a push stream", ID_ERROR, opened(number(PUSH) + number(0)))
for kind, name in ((CONTROL, "control"), (ENCODER, "encoder"), (DECODER, "decoder")):
    first = number(kind) + (settings([]) if kind == CONTROL else b"")
    broken(f"a second {name} stream", STREAM_CREATION, opened(first, number(kind)))

    def ended(server, first=first):
        opened(first)(server)
        server.settled()
        server.write_stream(3, b"", True)

    def reset(server, first=first):
        opened(first)(server)
        server.settled()
        server.send(APPLICATION, wire.reset(3, 0x100, len(first)))

    broken(f"the end of the {name} stream", CLOSED_CRITICAL, ended)
    broken(f"the reset of the {name} stream", CLOSED_CRITICAL, reset)


@case("control: STOP_SENDING for the control stream of the client", linux=True)
def stopped(world):
    server, client = world.play("get /", "wait", "end")
    server.request()
    server.until(lambda: CONTROL in [kind for kind, _ in server.remote.values()])
    stream = next(stream for stream, (kind, _) in server.remote.items() if kind == CONTROL)
    server.halted.add(stream)
    server.send(APPLICATION, wire.stop(stream, 0x100))
    server.ends(CLOSED_CRITICAL)
    lost(client, CLOSED_CRITICAL)


ENDLESS = b"\xff" * 20
for name, octets in {"a capacity above the limit": h3.set_capacity(1), "an insertion": h3.insert("a", "b"), "an insertion with a static name": h3.insert_named(1, "/", True),
                     "a duplicate": h3.duplicate(0), "a capacity without end": b"\x3f" + ENDLESS}.items():
    broken(f"{name} on the encoder stream", ENCODER_ERROR, opened(number(ENCODER) + octets))
for name, octets in {"an acknowledgment of a section": h3.acknowledge(0), "an increment of 0": h3.increment(0), "an increment of 1": h3.increment(1),
                     "a cancellation without end": b"\x7f" + ENDLESS}.items():
    broken(f"{name} on the decoder stream", DECODER_ERROR, opened(number(DECODER) + octets))
broken("a bidirectional stream of the server", STREAM_LIMIT, lambda server: server.write_stream(1, b"x"), kind="transport")


@case("control: a server that permits no unidirectional stream", linux=True)
def no_stream(world):
    server = world.scripted(change={wire.STREAMS_UNI: 0})
    client = world.client(server.address, "get /", "wait")
    server.begin().respond()
    server.ends(PROTOCOL_ERROR)
    client.finish(f"failed ended local-application {PROTOCOL_ERROR}")


# The stream of a request: errors of the connection

def broken_stream(name, code, octets, end=False, group="stream"):
    @case(f"{group}: {name}", linux=True)
    def action(world):
        server, client = world.play("get /", "wait", "end")
        server.request()
        server.write_stream(0, octets, end)
        server.ends(code)
        lost(client, code, ignore=BEGUN)


WHOLE = message(200, b"abc") + trailers(("a", "b"))
broken_stream("DATA before HEADERS", UNEXPECTED, data(b"abc") + OK)
broken_stream("DATA after an interim head", UNEXPECTED, head(103) + data(b"abc"))
broken_stream("HEADERS after the trailers", UNEXPECTED, WHOLE + trailers(("c", "d")))
broken_stream("DATA after the trailers", UNEXPECTED, WHOLE + data(b"abc"))
PROMISE = frame(PUSH_PROMISE, number(0) + section([(":method", "GET"), (":scheme", "https"), (":authority", "peer.test"), (":path", "/")]))
broken_stream("PUSH_PROMISE before the head", ID_ERROR, PROMISE)
broken_stream("PUSH_PROMISE after the head", ID_ERROR, OK + PROMISE)
for kind, payload in ((SETTINGS, b""), (GOAWAY, number(0)), (CANCEL_PUSH, number(0)), (MAX_PUSH_ID, number(0))):
    broken_stream(f"{NAMES[kind]} in a response", UNEXPECTED, OK + frame(kind, payload))
for kind in FORBIDDEN_FRAMES:
    broken_stream(f"the type {kind} of HTTP/2 in a response", UNEXPECTED, OK + frame(kind, bytes(5)))
for name, octets in {"the type of a frame": OK + b"\x40", "the length of a frame": OK + b"\x00\x40", "HEADERS": OK[:-1], "trailers": OK + trailers(("a", "b"))[:-1],
                     "DATA": OK + data(b"abc")[:-1], "DATA without content": OK + data(b"abc")[:2], "a frame of an unknown type": OK + frame(RESERVED, b"abc")[:-1]}.items():
    broken_stream(f"the end inside {name}", FRAME_ERROR, octets, True)

# RFC 9204 2.2.3, 3.1 and 4.5.1.1 demand an error of the connection for these.
TOP = (1 << 62) - 1
STATUS = indexed(25, True)
for name, octets in {"a static index of 99": prefix() + STATUS + indexed(99, True), "a static name of 99": prefix() + STATUS + named(99, "x", True),
                     "a huge static index": prefix() + STATUS + indexed(TOP, True), "a reference to the dynamic table": prefix() + STATUS + indexed(0),
                     "a reference behind the base": prefix() + STATUS + h3.indexed_later(0), "a name behind the base": prefix() + STATUS + h3.named_later(0, "x"),
                     "a required insert count of 1": integer(2, 8) + b"\0" + STATUS, "a required insert count that no encoder produces": integer(1, 8) + b"\0" + STATUS}.items():
    broken_stream(name, DECOMPRESSION, frame(HEADERS, octets), group="section")


def filled_up(padding, *symbols):
    """A field with a value in the Huffman code that ends with these bits."""
    coded = h3.huffman(symbols, padding)
    return prefix() + STATUS + b"\x21x" + integer(len(coded), 7, 0x80) + coded


# For these it names the code only (4.5.1.2, 6, and RFC 7541 5.2), or demands an error of the stream (7.4).
def broken_section(name, octets):
    @case(f"section: {name}", linux=True)
    def action(world):
        server, client = world.play("get /a", "wait", "get /b", "wait", "end")
        server.request()
        server.write_stream(0, frame(HEADERS, octets))
        server.until(lambda: server.incoming(0).stopped is not None)
        if server.closes:
            server.ends(DECOMPRESSION)
            client.finish("connected 1", "cancelled 1 disconnected", over("local-application", DECOMPRESSION), "refused 2 closed", "done")
        else:
            server.give_up(0, DECOMPRESSION, sending=False)
            server.request(1)
            server.reply(1)
            server.settled()
            server.close()
            client.finish("connected 1", "cancelled 1 malformed", *whole(2), over("peer-application", NO_ERROR), "done")


for name, octets in {"nothing": b"", "half a prefix": b"\0", "a line that is cut": prefix() + STATUS + literal("name", "value")[:-1],
                     "a name that is longer than the section": prefix() + STATUS + integer(1 << 40, 3, 0x20),
                     "an integer without end": prefix() + STATUS + b"\xff" * 30, "the end symbol in a string": filled_up(None, 97, h3.END_OF_STRING, 97),
                     "eight bits of padding": filled_up("1" * 8, *b"aaaaaaaa"), "padding with zeros": filled_up("000", 97)}.items():
    broken_section(name, octets)


# The stream of a request: errors of this stream only

def refused(name, octets, end=False, step="get /a", code=MESSAGE_ERROR, cause="malformed", ignore=("reply", "interim", "part"), group="message", expected=(),
            **options):
    """The next request succeeds. Without `end` the server's side stays open, so the client has to stop it."""
    @case(f"{group}: {name}", linux=True)
    def action(world):
        server, client = world.play(step, "wait", "get /b", "wait", **options)
        server.request()
        server.write_stream(0, octets, end)
        if not end:
            server.give_up(0, code, sending=False)
        server.request(1)
        server.reply(1, 200, b"good")
        client.finish("connected 1", *expected, f"cancelled 1 {cause}", *whole(2, b"good"), "done", ignore=ignore if not expected else ())


def refused_head(name, *fields):
    """These lines are the whole head. Nothing of it reaches the program."""
    refused(name, frame(HEADERS, section(fields)), ignore=(), group="head")


refused_head("no :status", ("a", "b"))
refused_head("nothing at all")
refused_head("a second :status", (":status", "200"), (":status", "200"))
refused_head(":status after a field", ("a", "b"), (":status", "200"))
for status in ("99", "1000", "20", "2x0", "101", "", "+200", " 200", "200 ", "0200"):
    refused_head(f"the status {status!r}", (":status", status))
for name in (":path", ":method", ":scheme", ":authority", ":unknown", ":"):
    refused_head(f"the pseudo field {name!r}", (":status", "200"), (name, "/"))
for name in ("Name", "", "a name", "a:b", "caf\xe9", "a\r", "a\0"):
    refused_head(f"the name {name!r}", (":status", "200"), (name, "x"))
for name, value in (("connection", "close"), ("transfer-encoding", "chunked"), ("transfer-encoding", "trailers"), ("keep-alive", "timeout=5"),
                    ("upgrade", "websocket"), ("proxy-connection", "close"), ("te", "trailers")):
    refused_head(f"the field {name}: {value}", (":status", "200"), (name, value))
for value in ("a\rb", "a\nb", "a\0b", " a", "a ", "\ta", "a\t"):
    refused_head(f"the value {value!r}", (":status", "200"), ("a", value))
for value in ("5, 6", "-1", "+1", str(1 << 64), "", "5;", "0x5"):
    refused_head(f"the content-length {value!r}", (":status", "200"), ("content-length", value))
refused_head("two different lengths", (":status", "200"), ("content-length", "5"), ("content-length", "6"))
refused("a wrong interim head", frame(HEADERS, section([(":status", "103"), ("connection", "close")])), ignore=())
for name, fields in {"a pseudo field": [(":status", "200")], "the field connection": [("connection", "close")], "a capital letter": [("Name", "x")]}.items():
    refused(f"{name} in trailers", message(200, b"abc") + trailers(*fields))
LENGTH = ("content-length", "5")
refused("more content than declared, in one frame", head(200, LENGTH) + data(b"123456"))
refused("more content than declared, in another frame", head(200, LENGTH) + data(b"1234") + data(b"5") + data(b"6"))
refused("less content than declared", head(200, LENGTH) + data(b"1234"), True)
refused("less content than declared before the trailers", head(200, LENGTH) + data(b"1234") + trailers(("a", "b")), True)
refused("the end without a head", b"", True, ignore=())
refused("the end after an interim head", head(103), True, ignore=(), expected=["interim 1 103"])
refused("the end after a frame of an unknown type", frame(RESERVED, b"abc"), True, ignore=())
refused("content for HEAD", head(200, LENGTH) + data(b"12345"), step="head /a")
for status in (204, 205, 304):
    refused(f"content with the status {status}", head(status) + data(b"x"))


@case("message: a wrong response while the content is under way", linux=True)
def both_sides(world):
    server, client = world.play("open /a 100", "write 1 10", "reply 1", "write 1 1", "get /b", "wait")
    server.request()
    server.write_stream(0, head(99))
    server.give_up(0, MESSAGE_ERROR)
    server.request(1)
    server.reply(1)
    client.finish("connected 1", "cancelled 1 malformed", "refused 1 closed", *whole(2), "done")


# Responses to requests that the client has not sent (RFC 9000 19.8)

@case("stream: a response to a request that nobody has made", linux=True)
def unasked(world):
    server, client = world.play("get /", "wait", "end")
    server.request()
    server.write_stream(4, message(200), True)
    server.ends(STREAM_STATE, "transport")
    lost(client, STREAM_STATE, "local-transport")


@case("stream: a response to a request that waits for a place", linux=True)
def waiting(world):
    server, client = world.play("get /a", "get /b", "wait", "end", server=dict(change={wire.STREAMS_BIDI: 1}))
    server.request()
    world.told(server, client, "busy")
    server.write_stream(4, message(200), True)
    server.ends(STREAM_STATE, "transport")
    client.finish("connected 1", "busy", "cancelled 1 disconnected", over("local-transport", STREAM_STATE), "refused 2 closed", "done")


@case("stream: a response to a request that has not left", linux=True)
def not_sent(world):
    """No credit has let a single octet of the request go. The library may use an error of QUIC or of HTTP/3."""
    server, client = world.play("get /", "wait", "end", server=dict(change={wire.DATA_REMOTE: 0}))
    server.until(lambda: server.settings is not None)
    server.rest(0.3)
    server.write_stream(0, message(200, b"abc"), True)
    server.until(lambda: server.closes)
    assert server.closes, f"the client took a response to a request that it has not sent: {client.report()}"
    lost(client, server.closes[0].code, "local-" + server.closes[0].kind)
