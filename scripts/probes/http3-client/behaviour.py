"""Cases with the scripted server that follow the rules, some of them in unusual ways: requests, the order of calls,
responses that a client has to accept, and CONNECT."""
import h3, wire
from h3 import CANCELLED, CONTROL, DATA, FIELD_SIZE, HEADERS, IGNORED, NO_ERROR, STREAM_CREATION, UNEXPECTED, frame, section, settings
from hostile import RESERVED, data, head, message, trailers
from stage import over, part, whole
from support import case, pattern
from wire import number



def rule(name, **options):
    return case(name, linux=True, **options)


def fields_of(request):
    return [f"{name}: {value}" for name, value in request.fields]


# Requests (RFC 9114 4.1, 4.3.1)

@rule("request: the octets of simple requests")
def simple(world):
    server, client = world.play("get /a?b=c", "head /b", "ask OPTIONS *", "ask DELETE /d", "post /e 0", "post /f 5", "unsized /g 5", "field x-name some value",
                                "field cookie a=b", "get /h", "wait")
    expected = [("GET", "/a?b=c", [], 0), ("HEAD", "/b", [], 0), ("OPTIONS", "*", [], 0), ("DELETE", "/d", [], 0), ("POST", "/e", ["content-length: 0"], 0),
                ("POST", "/f", ["content-length: 5"], 5), ("POST", "/g", [], 5), ("GET", "/h", ["x-name: some value", "cookie: a=b"], 0)]
    for at, (method, path, fields, size) in enumerate(expected):
        request = server.whole(at)
        found = request.method, request.path, fields_of(request), bytes(request.content)
        assert found == (method, path, fields, pattern(size)), f"the request {at + 1}: {found}"
        server.reply(at)
    client.finish("connected 1", *(line for at in range(8) for line in whole(at + 1)), "done")
    server.ends()


@rule("request: secrets are never indexed")
def secrets(world):
    """RFC 9204 7.1.3 and RFC 7541 7.1.3 leave this to the encoder; the library promises it for three fields."""
    server, client = world.play("field authorization secret-1", "field proxy-authorization secret-2", "field cookie secret-3", "field x-other open", "get /", "wait")
    server.whole()
    lines = sorted((name, bool(mark)) for name, mark in read_marks(server.incoming(0).data) if not name.startswith(":"))
    assert lines == [("authorization", True), ("cookie", True), ("proxy-authorization", True), ("x-other", False)], f"the marks {lines}"
    server.reply(0)
    client.finish("connected 1", *whole(1), "done")


def read_marks(octets):
    """The names of a field section with the bit "never indexed" (RFC 9204 4.5.4 and 4.5.6)."""
    _, size, start = h3.read_frame(octets, 0)
    reader = h3.Coded(bytes(octets[start:start + size]))
    reader.prefixed(8), reader.prefixed(7)
    while reader.left():
        first = reader.peek()
        if first & 0x80:
            yield h3.STATIC[reader.prefixed(6)][0], 0
        elif first & 0x40:
            name = h3.STATIC[reader.prefixed(4)][0]
            reader.text()
            yield name, first & 0x20
        else:
            name = reader.text(4)
            reader.text()
            yield name, first & 0x10


@rule("request: the name of the server")
def names(world):
    for authority in ("", "peer.test:PORT", "peer.test"):
        server = world.scripted()
        given = authority.replace("PORT", str(server.address[1]))
        server.authority = given or server.authority
        client = world.connected(server, "get /", "wait", authority=given)
        assert server.offer.protocols() == ["h3"] and server.offer.name() == "peer.test", f"ALPN {server.offer.protocols()}, SNI {server.offer.name()}"
        server.whole()
        server.reply(0)
        client.finish("connected 1", *whole(1), "done")


@rule("request: an address as the name of the server", identity="address")
def addresses(world):
    for name, authority in (("127.0.0.1", "127.0.0.1"), ("::1", "[::1]"), ("2001:db8::a:1", "[2001:db8::a:1]")):
        server = world.scripted(name=authority)
        client = world.connected(server, "get /", "wait", name=name)
        server.whole()
        server.reply(0)
        client.finish("connected 1", *whole(1), "done")


@rule("request: no SNI for an address", identity="address")
def without_name(world):
    server = world.scripted(name="127.0.0.1")
    world.connected(server, "get /", "wait", name="127.0.0.1")
    assert server.offer.name() is None, f"RFC 6066 3 permits no address as the name: {server.offer.name()}"


