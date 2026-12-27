"""Cases for the number of packets that one key may protect (RFC 9001 6.6).

AES-128-GCM allows 2^23 packets, which no case can send. So these cases need a client whose library allows 100:
copy the folder `stdlib`, let `confidentialityLimit` in `std/net/quic/protector.slg` of the copy give 100, build
`peer.slg` with it (`--stdlib COPY` of the self-hosted compiler) and name the program with `--limited`.
"""
import wire
from support import case, pattern
from wire import APPLICATION
from world import digest

LIMIT, REACHED = 100, 15


def packets(server):
    """How many different 1-RTT packets of the client have arrived."""
    return sum(high - low + 1 for low, high in server.spaces[APPLICATION].received)


def ask(server, count):
    """Asks the client for so many packets, as long as it answers."""
    for _ in range(count):
        server.send(APPLICATION, wire.PING, repeat=False)
        server.rest(0.002)
        if server.closes:
            break


def register(program):
    """Registers the cases with this client program."""

    @case("limited: the client updates its keys in time")
    def updates(world):
        world.program = program
        server = world.scripted()
        # Small requests, because more than 100 packets must not be on their way.
        data, count = pattern(20_000), 30
        client = world.connected(server, *["request 20000 echo", "wait"] * count, "close 7", update=50)
        for at in range(count):
            assert server.serve(4 * at) == data, "the server received other data"
        client.finish("connected 1", *[f"stream {at + 1} {digest(data)}" for at in range(count)], "done")
        assert server.updates >= 4 and packets(server) <= LIMIT * (server.updates + 1), f"{packets(server)} packets and {server.updates} key updates"

    def without_update(name, is_confirmed):
        @case(f"limited: {name}")
        def action(world):
            """The next key needs an acknowledgement and a confirmed handshake (RFC 9001 6.1), so only the end is left."""
            world.program = program
            server = world.scripted()
            client = world.client(server.address, "end")
            server.begin()
            server.completing = server.acknowledging = False
            server.respond()
            client.wait("connected", 1)
            if is_confirmed:
                server.send(APPLICATION, wire.HANDSHAKE_DONE, repeat=False)
            ask(server, 600)
            server.wait(lambda: server.closes)
            assert server.closes and server.closes[0][:2] == ("transport", REACHED), f"{packets(server)} packets, {server.closes}"
            client.finish("connected 1", f"ended local-transport {REACHED}", "done")
            assert packets(server) <= LIMIT and not server.updates, f"{packets(server)} packets, {server.updates} key updates"

    without_update("no packet under the key was acknowledged", True)
    without_update("the handshake was never confirmed", False)
