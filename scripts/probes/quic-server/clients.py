"""Scenarios that other QUIC implementations run against the server, directly and through the relay.

Every client checks the server's certificate for peer.test against the root of the run and the content of
every answer. The scenarios are functions with the same names in client.py, peer.cs and libssl.py.
"""
import subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
import support
from support import FAULTS, HERE, case, linux_path, run_client

AIOQUIC, DOTNET, OPENSSL = "aioquic", ".NET", "OpenSSL"
EVERY = (AIOQUIC, DOTNET, OPENSSL)
VERSION_2, UNKNOWN_VERSION = "0x6b3343cf", "0x1a2a3a4a"


def start(world, peer, address, scenario, *numbers, timeout=100, **options):
    """Runs a client program to its end; returns its lines."""
    root, command = world.identity.root, HERE / "client.py"
    if peer == AIOQUIC:
        root = linux_path(root)
    elif peer == DOTNET:
        command = support.dotnet(HERE / "peer.cs")
    else:
        command = [sys.executable, "-B", str(HERE / "libssl.py")]
    return run_client(command, *address, root, scenario, *numbers, timeout=timeout, **options)


def run(world, peer, scenario, *numbers, end=("peer-application", 7), version=None, **options):
    """Runs one client without faults and checks what the server reports about its connection."""
    with world.route(peer == AIOQUIC) as (address, _):
        lines = start(world, peer, address, scenario, *numbers, **options)
    world.count += 1
    found = world.server.wait("connected", world.count)
    assert version in (None, *found), f"version {found[0]} instead of {version}"
    for line in lines:
        # A stream of the client in one direction; its digest is what the server has to report.
        assert world.server.wait("received", world.count) == line.split()[1:], f"the server has not received what the client {line}"
    if end:
        assert world.server.wait("closed", world.count) == [end[0], str(end[1])], f"the server printed another end than {end}"


# The clients that can run a scenario, its name in the programs, its numbers and the options of the server.
SCENARIOS = {
    "one stream": (EVERY, "echo", (), {}),
    # OpenSSL gives 786,432 octets of credit for the whole connection, and libssl.py reads one stream after another.
    "16 concurrent streams": (EVERY, "concurrent", (16, 40_000), {}),
    "200 concurrent streams": (EVERY, "concurrent", (200, 3000), dict(bidi=200, cost=2)),
    "500 sequential streams": (EVERY, "sequential", (500,), dict(cost=2)),
    "20 MiB in each direction": (EVERY, "both", (20 << 20,), dict(cost=5)),
    "streams in one direction": (EVERY, "one_way", (100, 5000), {}),
    "resets and stops": (EVERY, "codes", (), {}),
    "a silence of 2 s": (EVERY, "pause", (2000,), {}),
    "an answer that is not read": ((DOTNET, OPENSSL), "unread", (), dict(cost=4)),
    "key updates of the client": ((AIOQUIC, OPENSSL), "updates", (5,), dict(cost=2)),
    "key updates of the server": (EVERY, "both", (2 << 20,), dict(update=100, cost=1)),
    "Retry": (EVERY, "echo", (), dict(retry=1)),
    "a large certificate chain": (EVERY, "echo", (), dict(identity="large")),
    # Windows has no Ed25519 in its TLS.
    "an Ed25519 certificate": ((AIOQUIC, OPENSSL), "echo", (), dict(identity="ed25519")),
}


def client_case(peer, name, **options):
    """A case for one client. .NET needs a certificate that the root itself has signed."""
    return case(f"{peer}: {name}", **{"identity": "direct" if peer == DOTNET else "p256", "linux": peer == AIOQUIC, **options})


def scenario_case(peer, name, scenario, numbers, options):
    @client_case(peer, name, **options)
    def action(world):
        run(world, peer, scenario, *numbers)


for name, (peers, scenario, numbers, options) in SCENARIOS.items():
    for peer in peers:
        scenario_case(peer, name, scenario, numbers, options)


@client_case(OPENSSL, "an upload to a busy server with a small window", busy=5, streamwindow=65_536, cost=2)
def awake(world):
    """A writer of OpenSSL can miss the credit that arrives while it goes to sleep. The next datagram wakes it up, so
    the server must not stay silent until the idle timeout. The way through the relay makes this happen nearly each time."""
    with world.route(False, {}) as (address, _):
        for _ in range(3):
            start(world, OPENSSL, address, "upload", 3_000_000, timeout=9)
            world.count += 1
            assert world.server.wait("closed", world.count) == ["peer-application", "7"], "the end of the connection"


def close_case(peer):
    @client_case(peer, "the server closes the connection")
    def action(world):
        run(world, peer, "closed", 4242, end=("local-application", 4242))