@rule("request: the settings and the streams of the client")
def of_client(world):
    server, client = world.play("get /", "wait")
    server.whole()
    server.until(lambda: server.settings is not None)
    assert server.settings.get(h3.CAPACITY, 0) == 0 and server.settings.get(h3.BLOCKED, 0) == 0, f"the settings {server.settings}"
    assert server.settings.get(FIELD_SIZE) == 65_536, f"the settings {server.settings}"
    assert not server.pushes, f"MAX_PUSH_ID {server.pushes}"
    server.reply(0)
    client.finish("connected 1", *whole(1), "done")


# The order of calls and refusals

@rule("calls: content after the end")
def after_end(world):
    server, client = world.play("open /a 5", "write 1 5", "finish 1", "write 1 1", "finish 1", "wait")
    assert server.whole().content == pattern(5)
    server.reply(0)
    client.finish("connected 1", *["refused 1 out-of-order"] * 2, *whole(1), "done")


@rule("calls: more content than declared")
def too_much(world):
    server, client = world.play("open /a 5", "write 1 6", "write 1 5", "write 1 1", "finish 1", "wait")
    assert server.whole().content == pattern(5)
    server.reply(0)
    client.finish("connected 1", *["refused 1 wrong-length"] * 2, *whole(1), "done")


@rule("calls: less content than declared")
def too_little(world):
    server, client = world.play("open /a 5", "write 1 3", "finish 1", "finish 1 a b", f"cancel 1 {CANCELLED}", "get /b", "wait")
    server.give_up(0)
    server.request(1)
    server.reply(1)
    client.finish("connected 1", *["refused 1 wrong-length"] * 2, *whole(2), "done")


@rule("calls: trailers of a request")
def with_trailers(world):
    server, client = world.play("open /a -", "write 1 5", "finish 1 x-end a value", "open /b 3", "write 2 3", "finish 2 x-end other", "wait")
    for at, (content, value) in enumerate(((pattern(5), "a value"), (pattern(3), "other"))):
        request = server.whole(at)
        assert (request.content, request.trailers) == (content, [("x-end", value)]), f"the request {request}, {request.trailers}"
        server.reply(at)
    client.finish("connected 1", *whole(1), *whole(2), "done")


@rule("calls: a head above the limit of the server")
def large_head(world):
    """Exactly the limit is permitted, one octet more is not (RFC 9114 4.2.2)."""
    server = world.scripted(pairs=[(FIELD_SIZE, 400)])
    control = [(":method", "GET"), (":scheme", "https"), (":authority", server.authority), (":path", "/b"), ("x-fill", "")]
    fill = 400 - sum(len(name) + len(value) + 32 for name, value in control)
    client = world.connected(server, "get /a", "wait", f"fill {fill}", "get /b", f"fill {fill + 1}", "get /b", "get /d", "wait")
    server.whole()
    server.settled()
    server.reply(0)
    for at in (1, 2):
        server.whole(at)
        server.reply(at)
    assert [server.asked[at].path for at in (4, 8)] == ["/b", "/d"]
    client.finish("connected 1", *whole(1), *whole(2), "refused 3 head-too-large", *whole(4), "done")


@rule("calls: a limit for heads that arrives after the first request")
def late_limit(world):
    server, client = world.play("fill 1000", "get /a", "wait", "fill 1000", "get /b", "get /c", "wait", server=dict(opening=[]))
    server.whole()
    server.critical[CONTROL] = server.open_stream()
    server.control(number(CONTROL) + settings([(FIELD_SIZE, 300)]))
    server.settled()
    server.reply(0)
    server.whole(1)
    server.reply(1)
    client.finish("connected 1", *whole(1), "refused 2 head-too-large", *whole(3), "done")


@rule("calls: requests after shutdown and after the end")
def after_shutdown(world):
    server, client = world.play("get /a", "shutdown 20000", "get /b", "open /c 5", "wait 1", "end", "get /d", "again")
    server.whole()
    server.until(lambda: server.goaways)
    server.reply(0)
    client.finish("connected 1", *whole(1), "refused 2 leaving", "refused 3 leaving", over("local-application", NO_ERROR), "refused 4 closed",
                  f"again ended local-application {NO_ERROR}", "done")
    server.ends()


@rule("calls: next without waiting and with a cancellation")
def interrupted(world):
    server, client = world.play("interrupt", "late", "get /a", "interrupt", "wait")
    server.whole()
    server.reply(0, 200, b"abc")
    client.finish("connected 1", *["next cancelled"] * 2, "late false", *whole(1, b"abc"), "done")


