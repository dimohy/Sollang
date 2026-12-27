"""The client against other QUIC servers: programs that follow the README of quic-server, directly and through its relay."""
import time
from concurrent.futures import ThreadPoolExecutor
import support
from support import FAULTS, case, pattern
from world import days, digest

ECHO = ("request 4000 echo", "wait", "close 7")
RESULT = f"stream 1 {digest(pattern(4000))}"
LARGE = 20 << 20


def stream(index, data):
    return f"stream {index} {digest(data)}"


class Peer:
    """A server program. `version_2` tells that it speaks version 2, `options` that it has Retry and key updates of
    its own, `refusal` is its alert for an unknown application protocol, `overflows` tells that its socket drops
    datagrams of many clients, and `catches_up` that it receives everything after its program has worked for long."""

    def __init__(self, name, program, version_2=True, options=True, refusal=120, overflows=False, catches_up=False):
        self.name, self.program, self.version_2, self.options = name, program, version_2, options
        self.refusal, self.overflows, self.catches_up = refusal, overflows, catches_up

    @property
    def is_dotnet(self):
        return self.name == ".NET"


def register(peer):
    """Registers the cases for one server."""

    def scenario(name, *steps, expected=(RESULT,), version=1, end=("peer-application", 7), server_options=None, last="done", reports=(), **options):
        """One client without faults: its script, its lines and what the server says about the connection."""
        def action(world):
            server = world.server(peer.program(), **(server_options or {}))
            with world.route(server) as (address, _):
                client = world.client(address, *steps, **options)
                client.finish(f"connected {version}", *expected, last, timeout=60)
            assert server.wait("connected", 1) == ["1" if peer.is_dotnet else str(version)], "the version that the server printed"
            for report in reports:
                assert server.wait("received", 1) == report.split(), "what the server has received"
            if end:
                check_end(server, end)
        register_case(name, action)

    def register_case(name, action, **options):
        case(f"{peer.name}: {name}", linux=True, **{"identity": "direct" if peer.is_dotnet else "p256", **options})(action)

    def check_end(server, end):
        found = server.wait("closed", 1)
        assert found == [end[0], str(end[1])] or peer.is_dotnet and "transport" in end[0], f"the server printed {found} for the end"

    scenario("one stream", *ECHO)
    scenario("16 concurrent streams", *["request 40000 echo"] * 16, "wait", "close 7",
             expected=[stream(at + 1, pattern(40_000)) for at in range(16)])
    scenario("250 streams of which the server allows 100 at once", *["request 3000 echo"] * 250, "wait", "close 7",
             expected=[stream(at + 1, pattern(3000)) for at in range(250)])
    scenario("300 streams one after another", *["request 100 echo", "wait"] * 300, "close 7",
             expected=[stream(at + 1, pattern(100)) for at in range(300)])
    scenario("20 MiB in each direction", f"request {LARGE} echo", "wait", "close 7", expected=[stream(1, pattern(LARGE))])
    scenario("20 MiB to the client", f"request 0 send {LARGE}", "wait", "close 7", expected=[stream(1, pattern(LARGE))])
    scenario("5 MiB in small windows of the client", "request 0 send 5000000", "wait", "close 7", window=20_000, streamwindow=8_000,
             expected=[stream(1, pattern(5_000_000))])
    scenario("1 MB in small windows of the server", "request 1000000 echo", "wait", "close 7",
             expected=[stream(1, pattern(1_000_000))], server_options=dict(window=16_384, streamwindow=8_192))
    report = digest(pattern(5000))
    scenario("streams of the client in one direction", *["post 5000"] * 120, "wait", "deliver", "close 7", expected=["delivered"], reports=[report])
    scenario("streams of the server", "request 0 open 60 5000", "wait", "run 700", "close 7",
             expected=[stream(1, b"opened 60\n"), *[f"pushed {digest(pattern(5000))}"] * 60])
    scenario("resets and stops", "request 0 reset 10000 77", "request 3000000 stop 88", "request 3000000 hold", "run 300", "reset 3 97",
             "stop 3 98", "wait", "close 7", expected=["stream 1 reset 77", "stream 2 stopped 88", stream(2, b"stopped\n")])
    scenario("everything is delivered before the close", "post 700000", "wait", "deliver", "close 7", expected=["delivered"],
             reports=[digest(pattern(700_000))])
    scenario("an answer that is not read for a time", "request 0 send 5000000", "pause", "run 1500", "resume", "wait", "close 7",
             expected=[stream(1, pattern(5_000_000))])
    scenario("a program that works between the calls", "request 5000000 echo", "work 300", "run 50", "work 700", "wait", "close 7",
             expected=[stream(1, pattern(5_000_000))])
    scenario("key updates of the client", "request 3000000 echo", "wait", "close 7", update=100, expected=[stream(1, pattern(3_000_000))])
    scenario("the server closes the connection", "request 0 close 4242", "end", "close 7", expected=["ended peer-application 4242"],
             end=("local-application", 4242))
    scenario("a silence of 2 s", "request 4000 echo", "wait", "run 2000", "request 4000 echo", "wait", "close 7",
             expected=[RESULT, stream(2, pattern(4000))])
    scenario("the idle timeout of the client", "request 4000 echo", "wait", "end", expected=[RESULT, "ended idle 0"], idle=1200, end=("idle", 0))
    scenario("the idle timeout of the server", "request 4000 echo", "wait", "end", expected=[RESULT, "ended idle 0"], end=("idle", 0),
             server_options=dict(idle=1200))

    # The program ends before the server would, because its idle period begins with its last packet.
    scenario("a silence that the client bridges with PING frames", "keep 1", "run 4000", *ECHO, server_options=dict(idle=1500))
    scenario("no PING frames any more", "keep 1", "run 2500", "keep 0", "end", expected=["ended idle 0"], end=("idle", 0),
             server_options=dict(idle=1500))
    scenario("the client closes the connection and goes on", "request 4000 echo", "wait", "leave 7", "leave 8", "end", "again", "close 9",
             expected=[RESULT, "ended local-application 7", "again ended local-application 7", "ended"])

    def upload_beside_download(world):
        """The program works after every event, so there is always something to read. It has to hear of the other stream all the same."""
        server = world.server(peer.program())
        data = pattern(1_000_000)
        with world.route(server) as (address, _):
            client = world.client(address, f"request 0 send {LARGE}", "request 1000000 sink", "wait", "close 7", busy=10)
            first, second = stream(1, pattern(LARGE)), stream(2, f"{digest(data)}\n".encode())
            client.finish("connected 1", first, second, "done", timeout=60)
        assert client.lines.items.index(second) < client.lines.items.index(first), "the upload had to wait until the end of the download"

    register_case("an upload beside a long download", upload_beside_download, cost=2)

    def seldom(world):
        """Each call of `next` takes everything that has arrived, so few calls are enough."""
        # With 64 datagrams for each call it would take 12 s. aioquic can leave its slow start when the round trips
        # become longer; then each call brings only one datagram more than the one before, which takes 22 s.
        limit = 30 if peer.name == "aioquic" else 10
        server = world.server(peer.program())
        with world.route(server) as (address, _):
            began = time.monotonic()
            client = world.client(address, "request 0 send 3000000", "wait", "close 7", busy=300, window=8_000_000, streamwindow=8_000_000)
            client.finish("connected 1", stream(1, pattern(3_000_000)), "done", timeout=60)
            assert time.monotonic() - began < limit, f"{time.monotonic() - began:.1f} s for 3 MB"

    register_case("a program that calls the library three times in a second", seldom, cost=2)

    def seldom_server(world):
        """The same for an upload. With 64 datagrams for each call it would take 14 s."""
        data = pattern(3_000_000)
        server = world.server(peer.program(), busy=300, window=8_000_000, streamwindow=8_000_000)
        with world.route(server) as (address, _):
            began = time.monotonic()
            client = world.client(address, "request 3000000 sink", "wait", "close 7")
            client.finish("connected 1", stream(1, f"{digest(data)}\n".encode()), "done", timeout=60)
            assert time.monotonic() - began < 12, f"{time.monotonic() - began:.1f} s for 3 MB"

    if peer.catches_up:
        register_case("a server that calls the library three times in a second", seldom_server, cost=2)

    def late(jitter, seconds):
        def action(world):
            """Nothing gets lost, so nothing may slow the client down for long."""
            server = world.server(peer.program())
            with world.route(server, dict(delay=10, jitter=jitter)) as (address, relay):
                began = time.monotonic()
                client = world.client(address, "post 1000000", "wait", "deliver", "close 7")
                client.finish("connected 1", "delivered", "done", timeout=60)
                taken = time.monotonic() - began
                relay.check()
            assert taken < seconds, f"{taken:.1f} s for 1 MB"
        register_case(f"datagrams that are up to {jitter} ms late", action, cost=2)

    late(5, 4)
    late(20, 8)

    if peer.options:
        # After an update of its own aioquic drops the packets that the client has sent with the former keys, which RFC 9001 6.5
        # advises against. The only packet with the close may be one of them, so the client first takes over the last update.
        updated = [stream(1, pattern(3_000_000))]
        scenario("key updates of the server", "request 3000000 echo", "wait", "run 300", "close 7", server_options=dict(update=100),
                 expected=updated)
        scenario("key updates of both sides", "request 3000000 echo", "wait", "run 300", "close 7", server_options=dict(update=90),
                 update=70, expected=updated)
        scenario("Retry", *ECHO, server_options=dict(retry=1))
        scenario("version 2 with Retry", *ECHO, server_options=dict(retry=1), version=2, versions=2)
    if peer.version_2:
        scenario("version 2", *ECHO, version=2, versions=2)
        scenario("version 2 and its key updates", "request 2000000 echo", "wait", "close 7", version=2, versions=2, update=100,
                 expected=[stream(1, pattern(2_000_000))])
        scenario("version 2 before version 1", *ECHO, version=2, versions=21)

    def refusal(title, code, cause="local-transport", **options):
        def action(world):
            """The server goes on afterwards."""
            server = world.server(peer.program())
            with world.route(server) as (address, _):
                world.client(address, *ECHO, **options).finish(f"ended {cause} {code}", "failed ended")
                world.client(address, *ECHO).finish("connected 1", RESULT, "done")
        register_case(title, action)

    refusal("a certificate for another name", 0x100 + 42, name="other.test")
    refusal("a certificate of another root", 0x100 + 42, root="large")
    refusal("a certificate that is over", 0x100 + 45, now=days(20))
    refusal("a certificate that is not valid yet", 0x100 + 45, now=days(-20))
    refusal("no common application protocol", 0x100 + peer.refusal, "peer-transport", protocol=1)

    def with_identity(title, identity, **options):
        @case(f"{peer.name}: {title}", identity=identity, linux=True)
        def action(world):
            server = world.server(peer.program(), kind=int(world.identity.kind))
            with world.route(server) as (address, _):
                world.client(address, *ECHO, **options).finish("connected 1", RESULT, "done")

    with_identity("a large certificate chain", "large")
    with_identity("a certificate for an IPv4 address", "address", name="127.0.0.1")
    with_identity("a certificate for an IPv6 address", "address", name="::1")
    if not peer.is_dotnet:
        # Windows has no Ed25519 in its TLS.
        with_identity("an Ed25519 certificate", "ed25519")

    def fault(name, size, settings):
        def action(world):
            server = world.server(peer.program())
            with world.route(server, settings) as (address, relay):
                client = world.client(address, f"request {size} echo", "wait", "deliver", "close 7", handshake=30_000, budget=60_000, seconds=90)
                client.finish("connected 1", stream(1, pattern(size)), "delivered", "done", timeout=95)
                relay.check()
        register_case(name, action, cost=3)

    for name, (size, settings) in FAULTS.items():
        fault(name, size, settings)

    def many(world):
        # A client that has closed is gone and does not repeat its CONNECTION_CLOSE; a server that lost it ends by its idle timeout.
        server = world.server(peer.program(), bidi=100, **(dict(idle=5000) if peer.overflows else {}))
        with world.route(server) as (address, _), ThreadPoolExecutor(20) as pool:
            work = lambda _: world.client(address, "request 200000 echo", "wait", "close 7").finish(
                "connected 1", stream(1, pattern(200_000)), "done", timeout=60)
            list(pool.map(work, range(20)))
        ends = [server.wait("closed", at + 1) for at in range(20)]
        lost = ends.count(["idle", "0"]) if peer.overflows else 0
        assert lost <= 10 and ends.count(["peer-application", "7"]) == 20 - lost, f"the ends of the connections: {ends}"

    register_case("20 clients at the same time", many, cost=3)


@case("nobody listens at the port")
def nobody(world):
    began = time.monotonic()
    address = world.listen, support.free_port()
    world.client(address, *ECHO, handshake=1000).finish("ended handshake 0", "failed ended")
    assert 0.8 < time.monotonic() - began < 4, "the time until the end"
