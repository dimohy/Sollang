"""The client against servers that follow the README of ../http3-server: the usual work of a client."""
import support
from h3 import INTERNAL_ERROR, NO_ERROR
from stage import Stopwatch, end, part, whole
from support import case, pattern
from world import days, digest

ID_ERROR = 0x108
# What the client says at the end of a connection that the server leaves in peace: either side can be the first one.
LEFT = tuple(f"stopped {cause}-application {NO_ERROR}" for cause in ("local", "peer"))


class Peer:
    """A server program. `trailers` is the one for the cases with trailers if it is another one, `stops` tells that the
    server asks to stop content that nobody reads, and `versions` that it speaks version 2 of QUIC and sends Retry."""

    def __init__(self, name, program, trailers=None, is_own=False, is_dotnet=False):
        self.name, self.program, self.trailers, self.is_own, self.is_dotnet = name, program, trailers or program, is_own, is_dotnet


def text(line):
    return line.encode() + b"\n"


def hashed(data):
    """The answer to /sha256."""
    return text(digest(data))


def register(peer):
    """Registers the cases for one server."""

    def register_case(name, action, **options):
        case(f"{peer.name}: {name}", linux=True, **{"identity": "direct" if peer.is_dotnet else "p256", **options})(action)

    def scenario(name, *steps, expected=(), version=1, server_options=None, check=None, optional=(), ignore=(), order=(), program=None,
                 case_options=None, timeout=60, **options):
        """One client without faults: its script, its lines and a function that looks at it afterwards."""
        def action(world):
            server = world.server((program or peer.program)(), **(server_options or {}))
            with world.route(server) as (address, _):
                client = world.client(address, *steps, **options)
                client.finish(f"connected {version}", *expected, "done", timeout=timeout, optional=optional, ignore=ignore, order=order)
                if check:
                    check(client, address)
        register_case(name, action, **(case_options or {}))

    def lengths(client, _):
        assert [client.value(at, "content-length") for at in (1, 2, 3)] == ["0", "1", "100"], "content-length"
        assert client.value(3, "content-type") == "application/octet-stream", "content-type"

    scenario("content of 0, 1 and 100 octets", "get /bytes/0", "get /bytes/1", "get /bytes/100", "wait", check=lengths,
             expected=[*whole(1), *whole(2, pattern(1)), *whole(3, pattern(100))])
    scenario("one request after another", *["get /bytes/1000", "wait"] * 20, expected=[line for at in range(20) for line in whole(at + 1, pattern(1000))])
    scenario("content of 10 MB", "get /bytes/10000000", "wait", expected=whole(1, pattern(10_000_000)))

    def declared(client, _):
        assert (client.value(1, "content-length"), client.value(2, "content-length")) == ("1000000", None), "content-length"

    scenario("content in pieces, with and without a length", "get /pieces/1000000", "get /unsized/1000000", "wait", check=declared,
             expected=[*whole(1, pattern(1_000_000)), *whole(2, pattern(1_000_000))])

    def slow(world):
        """Every piece arrives when it was sent, not at the end."""
        server = world.server(peer.program())
        with world.route(server) as (address, _):
            client = world.client(address, "get /slow/20/50", "arrived 1 300", "note some", "wait")
            client.wait("note", "some")
            watch = Stopwatch()
            client.wait("end", 1)
            assert watch.seconds > 0.2, "the first pieces came together with the last one"
            client.finish("connected 1", "note some", *whole(1, pattern(2000)), "done")

    register_case("content that arrives piece by piece", slow)

    def of_head(client, _):
        assert client.value(1, "content-length") == "100000", "content-length"

    scenario("HEAD", "head /bytes/100000", "wait", "get /bytes/5", "wait", check=of_head, expected=[*whole(1), *whole(2, pattern(5))])
    statuses = [204, *([205] if peer.is_own else []), 304, 404, 500]
    scenario("status codes with and without content", *[f"get /status/{status}" for status in statuses], "wait",
             expected=[line for at, status in enumerate(statuses, 1) for line in whole(at, b"" if status in (204, 205, 304) else text(str(status)), status)])

    if not peer.is_dotnet:  # Kestrel sorts the fields.
        given = [*((f"x-field-{at}", f"value {at}") for at in range(36)), ("x-long", "v" * 8000), ("x-foreign", "caf%C3%A9"),
                 ("x-twice", "one"), ("x-between", ""), ("x-twice", "two"), ("x-twice", "three")]

        def fields(world):
            server = world.server(peer.program())
            with world.route(server) as (address, _):
                client = world.client(address, *(f"field {name} {value}" for name, value in given), "get /headers", "wait")
                lines = f"GET https peer.test:{address[1]} /headers\n" + "".join(f"{name}: {value}\n" for name, value in given)
                client.finish("connected 1", *whole(1, lines.encode().replace(b"%C3%A9", b"\xc3\xa9")), "done")

        register_case("many and long fields, their order and their octets", fields)

    sizes = (0, 1, 16_384, 3_000_000)
    scenario("content in both directions", *[f"post /echo {size}" for size in sizes], "wait",
             expected=[line for at, size in enumerate(sizes, 1) for line in whole(at, pattern(size))])
    scenario("content with a known and an unknown length", "post /sha256 700000", "unsized /sha256 700000", "unsized /sha256 0", "wait",
             expected=[*whole(1, hashed(pattern(700_000))), *whole(2, hashed(pattern(700_000))), *whole(3, hashed(b""))])
    # Kestrel sometimes gives no more credit after such a response, so its content has to fit into the first window.
    scenario("a response before the content", f"post /early {40_000 if peer.is_dotnet else 1_000_000}", "wait", "get /bytes/7", "wait", optional=["refused 1 unwanted"],
             expected=[*whole(1, b"early\n"), *whole(2, pattern(7))])
    scenario("content that the server does not want", "post /unread 5000000", "wait", "get /bytes/7", "wait",
             optional=["refused 1 unwanted"] if not peer.is_own else (),
             expected=[*(["refused 1 unwanted"] if peer.is_own else []), *whole(1, b"unread\n"), *whole(2, pattern(7))])
    scenario("a request that expects the status 100", "expect /sha256 5000", "wait", order=["interim 1 100", "reply 1 200"],
             expected=["interim 1 100", *whole(1, hashed(pattern(5000)))])
    scenario("content with the coding gzip", "decode /gzip/100000", "wait", expected=whole(1, pattern(100_000)),
             check=lambda client, _: client.value(1, "content-encoding") == "gzip" or client.fail("no content-encoding"))
    scenario("trailers in both directions", "open /echo 1000", "write 1 1000", "finish 1 x-end the%20end", "wait", program=peer.trailers,
             expected=[*whole(1, pattern(1000)), "trailer 1 x-end the%2520end"])
    scenario("a path and methods that the server does not know", "get /nothing", "ask DELETE /bytes/5", "get /echo", "wait",
             expected=[*whole(1, b"404\n", 404), *whole(2, b"405\n", 405), *whole(3, b"405\n", 405)])

    def prefix(client, _):
        """A reset ends the delivery (RFC 9000 section 3.2), so a slow client gets only the beginning of the content."""
        line = next((line for line in client.lines.items if line.startswith("part 1 ")), "part 1 0")
        size = int(line.split(" ")[2])
        assert 0 < size <= 50_000 and line == part(1, pattern(size)), f"not the beginning of the content: {line}"

    scenario("a response that the server gives up", "get /abort/50000", "wait", "get /bytes/7", "wait", check=prefix, ignore=["part"],
             expected=["reply 1 200", f"cancelled 1 reset {INTERNAL_ERROR}", *whole(2, pattern(7))])

    # How the program calls the library
    scenario("a program that reads one octet for each event", "read 1", "get /bytes/50000", "wait", expected=whole(1, pattern(50_000)), timeout=70)
    scenario("a program that reads a little for each event", "read 1000", "get /bytes/3000000", "post /echo 300000", "wait",
             expected=[*whole(1, pattern(3_000_000)), *whole(2, pattern(300_000))])
    scenario("reads for nothing", "get /bytes/500000", "wait", zero=1, expected=whole(1, pattern(500_000)))
    scenario("a program that never waits", "get /bytes/500000", "post /echo 500000", "wait", poll=1,
             expected=[*whole(1, pattern(500_000)), *whole(2, pattern(500_000))])
    scenario("a program that works between the calls", "get /bytes/1000000", "work 300", "run 50", "work 700", "post /echo 300000", "wait", busy=2,
             expected=[*whole(1, pattern(1_000_000)), *whole(2, pattern(300_000))])

    # Several requests
    scenario("100 requests at once", *["get /bytes/1000"] * 100, "active", "wait", "run 50", "active",
             expected=["active 100", "active 0", *(line for at in range(100) for line in whole(at + 1, pattern(1000)))])

    def many(world):
        """What a request used is free when it is over."""
        server = world.server(peer.program())
        with world.route(server) as (address, _):
            client = world.client(address, "many 200 50 /bytes/1000", "note one", "many 3000 50 /bytes/1000", "note two", "run 500", seconds=80)
            client.wait("note", "one", timeout=60)
            before = 0 if world.program.linux else client.peak()
            client.wait("note", "two", timeout=70)
            after = 0 if world.program.linux else client.peak()
            client.finish("connected 1", "many 200 0 200000", "note one", "many 3000 0 3000000", "note two", "done", timeout=20,
                          optional=["busy"])
        assert after < before + (8 << 20), f"{before >> 10} KiB after 200 requests, {after >> 10} KiB after 3,200"

    register_case("3,200 requests over one connection", many, cost=3)
    scenario("20 requests of which the server permits 4", *["get /pieces/30000"] * 20, "wait", server_options=dict(bidi=4),
             expected=["busy", *(line for at in range(20) for line in whole(at + 1, pattern(30_000)))])
    slow_content = pattern(3000)
    scenario("short requests beside a slow one", "get /slow/30/100", *["get /bytes/100"] * 20, "wait", order=["end 21 " + digest(pattern(100)), end(1, slow_content)],
             expected=[*whole(1, slow_content), *(line for at in range(2, 22) for line in whole(at, pattern(100)))])

    def unread(count):
        """Responses that the program does not read stop no other one."""
        size, late = 2_000_000, count + 1
        held = [line for at in range(count) for line in (f"get /bytes/{size}", f"hold {at + 1}")]
        scenario(f"a request beside {count} unread responses", *held, "run 700", "get /bytes/100000", "wait", "note small",
                 *(f"resume {at + 1}" for at in range(count)), "wait", case_options=dict(cost=2),
                 order=[end(late, pattern(100_000)), "note small", end(1, pattern(size))],
                 expected=["note small", *whole(late, pattern(100_000)), *(line for at in range(count) for line in whole(at + 1, pattern(size)))])

    unread(1)
    unread(3)
    unread(12)
    five = pattern(5_000_000)
    scenario("five uploads and five downloads of 5 MB", *["post /sha256 5000000", "get /bytes/5000000"] * 5, "wait", case_options=dict(cost=3), timeout=90, seconds=85,
             expected=[line for at in range(10) for line in whole(at + 1, five if at % 2 else hashed(five))])
    scenario("the name of a request that is over", "get /bytes/10", "wait", "run 50", "get /slow/3/100", "gone 1", "wait",
             expected=[*whole(1, pattern(10)), "gone 1 closed closed closed closed none", *whole(2, pattern(300))])

    # Time and the end
    scenario("a pause that the client bridges with PING frames", "get /slow/2/3500", "wait", idle=1500, expected=whole(1, pattern(200)))
    scenario("the idle timeout without a request", "get /bytes/10", "wait", "end", "again", idle=1000,
             expected=[*whole(1, pattern(10)), "stopped idle 0", "again ended idle 0"])
    scenario("the server closes the connection", "get /bytes/10", "wait", "get /close", "wait", "end", "get /bytes/10",
             expected=[*whole(1, pattern(10)), "cancelled 2 disconnected", f"stopped peer-application {NO_ERROR}", "refused 3 closed"])
    open_requests = ["get /slow/10/50", "get /bytes/3000000", "post /sha256 2000000"]
    if peer.is_dotnet:
        # It announces the shutdown with 2^62 - 1, which is no request (RFC 9114 5.2 and 7.2.6). Chromium ends the connection for it too.
        scenario("a shutdown with a wrong number", "get /slow/40/100", "reply 1", "get /shutdown", "wait", "end", optional=[*whole(2, b"shutdown\n"), "cancelled 2 disconnected"],
                 ignore=("part",), expected=["reply 1 200", "cancelled 1 disconnected", f"stopped local-application {ID_ERROR}"])
    else:
        scenario("a shutdown of the server with open requests", *open_requests, "reply 1", "reply 2", "get /shutdown", "leaving", "get /bytes/1", "wait", "end",
                 server_options=dict(drain=20_000), expected=[
                     *whole(1, pattern(1000)), *whole(2, pattern(3_000_000)), *whole(3, hashed(pattern(2_000_000))), *whole(4, b"shutdown\n"), "goaway",
                     ("refused 5 leaving", "refused 5 closed"), LEFT])
    left = ["refused 4 leaving", f"stopped local-application {NO_ERROR}"]
    scenario("a shutdown of the client with open responses", "get /slow/10/50", "get /bytes/3000000", "post /echo 300000", "reply 1", "reply 2", "reply 3",
             "shutdown 20000", "get /bytes/1", "end",
             expected=[*whole(1, pattern(1000)), *whole(2, pattern(3_000_000)), *whole(3, pattern(300_000)), *left])
    at_once = (*open_requests, "shutdown 20000", "get /bytes/1", "end")
    if peer.is_dotnet:
        # Kestrel rejects the requests that it has not begun when the GOAWAY of the client arrives.
        scenario("a shutdown of the client right after its requests", *at_once, ignore=("reply", "end", "cancelled", "refused"), expected=left[1:],
                 check=lambda client, _: [client.fail(f"request {at} is lost") for at, line in enumerate((
                     whole(1, pattern(1000))[1], whole(2, pattern(3_000_000))[1], whole(3, hashed(pattern(2_000_000)))[1]), 1)
                     if not {line, f"cancelled {at} unprocessed"} & set(client.lines.items)])
    else:
        scenario("a shutdown of the client right after its requests", *at_once, expected=[
            *whole(1, pattern(1000)), *whole(2, pattern(3_000_000)), *whole(3, hashed(pattern(2_000_000))), *left])

    # Connecting
    if not peer.is_dotnet:
        scenario("version 2 of QUIC", "get /bytes/1000", "wait", version=2, versions=2, expected=whole(1, pattern(1000)))
        scenario("a Retry packet", "get /bytes/1000", "wait", server_options=dict(retry=1), expected=whole(1, pattern(1000)))
        scenario("a Retry packet and version 2", "get /bytes/1000", "wait", version=2, versions=2, server_options=dict(retry=1), expected=whole(1, pattern(1000)))

    def refusal(title, code, **options):
        def action(world):
            """The server goes on afterwards."""
            server = world.server(peer.program())
            with world.route(server) as (address, _):
                world.client(address, "get /bytes/5", "wait", **options).finish(f"failed ended local-transport {0x100 + code}")
                world.client(address, "get /bytes/5", "wait").finish("connected 1", *whole(1, pattern(5)), "done")
        register_case(title, action)

    refusal("a certificate for another name", 42, name="other.test")
    refusal("a certificate of another root", 42, root="large")
    refusal("a certificate that is over", 45, now=days(20))

    def with_address(name, host):
        def action(world):
            server = world.server(peer.program())
            with world.route(server) as (address, _):
                client = world.client(address, "get /headers", "wait", name=name)
                client.finish("connected 1", *whole(1, f"GET https {host}:{address[1]} /headers\n".encode()), "done")
        register_case(f"a certificate for the address {name}", action, identity="address")

    with_address("127.0.0.1", "127.0.0.1")
    with_address("::1", "[::1]")

    def ended(world):
        """The process of the server is gone. Its system may say so or not; the client has to notice by itself."""
        server = world.server(peer.program())
        with world.route(server) as (address, _):
            client = world.client(address, "get /slow/100/100", "arrived 1 300", "note some", "end", idle=2000)
            client.wait("note", "some")
            server.stop()
            client.finish("connected 1", "note some", "reply 1 200", "cancelled 1 disconnected", ("stopped idle 0", "stopped peer-reset 0"), "done",
                          ignore=("part",))

    register_case("a server that is ended by force", ended)