@rule("calls: the names of requests that are over")
def gone(world):
    server, client = world.play("get /a", "wait", "get /b", "wait 2", "run 50", "get /c", "gone 1", "gone 2", "wait")
    server.whole()
    server.reply(0)
    server.whole(1)
    server.reset(1, CANCELLED)
    server.whole(2)
    server.rest(0.3)
    assert not server.closes and server.incoming(8).stopped is None, "the name of an old request has touched another one"
    server.reply(2)
    old = "closed closed closed closed none"
    client.finish("connected 1", *whole(1), f"cancelled 2 reset {CANCELLED}", f"gone 1 {old}", f"gone 2 {old}", *whole(3), "done")


# Responses that are unusual and right

@rule("accepted: frames, settings and streams of unknown types")
def unknown(world):
    first = number(CONTROL) + settings([(RESERVED, 0), (0x1F * 5000 + 0x21, (1 << 62) - 1)])
    noise = b"".join(frame(kind, b"noise" * at) for at, kind in enumerate(IGNORED))
    server, client = world.play("get /", "wait", server=dict(opening=[first + noise, number(RESERVED) + b"never ends", number(0x1F * 77 + 0x21)]))
    server.whole()
    server.write_stream(0, noise + head(103) + noise + head(200, ("a", "b")) + noise + data(b"abc") + noise + data(b"def") + noise + trailers(("c", "d")) + noise, True)
    client.finish("connected 1", "interim 1 103", *whole(1, b"abcdef"), "trailer 1 c d", "done")
    for stream in (7, 11):
        # RFC 9114 6.2 and 8.1: the client reads on, or stops the stream with one of these codes.
        code = server.incoming(stream).stopped
        assert code in (None, STREAM_CREATION) or code % 0x1F == 0x21 % 0x1F, f"the client stopped an unknown stream with {code:#x}"
    server.ends()


@rule("accepted: SETTINGS after the first response")
def late_settings(world):
    """RFC 9114 7.2.4.2."""
    server, client = world.play("get /a", "wait", "get /b", "wait", server=dict(opening=[]))
    server.whole()
    server.reply(0, 200, b"abc")
    server.whole(1)
    server.critical[CONTROL] = server.open_stream()
    server.control(number(CONTROL) + settings([(RESERVED, 3)]))
    server.settled()
    server.reply(1, 200, b"def")
    client.finish("connected 1", *whole(1, b"abc"), *whole(2, b"def"), "done")


@rule("accepted: no control stream at all")
def no_control(world):
    server, client = world.play("get /a", "wait", server=dict(opening=[]))
    server.whole()
    server.reply(0, 200, b"abc")
    client.finish("connected 1", *whole(1, b"abc"), "done")


@rule("accepted: several interim responses")
def interims(world):
    """RFC 9110 15.2: also those that the client has not asked for."""
    server, client = world.play("get /", "wait")
    server.whole()
    server.write_stream(0, head(100) + head(103, ("link", "</a>")) + head(103, ("link", "</b>"), ("x-two", "2")) + message(200, b"abc", ("x-three", "3")), True)
    client.finish("connected 1", "interim 1 100", *["interim 1 103"] * 2, *whole(1, b"abc"), "done")
    found = [client.fields(1, at) for at in range(4)]
    assert found == [[], [("link", b"</a>")], [("link", b"</b>"), ("x-two", b"2")], [("content-length", b"3"), ("x-three", b"3")]], f"the fields {found}"


@rule("accepted: empty frames and trailers without a field")
def empty(world):
    server, client = world.play("get /a", "get /b", "wait")
    server.whole(1)
    server.write_stream(0, data(b"")[:0] + head(200) + data(b"") + data(b"abc") + data(b"") * 3 + data(b"d") + data(b""), True)
    server.write_stream(4, head(200) + data(b"abc") + trailers(), True)
    client.finish("connected 1", *whole(1, b"abcd"), *whole(2, b"abc"), "done")


@rule("accepted: a declared length without content")
def without_content(world):
    """RFC 9110 8.6 and RFC 9114 4.1.2, for the last two also what servers do that do not follow 8.6."""
    cases = [("get", 304, "100"), ("head", 200, "100"), ("head", 404, "7"), ("get", 204, "0"), ("get", 205, "0"), ("get", 204, "5")]
    server, client = world.play(*(f"{step} /{at}" for at, (step, _, _) in enumerate(cases)), "wait")
    server.whole(len(cases) - 1)
    for at, (_, status, length) in enumerate(cases):
        server.write_stream(4 * at, head(status, ("content-length", length)), True)
    client.finish("connected 1", *(line for at, (_, status, _) in enumerate(cases) for line in whole(at + 1, b"", status)), "done")
    found = [client.value(at + 1, "content-length") for at in range(len(cases))]
    assert found == [length for _, _, length in cases], f"content-length {found}"


