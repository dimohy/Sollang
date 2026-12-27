"""Runs an HTTP/3 client program that follows README.md against other servers and a scripted one. `run.py --help` shows the options."""
import argparse, fnmatch, pathlib, sys, time
from concurrent.futures import ThreadPoolExecutor
sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
sys.path += [str(HERE.parent / name) for name in ("quic-client", "quic-server", "http3-server")]
import support
import behaviour, contracts, endings, faults, limits, speed, violations
from contracts import Peer
from stage import Reference, Stage
from support import CASES, Program

SERVERS = HERE.parent / "http3-server"
REFERENCES = {"aioquic": lambda: Reference(HERE / "reference.py"), "strict": lambda: Reference(HERE / "reference.py", layer=1)}
# What both layers get from aioquic's QUIC, and what they cannot do.
TRANSPORT = {
    "does not know a stateless reset; the connection ends by its idle timeout (RFC 9000 10.3.1)": ["end: a stateless reset"],
    "keeps the connection ID after Version Negotiation, which is permitted, but which the scripted server cannot tell from a repetition":
        ["connect: Version Negotiation"]}
# The cases that a reference fails and why. A reference that passes one of them fails here, so that the list stays true.
DIFFERENCES = {"strict": TRANSPORT, "aioquic": {
    **TRANSPORT,
    # Not demanded by an RFC
    "offers a dynamic table and blocked streams, and sends MAX_PUSH_ID, which is permitted": ["request: the settings and the streams of the client"],
    "has no way to mark secret fields; RFC 9204 7.1.3 only advises to do it": ["request: secrets are never indexed"],
    "has no limit for the size of field sections, the number of fields and interim responses (RFC 9114 4.2.2 and 10.5.1 permit limits)": [
        "limits: a head of 65,537 octets", "limits: * above the *", "limits: * than the chosen *", "limits: a head that grows when it is decoded",
        "limits: 2,049 fields", "limits: a length of 2^40 for the head", "limits: 33 interim responses", "limits: an interim response that none may be",
        "limits: interim heads of 65,537 octets together", "limits: interim heads that wait for the program"],
    # RFC 9114
    "closes the connection for a malformed response instead of ending its stream (4.1.2 and 8)": [
        "head: no :status", "head: a second :status", "head: :status after a field", "head: the pseudo field *", "head: the name '?*'",
        "head: the status ' 200'", "head: the status '200 '", "head: the field transfer-encoding: chunked", "head: the value *",
        "head: the content-length '5, 6'", "head: the content-length '-1'", "head: the content-length ''", "head: the content-length '5;'",
        "head: the content-length '0x5'", "message: a pseudo field in trailers", "message: a capital letter in trailers", "message: less content *"],
    "accepts any :status (4.3.2, 4.5 and RFC 9110 15)": [
        "head: the status '99'", "head: the status '1000'", "head: the status '20'", "head: the status '2x0'", "head: the status '101'",
        "head: the status ''", "head: the status '+200'", "head: the status '0200'", "message: a wrong response while the content is under way"],
    "cannot encode a field line of 4,096 octets or more, although only the limit of the server counts (4.2.2)": [
        "*: many and long fields, their order and their octets"],
    "accepts fields for the connection (4.2)": [
        "head: the field connection: close", "head: the field transfer-encoding: trailers", "head: the field keep-alive: timeout=5",
        "head: the field upgrade: websocket", "head: the field proxy-connection: close", "head: the field te: trailers", "message: a wrong interim head",
        "message: the field connection in trailers"],
    "accepts +1, 2^64 and two different values as the length (4.1.2 and RFC 9110 8.6)": [
        "head: the content-length '+1'", "head: the content-length '18446744073709551616'", "head: two different lengths"],
    "refuses a length that comes twice with the same value in one line, which RFC 9110 8.6 leaves to the recipient": ["accepted: a declared length that comes twice"],
    "compares the length only at the end of the stream, and knows no response without content (4.1.2, RFC 9110 6.4.1)": [
        "message: more content than declared, *", "message: content for HEAD", "message: content with the status *"],
    "refuses a length without content for HEAD and the status 304 (4.1.2, RFC 9110 8.6)": ["accepted: a declared length without content", "*: HEAD"],
    "takes the end of the stream as the end of the response, even without a head (4.1.2)": ["message: the end *"],
    "ignores the end inside a frame (7.1)": ["stream: the end inside *"],
    "accepts the frame types of HTTP/2 except 2 in responses, and all of them on the control stream (7.2.8)": [
        "stream: the type [!2] of HTTP/2 in a response", "control: the type * of HTTP/2 on the control stream"],
    "ignores CANCEL_PUSH (7.2.3)": ["control: CANCEL_PUSH for a push that cannot exist"],
    "announces 8 pushes, but has no way to refuse them, so that a push is no error (4.6)": ["control: a push stream", "stream: PUSH_PROMISE *"],
    "does not check the size of control frames before their content has arrived (10.5)": ["control: GOAWAY with the length of a gigabyte"],
    "stumbles over a setting without a value (7.1)": ["control: a setting without a value", "control: a setting with half a value"],
    "does not notice the reset of a critical stream and the end of the QPACK streams (6.2.1, RFC 9204 4.2)": [
        "control: the reset of the *", "control: the end of the encoder stream", "control: the end of the decoder stream",
        "control: STOP_SENDING for the control stream of the client"],
    "accepts trailers in a tunnel and applies content-length to it (4.4, RFC 9110 9.3.6)": [
        "tunnel: HEADERS after the response", "tunnel: content-length does not count"],
    "takes any number of elements without effect (10.5)": ["limits: 5,000 *", "limits: 3,000 settings"],
    "keeps a whole frame of an unknown type in memory and copies it for every packet (9 and 10.5)": ["limits: an unknown frame of 20 MB"],
    "tells nothing of what has arrived together with an error of the connection": [
        "complete: a response and an error of QUIC in one datagram", "goaway: something wrong behind it"],
    # RFC 9204, 9000
    "cannot decode a field section without a line (RFC 9204 4.5)": ["head: nothing at all", "head: the name ''", "accepted: empty frames and trailers without a field"],
    "waits for the dynamic table that it has offered (RFC 9204 2.1.2), so that some errors are none": [
        "control: a capacity above the limit on the encoder stream", "control: an insertion on the encoder stream",
        "control: an insertion with a static name on the encoder stream", "section: a required insert count of 1"],
    "answers STOP_SENDING with the code 0 instead of the same one (RFC 9000 3.5)": ["complete: the code after a stop"],
    "takes a response to a request that has not left": ["stream: a response to a request that has not left"]}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", nargs="?", help="the client program: a Windows executable or a Linux one, which runs in WSL")
    parser.add_argument("--reference", choices=sorted(REFERENCES), help="test a reference client instead")
    parser.add_argument("--server", action="append", default=[], metavar="PATH",
                        help="a Sollang server program of http3-server that the client has to work with; can be repeated")
    parser.add_argument("--only", action="append", help="run the cases whose name contains this text; can be repeated")
    parser.add_argument("--without", action="append", default=[], metavar="GROUP",
                        help="leave out the cases whose name begins with this word; can be repeated")
    parser.add_argument("--list", action="store_true", help="show the names of the cases")
    parser.add_argument("--speed", action="store_true", help="only measure, with the Sollang servers")
    parser.add_argument("--workers", type=int, default=6, help="cases at the same time")
    parser.add_argument("--verbose", action="store_true", help="show the peak memory of the client, and where an error was found")
    options = parser.parse_args()
    peers = [Peer("aioquic", lambda: Program(HERE / "trailers.py", True)),
             Peer("kestrel", lambda: Program(support.dotnet(SERVERS / "kestrel.cs"), False, dotnet=True),
                  lambda: Program(support.dotnet(HERE / "trailers.cs"), False, dotnet=True), is_dotnet=True),
             *(Peer(f"Sollang {at}", lambda path=path: Program.of(path), is_own=True) for at, path in enumerate(options.server, 1))]
    for peer in peers:
        contracts.register(peer)
        faults.register(peer)
    if unknown := set(options.without) - {item.name.split(":")[0] for item in CASES}:
        parser.error(f"no case belongs to {', '.join(sorted(unknown))}")
    chosen = [item for item in CASES if (not options.only or any(text in item.name for text in options.only))
              and item.name.split(":")[0] not in options.without]
    if options.list:
        print("\n".join(item.name for item in chosen))
        return
    if bool(options.client) == bool(options.reference):
        parser.error("name either a client program or a reference")
    program = REFERENCES[options.reference]() if options.reference else Program.of(options.client)
    if options.speed:
        # aioquic as a client shows what this machine and this relay permit.
        speed.run({"the client": program} | ({} if options.reference else {"aioquic": REFERENCES["strict"]()}), {peer.name: peer.program() for peer in peers if peer.is_own})
        return
    known = {}
    for reason, names in DIFFERENCES.get(options.reference, {}).items():
        for name in names:
            affected = [item.name for item in CASES if fnmatch.fnmatchcase(item.name, name)]
            assert affected and not known.keys() & affected, f"the list of differences is wrong at {name!r}"
            known |= dict.fromkeys(affected, reason)
    began = time.perf_counter()
    if program.linux or any(item.options.get("linux") for item in chosen):
        # What all cases share is looked up once; the start of the forker can take longer than a server waits.
        support.linux_address(), support.windows_address(), support.forker()
    # The slowest cases first, so that none of them runs alone at the end.
    chosen.sort(key=lambda item: -item.options.get("cost", 0))
    with ThreadPoolExecutor(options.workers) as pool:
        results = list(pool.map(lambda item: support.attempt(Stage, program, item, known.get(item.name), options.verbose), chosen))
    print(f"{sum(results)}/{len(results)} passed in {time.perf_counter() - began:.0f} s")
    sys.exit(0 if results and all(results) else 1)


if __name__ == "__main__":
    main()
