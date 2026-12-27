"""Cases for the limits of the client. The values are those of its options or, where a case says nothing, of the library."""
import h3, wire
from h3 import CANCELLED, CONTROL, DECODER, ENCODER, EXCESSIVE, GOAWAY, HEADERS, NO_ERROR, frame, indexed, literal, prefix, settings
from hostile import RESERVED, data, head, trailers
from stage import over, whole
from support import case, pattern
from violations import refused
from wire import APPLICATION, number

# A long field of the static table: one octet stands for 132 octets as RFC 9114 4.2.2 counts.
LONG, LONG_SIZE = indexed(85, True), 23 + 53 + 32
STATUS_SIZE = 7 + 3 + 32
MEMORY = 8 << 20


def limit(name, **options):
    return case(f"limits: {name}", linux=True, **options)


def fill(size):
    """A field that counts `size` octets."""
    return "a", "x" * (size - 33)


# Field sections

def accepted(name, *frames, content=b"", trailer=(), **options):
    @limit(name)
    def action(world):
        server, client = world.play("get /", "wait", **options)
        server.whole()
        server.write_stream(0, b"".join(frames), True)
        client.finish("connected 1", *whole(1, content), *(f"trailer 1 {name} {value}" for name, value in trailer), "done", ignore=("interim",))


def too_large(name, *frames, ignore=(), expected=(), **options):
    refused(name, b"".join(frames), code=EXCESSIVE, cause="too-large", ignore=ignore, expected=expected, group="limits", **options)


