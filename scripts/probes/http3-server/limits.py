"""Limits of time, size and number, and answers that depend on the client.

README.md demands these answers from the library's server only: other servers may have other limits. Numbers in the
comments are sections of RFC 9114 unless another RFC is named.
"""
import calendar, os, time
import h3, wire
from clients import BROWSER, client_case, start
from h3 import CANCELLED, CONTROL, DATA, EXCESSIVE, HEADERS, INTERNAL_ERROR, NO_ERROR, REJECTED, frame, section
from protocol import check, digest, settled, shut_down
from support import case, pattern
from wire import APPLICATION, number


def given_up(client, message, code, least, most):
    """The server must reset the response with this code within a time in seconds."""
    began = time.monotonic()
    assert client.until(lambda: message.incoming.reset is not None, most), f"no reset within {most} s: {client.closes[:1]}"
    took = time.monotonic() - began
    assert message.incoming.reset == code and took >= least, f"the reset has the code {message.incoming.reset:#x} and came after {took:.1f} s"


# Answers

def date_of(message):
    text, form = message.get("date") or "", "%a, %d %b %Y %H:%M:%S GMT"
    moment = time.strptime(text, form)
    assert time.strftime(form, moment) == text, f"date: {text}"
    return calendar.timegm(moment)


@case("answers: a date in every response")
def dates(world):
    # RFC 9110 6.6.1 and 5.6.7
    client = world.connect()
    large = [("x-large", "v" * 20_000)]
    for path, status, fields in (("/bytes/10", 200, []), ("/unsized/10", 200, []), ("/status/204", 204, []), ("/status/205", 205, []),
                                 ("/status/304", 304, []), ("/nothing", 404, []), ("/echo", 405, []), ("/gzip/1", 406, []),
                                 ("/bytes/10", 431, large), ("/status/503", 503, [])):
        for method in ("GET", "HEAD"):
            found = client.fetch(path, method, fields)
            assert found.status == status and abs(date_of(found) - time.time()) < 5, f"{method} {path} gave {found.status} {found.fields}"
    first = date_of(client.fetch("/bytes/10"))
    client.rest(2.1)
    assert 2 <= date_of(client.fetch("/bytes/10")) - first <= 4, "the date stands still"


@case("answers: a response 205 is empty")
def reset_content(world):
    # RFC 9110 15.3.6
    check(world.connect().fetch("/status/205"), 205, b"", content_length="0")


@case("answers: the methods of a path")
def permitted_methods(world):
    # RFC 9110 15.5.6
    client = world.connect()
    for method, path, permitted in (("POST", "/bytes/1", {"GET", "HEAD"}), ("DELETE", "/headers", {"GET", "HEAD"}), ("GET", "/echo", {"POST"}), ("HEAD", "/unread", {"POST"})):
        found = client.fetch(path, method)
        assert found.status == 405 and {word.strip() for word in found.get("allow").split(",")} == permitted, f"{method} {path}: {found.status} {found.fields}"
    assert client.fetch("*", "OPTIONS").status == 404


@case("answers: codings with a weight")
def weights(world):
    # RFC 9110 12.4.2 and 12.5.3
    client = world.connect()
    for accepted, status in (("gzip", 200), ("GZip", 200), ("br, gzip;q=0.5", 200), ("br , gzip ; q=1.000", 200), ("*", 200), ("br;q=0, *;q=0.001", 200), ("gzip;q=0.001", 200),
                             ("gzip;q=0", 406), ("gzip;q=0.000, br", 406), ("*;q=0", 406), ("gzip;q=0, *", 406), ("identity, notgzip, gzip2", 406), ("", 406)):
        found = client.fetch("/gzip/1000", fields=[("accept-encoding", accepted)])
        assert found.status == status, f"accept-encoding: {accepted} gave {found.status}"
    # RFC 9110 5.3: several lines count as one list.
    assert client.fetch("/gzip/1000", fields=[("accept-encoding", "br"), ("accept-encoding", "gzip")]).status == 200