for peer in EVERY:
    close_case(peer)


@client_case(AIOQUIC, "version 2 and its key updates")
def version_2(world):
    run(world, AIOQUIC, "echo", versions=VERSION_2, version="2")
    run(world, AIOQUIC, "updates", 3, versions=VERSION_2, version="2")


@client_case(AIOQUIC, "version 2 with Retry", retry=1)
def version_2_retry(world):
    run(world, AIOQUIC, "echo", versions=VERSION_2, version="2")


@client_case(AIOQUIC, "version negotiation")
def version_negotiation(world):
    run(world, AIOQUIC, "echo", versions=f"{UNKNOWN_VERSION},1", version="1")
    run(world, AIOQUIC, "echo", versions=f"{UNKNOWN_VERSION},{VERSION_2}", version="2")


@client_case(AIOQUIC, "connection IDs of 20 octets")
def long_identifiers(world):
    # .NET uses IDs without octets. aioquic takes the length for the server's first ID too, so less than 8 is wrong.
    run(world, AIOQUIC, "sequential", 20, id=20)


@client_case(OPENSSL, "openssl s_client -quic")
def openssl_program(world):
    # Its input must not be a pipe: then it would end with an error before the handshake is over.
    host = ":".join(map(str, world.server.address))
    command = [support.OPENSSL, "s_client", "-quic", "-alpn", "echo", "-connect", host, "-CAfile", world.identity.root, "-brief",
               "-verify_return_error", "-servername", "peer.test", "-verify_hostname", "peer.test"]
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0 and "Verification: OK" in result.stdout + result.stderr, result.stderr[-500:]
    world.count += 1
    world.server.wait("connected", world.count)


@case("all clients at the same time on one server", identity="direct", linux=True, cost=4)
def everyone(world):
    jobs = [(peer, "both", 2 << 20) for peer in EVERY] + [(peer, "sequential", 100) for peer in EVERY]
    with ThreadPoolExecutor(len(jobs)) as pool:
        def work(job):
            with world.route(job[0] == AIOQUIC) as (address, _):
                start(world, job[0], address, *job[1:])
        list(pool.map(work, jobs))
    world.count += len(jobs)
    assert [world.server.wait("closed", at + 1) for at in range(len(jobs))] == [["peer-application", "7"]] * len(jobs)


def fault_case(peer, name, size, faults):
    @client_case(peer, name, cost=3)
    def action(world):
        with world.route(peer == AIOQUIC, faults) as (address, relay):
            start(world, peer, address, "both", size)
        relay.check()
        world.count += 1
        world.server.wait("connected", world.count)


for name, (size, faults) in FAULTS.items():
    for peer in (AIOQUIC, DOTNET):
        fault_case(peer, name, size, faults)
fault_case(OPENSSL, "10 percent loss", *FAULTS["10 percent loss"])


def handshake_case(peer, count):
    @client_case(peer, f"{count} handshakes with 20 percent loss", identity="large", cost=3)
    def action(world):
        with ThreadPoolExecutor(5) as pool:
            def work(seed):
                with world.route(peer == AIOQUIC, dict(loss=0.2, seed=seed)) as (address, _):
                    start(world, peer, address, "echo")
            list(pool.map(work, range(count)))
        # A lost reset of a client that has given up would count too, so only the last one is certain.
        world.count = len([line for line in world.server.lines.items if line.startswith("connected")])
        assert world.count >= count, f"{world.count} connections"


handshake_case(AIOQUIC, 20)
handshake_case(DOTNET, 5)


def moving_case(peer, name, commands, scenario, *numbers, **faults):
    """`commands` lists what the relay is told and the seconds before that. The client sends PING frames, because
    the server cannot learn a new address from a client that waits in silence."""
    @client_case(peer, name, cost=4)
    def action(world):
        with world.route(peer == AIOQUIC, faults) as (address, relay), ThreadPoolExecutor(1) as pool:
            result = pool.submit(start, world, peer, address, scenario, *numbers, keep=100)
            world.server.wait("connected", 1, timeout=30)
            for seconds, command in commands:
                time.sleep(seconds)
                assert not result.done(), f"the client ended too early: {result.exception()}"
                assert relay.tell(command) == "ok"
            result.result()
        world.count += 1


for peer in (AIOQUIC, DOTNET):
    moving_case(peer, "nothing arrives for 1.5 s", [(0.5, "blackhole on"), (1.5, "blackhole off")], "both", 6 << 20, rate=3_000_000)
    moving_case(peer, "the address changes during a transfer", [(0.5, "rebind"), (0.5, "rebind"), (0.5, "rebind")], "both", 6 << 20, rate=3_000_000)
    moving_case(peer, "the address changes in silence", [(1, "rebind")], "pause", 2000)
