"""Measurements without a limit: `run.py CLIENT --server SERVER --speed`. Each line is one run of the client."""
import support
from stage import Stage, Stopwatch

# The name, the steps of the client, and the amount with its unit.
SIZE, COUNT = 200_000_000, 20_000
WORK = (("a download", [f"get /bytes/{SIZE}", "wait"], SIZE / 1e6, "MB"),
        ("an upload", [f"post /sha256 {SIZE}", "wait"], SIZE / 1e6, "MB"),
        ("requests one after another", ["many 5000 1 /bytes/100"], 5000, "requests"),
        ("requests, 50 at once", [f"many {COUNT} 50 /bytes/100"], COUNT, "requests"))


def measure(world, program, steps):
    """The seconds from the handshake to the end, and the peak memory of the client."""
    server = world.server(program, seconds=600)
    with world.route(server) as (address, _):
        client = world.client(address, *steps, seconds=600)
        client.wait("connected", 1, timeout=20)
        watch = Stopwatch()
        assert client.lines.wait_end(600), f"the client did not end: {client.report()}"
        seconds = watch.seconds
        assert client.said()[-1:] == ["done"] and not any(line.startswith(("cancelled", "refused", "stopped")) for line in client.said()), client.report()
        client.process.wait(10)
        return seconds, client.peak()


def run(clients, servers):
    """`clients` and `servers` map names to programs. One run at a time."""
    support.linux_address(), support.windows_address(), support.forker()
    for title, steps, amount, unit in WORK:
        for server, program in servers.items():
            for name, client in clients.items():
                results = []
                Stage(client, {}).run(lambda world: results.append(measure(world, program, steps)))
                seconds, peak = results[0]
                print(f"{title}, {name} with {server}: {amount / seconds:.0f} {unit}/s, {seconds:.1f} s, {peak >> 20} MiB", flush=True)