@rule("accepted: a status above 599")
def status_600(world):
    """It counts as one from 500 to 599 (RFC 9110 15), so it is no reason to refuse the response."""
    server, client = world.play("get /", "wait")
    server.request()
    server.reply(0, 600, b"abc")
    client.finish("connected 1", *whole(1, b"abc", 600), "done")


@rule("accepted: a declared length that comes twice")
def same_length(world):
    server, client = world.play("get /a", "get /b", "wait")
    server.whole(1)
    server.write_stream(0, head(200, ("content-length", "5, 5")) + data(b"12345"), True)
    server.write_stream(4, head(200, ("content-length", "5"), ("content-length", "5")) + data(b"12345"), True)
    client.finish("connected 1", *whole(1, b"12345"), *whole(2, b"12345"), "done")


@rule("accepted: a response octet by octet")
def octet_by_octet(world):
    """Every octet comes in a packet of its own, and the lengths and types have eight octets."""
    long = lambda kind, payload: number(kind, 8) + number(len(payload), 8) + payload
    octets = long(HEADERS, section([(":status", "103"), ("a", "1")])) + long(RESERVED, b"xy") + long(HEADERS, section([(":status", "200"), ("b", "2")])) \
        + long(DATA, b"abc") + long(DATA, b"") + long(DATA, b"def") + long(HEADERS, section([("c", "3")]))
    server, client = world.play("get /", "wait")
    server.whole()
    for at in range(len(octets)):
        server.write_stream(0, octets[at:at + 1], at == len(octets) - 1)
        server.wait(lambda: len(server.spaces[wire.APPLICATION].waiting) < 16)
    client.finish("connected 1", "interim 1 103", *whole(1, b"abcdef"), "trailer 1 c 3", "done")


@rule("accepted: frames cut at every place")
def cut(world):
    octets = head(103, ("a", "1")) + head(200, ("b", "2")) + data(b"abc") + frame(RESERVED, b"xyz") + trailers(("c", "3"))
    server, client = world.play(f"many {len(octets) - 1} 200 /", "get /last", "wait", server=dict(change={wire.STREAMS_BIDI: 200}))
    for at in range(1, len(octets)):
        server.request(at - 1)
        server.write_stream(4 * at - 4, octets[:at])
        server.write_stream(4 * at - 4, octets[at:], True)
    server.request(len(octets) - 1)
    server.reply(len(octets) - 1)
    client.finish("connected 1", f"many {len(octets) - 1} 0 {3 * len(octets) - 3}", *whole(1), "done")


@rule("accepted: the forms of field lines")
def forms(world):
    """The Huffman code, literals with and without names of the static table, and marks (RFC 9204 4.5)."""
    lines = h3.prefix() + h3.named(24, "299", True, True) + h3.literal("x-coded", "value % \xe9", True) + h3.literal("x-never", "1", never=True) \
        + h3.indexed(52, True) + h3.named(54, "text/plain", True) + h3.literal("x-empty", "", True) + h3.literal("x-tab", "a\tb")
    server, client = world.play("get /", "wait")
    server.whole()
    server.write_stream(0, frame(HEADERS, lines), True)
    client.finish("connected 1", *whole(1, b"", 299), "done")
    expected = [("x-coded", b"value % \xe9"), ("x-never", b"1"), (h3.STATIC[52][0], h3.STATIC[52][1].encode()), (h3.STATIC[54][0], b"text/plain"), ("x-empty", b""),
                ("x-tab", b"a\tb")]
    assert client.fields(1) == expected, f"the fields {client.fields(1)}"


@rule("accepted: a capacity of 0 and the cancellation of a stream")
def harmless_instructions(world):
    server, client = world.play("get /", "wait", server=dict(opening=[
        number(CONTROL) + settings([]), number(h3.ENCODER) + h3.set_capacity(0) * 3, number(h3.DECODER) + h3.cancel(0) + h3.cancel(1 << 40)]))
    server.whole()
    server.settled()
    server.reply(0, 200, b"abc")
    client.finish("connected 1", *whole(1, b"abc"), "done")