@case("answers: the names of other servers", names=1)
def other_names(world):
    # RFC 9110 7.4 and 15.5.20
    client = world.connect()
    port = client.address[1]
    for scheme, authority, status in (("https", f"peer.test:{port}", 200), ("https", f"PEER.test:{port}", 200), ("https", "peer.test", 421), ("https", f"peer.test:{port ^ 1}", 421),
                                      ("https", f"other.example:{port}", 421), ("https", f"peer.test.example:{port}", 421), ("https", "192.0.2.1", 421), ("http", f"peer.test:{port}", 421)):
        message = client.send_message(frame(HEADERS, section([(":method", "GET"), (":scheme", scheme), (":authority", authority), (":path", "/bytes/5")])))
        assert client.response(message).status == status, f"{scheme}://{authority} gave {message.status}"


@case("answers: many lines of cookie", fields=60_000)
def many_cookies(world):
    # 4.2.1: browsers send a line for each cookie.
    client = world.connect()
    for count, status in ((500, 200), (1000, 431)):
        found = client.fetch("/headers", fields=[("cookie", f"n{at}=v") for at in range(count)])
        assert found.status == status, f"{count} lines gave {found.status}"
        if status == 200:
            assert found.content.decode().split("\n")[1] == "cookie: " + "; ".join(f"n{at}=v" for at in range(count))
        world.echo(client)


@case("answers: a client that accepts no large heads")
def small_heads(world):
    # 4.2.2: such a response cannot be sent, so its stream is reset, and the connection goes on.
    client, other = world.connect(limits={h3.FIELD_SIZE: 100}), world.connect()
    for path, method in (("/bytes/5", "GET"), ("/pieces/5", "HEAD"), ("/slow/3/10", "GET"), ("/echo", "POST"), ("/sha256", "POST"), ("/nothing", "GET"), ("/status/204", "GET")) * 20:
        message = client.start(path, method)
        given_up(client, message, INTERNAL_ERROR, 0, 5)
    assert client.until(lambda: client.credit[0x12] > 140), "no credit for other streams"
    assert not client.closes
    world.echo(other)


@case("answers: HEAD for content that the program writes in pieces")
def pieces_without_content(world):
    client = world.connect()
    for size in (0, 1, 10_000, 5_000_000):
        check(client.fetch(f"/pieces/{size}", "HEAD"), 200, b"", content_length=str(size))
    world.echo(client)


@case("answers: a head whose Huffman codes are longer than its octets")
def long_codes(world):
    # RFC 7541 appendix B: 28 bits for one octet. Clients only learn the limit for the decoded fields (4.2.2).
    client = world.connect()
    rare = max(range(0x80, 0x100), key=lambda octet: h3.CODES[octet][1])
    for size, status in ((4_000, 200), (16_000, 200), (17_000, 431)):
        found = client.fetch("/bytes/5", fields=[("x-rare", chr(rare) * size)], coded=True)
        assert found.status == status, f"{size} octets with codes of {h3.CODES[rare][1]} bits gave {found.status}"


@case("answers: a tunnel")
def tunnel(world):
    # 4.4: only DATA follows. The program tries to send trailers, which a tunnel does not have.
    client = world.connect()
    head = frame(HEADERS, section([(":method", "CONNECT"), (":authority", "echo.test:443")]))
    message = client.send_message(head, False, "CONNECT")
    for part in (b"first", b"second"):
        client.write_stream(message.stream, frame(DATA, part) + frame(0x21))
        assert client.until(lambda: message.content.endswith(part)), f"the tunnel sent {bytes(message.content)} back"
    client.write_stream(message.stream, b"", True)
    check(client.response(message), 200, b"firstsecond", content_length=None)
    assert message.trailers is None, message.trailers
    other = client.send_message(head, False, "CONNECT")
    assert client.until(lambda: other.status == 200)
    client.write_stream(other.stream, frame(HEADERS, section([("x-end", "1")])))
    world.expect(client, h3.UNEXPECTED)