HALF = 32_768
accepted("a head of 65,536 octets", head(200, fill(HALF), fill(HALF - STATUS_SIZE)))
too_large("a head of 65,537 octets", head(200, fill(HALF), fill(HALF - STATUS_SIZE + 1)))
accepted("a chosen size of a head", head(200, fill(1000 - STATUS_SIZE)), fields=1000)
too_large("a head above the chosen size", head(200, fill(1001 - STATUS_SIZE)), fields=1000)
too_large("an interim head above the chosen size", head(103, fill(1001 - STATUS_SIZE)), fields=1000)
too_large("a head that grows when it is decoded", frame(HEADERS, prefix() + indexed(25, True) + LONG * (65_536 // LONG_SIZE + 1)), count=100_000)
FEW = [("a", "b")]
accepted("2,048 fields", head(200, *FEW * 2047), fields=100_000)
too_large("2,049 fields", head(200, *FEW * 2048), fields=100_000)
# RFC 9114 4.2.2 lets a server know the size only, so no other limit of the library may be reached before it.
accepted("as many small fields as the size permits", head(200, *FEW * ((2 * HALF - STATUS_SIZE) // 34)))
accepted("a chosen number of fields", head(200, *FEW * 9), count=10)
too_large("one field more than the chosen number", head(200, *FEW * 10), count=10)
accepted("a chosen size of the octets of a head", frame(HEADERS, coded := prefix() + indexed(25, True) + literal("a", "x" * 91)), encoded=len(coded))
too_large("more octets than the chosen size", frame(HEADERS, coded + indexed(25, True)), encoded=len(coded))
CONTENT = head(200) + data(b"abc")
accepted("trailers of the chosen size", CONTENT, trailers(fill(1000)), content=b"abc", trailer=[fill(1000)], fields=1000)
too_large("trailers above the chosen size", CONTENT, trailers(fill(1001)), fields=1000, ignore=("reply", "part"))
too_large("trailers above the size of the library", CONTENT, trailers(fill(HALF), fill(HALF + 1)), ignore=("reply", "part"))


@limit("a length of 2^40 for the head")
def announced(world):
    """The client refuses it at the length and reserves nothing for it."""
    server, client = world.play("get /a", "wait", "get /b", "wait")
    server.request()
    before = client.peak()
    server.write_stream(0, frame(HEADERS, b"x" * 1000, 1 << 40))
    server.give_up(0, EXCESSIVE, sending=False)
    server.request(1)
    after = client.peak()
    server.reply(1)
    client.finish("connected 1", "cancelled 1 too-large", *whole(2), "done")
    assert after < before + MEMORY, f"{before >> 10} KiB before the frame, {after >> 10} KiB after it"


accepted("32 interim responses", head(103) * 32, head(200))
too_large("33 interim responses", head(103) * 33, ignore=("interim",))
accepted("a chosen number of interim responses", head(103) * 2, head(200), interim=2)
too_large("one interim response more than the chosen number", head(103) * 3, interim=2, expected=["interim 1 103"] * 2)
too_large("an interim response that none may be", head(103), interim=0)
INTERIM = head(103, fill(HALF - STATUS_SIZE))
accepted("interim heads of 65,536 octets together", INTERIM * 2, head(200, fill(HALF)))
too_large("interim heads of 65,537 octets together", INTERIM, head(103, fill(HALF - STATUS_SIZE + 1)), ignore=("interim",))


@limit("interim heads that wait for the program", cost=2)
def waiting_heads(world):
    """Few octets on the way stand for 32 large heads of each response, for which the program has no time."""
    count, before = 20, None
    server, client = world.play(*["get /"] * count, "wait", busy=100, uni=16)
    server.request(count - 1)
    before = client.peak()
    many = frame(HEADERS, prefix() + indexed(24, True) + LONG * (60_000 // LONG_SIZE)) * 32
    for at in range(count):
        server.write_stream(4 * at, many)
    server.give_up(count - 1, EXCESSIVE, sending=False)
    after = client.peak()
    client.finish("connected 1", *(f"cancelled {at + 1} too-large" for at in range(count)), "done", ignore=("interim",))
    assert after < before + 2 * MEMORY, f"{before >> 10} KiB before the heads, {after >> 10} KiB after them"


# Elements without effect (RFC 9114 10.5)

def patient(name, act, leaves=False):
    """4,000 in a row are accepted, 5,000 end the connection. `leaves` when they announce the end."""
    goodbye = ["goaway"] if leaves else []

    @limit(f"4,000 {name}")
    def few(world):
        server, client = world.play("get /", "wait")
        server.request()
        act(server, 4000)
        server.settled(20)
        server.write_stream(0, head(200) + data(b"abc"), True)
        client.finish("connected 1", *goodbye, *whole(1, b"abc"), "done")

    @limit(f"5,000 {name}")
    def many(world):
        server, client = world.play("get /", "wait", "end")
        server.request()
        act(server, 5000)
        server.ends(EXCESSIVE, timeout=20)
        client.finish("connected 1", *goodbye, "cancelled 1 disconnected", over("local-application", EXCESSIVE), "done")


def streams(server, count, octets=number(RESERVED)):
    """Unidirectional streams with these octets, one after another, as many as the client permits."""
    first, sent = server.opened[1], 0
    while sent < count and not server.closes:
        granted = server.credit.get(0x13, server.offer.parameter(wire.STREAMS_UNI)) - server.opened[1]
        if granted <= 0:
            server.until(lambda: server.credit.get(0x13, 0) > server.opened[1])
            assert server.closes or server.credit.get(0x13, 0) > server.opened[1], f"no place for the stream {server.opened[1] - first}"
            continue
        parts = [server.open_stream() for _ in range(min(granted, count - sent, 100))]
        server.send(APPLICATION, *(wire.stream(stream, octets, 0, True) for stream in parts))
        sent += len(parts)
        server.poll(0.001)


patient("empty frames of an unknown type in a response", lambda server, count: server.write_stream(0, frame(RESERVED) * count))
patient("frames of an unknown type on the control stream", lambda server, count: server.control(frame(RESERVED, b"xy") * count))
patient("streams of an unknown type", streams)
patient("streams without a type", lambda server, count: streams(server, count, b""))
patient("streams that end inside their type", lambda server, count: streams(server, count, b"\x40"))
patient("equal GOAWAY frames", lambda server, count: server.control(frame(GOAWAY, number((1 << 62) - 4)) * count), leaves=True)
patient("instructions for a capacity of 0", lambda server, count: server.write_stream(server.critical[ENCODER], h3.set_capacity(0) * count))
patient("stream cancellations", lambda server, count: server.write_stream(server.critical[DECODER], h3.cancel(0) * count))


@limit("a stream cancellation for each of 4,500 requests that the client gives up", cost=4)
def lawful_cancellations(world):
    """A server with a dynamic table has to tell of each one (RFC 9204 2.2.2.2), so that is no reason to end the
    connection."""
    count, together, steps = 4_500, 50, []
    for first in range(1, count, together):
        group = range(first, first + together)
        steps += [*(f"get /{at}" for at in group), "run 5", *(f"cancel {at} {CANCELLED}" for at in group)]
    server, client = world.play(*steps, "get /last", "wait", seconds=100,
                                server=dict(pairs=((h3.CAPACITY, 4096), (h3.BLOCKED, 16)), change={wire.STREAMS_BIDI: 1 << 20}))
    told = 0
    while told < count:
        assert server.until(lambda: server.incoming(4 * told).stopped is not None, 20), f"the request {told} was not given up: {server.closes[:1]}"
        first = told
        while told < count and server.incoming(4 * told).stopped is not None:
            told += 1
        server.write_stream(server.critical[DECODER], b"".join(h3.cancel(4 * at) for at in range(first, told)))
    server.whole(count, 20)
    server.settled()
    server.reply(count, 200, b"abc")
    client.finish("connected 1", *whole(count + 1, b"abc"), "done")


@limit("4,000 empty DATA frames")
def few_empty(world):
    server, client = world.play("get /", "wait")
    server.request()
    server.write_stream(0, head(200) + data(b"") * 4000 + data(b"abc") + data(b"") * 4000 + data(b"def"), True)
    client.finish("connected 1", *whole(1, b"abcdef"), "done")


@limit("5,000 empty DATA frames")
def many_empty(world):
    server, client = world.play("get /", "wait", "end")
    server.request()
    server.write_stream(0, head(200) + data(b"") * 5000)
    server.ends(EXCESSIVE, timeout=20)
    client.finish("connected 1", "reply 1 200", "cancelled 1 disconnected", over("local-application", EXCESSIVE), "done")


accepted("60 settings of unknown names", head(200), server=dict(pairs=[(0x1F * at + 0x21, at) for at in range(60)]))


@limit("3,000 settings")
def many_settings(world):
    server, client = world.play("get /", "wait", "end", server=dict(opening=[]))
    server.request()
    server.write_stream(server.open_stream(), number(CONTROL) + settings([(0x1F * at + 0x21, at) for at in range(3000)]))
    server.ends(EXCESSIVE)
    client.finish("connected 1", "cancelled 1 disconnected", over("local-application", EXCESSIVE), "done")


# Memory

@limit("an unknown frame of 20 MB", cost=3)
def huge_frame(world):
    server, client = world.play("get /", "wait")
    server.request()
    server.write_stream(0, head(200) + data(b"abc"))
    server.settled()
    before, size = client.peak(), 20_000_000
    server.write_stream(0, number(RESERVED) + number(size))
    assert server.upload(0, bytes(size)) == size, f"the client took only a part: {server.closes[:1]}"
    server.write_stream(0, data(b"def"), True)
    client.finish("connected 1", *whole(1, b"abcdef"), "done")
    assert world.program.linux or client.peak() < before + MEMORY, f"{before >> 10} KiB before the frame, {client.peak() >> 10} KiB after it"


@limit("a program that reads nothing", cost=2)
def unread(world):
    """The server gets credit for the windows and not more, and everything arrives when the program reads."""
    window, count = 4_000_000, 6
    content = pattern(1_500_000)
    server, client = world.play(*(line for at in range(1, count + 1) for line in (f"get /{at}", f"hold {at}")), "leaving",
                                *(f"resume {at}" for at in range(1, count + 1)), "wait", window=window, streamwindow=1_000_000, seconds=80)
    server.request(count - 1)
    server.settled()
    server.reserve, octets = 1000, head(200) + data(content)
    before = client.peak()
    sent = [server.upload(4 * at, octets, True, timeout=0.6) for at in range(count)]
    after = client.peak()
    # The client may take the first octets of a response from QUIC together with its head.
    assert 3 * window // 4 <= sum(sent) <= window + 4096 * count, f"the client gave credit for {sum(sent)} octets with a window of {window}"
    assert after < before + window + MEMORY, f"{before >> 10} KiB before the content, {after >> 10} KiB after it"
    # The script goes on.
    server.go_away((1 << 60) - 1)
    server.reserve = 0
    for at in range(count):
        assert server.upload(4 * at, octets[sent[at]:], True) == len(octets) - sent[at], f"the client does not go on: {server.closes[:1]}"
    client.finish("connected 1", "goaway", *(line for at in range(count) for line in whole(at + 1, content)), "done", ignore=("stopped",))


@limit("10,000 requests that the server resets at once", cost=4)
def resets(world):
    count = 10_000
    server, client = world.play("many 500 50 /", "note one", f"many {count - 500} 50 /", "get /last", "wait", seconds=100)
    before = None
    for at in range(count):
        if at % 50 == 0:
            server.send(APPLICATION, wire.max_streams(at + 200))
        if before is None and at > 500:
            before = client.peak()
        server.request(at, 20)
        server.reset(at, CANCELLED)
        # What is over needs no more memory here either.
        del server.asked[4 * at]
        server.streams.pop(4 * at)
    server.request(count)
    after = client.peak()
    server.reply(count)
    client.finish("connected 1", "many 0 500 0", "note one", f"many 0 {count - 500} 0", *whole(1), "done", optional=["busy"])
    assert after < before + MEMORY, f"{before >> 10} KiB after 500 requests, {after >> 10} KiB after {count}"


@limit("the content of a request that the server does not take", cost=2)
def unsent(world):
    """The client keeps a bounded part of it, not all of it."""
    server, client = world.play("open /a -", "note begun", "write 1 60000000", "note never", server=dict(change={wire.DATA_REMOTE: 50_000}))
    server.request()
    world.told(server, client, "note")
    before = client.peak()
    server.rest(2)
    server.reset(0, CANCELLED)
    client.finish("connected 1", "note begun", f"cancelled 1 reset {CANCELLED}", "refused 1 closed", "note never", "done")
    assert world.program.linux or client.peak() < before + MEMORY, f"{before >> 10} KiB before the content, {client.peak() >> 10} KiB after it"
