"""Scenarios that other HTTP/3 implementations run against the server, directly and through the relay.

aioquic and .NET check the server's certificate for peer.test against the root of the run, and the browser
compares its key; all clients check the content of every response. The scenarios are functions with the same names
in client.py, peer.cs and browser.mjs.
"""
import functools, os, pathlib, shutil
import support
from support import FAULTS, case, linux_path, run_client

HERE = pathlib.Path(__file__).resolve().parent
AIOQUIC, DOTNET, BROWSER = "aioquic", ".NET", "browser"


@functools.cache
def browser():
    """The program of Microsoft Edge or another browser with Chromium, from PEER_BROWSER or the usual places."""
    folders = [os.environ.get(name, "") for name in ("ProgramFiles(x86)", "ProgramFiles")]
    known = [pathlib.Path(folder, *words) for words in (("Microsoft", "Edge", "Application", "msedge.exe"), ("Google", "Chrome", "Application", "chrome.exe")) for folder in folders]
    found = os.environ.get("PEER_BROWSER") or next((path for path in known if path.exists()), None)
    assert found, "no browser was found; PEER_BROWSER can name one"
    return found


def start(world, peer, address, *scenarios):
    """Runs a client program to its end. A scenario is its name and its numbers; the browser takes several."""
    if peer == BROWSER:
        # The start of a browser takes longer than most scenarios.
        words = [":".join(map(str, scenario)) for scenario in scenarios]
        run_client([shutil.which("node"), HERE / "browser.mjs"], *address, world.identity.fingerprint(), browser(), support.OUTPUT, *words, timeout=190)
        return
    command, root = HERE / "client.py", linux_path(world.identity.root)
    if peer == DOTNET:
        command, root = support.dotnet(HERE / "peer.cs"), world.identity.root
    for scenario in scenarios:
        run_client(command, *address, root, *scenario)


# The scenarios and their numbers.
SCENARIOS = {
    "every request": ("requests",),
    "100 requests one after another": ("sequential", 100),
    "50 concurrent requests": ("concurrent", 50, 30_000),
    "10 MiB in each direction": ("both", 10 << 20),
    "an upload that stops in the middle": ("stalled", 300_000),
    "requests that are given up": ("cancelled",),
}


def client_case(peer, name, **options):
    """A case for one client. .NET needs a certificate that the root itself has signed, and a browser needs time."""
    return case(f"{peer}: {name}", **{"identity": "direct" if peer == DOTNET else "p256", "linux": peer == AIOQUIC,
                                      "seconds": 200 if peer == BROWSER else 90, **options})


def scenario_case(peer, name, *scenarios, **options):
    @client_case(peer, name, **options)
    def action(world):
        with world.route(peer == AIOQUIC) as (address, _):
            start(world, peer, address, *scenarios)
        if ("cancelled",) in scenarios:
            world.server.wait("cancelled", "/slow/1001/20", 0x10C)
            if peer != BROWSER:
                # Chromium ends a stream of content that is given up as if it were complete.
                world.server.wait("cancelled", "/sha256", 0x10C)


def shutdown_case(peer):
    @client_case(peer, "a shutdown while a response is open")
    def action(world):
        with world.route(peer == AIOQUIC) as (address, _):
            start(world, peer, address, ("shutdown",))
        world.over = True


def fault_case(peer, name, size, faults):
    @client_case(peer, name, cost=3)
    def action(world):
        with world.route(peer == AIOQUIC, faults) as (address, relay):
            start(world, peer, address, ("both", size))
        relay.check()


for peer in (AIOQUIC, DOTNET):
    for name, scenario in SCENARIOS.items():
        scenario_case(peer, name, scenario)
    for name, (size, faults) in FAULTS.items():
        fault_case(peer, name, size, faults)
scenario_case(BROWSER, "all scenarios on one connection", *SCENARIOS.values(), cost=4)
for peer in (AIOQUIC, DOTNET, BROWSER):
    shutdown_case(peer)
fault_case(BROWSER, "10 percent loss", *FAULTS["10 percent loss"])