@case("answers: the number of open requests")
def open_requests(world):
    first, second = world.connect(), world.connect()

    def active(expected):
        # The last requests can still be waiting for an acknowledgment.
        assert second.until(lambda: second.fetch("/active").content == b"%d\n" % expected, 5), second.fetch("/active").content

    active(1)
    uploads = [client.start("/sha256", "POST", end=False) for client in (first, second, first)]
    active(4)
    for client, message in zip((first, second), uploads):
        client.write_stream(message.stream, frame(DATA, b"abc"), True)
        check(client.response(message), 200, digest(b"abc"))
    active(2)
    first.reset_stream(uploads[2].stream)
    active(1)


@case("trailers: those of the request sent back")
def echoed_trailers(world):
    client = world.connect()
    for content in (b"", os.urandom(50_000)):
        for fields in ([("x-sum", "1")], [("x-sum", "1"), ("etag", '"a"'), ("x-empty", ""), ("x-sum", "2"), ("server-timing", "\xc3\xa9")], []):
            message = client.start("/echo", "POST", end=False)
            client.upload(message, frame(DATA, content) + frame(HEADERS, section(fields)))
            check(client.response(message), 200, content)
            assert message.trailers == (fields or None), f"{message.trailers} for {fields}"


@case("trailers: more than the client accepts")
def large_trailers(world):
    # 4.2.2: the program gets a refusal and ends the response without them.
    client = world.connect(limits={h3.FIELD_SIZE: 500})
    for size, expected in ((100, 1), (1000, None)):
        message = client.start("/echo", "POST", end=False)
        client.upload(message, frame(DATA, b"abc") + frame(HEADERS, section([("x-sum", "v" * size)])))
        check(client.response(message), 200, b"abc")
        assert (message.trailers and len(message.trailers)) == expected, f"{size} octets gave {message.trailers}"


@case("trailers: after the end of the response")
def late_trailers(world):
    client = world.connect()
    for count in range(1, 9):
        message = client.start("/early", "POST", end=False)
        # The last parts arrive together, and then one after the other.
        end = frame(HEADERS, section([(f"x-{index}", "v") for index in range(count)]))
        if count % 2:
            check(client.response(message), 200, b"early\n")
        client.upload(message, frame(DATA, b"abc"), False)
        if count % 4 > 1:
            client.rest(0.05)
        client.upload(message, end)
        check(client.response(message), 200, b"early\n")
        # Without this line the program did not get them.
        world.server.wait("trailers", "/early", count)
        assert message.incoming.stopped is None, f"the server stopped a request that is over with {message.incoming.stopped}"
    world.echo(client)


# Content that the program does not read (4.1)

@case("content: the rest is discarded after the response")
def discarded(world):
    client = world.connect()
    for size in (1, 20_000, 600_000):
        for announced in ([("content-length", str(size))], []):
            message = client.start("/unread", "POST", announced, end=False)
            check(client.response(message), 200, b"unread\n")
            client.upload(message, frame(DATA, os.urandom(size)))
            assert client.until(lambda: not client.spaces[APPLICATION].waiting), "the content was not acknowledged"
            client.rest(0.1)
            assert message.incoming.stopped is None, f"the server stopped the client after {size} octets"
    world.echo(client)


