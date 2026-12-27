"""Requests that follow the rules, also in unusual forms, and what the server has to answer.

Numbers in the comments are sections of RFC 9114 unless another RFC is named.
"""
import gzip, hashlib, os, time
import h3, wire
from h3 import CANCELLED, DATA, HEADERS, INTERNAL_ERROR, NO_ERROR, REJECTED, frame, line, literal, prefix, section
from support import case, pattern
from wire import APPLICATION, number

OCTETS, LINES = "application/octet-stream", "text/plain"


def check(message, status, content, **fields):
    """Checks a complete response; `content_length` stands for content-length, None for an absent field."""
    found = {name: message.get(name.replace("_", "-")) for name in fields}
    assert (message.status, found) == (status, fields), f"the answer was {message.status} {found}, expected {status} {fields}"
    assert bytes(message.content) == content, f"the content has {len(message.content)} octets and differs from {len(content)} expected ones"


def digest(data):
    return b"%d %s\n" % (len(data), hashlib.sha256(data).hexdigest().encode())


def divided(data, size, between=b""):
    """The content in DATA frames of this size."""
    return b"".join(frame(DATA, data[at:at + size]) + between for at in range(0, len(data), size))


# Requests

@case("requests: every kind of GET")
def every_get(world):
    client = world.connect()
    for size in (0, 1, 9999, 10_000, 100_000):
        length = str(size)
        check(client.fetch(f"/bytes/{size}"), 200, pattern(size), content_length=length, content_type=OCTETS, content_encoding=None)
        check(client.fetch(f"/pieces/{size}"), 200, pattern(size), content_length=length, content_type=OCTETS)
        check(client.fetch(f"/unsized/{size}"), 200, pattern(size), content_length=None, content_type=OCTETS)
    coded = client.fetch("/gzip/50000", fields=[("accept-encoding", "br, gzip")])
    assert gzip.decompress(bytes(coded.content)) == pattern(50_000) and len(coded.content) < 50_000, "the coded content"
    check(coded, 200, coded.content, content_encoding="gzip", vary="accept-encoding", content_type=OCTETS, content_length=str(len(coded.content)))
    check(client.fetch("/gzip/50000"), 406, b"406\n", content_encoding=None)
    check(client.fetch("/slow/3/10"), 200, pattern(300), content_length=None, content_type=OCTETS)
    # RFC 9110 9.3.1: content has no meaning here, but it is permitted.
    check(client.fetch("/bytes/5", content=b"content"), 200, pattern(5))


@case("requests: every status")
def every_status(world):
    client = world.connect()
    for status in (200, 201, 206, 226, 301, 400, 401, 404, 418, 429, 431, 500, 503, 599):
        check(client.fetch(f"/status/{status}"), status, b"%d\n" % status, content_type=LINES, content_length="4")
    # RFC 9110 15.3.5 and 15.4.5: they end with their fields.
    check(client.fetch("/status/204"), 204, b"", content_length=None)
    check(client.fetch("/status/304"), 304, b"")
    for path in ("/", "/nothing", "/bytes", "/bytes/x", "/bytes/1/2", "/slow/1", "/status/"):
        check(client.fetch(path), 404, b"404\n", content_type=LINES, content_length="4")


@case("requests: HEAD and other methods")
def other_methods(world):
    client = world.connect()
    for path in ("/bytes/1000", "/pieces/1000", "/unsized/1000", "/gzip/1000", "/status/200", "/status/404", "/slow/2/1", "/nothing"):
        accept = [("accept-encoding", "gzip")]
        whole, head = client.fetch(path, fields=accept), client.fetch(path, "HEAD", accept)
        same = [[item for item in message.fields if item[0] != "date"] for message in (whole, head)]
        assert head.status == whole.status and same[0] == same[1] and not head.content, f"HEAD {path}: {head.status} {head.fields}"
    for method, path in (("POST", "/bytes/1"), ("PATCH", "/bytes/1"), ("GET", "/echo"), ("OPTIONS", "*"), ("M!#$%&'*+-.^_`|~9z", "/bytes/1")):
        found = client.fetch(path, method)
        assert found.status == (405 if path != "*" else found.status) and found.status < 500, f"{method} {path} gave {found.status}"
    # 4.4: a request without :scheme and :path, whose stream stays open.
    tunnel = client.send_message(frame(HEADERS, section([(":method", "CONNECT"), (":authority", "peer.test:443")])), False)
    client.until(lambda: tunnel.status or tunnel.incoming.reset is not None)
    assert tunnel.incoming.reset is not None or tunnel.status and tunnel.status >= 400, f"CONNECT gave {tunnel.status}"
    world.echo(client)


