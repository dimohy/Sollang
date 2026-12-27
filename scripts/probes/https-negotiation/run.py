"""Runs the server of both HTTP versions against scripted peers and independent clients.

usage: run.py <server executable> [HTTPS client] [HTTP/2 peer] [--workers N] [--only TEXT] [--list]

The executables are server.slg, ../https-client/client.slg and ../http2-peer/peer.slg.
The scripted peers use the Python package hpack. The independent clients are curl, .NET,
Node.js and a browser with Chromium; the cases of one that is missing are skipped with a
line that says so. See README.md.
"""
import argparse, base64, functools, hashlib, os, pathlib, re, socket, ssl, struct, subprocess, sys, tempfile, threading, time, traceback

parser = argparse.ArgumentParser()
parser.add_argument("server")
parser.add_argument("single", nargs="?")
parser.add_argument("multiplexed", nargs="?")
parser.add_argument("--workers", type=int, default=4)
parser.add_argument("--only", default="")
parser.add_argument("--list", action="store_true")
arguments = parser.parse_args()

sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "http2-peer"))
import pairs, support
from cryptography.hazmat.primitives import serialization
from pairs import dotnet_environment, output, tool
from support import Channel, IDENTITY, Lost, PREFACE, Skip, Wire, blocks, data, frame, pattern, peer, settings, word

EXE = str(pathlib.Path(arguments.server).resolve(strict=True))
H1, H2 = "http/1.1", "h2"
BOTH = (H2, H1)
CASES = {}


def expect(found, wanted):
    assert found == wanted, f"{found} instead of {wanted}"


def case(label):
    def add(test):
        assert label not in CASES, label
        CASES[label] = test
        return test
    return add


# ---- The program