@case("content: a rest that is too large")
def too_much(world):
    client = world.connect()
    # Such a length tells at once that the client has to be stopped.
    message = client.start("/unread", "POST", [("content-length", "5000000")], end=False)
    check(client.response(message), 200, b"unread\n")
    assert client.until(lambda: message.incoming.stopped == NO_ERROR, 1), "the client may send 5,000,000 octets"
    client.reset_stream(message.stream)
    # Without a length it shows after 1 MiB.
    message, data, sent = client.start("/unread", "POST", end=False), frame(DATA, b"", 10 << 20) + bytes(3 << 20), 0
    check(client.response(message), 200, b"unread\n")
    while message.incoming.stopped is None and sent < len(data):
        assert client.until(lambda: client.room(message.stream) > 0 or message.incoming.stopped is not None), f"no credit after {sent} octets"
        part = data[sent:sent + min(max(client.room(message.stream), 0), 11_000)]
        client.write_stream(message.stream, part)
        sent += len(part)
    assert message.incoming.stopped == NO_ERROR and 1 << 20 <= sent < 2 << 20, f"stopped with {message.incoming.stopped} after {sent} octets"
    client.reset_stream(message.stream)
    world.echo(client)


@case("content: a rest that takes too long")
def too_slow(world):
    client = world.connect()
    silent, slow = client.start("/unread", "POST", end=False), client.start("/unread", "POST", end=False)
    for message in (silent, slow):
        check(client.response(message), 200, b"unread\n")
    began = time.monotonic()
    while slow.incoming.stopped is None and time.monotonic() - began < 6:
        client.write_stream(slow.stream, frame(DATA, b"x"))
        client.until(lambda: False, 0.1)
    took = time.monotonic() - began
    assert slow.incoming.stopped == silent.incoming.stopped == NO_ERROR and 1.5 < took < 4, f"stopped with {slow.incoming.stopped} and {silent.incoming.stopped} after {took:.1f} s"
    world.echo(client)


@case("content: a program that reads once for each event", read=1000)
def once(world):
    client = world.connect()
    data = os.urandom(300_000)
    message = client.start("/sha256", "POST", end=False)
    client.upload(message, frame(DATA, data))
    check(client.response(message), 200, digest(data))
    # The end comes alone.
    message = client.start("/sha256", "POST", end=False)
    client.write_stream(message.stream, frame(DATA, data[:2500]))
    client.rest(0.3)
    client.write_stream(message.stream, b"", True)
    check(client.response(message), 200, digest(data[:2500]))


@case("content: a program that reads very little for each event", read=10)
def little(world):
    """Nobody else waits until everything is read."""
    busy, other = world.connect(), world.connect()
    data = os.urandom(200_000)
    message = busy.start("/sha256", "POST", end=False)
    busy.upload(message, frame(DATA, data))
    world.echo(other)
    busy.until(lambda: False, 0.01)
    assert not message.ended(), "the program was too fast for this case"
    check(busy.response(message), 200, digest(data))


@client_case(BROWSER, "content that nobody reads")
def browser_unread(world):
    # The browser loses a response when it has to stop before it has sent everything.
    start(world, BROWSER, world.server.address, *(("unread", size) for size in (10_000, 100_001, 900_000)))


# Elements without any effect (10.5). A connection may have 4,096 of them since the last head or octet of content.

UNKNOWN, EMPTY = frame(0x21), frame(DATA)


def in_content(piece):
    def begin(client):
        message = client.start("/sha256", "POST", end=False)
        return lambda count: client.upload(message, piece * count, False)
    return begin


def before_head(client):
    message = client.send_message(b"", False)
    return lambda count: client.upload(message, UNKNOWN * count, False)


def on_control(client):
    return lambda count: client.write_stream(client.critical[CONTROL], UNKNOWN * count)


def as_streams(client):
    def send(count):
        for _ in range(count):
            if not client.until(lambda: client.credit[0x13] > client.opened[1]):
                assert client.closes, f"no credit for another stream after {client.opened[1]}"
                return
            client.write_stream(client.open_stream(False), number(0x21), True)
    return send