@case("requests: every POST")
def every_post(world):
    client = world.connect()
    for size in (0, 1, 5000, 100_000):
        data = os.urandom(size)
        length = [("content-length", str(size))] if size % 3 else []
        check(client.fetch("/echo", "POST", length, data), 200, data, content_length=None, content_type=OCTETS)
        check(client.fetch("/sha256", "POST", length, data), 200, digest(data), content_type=LINES)
        check(client.fetch("/early", "POST", length, data), 200, b"early\n", content_length="6", content_type=LINES)
        check(client.fetch("/unread", "POST", length, data), 200, b"unread\n", content_length="7", content_type=LINES)
    # Without content the stream ends with the fields.
    check(client.fetch("/echo", "POST"), 200, b"")
    check(client.fetch("/sha256", "POST"), 200, digest(b""))


FIELDS = [("a", ""), ("x-long", "v" * 5000), ("!#$%&'*+-.^_`|~0z", "~!"), ("x-inner", "a \t b"), ("x-latin", "\xe4\xf6\x80\xff"), ("te", "trailers"),
          ("x-twice", "2"), ("x-twice", "1"), ("accept", "*/*"), ("accept", "text/html"), ("priority", "u=1, i"), ("content-length", "0")]


@case("requests: fields keep their order and their octets")
def every_field(world):
    client = world.connect()
    for coded in (False, True):
        found = client.fetch("/headers", fields=FIELDS, coded=coded)
        expected = [f"GET https peer.test:{client.address[1]} /headers", *(f"{name}: {value}" for name, value in FIELDS)]
        check(found, 200, "".join(text + "\n" for text in expected).encode("latin-1"), content_type=LINES)


@case("requests: the lines of cookie become one field")
def cookies(world):
    # 4.2.1
    client = world.connect()
    found = client.fetch("/headers", fields=[("cookie", "a=1"), ("x-between", "y"), ("cookie", "b=2; c=3"), ("cookie", "d=4")])
    lines = found.content.decode().split("\n")
    assert [text for text in lines if text.startswith("cookie")] == ["cookie: a=1; b=2; c=3; d=4"] and "x-between: y" in lines, lines


@case("requests: other permitted heads")
def other_heads(world):
    # 4.3: the order of the pseudo-header fields is free. 4.3.1: Host may stand for :authority or repeat it.
    client = world.connect()
    method, scheme, authority, path = client.head("/bytes/5")
    host = ("host", authority[1])
    for fields in ([path, authority, scheme, method], [method, scheme, path, host], [method, scheme, authority, path, host]):
        check(client.response(client.send_message(frame(HEADERS, section(fields)))), 200, pattern(5))
    # RFC 9204 4.5.4 and 4.5.6: field lines that must never be stored.
    lines = prefix() + b"".join(literal(name, value, never=True) for name, value in client.head("/bytes/5"))
    check(client.response(client.send_message(frame(HEADERS, lines))), 200, pattern(5))


@case("requests: any base in a section without references")
def free_base(world):
    # RFC 9204 4.5.1.2; integers have up to 62 bits (4.1.1).
    client = world.connect()
    lines = b"".join(line(name, value) for name, value in client.head("/bytes/5"))
    for base in (1, 127, 100_000, (1 << 62) - 1):
        check(client.response(client.send_message(frame(HEADERS, prefix(0, base) + lines))), 200, pattern(5))


@case("requests: one octet at a time")
def single_octets(world):
    client = world.connect()
    data = frame(HEADERS, section(client.head("/echo", "POST", [("content-length", "9")]))) + frame(0x21, b"xy") + frame(DATA, b"abcd") + frame(DATA) + frame(DATA, b"efghi")
    message = client.send_message(b"", False)
    for at in range(len(data)):
        client.write_stream(message.stream, data[at:at + 1], at + 1 == len(data))
        if at % 20 == 0:
            client.rest(0.002)
    check(client.response(message), 200, b"abcdefghi")
    # The same backwards.
    message = client.send_message(b"", False)
    for at in reversed(range(len(data))):
        client.send(APPLICATION, wire.stream(message.stream, data[at:at + 1], at, at + 1 == len(data)))
    check(client.response(message), 200, b"abcdefghi")


@case("requests: content in many frames")
def many_frames(world):
    client = world.connect()
    data = os.urandom(30_000)
    head = frame(HEADERS, section(client.head("/sha256", "POST")))
    for size in (1, 7, 63, 64, 5000):
        part = data[:3000 * size]
        message = client.send_message(head, False)
        client.upload(message, divided(part, size, frame(DATA)))
        check(client.response(message), 200, digest(part))
    # A length may take more octets than it needs (RFC 9000 16).
    message = client.send_message(head + number(DATA, 8) + number(5, 8) + data[:5])
    check(client.response(message), 200, digest(data[:5]))


