"""The client behind the relay of ../quic-server, which loses, delays, repeats, reorders and damages datagrams."""
import time
from contracts import hashed
from h3 import NO_ERROR
from stage import over, whole
from support import case, pattern

SEEDS = range(1, 6)
FAULTS = {"5 percent loss": dict(loss=0.05), "20 percent loss": dict(loss=0.2),
          "reordering, duplicates and damage": dict(reorder=0.1, hold=5, duplicate=0.1, corrupt=0.03)}
PATIENT = dict(handshake=30_000, budget=60_000, seconds=100)


def register(peer):
    """Registers the cases for one server."""

    def faulty(name, settings, *steps, expected, cost=3, server_options=None, meanwhile=lambda client, relay: None, optional=(), ignore=(), **options):
        def action(world):
            server = world.server(peer.program(), **{"seconds": 120, **(server_options or {})})
            with world.route(server, settings) as (address, relay):
                client = world.client(address, *steps, **{**PATIENT, **options})
                meanwhile(client, relay)
                client.finish("connected 1", *expected, "done", timeout=110, optional=optional, ignore=ignore)
                relay.check()
        case(f"relay: {peer.name}, {name}", linux=True, identity="direct" if peer.is_dotnet else "p256", cost=cost)(action)

    upload = 1_000_000
    for name, settings in FAULTS.items():
        for seed in SEEDS:
            faulty(f"{name}, sequence {seed}", {**settings, "seed": seed}, *["get /bytes/3000"] * 50, f"post /sha256 {upload}", "wait",
                   expected=[*(line for at in range(50) for line in whole(at + 1, pattern(3000))), *whole(51, hashed(pattern(upload)))])

    large = 5_000_000
    faulty("a long way", dict(delay=100, jitter=10), f"get /bytes/{large}", "wait", expected=whole(1, pattern(large)))

    # Every request has to wait for its turn for longer than the time limit, but the line is never quiet.
    line, count, size = dict(rate=200_000, queue=50_000), 100, 20_000
    narrow, uploads, part = dict(rate=30_000, queue=10_000), 50, 10_000
    strict = dict(stall=2000) if peer.is_own else None
    faulty("many responses over a slow line", line, *[f"get /bytes/{size}"] * count, "wait", stall=2000, server_options=strict,
           expected=[item for at in range(count) for item in whole(at + 1, pattern(size))])
    faulty("much content over a slow line", narrow, *[f"post /sha256 {part}"] * uploads, "wait", stall=2000, server_options=strict,
           expected=[item for at in range(uploads) for item in whole(at + 1, hashed(pattern(part)))])
    # Acknowledgments leave only when the program calls the library, so a response can wait for long until its next part comes.
    faulty("a program that works for long after every event", dict(rate=4_000_000, queue=60_000), *["get /bytes/250000"] * 40, "wait", stall=600, busy=100,
           server_options=strict, expected=[item for at in range(40) for item in whole(at + 1, pattern(250_000))])

    def interrupted(seconds):
        def meanwhile(client, relay):
            client.wait("note", "begun", timeout=60)
            assert relay.tell("blackhole on") == "ok"
            time.sleep(seconds)
            assert relay.tell("blackhole off") == "ok"
        return meanwhile

    # The rate keeps the transfers going until the fault comes.
    slow = dict(rate=1_500_000, queue=60_000)
    both = (f"get /bytes/{large}", f"post /sha256 {large}", "arrived 1 200000", "note begun", "wait")
    results = ["note begun", *whole(1, pattern(large)), *whole(2, hashed(pattern(large)))]
    faulty("no connection for 5 s", slow, *both, expected=results, meanwhile=interrupted(5))

    def moved(client, relay):
        client.wait("note", "begun", timeout=60)
        assert relay.tell("rebind") == "ok"

    faulty("another address of the client", slow, *both, expected=results, meanwhile=moved)
    faulty("no connection for longer than the idle timeout", slow, f"get /bytes/{large}", "arrived 1 200000", "note begun", "wait", "end", idle=2000,
           server_options=dict(seconds=20), meanwhile=interrupted(5), ignore=("part",),
           expected=["note begun", "reply 1 200", "cancelled 1 disconnected", over("idle", 0)])

    bursts = dict(burst=0.03, length=200)
    ended = tuple(over(f"{side}-application", NO_ERROR) for side in ("local", "peer"))
    # Kestrel rejects the requests that it has not begun when the GOAWAY of the client arrives, and a lost one can arrive after it.
    # It can also answer with a GOAWAY and end the connection first; when its last packets are lost, only the time ends it here.
    begun = [f"reply {at}" for at in range(1, 23)] if peer.is_dotnet else ["reply 1"]
    path, answer = ("/echo", pattern(upload)) if peer.is_dotnet else ("/sha256", hashed(pattern(upload)))
    for seed in SEEDS:
        faulty(f"bursts of losses while the client shuts down, sequence {seed}", {**bursts, "seed": seed}, "get /slow/10/50", f"post {path} {upload}",
               *["get /bytes/3000"] * 20, *begun, "shutdown 60000", "get /bytes/1", "end", optional=["goaway"] if peer.is_dotnet else [], expected=[
                   *whole(1, pattern(1000)), *whole(2, answer), *(line for at in range(3, 23) for line in whole(at, pattern(3000))),
                   "refused 23 leaving", (*ended, over("idle", 0)) if peer.is_dotnet else over("local-application", NO_ERROR)])
        if not peer.is_dotnet:
            # The server can end the connection before the client does; when all of its last packets are lost, only the time ends it here.
            # aioquic closes without waiting for the acknowledgment of its last response.
            last = whole(23, b"shutdown\n")
            faulty(f"bursts of losses while the server shuts down, sequence {seed}", {**bursts, "seed": seed}, "get /slow/10/50", f"post /sha256 {upload}",
                   *["get /bytes/3000"] * 20, "reply 1", "get /shutdown", "leaving", "wait", "end", idle=8000, server_options=dict(drain=60_000),
                   optional=[] if peer.is_own else [*last, "cancelled 23 disconnected"], expected=[
                       *whole(1, pattern(1000)), *whole(2, hashed(pattern(upload))), *(line for at in range(3, 23) for line in whole(at, pattern(3000))),
                       *(last if peer.is_own else []), "goaway", (*ended, over("idle", 0))])