for name, begin in {"empty DATA frames": in_content(EMPTY), "unknown frames in content": in_content(UNKNOWN), "unknown frames before a request": before_head,
                    "unknown frames on the control stream": on_control, "streams of unknown types": as_streams}.items():
    @case(f"excess: {name}", hostile=True, cost=2)
    def excess(world, begin=begin):
        client = settled(world)
        send = begin(client)
        # The head of the second request certainly comes after all of them and begins a new count.
        for _ in range(2):
            send(4000)
            world.echo(client)
            world.echo(client)
        send(5000)
        world.expect(client, EXCESSIVE)


def with_head(count, client):
    return UNKNOWN * count + frame(HEADERS, section(client.head("/bytes/300")))


def with_content(count, client):
    return frame(HEADERS, section(client.head("/sha256", "POST"))) + EMPTY * count + frame(DATA, b"abc")


for form in (with_head, with_content):
    @case(f"excess: the pieces do not matter {form.__name__.replace('_', ' ')}", hostile=True)
    def pieces(world, form=form):
        for count in (4_096, 4_097, 6_000):
            for size in (100_000, 1_000):
                client = settled(world)
                message, data = client.send_message(b"", False), form(count, client)
                for at in range(0, len(data), size):
                    client.upload(message, data[at:at + size], at + size >= len(data))
                    client.rest(0.002)
                if count > 4_096:
                    world.expect(client, EXCESSIVE)
                else:
                    assert client.response(message).status == 200


@case("excess: the streams of a connection count together", hostile=True)
def together(world):
    client = settled(world)
    ways = [begin(client) for begin in (in_content(UNKNOWN), in_content(EMPTY), on_control)]
    world.echo(client)
    for send in ways:
        send(1500)
    world.expect(client, EXCESSIVE)


# Time

@case("stall: a request that does not go on", stall=1000)
def stalled_requests(world):
    client = world.connect()
    head = frame(HEADERS, section(client.head("/sha256", "POST")))
    waiting = client.send_message(head + frame(DATA, b"x" * 10, 1000), False)
    # 4.1.1: the program has not seen it.
    unknown = client.send_message(head[:-3], False)
    given_up(client, waiting, CANCELLED, 0.8, 3)
    given_up(client, unknown, REJECTED, 0, 1)
    world.server.wait("stalled", "/sha256")
    world.echo(client)


@case("stall: a response that the client does not take", stall=1000)
def stalled_responses(world):
    client = world.connect(change={wire.DATA_LOCAL: 1000})
    for path in ("/pieces/3000000", "/bytes/5000", "/slow/1000/20"):
        message = client.start(path)
        assert client.until(lambda: len(message.incoming.data) == 1000)
        given_up(client, message, CANCELLED, 0.8, 4)
    check(client.fetch("/bytes/10"), 200, pattern(10))


@case("stall: clients that are slow but go on", stall=1000)
def steady(world):
    client = world.connect(change={wire.DATA_LOCAL: 1000})
    upload, download = client.start("/sha256", "POST", end=False), client.start("/pieces/12000")
    data = os.urandom(12)
    for at in range(12):
        client.write_stream(upload.stream, frame(DATA, data[at:at + 1]), at == 11)
        client.send(APPLICATION, wire.max_stream_data(download.stream, 1000 * (at + 2) + 200))
        client.until(lambda: False, 0.5)
    check(client.response(upload), 200, digest(data))
    check(client.response(download), 200, pattern(12_000))


@case("stall: requests that go on one after the other", stall=1000)
def in_turn(world):
    """The second one has to wait for its turn, which is not a silent client."""
    client, data = world.connect(), os.urandom(120)
    messages = [client.start("/sha256", "POST", end=False) for _ in range(2)]
    for message in messages:
        for at in range(12):
            client.write_stream(message.stream, frame(DATA, data[10 * at:10 * at + 10]), at == 11)
            client.until(lambda: False, 0.2)
    for message in messages:
        check(client.response(message), 200, digest(data))