@case("requests: content in one large frame")
def large_frame(world):
    client = world.connect()
    data = os.urandom(3_000_000)
    message = client.start("/sha256", "POST", end=False)
    client.upload(message, frame(DATA, data))
    check(client.response(message), 200, digest(data))


@case("requests: frames and streams of unknown types")
def unknown_types(world):
    # 7.2.8, 6.2.3, 9
    client = world.connect()
    for kind in h3.IGNORED:
        unknown = frame(kind, os.urandom(kind % 50))
        client.write_stream(client.critical[h3.CONTROL], unknown)
        client.write_stream(client.open_stream(False), number(kind) + os.urandom(500), kind % 2 == 0)
        message = client.send_message(unknown + frame(HEADERS, section(client.head("/echo", "POST"))) + unknown + frame(DATA, b"ab") + unknown
                                      + frame(DATA, b"c") + frame(HEADERS, section([("x-end", "1")])) + unknown)
        check(client.response(message), 200, b"abc")


@case("requests: trailers")
def trailers(world):
    client = world.connect()
    for content in (b"", frame(DATA, b"content")):
        message = client.send_message(frame(HEADERS, section(client.head("/echo", "POST"))) + content + frame(HEADERS, section([("x-sum", "1"), ("y", "")])))
        check(client.response(message), 200, content[2:])


@case("requests: trailers without a field")
def empty_trailers(world):
    # RFC 9204 4.5: the sequence of lines may be empty.
    client = world.connect()
    message = client.send_message(frame(HEADERS, section(client.head("/echo", "POST"))) + frame(DATA, b"content") + frame(HEADERS, section([])))
    check(client.response(message), 200, b"content")


@case("requests: 100-continue")
def expectation(world):
    # RFC 9110 10.1.1
    client = world.connect()
    message = client.start("/sha256", "POST", [("expect", "100-continue"), ("content-length", "5")], end=False)
    assert client.until(lambda: message.interim, 5), "no interim response"
    assert message.interim == [(100, [])] and not message.status, f"the interim responses are {message.interim}"
    client.write_stream(message.stream, frame(DATA, b"abcde"), True)
    check(client.response(message), 200, digest(b"abcde"))
    # A final status needs no content.
    check(client.fetch("/nothing", "POST", [("expect", "100-continue")]), 404, b"404\n")


@case("requests: an echo while the request goes on")
def live_echo(world):
    client = world.connect()
    message = client.start("/echo", "POST", end=False)
    expected = b""
    for at in range(10):
        client.write_stream(message.stream, frame(DATA, b"part %d " % at))
        expected += b"part %d " % at
        assert client.until(lambda: message.content == expected, 5), f"{bytes(message.content)} after {at + 1} parts"
    client.write_stream(message.stream, b"", True)
    check(client.response(message), 200, expected)


@case("requests: a slow response arrives in pieces")
def slow_pieces(world):
    client = world.connect()
    message, times = client.start("/slow/5/300"), []
    for count in range(1, 6):
        assert client.until(lambda: len(message.content) >= 100 * count, 5), f"{len(message.content)} octets"
        times.append(time.monotonic())
    assert times[-1] - times[0] > 0.8, f"the pieces came within {times[-1] - times[0]:.2f} s"
    check(client.response(message), 200, pattern(500))


@case("requests: a response before the content")
def early_answer(world):
    # 4.1: the server goes on reading, so it neither stops the client nor withholds credit.
    client = world.connect()
    message = client.start("/early", "POST", [("content-length", "600000")], end=False)
    check(client.response(message), 200, b"early\n")
    client.upload(message, divided(os.urandom(600_000), 10_000))
    assert client.until(lambda: not client.spaces[APPLICATION].waiting), "the content was not acknowledged"
    assert message.incoming.stopped is None, f"the server stopped the client with {message.incoming.stopped}"
    world.echo(client)


@case("requests: a response without reading the content")
def unread_content(world):
    # 4.1: H3_NO_ERROR
    client = world.connect()
    for sent in (b"", b"x" * 5000):
        message = client.start("/unread", "POST", [("content-length", "600000")], end=False)
        client.write_stream(message.stream, frame(DATA, sent, 600_000))
        check(client.response(message), 200, b"unread\n")
        assert client.until(lambda: message.incoming.stopped == NO_ERROR), f"the server stopped the client with {message.incoming.stopped}"
        client.reset_stream(message.stream)
        world.echo(client)


@case("requests: an aborted response")
def aborted(world):
    # 8.1
    client = world.connect()
    for size in (0, 100, 50_000):
        message = client.start(f"/abort/{size}")
        client.until(lambda: message.incoming.reset is not None or message.incoming.size is not None)
        assert message.incoming.reset == INTERNAL_ERROR, f"the end was {message.incoming.reset}"
        assert pattern(size).startswith(message.content), "the content before the reset"
    world.echo(client)


