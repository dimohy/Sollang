"""The probe program and scripted HTTP/2 peers over Python's TLS for run.py."""
import collections, os, pathlib, socket, ssl, struct, subprocess, sys, tempfile, threading, time
from hpack import Decoder, Encoder

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tls-server"))
import peer

IDENTITY = peer.Identity("h2", peer.p256, 0)
PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
DATA, HEADERS, PRIORITY, RESET, SETTINGS, PUSH, PING, GOAWAY, WINDOW, CONTINUATION = range(10)
WIDE = 1 << 30
PROGRAM = [None, None]
TILE = peer.pattern(251 * 256)
class Skip(Exception):
    """Something that the case needs is missing on this computer."""


Frame = collections.namedtuple("Frame", "kind flags sid body")


def pattern(size, start=0):
    """The content that both programs send, whose period is 64,256 octets."""
    start %= len(TILE)
    return (TILE * ((start + size) // len(TILE) + 1))[start:start + size]


def frame(kind, sid, body=b"", flags=0):
    return len(body).to_bytes(3, "big") + struct.pack("!BBI", kind, flags, sid) + body


def word(*numbers):
    return struct.pack("!%dI" % len(numbers), *numbers)


def settings(**values):
    keys = {"table": 1, "push": 2, "streams": 3, "window": 4, "frame": 5, "section": 6}
    return b"".join(struct.pack("!HI", keys[name], value) for name, value in values.items())


def blocks(sid, encoded, end=False, size=16384):
    """HEADERS and as many CONTINUATION frames as the section needs."""
    parts = [encoded[at:at + size] for at in range(0, len(encoded), size)] or [b""]
    return b"".join(frame(CONTINUATION if at else HEADERS, sid, part, (4 if at == len(parts) - 1 else 0) + (1 if end and not at else 0))
                    for at, part in enumerate(parts))


def data(sid, content, end=False):
    parts = [content[at:at + 16384] for at in range(0, len(content), 16384)] or [b""]
    return b"".join(frame(DATA, sid, part, 1 if end and at == len(parts) - 1 else 0) for at, part in enumerate(parts))


def credit_in_steps(sid, count, step):
    """Gives back `count` octets on the connection and on a stream, as a program does that reads `step` octets at a time."""
    return b"".join(frame(WINDOW, target, word(min(step, count - at))) for at in range(0, count, step) for target in (0, sid))


class Channel:
    """TLS over a socket. One thread may send while another one receives."""

    def __init__(self, tcp, context, name=None):
        self.tcp, self.incoming, self.outgoing = tcp, ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = context.wrap_bio(self.incoming, self.outgoing, server_side=name is None, server_hostname=name)
        self.lock, self.sending = threading.Lock(), threading.Lock()
        tcp.settimeout(10)
        tcp.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.repeat(self.tls.do_handshake)
        self.flush()

    def flush(self):
        with self.sending:
            with self.lock:
                octets = self.outgoing.read()
            self.tcp.sendall(octets)

    def repeat(self, call, *values):
        """Calls a function of TLS until it needs no more input."""
        while True:
            try:
                with self.lock:
                    return call(*values)
            except ssl.SSLWantReadError:
                if self.outgoing.pending:
                    self.flush()
                part = self.tcp.recv(1 << 18)
                with self.lock:
                    self.incoming.write(part) if part else self.incoming.write_eof()

    def recv(self, size):
        return self.repeat(self.tls.read, size)

    def record(self, octets):
        """The octets as records that were not sent yet."""
        with self.lock:
            self.tls.write(octets)
            return self.outgoing.read()

    def sendall(self, octets):
        with self.sending:
            for at in range(0, len(octets), 1 << 20):
                self.tcp.sendall(self.record(octets[at:at + (1 << 20)]))

    def end(self):
        """Announces the end of this side. The other one can still be read."""
        with self.lock:
            try:
                self.tls.unwrap()
            except ssl.SSLError:
                pass
        self.flush()

    def close(self):
        self.tcp.close()


class Lost(Exception):
    """The peer has closed the connection, properly when the text is `eof`."""


class Answer:
    """What has arrived on one stream."""

    def __init__(self):
        self.heads, self.body, self.trailers, self.ended, self.reset = [], bytearray(), None, False, None

    @property
    def status(self):
        return self.heads[-1][":status"] if self.heads else None

    def __repr__(self):
        return f"Answer({[head.get(':status') for head in self.heads]} {len(self.body)} {bytes(self.body[:60])} {self.trailers} ended={self.ended} reset={self.reset})"


class Wire:
    """One HTTP/2 connection of a scripted peer."""

    def __init__(self, sock):
        self.sock, self.buffer, self.encoder, self.decoder = sock, bytearray(), Encoder(), Decoder()
        self.answers, self.control = collections.defaultdict(Answer), []

    def send(self, *parts):
        self.sock.sendall(b"".join(parts))

    def fill(self, timeout):
        self.sock.tcp.settimeout(timeout)
        try:
            part = self.sock.recv(65536)
        except TimeoutError:
            raise
        except ssl.SSLZeroReturnError:
            raise Lost("eof") from None
        except (ssl.SSLError, ConnectionError) as error:
            raise Lost(type(error).__name__) from None
        if not part:
            raise Lost("eof")
        self.buffer += part
        return part

    def frame(self, timeout=8):
        end = time.monotonic() + timeout
        while True:
            size = 9 + int.from_bytes(self.buffer[:3], "big")
            if len(self.buffer) >= max(9, size):
                kind, flags, sid = struct.unpack("!BBI", self.buffer[3:9])
                item = Frame(kind, flags, sid, bytes(self.buffer[9:size]))
                del self.buffer[:size]
                return item
            self.fill(max(0.01, end - time.monotonic()))

    def wait(self, kind, sid=None, timeout=8):
        """The next frame of a kind. Answers are collected and other frames are kept in `control`."""
        while True:
            item = self.frame(timeout)
            self.take(item)
            if item.kind == kind and sid in (None, item.sid):
                return item

    def take(self, item):
        if item.kind == HEADERS:
            encoded = item.body
            flags = item.flags
            while not flags & 4:
                more = self.frame()
                assert more.kind == CONTINUATION and more.sid == item.sid, more
                encoded, flags = encoded + more.body, more.flags
            answer, head = self.answers[item.sid], dict(self.decoder.decode(encoded))
            if ":status" in head or ":method" in head:
                answer.heads.append(head)
            else:
                answer.trailers = head
        elif item.kind == DATA:
            answer = self.answers[item.sid]
            answer.body += item.body
        elif item.kind == RESET:
            answer = self.answers[item.sid]
            answer.reset = int.from_bytes(item.body, "big")
        else:
            self.control.append(item)
            return
        if item.kind in (HEADERS, DATA) and item.flags & 1:
            answer.ended = True

    def collect(self, *sids, timeout=20):
        """Waits until these streams have ended and returns their answers."""
        end = time.monotonic() + timeout
        while not all(self.answers[sid].ended or self.answers[sid].reset is not None for sid in sids):
            self.take(self.frame(max(0.01, end - time.monotonic())))
        return [self.answers[sid] for sid in sids]

    def rest(self, timeout=8):
        """Reads up to the end of the connection, which has to be announced by TLS."""
        try:
            while True:
                self.take(self.frame(timeout))
        except Lost as error:
            return str(error)
        except TimeoutError:
            return "silence"

    def quiet(self, timeout=0.3):
        """The frames that arrive within a while."""
        items = []
        try:
            while True:
                items.append(self.frame(timeout))
                self.take(items[-1])
        except TimeoutError:
            return items

    # ---- Requests of a scripted client

    def request(self, sid, path="/small", method="GET", extra=(), end=True, drop=(), authority="peer.test"):
        fields = [(":method", method), (":scheme", "https"), (":authority", authority), (":path", path)]
        if method == "CONNECT":
            fields = [(":method", method), (":authority", authority)]
        return blocks(sid, self.encoder.encode([field for field in fields if field[0] not in drop] + list(extra)), end)

    def ask(self, sid, path="/small", **options):
        """Sends a request without content and returns its answer."""
        self.send(self.request(sid, path, **options))
        return self.collect(sid)[0]

    def works(self, sid):
        """The connection still serves requests."""
        answer = self.ask(sid)
        assert answer.status == "200" and answer.body == b"Sollang!", answer

    # ---- Responses of a scripted server

    def reply(self, sid, status="200", extra=(), end=False):
        return blocks(sid, self.encoder.encode([(":status", status), *extra]), end)

    def asked(self, sid, timeout=8):
        """The head of a request of the program."""
        while not self.answers[sid].heads:
            self.take(self.frame(timeout))
        return self.answers[sid].heads[0]


class SlowLine:
    """A line to a program that passes `rate` octets in a second in each direction and holds hardly any of them."""

    def __init__(self, port, rate):
        self.target, self.rate, self.sockets = port, rate, []
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        near = self.listener.accept()[0]
        far = socket.socket()
        far.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 16384)
        far.connect(("127.0.0.1", self.target))
        self.sockets = [near, far]
        for source, target in ((near, far), (far, near)):
            threading.Thread(target=self.pump, args=(source, target), daemon=True).start()

    def pump(self, source, target):
        free = 0
        try:
            while part := source.recv(4096):
                free = max(free, time.monotonic()) + len(part) / self.rate
                time.sleep(max(0, free - time.monotonic()))
                target.sendall(part)
            target.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for item in (self.listener, *self.sockets):
            item.close()


class Program:
    """One run of the probe program."""

    def __init__(self, serving, jobs=(), exe=None, trust=IDENTITY, port=None, connections=1, millis=20000, slice=0, streams=0, window=0,
                 total=0, held=0, heldtotal=0, octets=0, fields=512, interims=32, stall=60000, flags=0):
        self.folder = pathlib.Path(tempfile.mkdtemp(dir=peer.ROOT))
        peer.CURRENT.server = self
        IDENTITY.write(self.folder)
        (self.folder / "root.der").write_bytes((trust.folder / "root.der").read_bytes())
        (self.folder / "jobs.txt").write_text("".join(f"{method} {target} {size} {letters or '-'}\n" for method, target, size, letters in jobs), newline="\n")
        octets = octets or (16384 if serving else 65536)
        command = [str(exe or PROGRAM[0])]
        for attempt in range(5):
            self.port = port or peer.free_port()
            (self.folder / "case.bin").write_bytes(struct.pack("<15I", self.port, serving, connections, millis, slice, streams, window, total,
                                                               held, heldtotal, octets, fields, interims, stall, flags))
            self.lines, self.changed, self.ended = [], threading.Condition(), False
            self.listener = None
            if not serving and not port:
                self.listener = socket.create_server(("127.0.0.1", self.port))
                self.listener.settimeout(10)
            self.process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", cwd=self.folder)
            threading.Thread(target=self.follow, daemon=True).start()
            if not serving or self.wait_for("listening"):
                return
        raise AssertionError(self.lines)

    def follow(self):
        for line in self.process.stdout:
            with self.changed:
                self.lines.append(line.rstrip("\r\n"))
                self.changed.notify_all()
        with self.changed:
            self.ended = True
            self.changed.notify_all()

    def wait_for(self, line, timeout=15):
        with self.changed:
            self.changed.wait_for(lambda: line in self.lines or self.ended, timeout)
            return line in self.lines

    def finish(self, timeout=30):
        """What the program has printed after `listening`."""
        try:
            code = self.process.wait(timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = "hung"
        with self.changed:
            self.changed.wait_for(lambda: self.ended, 5)
        if self.listener:
            self.listener.close()
        return [line for line in self.lines if line != "listening"] + ([] if code == 0 else [f"exit={code}"])

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        if self.process.poll() is None:
            if kind is None:
                self.finish()
            else:
                self.process.kill()
        if self.listener:
            self.listener.close()

    def connect(self, initial=None, start=True, credit=WIDE, protocols=("h2",)):
        """A scripted client. Its windows are wide unless `initial` says something else."""
        context = ssl.create_default_context(cafile=str(IDENTITY.root))
        context.set_alpn_protocols(list(protocols))
        wire = Wire(Channel(socket.create_connection(("127.0.0.1", self.port), timeout=10), context, "peer.test"))
        if start:
            wire.send(PREFACE, frame(SETTINGS, 0, settings(window=WIDE) if initial is None else initial),
                      frame(WINDOW, 0, word(credit)) if credit else b"")
            self.settle(wire)
        return wire

    def accept(self, initial=None, start=True, credit=WIDE, protocols=("h2",), settle=True):
        """A scripted server for the next connection of the program."""
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(IDENTITY.folder / "leaf.pem", IDENTITY.folder / "key.pem")
        context.set_alpn_protocols(list(protocols))
        # A ticket would arrive after a peer that closes at once.
        context.num_tickets = 0
        wire = Wire(Channel(self.listener.accept()[0], context))
        if start:
            assert peer.exactly(wire.sock, len(PREFACE)) == PREFACE
            wire.send(frame(SETTINGS, 0, settings(window=WIDE) if initial is None else initial),
                      frame(WINDOW, 0, word(credit)) if credit else b"")
            if settle:
                self.settle(wire)
        return wire

    def settle(self, wire):
        """The SETTINGS of the program and its answer to those of the peer."""
        first = wire.frame()
        assert (first.kind, first.flags, first.sid) == (SETTINGS, 0, 0) and len(first.body) % 6 == 0, first
        wire.settings = {key: value for key, value in struct.iter_unpack("!HI", first.body)}
        while True:
            item = wire.frame()
            wire.take(item)
            if (item.kind, item.flags) == (SETTINGS, 1):
                break
        wire.send(frame(SETTINGS, 0, flags=1))