def incomplete(client, count=6):
    """Requests of which nothing more comes: half of them stop in the content and half of them in the head."""
    head = frame(HEADERS, section(client.head("/sha256", "POST")))
    return [client.send_message(head[:-3] if at % 2 else head + frame(DATA, b"abc", 1000), False) for at in range(count)]


def none_kept(client, messages, act, every, spared=0):
    """The server must give up these requests, except as many as `spared`, whatever `act` does from time to time."""
    began = time.monotonic()
    left = lambda: sum(message.incoming.reset is None for message in messages)
    while left() > spared and time.monotonic() - began < 12:
        act()
        assert not client.closes, f"the connection has ended with {client.closes[0]}"
        client.until(lambda: left() <= spared, every)
    took = time.monotonic() - began
    assert left() <= spared, f"{left()} of {len(messages)} requests are open after {took:.1f} s"
    return took


def ping(client):
    client.send(APPLICATION, b"\x01", repeat=False)


@case("stall: a window that is full of gaps", stall=1500)
def gaps(world):
    """The client has used up all credit, but what the program could read is missing. So the program is not to blame."""
    client = world.connect()
    messages = incomplete(client)
    client.until(lambda: False, 0.3)
    # The server gives credit for what it has read of the requests, so the last octets come after that.
    while (left := client.credit[0x10] - sum(client.offsets.values())) > 0:
        while left > 0:
            stream, size = client.open_stream(), min(client.limit(wire.DATA_REMOTE), left)
            client.send(APPLICATION, wire.stream(stream, b"x", size - 1))
            client.offsets[stream] = size
            left -= size
        client.until(lambda: False, 0.3)
    none_kept(client, messages, lambda: ping(client), 0.5)


@case("stall: octets that nobody has asked for", stall=1500)
def refused_octets(world):
    """They belong to no request, so they do not show that the client goes on with one."""
    client = world.connect()
    messages, stream = incomplete(client), client.open_stream(False)
    client.write_stream(stream, number(0x21))
    assert client.until(lambda: client.incoming(stream).stopped is not None), "the server has not refused the stream"
    none_kept(client, messages, lambda: client.write_stream(stream, bytes(100)), 0.2)
    # An endless frame of an unknown type on the control stream has no effect either.
    messages = incomplete(client)
    client.write_stream(client.critical[CONTROL], number(0x21) + number(1 << 40))
    none_kept(client, messages, lambda: client.write_stream(client.critical[CONTROL], bytes(100)), 0.2)
    world.echo(client)


@case("stall: a request that brings hardly anything beside the others", stall=1500)
def trickle(world):
    client = world.connect()
    messages, slow = incomplete(client), client.start("/sha256", "POST", end=False)
    client.write_stream(slow.stream, frame(DATA, b"", 1000))
    none_kept(client, messages, lambda: client.write_stream(slow.stream, b"x"), 1.0)
    assert slow.incoming.reset is None, "a request that goes on has ended"
    client.reset_stream(slow.stream)
    world.echo(client)


@case("stall: hardly any credit for the responses of a connection", stall=1500)
def little_credit(world):
    client = world.connect(change={wire.MAX_DATA: 60_000})
    messages, granted = [client.start("/bytes/50000") for _ in range(8)], [60_000]
    client.until(lambda: sum(len(message.incoming.data) for message in messages) > 59_000, 2)

    def grant():
        granted[0] += 1
        client.send(APPLICATION, wire.max_data(granted[0]))

    # One of them gets the octet each time.
    none_kept(client, messages, grant, 1.0, spared=1)