@rule("accepted: a response before the content of the request")
def early(world):
    """RFC 9114 4.1. The content goes on to its end, unless the server stops it."""
    server, client = world.play("post /a 3000000", "wait", "shutdown 20000", "end")
    server.request()
    server.reply(0, 200, b"early")
    world.told(server, client, "end")
    grown = 1 << 20
    while not server.asked[0].ended():
        grown += 1 << 20
        server.send(wire.APPLICATION, wire.max_stream_data(0, grown))
        server.until(lambda: server.incoming(0).complete() or len(server.incoming(0).data) > grown - (1 << 19), 5)
        assert not server.closes and grown < 1 << 23, f"the rest of the content is missing: {server.closes[:1]}, {len(server.incoming(0).data)} octets"
    assert server.asked[0].content == pattern(3_000_000), "the content"
    client.finish("connected 1", *whole(1, b"early"), over("local-application", NO_ERROR), "done")


# CONNECT (RFC 9114 4.4, RFC 9110 9.3.6)

TARGET = "echo.test:443"


@rule("tunnel: octets in both directions")
def tunnel(world):
    server, client = world.play(f"connect {TARGET} 100000", "wait")
    request = server.request()
    assert (request.method, request.authority, request.fields) == ("CONNECT", TARGET, []), f"the head {request.all}"
    server.rest(0.2)
    assert not request.content, "content before the response"
    server.write_stream(0, head(200))
    content, at = pattern(100_000), 0
    while at < len(content):
        # An unknown frame between is ignored.
        server.write_stream(0, data(content[at:at + 4096]) + frame(RESERVED, b"noise"))
        at += 4096
        server.wait(lambda: len(server.spaces[wire.APPLICATION].waiting) < 16)
        server.advance()
    assert server.whole().content == content, "the content"
    server.write_stream(0, b"", True)
    client.finish("connected 1", *whole(1, content), "done")


@rule("tunnel: octets before the response")
def tunnel_too_early(world):
    server, client = world.play(f"tunnel {TARGET}", "write 1 5", "finish 1", "reply 1", "write 1 5", "finish 1 a b", "finish 1", "wait")
    server.request()
    server.write_stream(0, head(200))
    assert server.whole().content == pattern(5)
    server.write_stream(0, data(b"abc"), True)
    client.finish("connected 1", *["refused 1 out-of-order"] * 3, *whole(1, b"abc"), "done")


@rule("tunnel: content-length does not count")
def tunnel_length(world):
    server, client = world.play(f"connect {TARGET} 10", "wait", "end")
    server.request()
    server.write_stream(0, head(200, ("content-length", "9")) + data(pattern(5000)), True)
    server.whole()
    server.close()
    client.finish("connected 1", *whole(1, pattern(5000)), over("peer-application", NO_ERROR), "done")


@rule("tunnel: a refusal")
def tunnel_refused(world):
    server, client = world.play(f"connect {TARGET} 10", "wait", "end")
    server.request()
    server.write_stream(0, message(407, b"who are you", ("proxy-authenticate", "Basic")) + trailers(("a", "b")), True)
    assert not server.whole().content, "content after a refusal"
    server.close()
    client.finish("connected 1", *whole(1, b"who are you", 407), "trailer 1 a b", over("peer-application", NO_ERROR), "done")


@rule("tunnel: HEADERS after the response")
def tunnel_trailers(world):
    server, client = world.play(f"connect {TARGET} 10", "wait", "end")
    server.request()
    server.write_stream(0, head(200) + data(b"abc") + trailers(("a", "b")), True)
    server.ends(UNEXPECTED)
    client.finish("connected 1", "cancelled 1 disconnected", over("local-application", UNEXPECTED), "done", ignore=("reply", "part"))


@rule("tunnel: the target breaks its connection")
def tunnel_broken(world):
    server, client = world.play(f"tunnel {TARGET}", "reply 1", "write 1 5", "wait", "end")
    server.request()
    server.write_stream(0, head(200) + data(b"abc"))
    server.until(lambda: len(server.asked[0].content) == 5)
    world.told(server, client, "reply")
    server.settled()
    server.reset(0, 0x10F)
    server.give_up(0, receiving=False)
    server.close()
    client.finish("connected 1", "reply 1 200", part(1, b"abc"), f"cancelled 1 reset {0x10F}", over("peer-application", NO_ERROR), "done")


@rule("tunnel: silence for longer than the time limit")
def tunnel_silent(world):
    server, client = world.play(f"tunnel {TARGET}", "arrived 1 3", "finish 1", "wait", "end", stall=600)
    server.request()
    server.write_stream(0, head(200))
    server.rest(2.5)
    server.write_stream(0, data(b"abc"), True)
    server.whole()
    server.close()
    client.finish("connected 1", *whole(1, b"abc"), over("peer-application", NO_ERROR), "done")