@case("requests: 100 one after another and 50 at the same time")
def numbers_of_requests(world):
    client = world.connect()
    for at in range(100):
        check(client.fetch(f"/bytes/{at * 11}"), 200, pattern(at * 11))
    uploads = [os.urandom(700) for _ in range(50)]
    opened = [client.start("/echo", "POST", end=False) for _ in uploads]
    for message, data in zip(opened, uploads):
        client.write_stream(message.stream, frame(DATA, data[:300]))
    for message, data in zip(opened, uploads):
        assert client.until(lambda: message.content == data[:300]), f"the first part on stream {message.stream}"
    for message, data in reversed(list(zip(opened, uploads))):
        client.write_stream(message.stream, frame(DATA, data[300:]), True)
    for message, data in zip(opened, uploads):
        check(client.response(message), 200, data)


# Streams and settings

@case("setup: the announced settings", fields=20_000, bidi=16)
def announced(world):
    client = settled(world)
    assert client.settings.get(h3.FIELD_SIZE) == 20_000, f"announced: {client.settings}"
    # 6.1, 6.2
    assert client.limit(wire.STREAMS_BIDI) == 16 and client.limit(wire.STREAMS_UNI) >= 3 and client.limit(wire.DATA_UNI) >= 1024, "the limits for streams"


@case("setup: SETTINGS arrive before the client has sent any")
def settings_first(world):
    # 7.2.4.2
    client = world.connect(opening=[b"\x21"])
    assert client.until(lambda: client.settings is not None, 3), "the server waits for the client"


@case("setup: requests before the first streams of the client")
def late_streams(world):
    # 7.2.4.2: until then the settings have their first values.
    client = world.connect(opening=[b"\x21"], limits={})
    world.echo(client)
    for data in (number(h3.DECODER), number(h3.CONTROL) + h3.settings([]), number(h3.ENCODER)):
        client.write_stream(client.open_stream(False), data)
        world.echo(client)


@case("setup: no dynamic table and no QPACK streams")
def no_table(world):
    # RFC 9204 4.2
    client = world.connect(limits={}, opening=[number(h3.CONTROL) + h3.settings([])])
    world.echo(client)
    assert not client.table.inserted


@case("setup: only the protocol h3")
def only_h3(world):
    client = world.client(alpn=("h2", "echo", "h3-29"))
    client.send_hello()
    world.expect(client, 0x178, kind="transport")
    world.echo(world.connect(alpn=("h2", "h3")))


@case("setup: version 2 and Retry", retry=1)
def version_2(world):
    client = world.connect(version=wire.V2)
    assert client.retried, "no Retry packet"
    world.echo(client)


# Requests that wait

@case("waiting: a stalled upload delays no other request")
def stalled_upload(world):
    first, second = world.connect(), world.connect()
    data = os.urandom(100_000)
    stalled = first.start("/sha256", "POST", [("content-length", "100000")], end=False)
    first.upload(stalled, frame(DATA, data)[:50_000], False)
    began = time.monotonic()
    for client in (second, first):
        for _ in range(20):
            world.echo(client)
        check(client.fetch("/sha256", "POST", content=data[:9000]), 200, digest(data[:9000]))
    assert time.monotonic() - began < 5, "other requests took too long"
    first.upload(stalled, frame(DATA, data)[50_000:])
    check(first.response(stalled), 200, digest(data))


@case("waiting: a request without its end and half a head")
def unfinished_heads(world):
    client = world.connect()
    data = frame(HEADERS, section(client.head("/sha256", "POST")))
    waiting = [client.send_message(data[:size], False) for size in (0, 1, 2, 10, len(data) - 1, len(data))]
    for _ in range(20):
        world.echo(client)
    for message in reversed(waiting):
        client.write_stream(message.stream, (data + frame(DATA, b"abc"))[client.offsets[message.stream]:], True)
    for message in waiting:
        check(client.response(message), 200, digest(b"abc"))


@case("waiting: a response that the client does not read", cost=2)
def unread_response(world):
    # The credit for each response ends after 20,000 octets, unlike that for the whole connection.
    client = world.connect(change={wire.DATA_LOCAL: 20_000})
    waiting = [client.start("/pieces/5000000"), client.start("/bytes/1000000")]
    client.until(lambda: all(len(message.incoming.data) == 20_000 for message in waiting))
    for _ in range(20):
        world.echo(client)
    for message in waiting:
        client.send(APPLICATION, wire.max_stream_data(message.stream, 1 << 30))
    check(client.response(waiting[1], 30), 200, pattern(1_000_000))
    check(client.response(waiting[0], 60), 200, pattern(5_000_000))