@case("stall: heads that do not end", stall=1500)
def endless_heads(world):
    """Nothing gives a head more time, neither its own octets nor those of others: the program does not know the request."""
    client = world.connect()
    whole = frame(HEADERS, section(client.head("/sha256", "POST", [("x-long", "v" * 5000)])))
    messages, upload = [client.send_message(whole[:20], False) for _ in range(4)], client.start("/sha256", "POST", end=False)

    def go_on():
        for message in messages[:2]:
            if message.incoming.reset is None:
                client.write_stream(message.stream, whole[client.offsets[message.stream]:][:20])
        client.write_stream(upload.stream, frame(DATA, bytes(500)))

    took = none_kept(client, messages, go_on, 0.1)
    assert took > 1.2 and all(message.incoming.reset == REJECTED for message in messages), f"after {took:.1f} s with {[message.incoming.reset for message in messages]}"
    assert upload.incoming.reset is None, "a request that goes on has ended"
    client.write_stream(upload.stream, b"", True)
    assert client.response(upload).status == 200


@case("stall: a head that waits for its turn", stall=1000)
def late_head(world):
    """A stream opens all earlier ones (RFC 9000 3.2), also one of which the client has not sent anything yet."""
    client, data = world.connect(), os.urandom(3000)
    first = client.open_stream()
    client.messages[first] = message = h3.Message(client, first, "GET")
    upload = client.start("/sha256", "POST", end=False)
    for at in range(25):
        client.write_stream(upload.stream, frame(DATA, data[120 * at:120 * at + 120]), at == 24)
        client.until(lambda: False, 0.1)
    head = frame(HEADERS, section(client.head("/bytes/10")))
    # The time of the head begins with its first octet.
    client.write_stream(first, head[:5])
    client.until(lambda: False, 0.6)
    client.write_stream(first, head[5:], True)
    check(client.response(message), 200, pattern(10))
    check(client.response(upload), 200, digest(data))


@case("stall: a request that finds no room in the window", stall=1500, window=40_000, streamwindow=50_000)
def full_window(world):
    """The program does not read the content of the first request, because the client does not take the response."""
    client = world.connect(change={wire.DATA_LOCAL: 1000})
    second = client.start("/sha256", "POST", end=False)
    client.write_stream(second.stream, frame(DATA, b"a"))
    # One that is over in time makes room for the second.
    first, sent = client.start("/echo", "POST", end=False), 0
    client.write_stream(first.stream, frame(DATA, b"", 10 << 20))
    while client.until(lambda: client.room(first.stream) > 0, 0.4) and sent < 5 << 20:
        size = min(client.room(first.stream), 11_000)
        client.write_stream(first.stream, bytes(size))
        sent += size
    assert client.room(second.stream) <= 0, "the window still has room"
    assert client.until(lambda: first.incoming.reset is not None, 5), "the response that the client does not take goes on"
    client.reset_stream(first.stream)
    client.write_stream(second.stream, frame(DATA, b"b"), True)
    check(client.response(second), 200, digest(b"ab"))


@case("room: unused connections make room for others", connections=16, cost=2)
def crowd(world):
    busy = world.connect()
    slow = busy.start("/slow/60/50")
    unused = [world.connect() for _ in range(13)]
    for client in unused[1:]:
        world.echo(client)
    busy.rest(2.1)
    # The one whose last request is the longest time ago goes first, and none with an open request.
    later = []
    for _ in range(10):
        later.append(world.connect())
        world.echo(later[-1])
        # A client only acknowledges GOAWAY while it runs.
        for client in unused:
            client.until(lambda: client.closes, 0.02)
    gone = [client for client in unused if client.goaways]
    assert gone and gone == unused[:len(gone)], f"GOAWAY for {[unused.index(client) for client in gone]}"
    for client in gone:
        world.closed(client, timeout=3)
    for client in [*unused[len(gone):], *later]:
        world.echo(client)
    check(busy.response(slow), 200, pattern(6000))
    assert not busy.goaways