class Server:
    """One run of server.slg. `connections` ends it by itself, `stop` in any case."""

    def __init__(self, mode=0, requires=False, wait=15000, drain=15000, connections=0, workers=4, streams=100, expected="listening"):
        self.folder = pathlib.Path(tempfile.mkdtemp(dir=peer.ROOT))
        peer.CURRENT.server = self
        IDENTITY.write(self.folder)
        for _ in range(5):
            self.port, self.stop_port = peer.free_port(), peer.free_port()
            (self.folder / "case.bin").write_bytes(struct.pack("<9I", self.port, self.stop_port, mode, requires, wait, drain, connections, workers, streams))
            self.lines, self.changed, self.ended = [], threading.Condition(), False
            self.process = subprocess.Popen([EXE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", cwd=self.folder)
            threading.Thread(target=self.follow, daemon=True).start()
            if self.wait_for(expected):
                return
            if self.lines != ["setup-error=socket"]:
                break
        raise AssertionError(self.lines)

    def follow(self):
        for line in self.process.stdout:
            with self.changed:
                self.lines.append(line.rstrip("\r\n"))
                self.changed.notify_all()
        with self.changed:
            self.ended = True
            self.changed.notify_all()

    def wait_for(self, line, count=1, timeout=15):
        with self.changed:
            self.changed.wait_for(lambda: self.lines.count(line) >= count or self.ended, timeout)
            return self.lines.count(line) >= count

    def finish(self, timeout=40):
        """What the program has printed after `listening`."""
        try:
            code = self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = "hung"
        with self.changed:
            self.changed.wait_for(lambda: self.ended, 5)
        return [line for line in self.lines if line != "listening"] + ([] if code == 0 else [f"exit={code}"])

    def stop(self):
        socket.create_connection(("127.0.0.1", self.stop_port), 5).close()
        return self.finish()

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait()

    # ---- Its clients

    def dial(self):
        plain = socket.create_connection(("127.0.0.1", self.port), 20)
        plain.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return plain

    def channel(self, protocols=(), plain=None):
        channel = Channel(plain or self.dial(), context(protocols), "peer.test")
        channel.tcp.settimeout(20)
        channel.chosen = channel.tls.selected_alpn_protocol()
        return channel

    def single(self, protocols=(H1,), **options):
        channel = self.channel(protocols, **options)
        expect(channel.chosen, H1 if protocols else None)
        return Single(channel)

    def multiplexed(self, protocols=(H2,), **options):
        channel = self.channel(protocols, **options)
        expect(channel.chosen, H2)
        return begin(channel)

    def client(self, version):
        return Single(self.channel((H1,))) if version == H1 else self.multiplexed()


def context(protocols):
    result = ssl.create_default_context(cafile=str(IDENTITY.root))
    if protocols:
        result.set_alpn_protocols(list(protocols))
    return result


class Single:
    """One HTTP/1.1 connection."""

    def __init__(self, channel):
        self.channel, self.buffer = channel, b""

    def send(self, method, target, body=None):
        length = "" if body is None else f"Content-Length: {len(body)}\r\n"
        self.channel.sendall(f"{method} {target} HTTP/1.1\r\nHost: peer.test\r\n{length}\r\n".encode() + (body or b""))

    def more(self):
        part = self.channel.recv(65536)
        assert part, f"the end after {self.buffer[:200]}"
        self.buffer += part

    def head(self):
        while b"\r\n\r\n" not in self.buffer:
            self.more()
        head, _, self.buffer = self.buffer.partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        self.fields = {name.lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
        return int(lines[0].split()[1])

    def content(self):
        size = int(self.fields["content-length"])
        while len(self.buffer) < size:
            self.more()
        body, self.buffer = self.buffer[:size], self.buffer[size:]
        return body

    def ask(self, method, target, body=None):
        self.send(method, target, body)
        return self.head(), self.content()

    def talks(self, label=b"HTTP/1.1"):
        """The connection serves several requests with content in both directions."""
        expect(self.ask("GET", "/version"), (200, label))
        expect(self.ask("POST", "/echo", pattern(70_000)), (200, pattern(70_000)))
        expect(self.ask("GET", "/bytes/100000"), (200, pattern(100_000)))
        expect(self.ask("GET", "/nothing"), (404, b""))
        return 4

    def leave(self):
        self.channel.end()
        try:
            while self.channel.recv(65536):
                pass
        except (OSError, ssl.SSLError):
            pass
        self.channel.close()


def begin(channel):
    """A scripted HTTP/2 client whose windows are wide."""
    wire = Wire(channel)
    wire.talks, wire.leave = functools.partial(talks, wire), functools.partial(leave, wire)
    wire.send(PREFACE, frame(support.SETTINGS, 0, settings(window=support.WIDE)), frame(support.WINDOW, 0, word(support.WIDE)))
    wire.wait(support.SETTINGS)
    wire.send(frame(support.SETTINGS, 0, flags=1))
    return wire


def talks(wire):
    """20 requests that are all open before the first content is complete."""
    first = max(wire.answers, default=-1) + 2
    sids = range(first, first + 40, 2)
    contents = [pattern(3_000 + 100 * at, at) for at in range(18)]
    wire.send(*(wire.request(sid, "/echo", "POST", end=False) for sid in sids[:18]))
    for start in (0, 1_500):
        wire.send(*(data(sid, content[start:start + 1_500 if start == 0 else None], start > 0) for sid, content in zip(sids, contents)))
    wire.send(wire.request(sids[18], "/version"), wire.request(sids[19], "/bytes/100000"))
    answers = wire.collect(*sids)
    expect([answer.status for answer in answers], ["200"] * 20)
    expect([bytes(answer.body) for answer in answers], contents + [b"HTTP/2", pattern(100_000)])
    return 20


def leave(wire):
    """Ends the connection as RFC 9113 6.8 and TLS want it."""
    wire.send(frame(support.GOAWAY, 0, word(0, 0)))
    wire.sock.end()
    wire.rest()
    wire.sock.close()


def hello(protocols=()):
    """The first record of a client."""
    incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
    side = context(protocols).wrap_bio(incoming, outgoing, server_hostname="peer.test")
    try:
        side.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return outgoing.read()


def with_alpn(record, content, times=1):
    """The ClientHello with this content of the ALPN extension."""
    body = record[9:]
    at = 34 + 1 + body[34]
    at += 2 + int.from_bytes(body[at:at + 2], "big")
    at += 1 + body[at]
    items, rest = b"", body[at + 2:]
    while rest:
        size = 4 + int.from_bytes(rest[2:4], "big")
        if rest[:2] != b"\0\x10":
            items += rest[:size]
        rest = rest[size:]
    items = (b"\0\x10" + struct.pack(">H", len(content)) + content) * times + items
    body = body[:at] + struct.pack(">H", len(items)) + items
    message = b"\1" + len(body).to_bytes(3, "big") + body
    return record[:3] + struct.pack(">H", len(message)) + message


def reply(server, record):
    """What the server answers to a first record: its alert, or `hello`."""
    with server.dial() as plain:
        plain.sendall(record)
        answer = b""
        while len(answer) < 7:
            part = plain.recv(7 - len(answer))
            assert part, f"the end after {answer}"
            answer += part
        if answer[0] == 22:
            return "hello"
        assert answer[:6] == b"\x15\3\3\0\2\2", answer
        rest = b""
        try:
            rest = plain.recv(100)
        except ConnectionError:
            pass
        assert not rest, rest
        return f"alert {answer[6]}"


# ---- The choice

def choice(offer, chosen, requires=False):
    def test():
        with Server(connections=1, requires=requires) as server:
            link = server.channel(offer)
            expect(link.chosen, chosen)
            link = begin(link) if chosen == H2 else Single(link)
            count = link.talks() + link.talks()
            link.leave()
            ends = ["h2 requests=40 end=peer 0"] if chosen == H2 else ["http/1.1 requests=8 end=peer-closed"]
            expect(count, 40 if chosen == H2 else 8)
            expect(server.finish(), ends + ["served=1"])
    return test


NAMES = ["x" * 255, "http/1.0", "h3"] + [f"other-{at}" for at in range(300)]
for label, offer, chosen in (
        ("h2 and http/1.1", (H2, H1), H2), ("http/1.1 and h2", (H1, H2), H2), ("only h2", (H2,), H2), ("only http/1.1", (H1,), H1),
        ("unknown protocols and h2", ("spdy/3", "h2c", H2, "h3"), H2), ("unknown protocols and http/1.1", ("h3", "http/1.0", H1), H1),
        ("a long list with both at its end", (*NAMES, H1, H2), H2), ("the same name twice", (H1, H1), H1)):
    for requires in (False, True):
        CASES[f"choice: {label}{', a protocol is required' if requires else ''}"] = choice(offer, chosen, requires)
CASES["choice: no ALPN"] = choice((), None)


@case("choice: refusals")
def refusals():
    """Each client gets its alert, and the next one is served."""
    for requires in (False, True):
        offers = [("spdy/3",), ("h2c",), ("H2",), ("HTTP/1.1",), ("h",), ("h2 ",), ("http/1",), ("h22",), tuple(NAMES)] + [()] * requires
        with Server(connections=len(offers) + 2, requires=requires) as server:
            for offer in offers:
                expect((offer[:1], reply(server, hello(offer))), (offer[:1], "alert 120"))
            for version in (H1, H2):
                link = server.client(version)
                link.talks()
                link.leave()
            lines = server.finish()
            expect(lines, ["refused=local 120"] * len(offers) + ["http/1.1 requests=4 end=peer-closed", "h2 requests=20 end=peer 0", f"served={len(offers) + 2}"])


@case("choice: malformed lists")
def malformed():
    """RFC 7301 3.1: a list with a wrong length or an empty name is not valid."""
    lists = {
        "nothing": b"", "half a length": b"\0", "an empty list": b"\0\0", "an empty name": b"\0\1\0", "h2 and an empty name": b"\0\4\2h2\0",
        "an empty name and h2": b"\0\4\0\2h2", "a list that is too long": b"\0\5\2h2", "a list that is too short": b"\0\3\2h2\x08http/1.1",
        "a name that is too long": b"\0\3\3h2", "half a name after h2": b"\0\5\2h2\2h", "half a name after http/1.1": b"\0\x0b\x08http/1.1\2h",
    }
    for requires in (False, True):
        with Server(connections=len(lists) + 3, requires=requires) as server:
            found = {name: reply(server, with_alpn(hello(BOTH), content)) for name, content in lists.items()}
            expect(found, dict.fromkeys(lists, "alert 50"))
            # The same extension twice, and the changed hello itself is not to blame.
            expect(reply(server, with_alpn(hello(BOTH), b"\0\3\2h2", 2)), "alert 47")
            expect(reply(server, with_alpn(hello(), b"\0\3\2h2")), "hello")
            link = server.multiplexed(BOTH)
            link.talks()
            link.leave()
            lines = server.finish()
            expect(lines[:len(lists) + 1], ["refused=local 50"] * len(lists) + ["refused=local 47"])
            expect(lines[-2:], ["h2 requests=20 end=peer 0", f"served={len(lists) + 3}"])


@case("choice: options that HTTP/2 cannot use")
def unusable():
    with Server(streams=0, expected="setup-error=invalid-options") as server:
        expect(server.finish(), ["setup-error=invalid-options"])


def refusal(channel):
    """How a stream ends that no module takes: `alert 120`, or what came instead."""
    try:
        return f"{len(channel.recv(100))} octets"
    except ssl.SSLError as error:
        # Older versions of OpenSSL have a name for every other alert, but none for this one.
        text = str(error).lower().replace("_", " ")
        return "alert 120" if "no application protocol" in text or "[ssl] unknown error" in text else text


@case("choice: streams of another listener")
def taken_over():
    """`accept` of both modules looks at the protocol of a stream that the program has accepted itself."""
    for requires in (False, True):
        with Server(mode=3, connections=4, requires=requires) as server:
            for name in ("other", "other-2"):
                channel = server.channel((name, H1))
                expect((channel.chosen, refusal(channel)), (name, "alert 120"))
                channel.close()
            link = server.single()
            link.talks()
            link.leave()
            link = server.single(())
            if requires:
                expect(refusal(link.channel), "alert 120")
            else:
                link.talks()
            link.leave()
            expect(server.finish(), ["refused=local 120", "refused by http2=local 120", "http/1.1 requests=4 end=peer-closed", "refused=local 120" if requires else "http/1.1 requests=4 end=peer-closed"])


# ---- The other version on the wire

@case("mistake: the preface of HTTP/2 after http/1.1")
def preface():
    for protocols in ((H1,), ()):
        with Server(connections=2) as server:
            link = server.single(protocols)
            link.channel.sendall(PREFACE + frame(support.SETTINGS, 0))
            expect((link.head(), link.fields["connection"], link.content()), (400, "close", b""))
            expect(link.channel.recv(100), b"")
            link.leave()
            link = server.single()
            link.talks()
            link.leave()
            expect(server.finish(), ["http/1.1 requests=0 end=http", "http/1.1 requests=4 end=peer-closed", "served=2"])


@case("mistake: a request of HTTP/1.1 after h2")
def request_line():
    with Server(connections=2) as server:
        channel = server.channel((H2,))
        channel.sendall(b"GET /version HTTP/1.1\r\nHost: peer.test\r\n\r\n")
        wire = Wire(channel)
        # RFC 9113 3.4: PROTOCOL_ERROR.
        expect(wire.wait(support.GOAWAY).body[:8], word(0, 1))
        expect(wire.rest(), "eof")
        channel.close()
        link = server.multiplexed()
        link.talks()
        link.leave()
        expect(server.finish(), ["h2 requests=0 end=local 1", "h2 requests=20 end=peer 0", "served=2"])


@case("mistake: HTTP without TLS")
def plain():
    """Neither version works without TLS, and Upgrade does nothing."""
    with Server(connections=3) as server:
        for start in (PREFACE + frame(support.SETTINGS, 0), b"GET / HTTP/1.1\r\nHost: peer.test\r\n\r\n"):
            with server.dial() as link:
                link.sendall(start)
                answer = link.recv(100)
                assert answer[:1] == b"\x15" and link.recv(100) == b"", answer
        link = server.single()
        link.channel.sendall(b"GET /version HTTP/1.1\r\nHost: peer.test\r\nConnection: Upgrade, HTTP2-Settings\r\nUpgrade: h2c\r\nHTTP2-Settings: AAMAAABk\r\n\r\n")
        expect((link.head(), link.content(), "upgrade" in link.fields), (200, b"HTTP/1.1", False))
        link.leave()
        lines = server.finish()
        assert all(line.startswith("refused=local") for line in lines[:2]), lines
        expect(lines[2:], ["http/1.1 requests=1 end=peer-closed", "served=3"])


# ---- Several connections

def counted(lines):
    """The number of connections and requests of each version, and the other lines."""
    result, others = {H1: [0, 0], H2: [0, 0]}, []
    for line in lines:
        words = line.split()
        if words[0] in result and line.endswith((" end=peer-closed", " end=peer 0")):
            result[words[0]][0] += 1
            result[words[0]][1] += int(words[1].split("=")[1])
        else:
            others.append(line)
    return result, others


@case("many: 60 connections one after the other")
def sequence():
    with Server(connections=60) as server:
        for at in range(60):
            link = server.client((H1, H2, H2, H1, H1)[at % 5])
            link.talks()
            link.leave()
        expect(counted(server.finish()), ({H1: [36, 144], H2: [24, 480]}, ["served=60"]))


def at_once(jobs):
    """Runs functions at the same time and raises what one of them has raised."""
    failures = []

    def guarded(job):
        try:
            job()
        except Exception as error:
            failures.append(f"{type(error).__name__} {error} line {error.__traceback__.tb_next.tb_lineno}")
    threads = [threading.Thread(target=guarded, args=(job,)) for job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not failures, failures


@case("many: 8 clients with 12 connections each at the same time")
def crowd():
    with Server(mode=1, workers=8) as server:
        def client(number):
            for at in range(12):
                link = server.client((H1, H2)[(at + number) % 2])
                for _ in range(3):
                    link.talks()
                link.leave()
        at_once([functools.partial(client, number) for number in range(8)])
        expect(counted(server.stop()), ({H1: [48, 576], H2: [48, 2880]}, ["served=96 workers=8"]))


@case("many: both kinds stay open next to each other")
def together():
    with Server(mode=1, workers=6) as server:
        links = [server.client(version) for version in (H1, H2) * 3]
        for _ in range(3):
            for link in links:
                link.talks()
        at_once([link.talks for link in links])
        for link in links:
            link.leave()
        expect(counted(server.stop()), ({H1: [3, 48], H2: [3, 240]}, ["served=6 workers=6"]))


@case("many: slow handshakes do not stop the others")
def slow():
    with Server(mode=1, workers=4) as server:
        # One client says nothing yet, and one stops within its ClientHello.
        silent, half, first = server.dial(), server.dial(), hello(BOTH)
        half.sendall(first[:100])
        time.sleep(0.5)
        began = time.monotonic()
        for at in range(10):
            link = server.client((H1, H2)[at % 2])
            link.talks()
            link.leave()
        assert time.monotonic() - began < 8, time.monotonic() - began
        link = server.multiplexed(plain=silent)
        link.talks()
        link.leave()
        half.close()
        result, others = counted(server.stop())
        expect((result, sorted(others)), ({H1: [5, 20], H2: [6, 120]}, ["refused=truncated", "served=12 workers=4"]))


@case("many: clients that say nothing give their workers back")
def silence():
    with Server(mode=1, workers=2, wait=1500) as server:
        idle, silent = server.single(), server.dial()
        idle.talks()
        began = time.monotonic()
        link = server.multiplexed()
        waited = time.monotonic() - began
        assert 0.5 < waited < 6, waited
        link.talks()
        link.leave()
        # The deadline ends both, whichever of them was first.
        expect(idle.channel.recv(100), b"")
        while silent.recv(100):
            pass
        silent.close()
        idle.channel.close()
        result, others = counted(server.stop())
        expect((result, sorted(others)), ({H1: [0, 0], H2: [1, 20]}, ["http/1.1 requests=4 end=timed-out", "refused=timed-out", "served=3 workers=2"]))


@case("sample: the documents print the code of server.slg")
def printed():
    """So the sample of the specification and of the module has been compiled."""
    def lines(text):
        return [line.strip() for line in text.splitlines()]

    root = HERE.parents[2]
    program = lines((HERE / "server.slg").read_text("utf-8"))
    section = (root / "docs/SPEC.md").read_text("utf-8").split("\n## HTTP/1.1 and HTTP/2 on One Port\n")[1].split("\n## ")[0]
    header = (root / "stdlib/std/net/http/negotiated_server.slg").read_text("utf-8").split("public struct")[0]
    samples = re.findall("```sollang\n(.*?)```", section, re.S) + ["\n".join(re.findall("^#     (.*)$", header, re.M))]
    expect([sample.count("parallel worker") for sample in samples], [0, 1, 1])
    for sample in map(lines, samples):
        assert sample and any(program[at:at + len(sample)] == sample for at in range(len(program))), sample


@case("sample: clients of both kinds until the time is over")
def sample():
    """Each callback runs in a worker of its own. If they ran one after the other, the silent client would stop all."""
    with Server(mode=4, workers=3, wait=30000, drain=15000) as server:
        silent = server.dial()
        time.sleep(0.5)
        links = [server.client(version) for version in (H1, H2)]
        at_once([link.talks for link in links])
        for link in links:
            link.leave()
        silent.close()
        result, others = counted(server.finish())
        expect((result, others), ({H1: [1, 4], H2: [1, 20]}, ["refused=truncated", "served=3 workers=3"]))


def drop(plain, reset):
    if reset:
        plain.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
    plain.close()


@case("many: clients that leave at every point")
def departures():
    def connected(server, version):
        return server.dial()

    def in_hello(server, version):
        plain = server.dial()
        plain.sendall(hello((version,))[:60])
        return plain

    def after_hello(server, version):
        plain = server.dial()
        plain.sendall(hello((version,)))
        return plain

    def before_finished(server, version):
        plain = after_hello(server, version)
        plain.recv(65536)
        return plain

    def after_handshake(server, version):
        return server.channel((version,)).tcp

    def in_request(server, version):
        channel = server.channel((version,))
        channel.sendall(PREFACE[:10] if version == H2 else b"GET /ver")
        return channel.tcp

    def in_content(server, version):
        if version == H1:
            link = server.single()
            link.channel.sendall(b"POST /echo HTTP/1.1\r\nHost: peer.test\r\nContent-Length: 100\r\n\r\nabc")
            return link.channel.tcp
        wire = server.multiplexed()
        wire.send(wire.request(1, "/echo", "POST", end=False), data(1, b"abc"))
        return wire.sock.tcp

    def in_response(server, version):
        link = server.client(version)
        if version == H1:
            link.send("GET", "/bytes/4000000")
            link.head()
            return link.channel.tcp
        link.send(link.request(1, "/bytes/4000000"))
        link.wait(support.DATA)
        return link.sock.tcp

    points = (connected, in_hello, after_hello, before_finished, after_handshake, in_request, in_content, in_response)
    with Server(mode=1, workers=4) as server:
        def visitor(version):
            for reset in (False, True):
                for point in points:
                    drop(point(server, version), reset)
                    link = server.client(version)
                    link.talks()
                    link.leave()
        at_once([functools.partial(visitor, version) for version in (H1, H2)])
        result, others = counted(server.stop())
        count = len(points) * 2
        assert result[H1][0] >= count and result[H2][0] >= count and others[-1].endswith(" workers=4"), (result, others)
        # A client that has gone at once may be gone before it was accepted.
        expect([line for line in others[:-1] if not line.startswith(("refused=", "http/1.1 requests=", "h2 requests=", "accept="))], [])


# ---- The end

@case("shutdown: open connections of both kinds")
def shutdown():
    versions, size = (H1, H2, H1, H2), 300_000
    with Server(mode=2, connections=4) as server:
        links = []
        for count, version in enumerate(versions, 1):
            link = server.client(version)
            if version == H1:
                link.send("GET", f"/bytes/{size}")
                expect(link.head(), 200)
            else:
                link.send(link.request(1, f"/bytes/{size}"))
                link.wait(support.DATA)
            assert server.wait_for("open", count), server.lines
            links.append(link)
        assert server.wait_for("shutdown"), server.lines
        try:
            server.dial().close()
            raise AssertionError("the port still takes connections")
        except (ConnectionError, TimeoutError):
            pass

        def rest(link, version):
            if version == H1:
                expect(link.content(), pattern(size))
                expect(link.channel.recv(100), b"")
                link.leave()
                return
            answer = link.collect(1)[0]
            expect((answer.status, bytes(answer.body), answer.reset), ("200", pattern(size), None))
            expect(link.rest(), "eof")
            goaways = [item.body for item in link.control if item.kind == support.GOAWAY]
            assert goaways and goaways[-1][:8] == word(1, 0), goaways
            link.sock.end()
            link.sock.close()
        at_once([functools.partial(rest, *pair) for pair in zip(links, versions)])
        expect(server.finish(), ["open"] * 4 + ["shutdown"] + ["http/1.1 end=drained", "h2 end=finished"] * 2)


@case("shutdown: the deadline ends connections of both kinds")
def deadline():
    """Neither client reads the rest. 4,000,000 octets do not fit into the buffers of a system."""
    with Server(mode=2, connections=2, drain=2000) as server:
        first = server.single()
        first.channel.tcp.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        first.send("GET", "/bytes/9000000")
        expect(first.head(), 200)
        assert server.wait_for("open"), server.lines
        channel = server.channel((H2,))
        second = Wire(channel)
        # The windows stay at 65,535 octets.
        second.send(PREFACE, frame(support.SETTINGS, 0))
        second.send(second.request(1, "/bytes/9000000"))
        assert server.wait_for("shutdown"), server.lines
        began = time.monotonic()
        lines = server.finish()
        assert time.monotonic() - began < 12, time.monotonic() - began
        expect(lines, ["open"] * 2 + ["shutdown", "http/1.1 end=timed-out", "h2 end=finished"])
        first.channel.close()
        channel.close()


# ---- The clients of the library

@case("library: std.net.http.secure and std.net.http.http2.client")
def library():
    """Both at the same time."""
    if not (arguments.single and arguments.multiplexed):
        raise Skip("their programs were not named")
    first, second = (str(pathlib.Path(path).resolve(strict=True)) for path in (arguments.single, arguments.multiplexed))
    with Server(mode=1, workers=4) as server:
        def single():
            folder = pathlib.Path(tempfile.mkdtemp(dir=peer.ROOT))
            for name in ("root.der", "other.der"):
                (folder / name).write_bytes((IDENTITY.folder / "root.der").read_bytes())
            # Ten times POST /echo with 50,000 octets.
            (folder / "case.bin").write_bytes(struct.pack("<17I", server.port, 0, 0, 0, 4, 15000, 6, 10, 2, 50_000, 0, 1000, 1000, 0, 0, 0, 0))
            result = output([first], cwd=folder)
            lines = result.stdout.splitlines()
            assert result.returncode == 0 and lines[-1] == "end idle=1" and sum("200" in line for line in lines) == 10, lines

        def multiplexed():
            jobs = [("POST", "/echo", 60_000, ""), ("GET", "/bytes/100000", 0, "")] * 20
            support.PROGRAM[:] = [second, second]
            with support.Program(False, jobs, port=server.port) as program:
                lines = program.finish(60)
                wanted = [f"{at} 200 0 {60_000 if at % 2 == 0 else 100_000} right complete" for at in range(40)]
                expect((sorted(lines[:-1]), lines[-1]), (sorted(wanted), "stopped=finished"))
        at_once([single, multiplexed] * 2)
        expect(counted(server.stop()), ({H1: [2, 20], H2: [2, 80]}, ["served=4 workers=4"]))


# ---- curl

def curl(version):
    path = tool("curl", lambda path: version == H1 or "HTTP2" in output([path, "--version"]).stdout or "this curl has no HTTP/2")
    # The test root has no revocation list, which Schannel would ask for.
    known = ["--ssl-no-revoke"] * ("Schannel" in output([path, "--version"]).stdout)
    return lambda server, *options: [path, "-sS", *known, "--noproxy", "*", "--cacert", str(IDENTITY.root), "--resolve", f"peer.test:{server.port}:127.0.0.1", *options]


def curl_reuse(version, number, *options):
    """Three requests on one connection."""
    def test():
        command, content = curl(version), pattern(300_000)
        with Server(connections=len(options)) as server:
            (server.folder / "body").write_bytes(content)
            base = f"https://peer.test:{server.port}"
            files = [server.folder / name for name in ("first", "second", "third")]
            for option in options:
                common = command(server, option, "-w", "%{stderr}%{http_code} %{http_version} %{num_connects}\n")
                result = output([*common, "-o", str(files[0]), f"{base}/version", "--next", *common[1:], "-o", str(files[1]), "--data-binary", f"@{server.folder / 'body'}",
                                 f"{base}/echo", "--next", *common[1:], "-o", str(files[2]), f"{base}/bytes/200000"])
                expect((option, result.stdout, result.stderr), (option, "", f"200 {number} 1\n200 {number} 0\n200 {number} 0\n"))
                found = [path.read_bytes() for path in files]
                assert found == [b"HTTP/" + number.encode(), content, pattern(200_000)], [len(part) for part in found]
            lines = server.finish()
            assert all(line.startswith(f"{version} requests=3 end=") for line in lines[:-1]) and lines[-1] == f"served={len(options)}", lines
    return test


def curl_parallel(version, number, option):
    def test():
        command = curl(version)
        with Server(mode=1, workers=8) as server:
            def transfers():
                folder = pathlib.Path(tempfile.mkdtemp(dir=peer.ROOT))
                result = output(command(server, option, "--parallel", "--parallel-max", "4", "-o", str(folder / "#1"), "-w", "%{http_code} %{http_version}\n",
                                        f"https://peer.test:{server.port}/bytes/[1000-1039]"))
                expect((result.stdout, result.stderr), (f"200 {number}\n" * 40, ""))
                assert all((folder / str(size)).read_bytes() == pattern(size) for size in range(1000, 1040))

            def scripted():
                link = server.client(H2 if version == H1 else H1)
                for _ in range(20):
                    link.talks()
                link.leave()
            at_once([transfers, scripted, scripted])
            lines = server.stop()
            assert sum(int(line.split("requests=")[1].split()[0]) for line in lines if line.startswith(version + " ")) == 40, lines
    return test


CASES["curl: HTTP/1.1"] = curl_reuse(H1, "1.1", "--http1.1", "--no-alpn")
CASES["curl: HTTP/2"] = curl_reuse(H2, "2", "--http2", "--tlsv1.3")
CASES["curl: HTTP/1.1, 40 transfers next to clients of HTTP/2"] = curl_parallel(H1, "1.1", "--http1.1")
CASES["curl: HTTP/2, 40 transfers next to clients of HTTP/1.1"] = curl_parallel(H2, "2", "--http2")


# ---- .NET, Node.js and a browser

def program(command, expected, versions, environment=None, workers=6):
    """A client that prints what it has seen. `versions` are the connections of each version, at least."""
    def test():
        base = command()
        with Server(mode=1, workers=workers) as server:
            result = output([*base, str(server.port), str(IDENTITY.folder)], env=environment and environment(), timeout=120)
            expect((result.stdout + result.stderr).splitlines(), expected)
            lines = server.stop()
            for version, count in versions.items():
                assert sum(line.startswith(version + " ") for line in lines) >= count, lines
    return test


BUILDING = threading.Lock()


@functools.lru_cache(None)
def build_dotnet():
    source = peer.ROOT / "negotiation"
    source.mkdir(exist_ok=True)
    (source / "clients.cs").write_bytes((HERE / "clients.cs").read_bytes())
    # The settings of the repository do not concern this program.
    (source / "global.json").write_text("{}")
    for name in ("Directory.Build.props", "Directory.Build.targets", "Directory.Packages.props"):
        (source / name).write_text("<Project />")

    def recent(path):
        version = output([path, "--version"], cwd=source).stdout.strip()
        return version.split(".")[0].isdigit() and int(version.split(".")[0]) >= 10 or f"dotnet {version or 'without an SDK'} cannot build a single file"
    path = tool("dotnet", recent)
    built = output([path, "build", str(source / "clients.cs"), "-o", str(source / "out"), "--disable-build-servers", "-p:UseSharedCompilation=false"],
                   env=dotnet_environment(), cwd=source, timeout=180)
    assert built.returncode == 0, built.stdout[-2000:] + built.stderr[-2000:]
    return [path, str(source / "out/clients.dll")]


def dotnet():
    with BUILDING:
        return build_dotnet()


CASES[".NET: HttpClient with four version policies"] = program(dotnet, [
    "1.1 exact: 1.1 HTTP/1.1 True True", "1.1 or higher: 2.0 HTTP/2 True True", "2.0 exact: 2.0 HTTP/2 True True", "2.0 or lower: 2.0 HTTP/2 True True"],
    {H1: 1, H2: 3}, dotnet_environment, 12)
CASES["Node.js: https, http2 and fetch"] = program(lambda: [tool("node"), str(HERE / "clients.cjs")], [
    "https: http/1.1 HTTP/1.1 true true", "https without ALPN: false HTTP/1.1 true true", "http2: h2 HTTP/2 true true", "fetch: true true true"],
    {H1: 2, H2: 1}, None, 12)


@case("browser: with and without HTTP/2")
def browser():
    folders = [os.environ.get(name, "") for name in ("ProgramFiles", "ProgramFiles(x86)")]
    known = [pathlib.Path(folder, *words) for words in (("Google", "Chrome", "Application", "chrome.exe"), ("Microsoft", "Edge", "Application", "msedge.exe"))
             for folder in folders if folder]
    found = os.environ.get("PEER_BROWSER") or next((str(path) for path in known if path.exists()), None)
    if not found:
        raise Skip("no browser was found; PEER_BROWSER can name one")
    key = IDENTITY.private.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pin = base64.b64encode(hashlib.sha256(key).digest()).decode()
    for option, version, name in (("", H2, "HTTP/2"), ("--disable-http2", H1, "HTTP/1.1")):
        with Server(mode=1, workers=12) as server:
            result = output([tool("node"), str(HERE / "browser.mjs"), str(server.port), pin, found, str(peer.ROOT), option], timeout=150)
            expect((result.stdout + result.stderr).splitlines(), [f"{version} {name} true true"])
            lines = server.stop()
            assert any(line.startswith(version + " ") for line in lines) and not any(line.startswith({H1: H2, H2: H1}[version] + " ") for line in lines), lines


# ---- The run

def guarded(label, test):
    def run():
        try:
            test()
        except Skip as reason:
            sys.stdout.write(f"SKIP {label}: {reason}\n")
        except Exception as error:
            chain = " < ".join(f"{pathlib.Path(item.filename).name}:{item.lineno}" for item in reversed(traceback.extract_tb(error.__traceback__)[1:]))
            lines = peer.CURRENT.server.finish(1) if peer.CURRENT.server else []
            return label, False, f"{type(error).__name__}: {str(error)[:900]} at {chain} server: {lines[:20]}"
        return label, True, ""
    return run


chosen = {label: test for label, test in CASES.items() if arguments.only in label}
if arguments.list:
    print("\n".join(chosen))
    sys.exit()
peer.run([guarded(label, test) for label, test in chosen.items()], arguments.workers)
