"""Runs the HTTP/2 probe against scripted peers and independent implementations.

usage: run.py <probe executable> [other probe executable] [--workers N] [--only TEXT] [--list]

The probe is peer.slg, which is a server or a client. The scripted peers use the
Python packages h2 and hpack. The other implementations are python-h2, .NET, Node.js
and curl; the cases of one that is missing are skipped with a line that says so.
A second executable is the other side of the cases with two probes.
"""
import argparse, pathlib, sys, traceback

parser = argparse.ArgumentParser()
parser.add_argument("probe")
parser.add_argument("other", nargs="?")
parser.add_argument("--workers", type=int, default=6)
parser.add_argument("--only", default="")
parser.add_argument("--list", action="store_true")
arguments = parser.parse_args()

sys.dont_write_bytecode = True
import support

support.PROGRAM[:] = [pathlib.Path(arguments.probe).resolve(strict=True), pathlib.Path(arguments.other or arguments.probe).resolve(strict=True)]
import clients, pairs, servers

CASES = servers.CASES | clients.CASES | pairs.CASES


def guarded(label, test):
    def run():
        try:
            test()
        except support.Skip as reason:
            sys.stdout.write(f"SKIP {label}: {reason}\n")
        except Exception as error:
            place = traceback.extract_tb(error.__traceback__)[-1]
            lines = support.peer.CURRENT.server.finish(1) if support.peer.CURRENT.server else []
            chain = " < ".join(f"{pathlib.Path(item.filename).name}:{item.lineno}" for item in reversed(traceback.extract_tb(error.__traceback__)[1:]))
            return label, False, f"{type(error).__name__}: {str(error)[:600]} at {chain} probe: {lines[:12]}"
        return label, True, ""
    return run


chosen = {label: test for label, test in CASES.items() if arguments.only in label}
if arguments.list:
    print("\n".join(chosen))
    sys.exit()
support.peer.run([guarded(label, test) for label, test in chosen.items()], arguments.workers)