@case("limits: a stream cancellation for each of 4,500 requests that the client gives up", cost=4)
def lawful_cancellations(world):
    """A client with a dynamic table has to tell of each one (RFC 9204 2.2.2.2), so that is no reason to end the
    connection. The server sees no head, because the reset comes with it."""
    client = world.connect()
    head = frame(HEADERS, section(client.head("/bytes/10")))
    for at in range(4500):
        assert client.until(lambda: client.credit[0x12] > client.opened[0]), f"no credit for the request {at}: {client.closes[:1]}"
        stream = client.open_stream()
        client.send(APPLICATION, wire.stream(stream, head), wire.reset(stream, CANCELLED, len(head)), wire.stop(stream, CANCELLED))
        client.offsets[stream] = len(head)
        client.write_stream(client.critical[h3.DECODER], h3.cancel(stream))
    world.echo(client)


@case("room: connections that were busy when the last place was taken", connections=8, cost=2)
def crowd_at_rest(world):
    """All of them have a request at first, so there is none to end for the next client."""
    clients, messages = [], []
    for at in range(8):
        clients.append(client := world.connect())
        # The request of the first one does not end.
        messages.append(client.start("/slow/20/50") if at else client.start("/sha256", "POST", content=b"abc", end=False))
        client.until(lambda: messages[at].status, 0.2)
    for client, message in zip(clients[1:], messages[1:]):
        check(client.response(message), 200, pattern(2000))

    def go_on():
        for client in clients:
            if not client.closes:
                ping(client)
            client.until(lambda: False, 0.01)

    began, served = time.monotonic(), 0
    while time.monotonic() - began < 30 and served < 2:
        go_on()
        try:
            other = world.connect()
        except wire.Failure:
            continue
        world.echo(other)
        served += 1
        clients.append(other)
    assert served == 2, f"{served} of 2 new clients were served, GOAWAY for {[at for at, client in enumerate(clients) if client.goaways]}"
    assert not clients[0].goaways, "GOAWAY for a client with an open request"
    clients[0].write_stream(messages[0].stream, b"", True)
    check(clients[0].response(messages[0]), 200, digest(b"abc"))


@case("shutdown: a client has time to read the last response")
def reading_time(world):
    # 5.2: browsers drop what the page has not read when the connection ends.
    client = world.connect()
    message = client.start("/slow/3/100")
    shut_down(world)
    check(client.response(message), 200, pattern(300))
    began = time.monotonic()
    world.closed(client)
    assert 0.2 < time.monotonic() - began < 2, f"the end came {time.monotonic() - began:.2f} s after the response"


@case("shutdown: the clients of a full server have time to read their last responses", connections=64, drain=20_000, cost=3)
def reading_time_of_many(world):
    """Room for others is no reason to be quicker. The latest responses belong to the first clients."""
    count, clients, messages = 64, [], []
    for at in range(count):
        clients.append(client := world.connect())
        messages.append(client.start(f"/slow/{60 + 2 * (count - at)}/50"))
    assert clients[-1].fetch("/shutdown").content == b"shutdown\n"
    world.over, ended, closed, began = True, {}, {}, time.monotonic()
    while len(closed) < count and time.monotonic() - began < 20:
        for at, client in enumerate(clients):
            while at not in closed and client.poll(0):
                client.advance()
                if messages[at].ended():
                    ended.setdefault(at, time.monotonic())
                if client.closes:
                    closed[at] = time.monotonic()
    lost = [at for at in range(count) if at not in ended or at not in closed]
    assert not lost, f"no complete response or no end for {lost}"
    left = {at: round(closed[at] - ended[at], 2) for at in range(count)}
    assert min(left.values()) > 0.2, f"seconds between the response and the end: { {at: time for at, time in left.items() if time < 0.4} }"


@case("shutdown: an answered request without its own end", drain=9000)
def missing_end(world):
    client = world.connect()
    message = client.start("/bytes/10", end=False)
    check(client.response(message), 200, pattern(10))
    began = time.monotonic()
    shut_down(world)
    world.closed(client, timeout=9)
    assert message.incoming.stopped == NO_ERROR and time.monotonic() - began < 5, f"the end came after {time.monotonic() - began:.1f} s"
