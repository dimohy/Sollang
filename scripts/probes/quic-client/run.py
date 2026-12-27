"""Runs a QUIC client program that follows README.md against other servers and a scripted one. `run.py --help` shows the options."""
import argparse, pathlib, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
SERVERS = pathlib.Path(__file__).resolve().parent.parent / "quic-server"
sys.path.append(str(SERVERS))
import support
import servers
import behaviour, limits, violations  # They register their cases.
from support import CASES, Program
from world import World


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", nargs="?", help="the client program: a Windows executable or a Linux one, which runs in WSL")
    parser.add_argument("--server", action="append", default=[], metavar="PATH",
                        help="a Sollang server program of quic-server that the client has to work with; can be repeated")
    parser.add_argument("--limited", metavar="PATH", help="a client program whose library has the limit of limits.py, for the cases of that file")
    parser.add_argument("--only", action="append", help="run the cases whose name contains this text; can be repeated")
    parser.add_argument("--without", action="append", default=[], metavar="GROUP",
                        help="leave out the cases whose name begins with this word; can be repeated")
    parser.add_argument("--list", action="store_true", help="show the names of the cases")
    parser.add_argument("--workers", type=int, default=6, help="cases at the same time")
    parser.add_argument("--verbose", action="store_true", help="show the peak memory of the client, and where an error was found")
    options = parser.parse_args()
    # The socket of reference.py has the receive buffer that Linux gives by default, 212,992 octets.
    servers.register(servers.Peer("aioquic", lambda: Program(SERVERS / "reference.py", True), refusal=40, overflows=True))
    servers.register(servers.Peer(".NET", lambda: Program(support.dotnet(SERVERS / "msquic.cs"), False, dotnet=True), version_2=False, options=False))
    for at, path in enumerate(options.server, 1):
        servers.register(servers.Peer(f"Sollang {at}", lambda path=path: Program.of(path), catches_up=True))
    if options.limited:
        limits.register(Program.of(options.limited))
    if unknown := set(options.without) - {item.name.split(":")[0] for item in CASES}:
        parser.error(f"no case belongs to {', '.join(sorted(unknown))}")
    chosen = [item for item in CASES if (not options.only or any(text in item.name for text in options.only))
              and item.name.split(":")[0] not in options.without]
    if options.list:
        print("\n".join(item.name for item in chosen))
        return
    if not options.client:
        parser.error("name a client program")
    program, began = Program.of(options.client), time.perf_counter()
    if program.linux or any(item.options.get("linux") for item in chosen):
        # What all cases share is looked up once; the start of the forker can take longer than a server waits.
        support.linux_address(), support.windows_address(), support.forker()
    # The slowest cases first, so that none of them runs alone at the end.
    chosen.sort(key=lambda item: -item.options.get("cost", 0))
    with ThreadPoolExecutor(options.workers) as pool:
        results = list(pool.map(lambda item: support.attempt(World, program, item, None, options.verbose), chosen))
    print(f"{sum(results)}/{len(results)} passed in {time.perf_counter() - began:.0f} s")
    sys.exit(0 if results and all(results) else 1)


if __name__ == "__main__":
    main()