@case("nobody listens at the port", linux=True)
def nobody(world):
    watch = Stopwatch()
    world.client((world.listen, support.free_port()), "get /", "wait", handshake=1000).finish("failed ended handshake 0")
    assert 0.8 < watch.seconds < 15, "the time until the end"


@case("the time for connect is over", linux=True)
def budget(world):
    watch = Stopwatch()
    world.client((world.listen, support.free_port()), "get /", "wait", budget=700, handshake=20_000).finish("failed timed-out")
    assert watch.seconds < 15, "the time until the end"


def refused(name, **options):
    @case(f"options: {name}", linux=True)
    def action(world):
        port = support.free_port()
        given = {key: value.replace("PORT", str(port)) if isinstance(value, str) else value for key, value in options.items()}
        world.client((world.listen, port), "get /", "wait", **given).finish("failed options")


refused("two unidirectional streams", uni=2)
refused("a bidirectional stream", bidi=1)
refused("a stream window of 1,000 octets", streamwindow=1000)
refused("a window that has no room for one stream", window=40_000, streamwindow=50_000)
refused("no request at all", requests=0)
refused("an authority with user information", authority="user@peer.test:PORT")
refused("an authority for another host", authority="other.test:PORT")
refused("an authority with the port 70000", authority="peer.test:70000")