@case("waiting: as many open requests as permitted", bidi=100)
def all_streams(world):
    client = world.connect()
    waiting = [client.start("/echo", "POST", end=False) for _ in range(100)]
    client.rest(0.3)
    client.write_stream(waiting[50].stream, frame(DATA, b"x"), True)
    check(client.response(waiting[50]), 200, b"x")
    assert client.until(lambda: client.credit[0x12] > 100), "no credit for another stream"
    world.echo(client)
    for message in waiting[:50] + waiting[51:]:
        client.write_stream(message.stream, b"", True)
        check(client.response(message), 200, b"")


# Cancelled requests

def cancelled(world, client, message, path, code, *codes):
    """The server must reset the response with one of the codes and tell the program."""
    assert client.until(lambda: message.incoming.reset is not None), f"no reset of {path}: {client.closes[:1]}"
    assert message.incoming.reset in codes, f"the reset has the code {message.incoming.reset:#x}"
    if path:
        world.server.wait("cancelled", path, code)
    world.echo(client)


@case("cancel: the client resets a request")
def reset_request(world):
    client = world.connect()
    head = frame(HEADERS, section(client.head("/sha256", "POST")))
    # In the head the program has not seen the request (4.1.1).
    for size in (1, len(head) // 2):
        message = client.send_message(head[:size], False)
        client.reset_stream(message.stream)
        cancelled(world, client, message, None, CANCELLED, CANCELLED, REJECTED)
    for code, content in ((CANCELLED, b""), (77, frame(DATA, b"x" * 100)), ((1 << 62) - 1, frame(DATA, b"x" * 100, 5000))):
        message = client.send_message(head + content, False)
        client.rest(0.1)
        client.reset_stream(message.stream, code)
        cancelled(world, client, message, "/sha256", code, CANCELLED)


@case("cancel: the client stops a response")
def stop_response(world):
    # RFC 9000 3.5: the server repeats the code.
    client = world.connect()
    for path, code in (("/slow/1000/20", CANCELLED), ("/slow/999/20", 0), ("/slow/998/20", (1 << 62) - 1)):
        message = client.start(path)
        assert client.until(lambda: len(message.content) > 200)
        client.stop_stream(message.stream, code)
        cancelled(world, client, message, path, code, code)
    # Before the request is complete, and together with a reset of it.
    message = client.start("/sha256", "POST", end=False)
    client.rest(0.1)
    client.stop_stream(message.stream)
    client.reset_stream(message.stream)
    cancelled(world, client, message, "/sha256", CANCELLED, CANCELLED)


@case("cancel: a response with much data")
def stop_download(world):
    client = world.connect(change={wire.DATA_LOCAL: 1 << 20})
    for _ in range(5):
        message = client.start("/pieces/100000000")
        assert client.until(lambda: len(message.content) > 100_000)
        client.stop_stream(message.stream)
        cancelled(world, client, message, None, CANCELLED, CANCELLED)


@case("cancel: 1,000 requests that are given up at once", hostile=True, cost=3)
def rapid_resets(world):
    client = world.connect(change={wire.DATA_LOCAL: 1000})
    for at in range(1000):
        if at % 50 == 0 and not client.closes:
            # Later streams need the credit that the end of earlier ones gives back.
            world.echo(client)
            assert client.until(lambda: client.credit[0x12] >= client.opened[0] + 50) or client.closes, "no credit for other streams"
        if client.closes:
            break
        message = client.start("/pieces/1000000" if at % 2 else "/sha256", "GET" if at % 2 else "POST", end=bool(at % 2))
        client.send(APPLICATION, wire.reset(message.stream, CANCELLED, client.offsets[message.stream]) + wire.stop(message.stream, CANCELLED))
        del client.messages[message.stream]
    if client.closes:
        # 10.5
        assert client.closes[0][:2] == ("application", h3.EXCESSIVE), f"closed with {client.closes[0]}"
    else:
        world.echo(client)


@case("cancel: the client closes the connection in the middle of requests")
def close_in_requests(world):
    for _ in range(5):
        client = world.connect()
        for path in ("/slow/1000/10", "/pieces/100000000"):
            client.start(path)
        client.start("/sha256", "POST", end=False)
        client.rest(0.05)
        client.leave(NO_ERROR)
    world.echo(world.connect())


# The dynamic table (RFC 9204), which a server need not have

def using(client, required, base, *lines, path="/headers"):
    """The frame of a request whose field lines go on with `lines`."""
    head = b"".join(line(name, value) for name, value in client.head(path))
    return frame(HEADERS, prefix(required, base, client.settings.get(h3.CAPACITY, 0)) + head + b"".join(lines))


def settled(world, **options):
    """A client that knows the server's settings."""
    client = world.connect(**options)
    assert client.until(lambda: client.settings is not None), "no SETTINGS"
    return client


def tabled(world):
    """A client that may use the dynamic table of the server."""
    client = settled(world)
    found = [client.settings.get(name, 0) for name in (h3.CAPACITY, h3.BLOCKED)]
    assert found == [world.options.get("table", 4096), world.options.get("blocked", 16)], \
        f"the server permits {found[0]} octets and {found[1]} waiting streams; --without table is for servers that permit none"
    return client


def instruct(client, *instructions):
    client.write_stream(client.critical[h3.ENCODER], b"".join(instructions))


def check_lines(client, message, *expected):
    found = client.response(message).content.decode("latin-1").split("\n")[1:-1]
    assert found == list(expected), f"the fields arrived as {found}, expected {expected}"
    # 2.2.2.1
    assert client.until(lambda: message.stream in client.acknowledged, 5), "no Section Acknowledgment"


@case("table: every instruction and every reference")
def every_reference(world):
    client = tabled(world)
    instruct(client, h3.set_capacity(1000), h3.insert("alpha", "1"), h3.insert("beta", "2", True), h3.insert_named(0, "3"), h3.insert_named(95, "agent", True),
             h3.duplicate(3), h3.insert("empty", ""))
    # Absolute indices: 0 alpha 1, 1 beta 2, 2 beta 3, 3 user-agent, 4 alpha 1, 5 empty.
    for base, lines in ((6, [h3.indexed(0), h3.indexed(5), h3.indexed(2), h3.named(3, "new"), h3.named(0, "coded", coded=True)]),
                        (2, [h3.indexed_later(3), h3.indexed(1), h3.indexed_later(1), h3.named_later(0, "new"), h3.named_later(3, "coded")]),
                        (9, [h3.indexed(3), h3.indexed(8), h3.indexed(5), h3.named(6, "new"), h3.named(3, "coded")])):
        message = client.send_message(using(client, 6, base, *lines))
        check_lines(client, message, "empty: ", "alpha: 1", "user-agent: agent", "beta: new", "empty: coded")


@case("table: the largest base")
def largest_base(world):
    # 4.1.1: integers have up to 62 bits.
    client = tabled(world)
    instruct(client, h3.set_capacity(4096), h3.insert("a", "1"), h3.insert("b", "2"))
    base = (1 << 62) - 1
    check_lines(client, client.send_message(using(client, 2, base, h3.indexed(base - 1), h3.indexed(base - 2))), "a: 1", "b: 2")


@case("table: the announced limits", table=1000, blocked=5)
def announced_table(world):
    world.echo(tabled(world))


@case("table: requests that arrive before their entries")
def blocked_requests(world):
    # 2.1.2
    client = tabled(world)
    instruct(client, h3.set_capacity(4096))
    waiting = [client.send_message(using(client, at + 1, at + 1, h3.indexed(0))) for at in range(16)]
    client.rest(0.3)
    assert not any(message.incoming.data or message.incoming.reset for message in waiting), "an answer without the entry"
    world.echo(client)
    instruct(client, *(h3.insert(f"x-{at}", str(at)) for at in range(8)))
    for at in range(8):
        check_lines(client, waiting[at], f"x-{at}: {at}")
    instruct(client, *(h3.insert(f"x-{at}", str(at)) for at in range(8, 16)))
    for at in range(8, 16):
        check_lines(client, waiting[at], f"x-{at}: {at}")


@case("table: instructions one octet at a time")
def single_instruction_octets(world):
    client = tabled(world)
    data = h3.set_capacity(4096) + h3.insert("x-long", "v" * 300, True) + h3.insert_named(0, "w" * 200) + h3.duplicate(1)
    message = client.send_message(using(client, 3, 3, h3.indexed(0), h3.indexed(1)))
    for at in range(len(data)):
        instruct(client, data[at:at + 1])
        if at % 20 == 0:
            client.rest(0.002)
    check_lines(client, message, "x-long: " + "v" * 300, "x-long: " + "w" * 200)


# An entry may only be evicted after the server has acknowledged it (2.1.1). The acknowledgment of a request that
# refers to the newest entry does that for all.

@case("table: evictions and many more entries than fit", table=1000, cost=2)
def evictions(world):
    # 3.2.2, and 4.5.1.1: the required insert count is sent modulo 62.
    client = tabled(world)
    instruct(client, h3.set_capacity(1000))
    for at in range(150):
        instruct(client, h3.insert("x", "v" * (at * 37 % 900)), h3.insert(f"y-{at}", str(at)))
        message = client.send_message(using(client, 2 * at + 2, 2 * at + 2, h3.indexed(0), h3.named(0, "w")))
        check_lines(client, message, f"y-{at}: {at}", f"y-{at}: w")


def filled(client, count):
    """Inserts entries of 136 octets that the server has acknowledged."""
    instruct(client, h3.set_capacity(4096), *(h3.insert(f"x-{at:03}", "v" * 99) for at in range(count)))
    check_lines(client, client.send_message(using(client, count, count, h3.indexed(0))), f"x-{count - 1:03}: " + "v" * 99)


@case("table: a smaller capacity")
def smaller_capacity(world):
    client = tabled(world)
    filled(client, 20)
    # The insert count is still sent with the limit that the server has announced.
    instruct(client, h3.set_capacity(300))
    check_lines(client, client.send_message(using(client, 20, 20, h3.indexed(0), h3.indexed(1))), "x-019: " + "v" * 99, "x-018: " + "v" * 99)


@case("table: the capacity zero and a larger one again")
def zero_capacity(world):
    client = tabled(world)
    filled(client, 20)
    instruct(client, h3.set_capacity(0), h3.set_capacity(4096), h3.insert("x-new", "1"))
    check_lines(client, client.send_message(using(client, 21, 21, h3.indexed(0))), "x-new: 1")
    instruct(client, h3.insert("x-large", "v" * (4096 - 39)))
    check_lines(client, client.send_message(using(client, 22, 22, h3.indexed(0))), "x-large: " + "v" * (4096 - 39))


@case("table: trailers that wait for an entry")
def blocked_trailers(world):
    client = tabled(world)
    instruct(client, h3.set_capacity(4096))
    trailer = frame(HEADERS, prefix(1, 1) + h3.indexed(0))
    message = client.send_message(frame(HEADERS, section(client.head("/sha256", "POST"))) + frame(DATA, b"abc") + trailer)
    client.rest(0.2)
    instruct(client, h3.insert("x-end", "1"))
    check(client.response(message), 200, digest(b"abc"))
    assert client.until(lambda: client.acknowledged == [message.stream]), "no Section Acknowledgment"


@case("table: a request that is reset while it waits")
def reset_blocked(world):
    # 2.2.2.2
    client = tabled(world)
    instruct(client, h3.set_capacity(4096))
    for _ in range(40):
        message = client.send_message(using(client, 1, 1, h3.indexed(0)), False)
        client.reset_stream(message.stream)
        assert client.until(lambda: message.stream in client.cancelled), "no Stream Cancellation"
    instruct(client, h3.insert("x", "1"))
    check_lines(client, client.send_message(using(client, 1, 1, h3.indexed(0))), "x: 1")


@case("table: a small field section that becomes large", hostile=True)
def table_bomb(world):
    client = tabled(world)
    instruct(client, h3.set_capacity(4096), h3.insert("x", "v" * 4000))
    world.refused(client, client.send_message(using(client, 1, 1, h3.indexed(0) * 10_000, path="/bytes/7")), h3.EXCESSIVE, statuses=(431,))


@case("table: endless instructions", hostile=True, cost=2)
def endless_instructions(world):
    # RFC 9114 10.5: entries that nothing refers to, more than 500,000 octets of them.
    client = tabled(world)
    instruct(client, h3.set_capacity(4096))
    for _ in range(500):
        client.until(lambda: len(client.spaces[APPLICATION].waiting) < 20, 5)
        instruct(client, h3.insert("x", "v" * 300) * 2, h3.duplicate(0) * 200)
        if client.closes:
            break
    world.expect(client, None, h3.EXCESSIVE)


@case("table: a reference to an entry that was evicted", hostile=True)
def evicted_entry(world):
    # 2.2.3
    client = tabled(world)
    instruct(client, h3.set_capacity(100), h3.insert("a", "1"), h3.insert("b", "2"), h3.insert("c", "3"))
    client.send_message(using(client, 3, 3, h3.indexed(0), h3.indexed(2)))
    world.expect(client, h3.DECOMPRESSION)


@case("table: more waiting streams than permitted", blocked=4, hostile=True)
def too_many_blocked(world):
    # 2.1.2
    client = tabled(world)
    instruct(client, h3.set_capacity(4096))
    for _ in range(5):
        client.send_message(using(client, 1, 1, h3.indexed(0)))
    world.expect(client, h3.DECOMPRESSION)


@case("table: any entry when the table is not permitted", table=0, blocked=0, hostile=True)
def forbidden_table(world):
    # 3.2.3
    client = tabled(world)
    instruct(client, h3.set_capacity(32))
    world.expect(client, h3.ENCODER_ERROR)


# Limits

def sized(client, size, path="/bytes/7"):
    """The fields of a request whose section has exactly this size (4.2.2)."""
    fields = client.head(path)
    used = sum(len(name) + len(value) + 32 for name, value in fields)
    return [*fields, ("x", "v" * (size - used - 33))]


@case("limit: the size of field sections", fields=10_000, hostile=True)
def field_size(world):
    client = world.connect()
    for coded in (False, True):
        check(client.response(client.send_message(frame(HEADERS, section(sized(client, 10_000), coded)))), 200, pattern(7))
        for size in (10_001, 11_000, 60_000):
            message = client.send_message(b"", False)
            client.upload(message, frame(HEADERS, section(sized(client, size), coded)))
            world.refused(client, message, h3.EXCESSIVE, statuses=(431,))


@case("limit: small field sections that become large", hostile=True)
def field_bombs(world):
    client = world.connect()
    head = section(client.head("/bytes/7"))
    world.refused(client, client.send_message(frame(HEADERS, head + h3.indexed(17 + 40, True) * 10_000)), h3.EXCESSIVE, statuses=(431,))


@case("limit: a field section that never ends", hostile=True)
def endless_fields(world):
    client = world.connect()
    message = client.send_message(frame(HEADERS, section(client.head("/bytes/7")), 1 << 40), False)
    for _ in range(100):
        if message.incoming.data or message.incoming.reset is not None or client.closes:
            break
        client.write_stream(message.stream, h3.indexed(29, True) * min(1000, max(0, client.room(message.stream))))
        client.rest(0.02)
    if client.closes:
        assert client.closes[0][:2] == ("application", h3.EXCESSIVE), f"closed with {client.closes[0]}"
    else:
        world.refused(client, message, h3.EXCESSIVE, statuses=(431,))


# Shutdown

def shut_down(world):
    """Asks for the graceful shutdown on a connection of its own."""
    client = world.connect()
    assert client.fetch("/shutdown").content == b"shutdown\n"
    world.over = True
    return client


@case("shutdown: open requests are finished")
def graceful(world):
    # 5.2
    slow, upload = world.connect(), world.connect()
    data = os.urandom(20_000)
    world.echo(slow)
    responses = [slow.start("/slow/10/100"), slow.start("/slow/12/100")]
    rest = upload.start("/sha256", "POST", end=False)
    upload.write_stream(rest.stream, frame(DATA, data)[:5000])
    assert slow.until(lambda: all(message.content for message in responses)) and upload.until(lambda: not upload.spaces[APPLICATION].waiting)
    world.closed(shut_down(world))
    for client, least in ((slow, 12), (upload, 4)):
        assert client.until(lambda: client.goaways, 3) and client.goaways[-1] >= least, f"GOAWAY {client.goaways} after stream {least - 4}"
    upload.write_stream(rest.stream, frame(DATA, data)[5000:], True)
    check(upload.response(rest), 200, digest(data))
    for message, count in zip(responses, (10, 12)):
        check(slow.response(message), 200, pattern(100 * count))
    world.closed(slow)
    world.closed(upload)


@case("shutdown: connections without a request")
def idle_connections(world):
    unused, idle = world.connect(), world.connect()
    world.echo(idle)
    shut_down(world)
    for client, least in ((unused, 0), (idle, 4)):
        world.closed(client)
        assert client.goaways and client.goaways[-1] >= least, f"GOAWAY {client.goaways} after stream {least - 4}"


@case("shutdown: later requests are rejected")
def rejected_requests(world):
    # 5.2, 4.1.1
    client = world.connect()
    slow = client.start("/slow/10/100")
    assert client.until(lambda: slow.content)
    shut_down(world)
    assert client.until(lambda: client.goaways), "no GOAWAY"
    for _ in range(50):
        late = client.start("/bytes/10")
        client.until(lambda: late.incoming.reset is not None or late.ended())
        if not late.ended():
            break
        assert late.stream < client.goaways[-1], f"an answer on stream {late.stream} after GOAWAY {client.goaways[-1]}"
    assert late.incoming.reset == REJECTED, f"the late request: reset {late.incoming.reset}, status {late.status}"
    assert all(name % 4 == 0 for name in client.goaways), f"GOAWAY {client.goaways}"
    check(client.response(slow), 200, pattern(1000))
    world.closed(client)


@case("shutdown: open requests do not get more than their time", drain=1000)
def drain_time(world):
    client = world.connect()
    client.start("/sha256", "POST", end=False)
    client.start("/slow/1000/100")
    client.rest(0.2)
    began = time.monotonic()
    world.closed(shut_down(world))
    world.closed(client)
    assert 0.5 < time.monotonic() - began < 5, f"the end came after {time.monotonic() - began:.1f} s"


@case("shutdown: the time limit of the program", seconds=8, cost=4)
def time_limit(world):
    client = world.connect()
    world.echo(client)
    world.closed(client)
    assert client.goaways, "no GOAWAY"
    world.over = True


@case("shutdown: all connections are closed at once")
def immediate(world):
    # 5.3
    clients = [world.connect() for _ in range(3)]
    for client in clients:
        client.start("/slow/1000/100")
        client.start("/sha256", "POST", end=False)
        client.rest(0.1)
    last = world.connect()
    last.start("/close")
    world.over = True
    for client in [last, *clients]:
        world.closed(client, timeout=3)
