"""Runs the TLS client probe against independent TLS servers.

usage: run.py <client executable> [openssl executable]

Peers are Python's ssl module, `openssl s_server` and `Scripted`, a small TLS
1.3 server that can break the protocol and records what the client sent. A relay between client
and server segments, corrupts, cuts or stalls the TCP stream. All certificates
are created for the run and expire with its temporary directory.
"""
import datetime as dt, hashlib, hmac, os, pathlib, shutil, socket, ssl, struct, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import NameOID

EXE = os.path.abspath(sys.argv[1])
OPENSSL = sys.argv[2] if len(sys.argv) > 2 else shutil.which("openssl")
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="tls-stream-"))
UTC = dt.timezone.utc
VALID = (dt.datetime(2026, 1, 1, tzinfo=UTC), dt.datetime(2036, 1, 1, tzinfo=UTC))
PAST = (dt.datetime(2026, 1, 1, tzinfo=UTC), dt.datetime(2026, 6, 1, tzinfo=UTC))


def certificate(subject, issuer, key, signer, ca, dates):
    name = lambda text: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])
    builder = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(dates[0]).not_valid_after(dates[1])
               .add_extension(x509.BasicConstraints(ca, None), True))
    if not ca:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName("peer.test")]), False)
    digest = None if isinstance(signer, ed25519.Ed25519PrivateKey) else hashes.SHA256()
    return builder.sign(signer, digest)


def identity(name, make, dates=VALID):
    folder = ROOT / name
    folder.mkdir()
    root, leaf = make(), make()
    ca = certificate("Root " + name, "Root " + name, root, root, True, VALID)
    end = certificate("peer.test", "Root " + name, leaf, root, False, dates)
    (folder / "root.der").write_bytes(ca.public_bytes(serialization.Encoding.DER))
    (folder / "leaf.pem").write_bytes(end.public_bytes(serialization.Encoding.PEM))
    (folder / "key.pem").write_bytes(leaf.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return folder


p256 = lambda: ec.generate_private_key(ec.SECP256R1())
IDS = {"p256": identity("p256", p256), "rsa": identity("rsa", lambda: rsa.generate_private_key(65537, 2048)),
       "ed25519": identity("ed25519", ed25519.Ed25519PrivateKey.generate),
       "expired": identity("expired", p256, PAST), "other": identity("other", p256)}


def client(port, trust="p256", host=0, group=0, rekey=1048576, size=5000, idle=0, wait=15000, cancelled=0):
    values = [port, host, group, rekey, size, idle, wait, cancelled]
    folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
    shutil.copy(IDS[trust] / "root.der", folder)
    (folder / "case.bin").write_bytes(struct.pack("<8I", *values))
    began = time.monotonic()
    done = subprocess.run([EXE], capture_output=True, text=True, cwd=folder, timeout=50)
    return done.returncode, done.stdout.split("\n"), time.monotonic() - began


def exactly(stream, count):
    data = bytearray()
    while len(data) < count:
        part = stream.recv(min(65536, count - len(data)))
        if not part:
            raise EOFError(len(data))
        data += part
    return bytes(data)


def pattern(size):
    return bytes((i * 7 + i // 251) % 256 for i in range(size))


class Server(threading.Thread):
    """Accepts one connection; `serve` receives the TLS socket."""

    def __init__(self, serve, name="p256", alpn=("http/1.1",), version=None, groups=None):
        super().__init__(daemon=True)
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(IDS[name] / "leaf.pem", IDS[name] / "key.pem")
        if alpn:
            self.context.set_alpn_protocols(list(alpn))
        if version:
            self.context.maximum_version = version
        if groups:
            self.context.set_ecdh_curve(groups)
        self.serve, self.error, self.sni = serve, None, "unset"
        self.context.sni_callback = lambda _s, name, _c: setattr(self, "sni", name)
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.start()

    def run(self):
        try:
            raw, _ = self.listener.accept()
            raw.settimeout(40)
            with self.context.wrap_socket(raw, server_side=True) as secure:
                self.info = (secure.version(), secure.cipher()[0], secure.selected_alpn_protocol())
                self.serve(secure)
        except Exception as error:
            self.error = error
        finally:
            self.listener.close()


def echo(size, chunk=65536):
    def serve(secure):
        data = exactly(secure, size)
        assert data == pattern(size)
        for at in range(0, size, chunk):
            secure.sendall(data[at:at + chunk])
        try:
            assert secure.recv(1) == b""
        except ssl.SSLZeroReturnError:
            pass
        secure.unwrap()
    return serve


class Relay(threading.Thread):
    """Forwards one connection; `change(direction, offset, data)` edits it.
    None closes both sides and False stops forwarding without closing."""

    def __init__(self, port, change, piece=65536):
        super().__init__(daemon=True)
        self.target, self.change, self.piece = port, change, piece
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.start()

    def pump(self, source, sink, direction):
        offset = 0
        try:
            while data := source.recv(self.piece):
                out = self.change(direction, offset, data)
                offset += len(data)
                if out is False:
                    time.sleep(8)
                    return
                if out is None:
                    for s in (source, sink):
                        s.shutdown(socket.SHUT_RDWR)
                    return
                sink.sendall(out)
            sink.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def run(self):
        near, _ = self.listener.accept()
        far = socket.create_connection(("127.0.0.1", self.target))
        for s in (near, far):
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        threads = [threading.Thread(target=self.pump, args=a, daemon=True)
                   for a in ((near, far, "up"), (far, near, "down"))]
        [t.start() for t in threads]
        [t.join() for t in threads]
        near.close(), far.close(), self.listener.close()


class OpenSsl:
    """`s_server` for features Python cannot select."""

    def __init__(self, *options, name="p256"):
        probe = socket.create_server(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()
        self.process = subprocess.Popen(
            [OPENSSL, "s_server", "-accept", f"127.0.0.1:{self.port}", "-cert", str(IDS[name] / "leaf.pem"),
             "-key", str(IDS[name] / "key.pem"), "-naccept", "1", "-alpn", "http/1.1", *options],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.output = b""
        threading.Thread(target=self.read, daemon=True).start()
        deadline = time.monotonic() + 10
        while b"ACCEPT" not in self.output and time.monotonic() < deadline:
            time.sleep(0.02)

    def read(self):
        while data := self.process.stdout.read1(65536):
            self.output += data

    def finish(self):
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            self.process.kill()
        return self.output.decode("latin1")


def expand(secret, label, context, length):
    label = b"tls13 " + label
    info = struct.pack(">HB", length, len(label)) + label + bytes([len(context)]) + context
    return hmac.new(secret, info + b"\x01", hashlib.sha256).digest()[:length]


def extract(salt, key):
    return hmac.new(salt, key, hashlib.sha256).digest()


class Keys:
    def __init__(self, secret):
        self.secret = secret
        self.aead, self.iv, self.count = AESGCM(expand(secret, b"key", b"", 16)), expand(secret, b"iv", b"", 12), 0

    def nonce(self):
        self.count += 1
        return bytes(a ^ b for a, b in zip(self.iv, (self.count - 1).to_bytes(12, "big")))

    def update(self):
        self.__init__(expand(self.secret, b"traffic upd", b"", 32))


def message(kind, body):
    return bytes([kind]) + len(body).to_bytes(3, "big") + body


def plain(kind, body):
    return bytes([kind, 3, 3]) + struct.pack(">H", len(body)) + body


CCS = plain(20, b"\x01")
KEY_UPDATE, KEY_UPDATE_REQUEST = message(24, b"\0"), message(24, b"\1")
TICKET = lambda lifetime: message(4, struct.pack(">II", lifetime, 0) + b"\x01n" + b"\x00\x04abcd" + b"\0\0")


class Scripted(threading.Thread):
    """A TLS_AES_128_GCM_SHA256 and X25519 server with an ECDSA certificate.

    `hello` may replace the ServerHello and `noise` precedes the encrypted
    flight. `serve(peer)` runs after the handshake; `seen` collects
    (content type, content) of every client record."""

    def __init__(self, serve, hello=None, noise=b""):
        super().__init__(daemon=True)
        self.serve, self.hello, self.noise = serve, hello, noise
        self.seen, self.error, self.inbox = [], None, b""
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.start()

    def run(self):
        try:
            self.raw, _ = self.listener.accept()
            self.raw.settimeout(20)
            self.handshake()
            self.serve(self)
        except Exception as error:
            self.error = error
        finally:
            self.raw.close()
            self.listener.close()

    def record(self):
        header = exactly(self.raw, 5)
        return header, exactly(self.raw, int.from_bytes(header[3:], "big"))

    def handshake(self):
        _, first = self.record()
        session = first[39:39 + first[38]]
        shares = first.index(b"\x00\x1d\x00\x20") + 4
        private = x25519.X25519PrivateKey.generate()
        share = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        extensions = b"\x00\x2b\x00\x02\x03\x04" + b"\x00\x33\x00\x24\x00\x1d\x00\x20" + share
        answer = message(2, b"\x03\x03" + os.urandom(32) + bytes([len(session)]) + session + b"\x13\x01\x00"
                         + struct.pack(">H", len(extensions)) + extensions)
        if self.hello:
            self.raw.sendall(self.hello(session))
            self.after()
            self.serve = lambda _: None
            return
        self.raw.sendall(plain(22, answer) + self.noise)
        digest = lambda data: hashlib.sha256(data).digest()
        transcript = first + answer
        shared = private.exchange(x25519.X25519PublicKey.from_public_bytes(first[shares:shares + 32]))
        early = extract(bytes(32), bytes(32))
        secret = extract(expand(early, b"derived", digest(b""), 32), shared)
        self.reader = Keys(expand(secret, b"c hs traffic", digest(transcript), 32))
        self.writer = Keys(expand(secret, b"s hs traffic", digest(transcript), 32))
        pem = x509.load_pem_x509_certificate((IDS["p256"] / "leaf.pem").read_bytes())
        der = pem.public_bytes(serialization.Encoding.DER)
        key = serialization.load_pem_private_key((IDS["p256"] / "key.pem").read_bytes(), None)
        entry = len(der).to_bytes(3, "big") + der + b"\0\0"
        flight = message(8, b"\x00\x0f\x00\x10\x00\x0b\x00\x09\x08http/1.1") + message(11, b"\0" + len(entry).to_bytes(3, "big") + entry)
        signed = b" " * 64 + b"TLS 1.3, server CertificateVerify\0" + digest(transcript + flight)
        signature = key.sign(signed, ec.ECDSA(hashes.SHA256()))
        flight += message(15, b"\x04\x03" + struct.pack(">H", len(signature)) + signature)
        flight += message(20, hmac.new(expand(self.writer.secret, b"finished", b"", 32), digest(transcript + flight), hashlib.sha256).digest())
        self.send(22, flight)
        if self.serve is None:
            self.serve = lambda _: None
            self.after()
            return
        transcript += flight
        master = extract(expand(secret, b"derived", digest(b""), 32), bytes(32))
        while True:
            header, body = self.record()
            if header[0] == 23:
                break
        kind, finished = self.open(header, body)
        assert kind == 22 and finished[0] == 20
        self.reader = Keys(expand(master, b"c ap traffic", digest(transcript), 32))
        self.writer = Keys(expand(master, b"s ap traffic", digest(transcript), 32))

    def seal(self, kind, content):
        header = bytes([23, 3, 3]) + struct.pack(">H", len(content) + 17)
        return header + self.writer.aead.encrypt(self.writer.nonce(), content + bytes([kind]), header)

    def send(self, kind, content):
        self.raw.sendall(self.seal(kind, content))

    def open(self, header, body):
        inner = self.reader.aead.decrypt(self.reader.nonce(), body, header).rstrip(b"\0")
        return inner[-1], inner[:-1]

    def receive(self):
        header, body = self.record()
        kind, content = self.open(header, body) if header[0] == 23 else (header[0], body)
        self.seen.append((kind, content))
        if kind == 22:
            self.reader.update()
        return kind, content

    def data(self, count):
        while len(self.inbox) < count:
            kind, content = self.receive()
            if kind == 23:
                self.inbox += content
        out, self.inbox = self.inbox[:count], self.inbox[count:]
        return out

    def after(self):
        """Collects alerts until the client closes."""
        try:
            while True:
                self.receive()
        except (EOFError, OSError):
            pass

    def updates(self):
        return [content for kind, content in self.seen if kind == 22]


def scripted(label, serve, check, size=100, hello=None, noise=b"", **options):
    peer = Scripted(serve, hello, noise)
    code, output, seconds = client(peer.port, size=size, **options)
    peer.join(10)
    ok = code == 0 and peer.error is None and check(output, peer)
    return label, ok, f"{output} {peer.error!r} {[(k, c[:8]) for k, c in peer.seen[-6:]]} {seconds:.1f}s"


def after_echo(action):
    def serve(peer):
        peer.send(23, peer.data(100))
        action(peer)
        peer.after()
    return serve


def unanswered(peer):
    """Never answers the client's KeyUpdate request."""
    peer.data(100)
    for at in range(0, 100, 10):
        peer.send(23, pattern(100)[at:at + 10])
    peer.after()


def answered(peer):
    """Answers each request; the client asks again under the new key."""
    peer.data(100)
    for at in range(0, 100, 10):
        peer.send(23, pattern(100)[at:at + 10])
        time.sleep(0.02)
        if at in (30, 60):
            assert peer.receive() == (22, KEY_UPDATE_REQUEST)
            peer.send(22, KEY_UPDATE)
            peer.writer.update()
    peer.after()


def ended_first(peer):
    """close_notify arrives in the same segment as the final data."""
    peer.data(100)
    peer.raw.sendall(peer.seal(23, pattern(100)) + peer.seal(21, b"\1\0"))
    peer.after()


def old_hello(together):
    def build(session):
        body = b"\x03\x03" + os.urandom(32) + bytes([len(session)]) + session + b"\xc0\x2f\x00" + b"\x00\x05\xff\x01\x00\x01\x00"
        rest = message(11, bytes(300))
        return plain(22, message(2, body) + (rest if together else b"")) + (b"" if together else plain(22, rest))
    return build


def refused(reason):
    return lambda output, peer: output == [f"connect-error=local {reason}", "done", ""] and (21, bytes([2, reason])) in peer.seen


def read_failure(reason, received=100):
    return lambda output, peer: output[-5:-2] == [f"received={received} same=true", f"read-error=local {reason}", "again=closed"]


def idle_is(answer):
    return lambda output, peer: f"idle={answer}" in output


def never_reads(peer):
    time.sleep(3)


def spoiled(peer):
    peer.data(100)
    peer.send(23, pattern(50))
    peer.send(22, KEY_UPDATE + TICKET(60))
    peer.after()


def flood(peer):
    peer.data(100)
    peer.raw.sendall(b"".join(peer.seal(23, b"") for _ in range(40)))
    peer.after()


GOOD = "connected http=true absent=false"


def complete(size):
    return [GOOD, f"sent={size}", "shutdown", f"end received={size} same=true", "done", ""]


def expect(name, result, lines, extra=True):
    code, output, seconds = result
    ok = code == 0 and output == lines and extra is True
    return name, ok, "" if ok else f"code={code} output={output} extra={extra} seconds={seconds:.1f}"


def positive(label, size=5000, server=None, relay=None, **options):
    server = server or {}
    peer = Server(echo(size, **({"chunk": server.pop("chunk")} if "chunk" in server else {})), **server)
    port = Relay(peer.port, *relay).port if relay else peer.port
    result = client(port, trust=server.get("name", "p256"), size=size, **options)
    peer.join(10)
    return expect(label, result, complete(size), peer.error is None or repr(peer.error))


def failure(label, reason, size=5000, relay=None, server=None, peer_alert=None, limit=None, body=None, **options):
    peer = Server(body or echo(size), **(server or {}))
    port = Relay(peer.port, *relay).port if relay else peer.port
    result = client(port, size=size, **options)
    peer.join(10)
    extra = True
    if peer_alert:
        extra = peer_alert in repr(peer.error) or repr(peer.error)
    if limit and not limit[0] <= result[2] <= limit[1]:
        extra = f"took {result[2]:.1f}s"
    return expect(label, result, [f"connect-error={reason}", "done", ""], extra)


def suite(name):
    peer = OpenSsl("-tls1_3", "-ciphersuites", name, "-rev")
    code, output, _ = client(peer.port, size=16)
    text = peer.finish()
    return "suite " + name, code == 0 and output[0] == GOOD and name in text, f"{output} {text[-300:]}"


def key_updates():
    """The server updates its keys in both forms around the data it sends.

    On Windows s_server waits for standard input before it reads the socket
    again, so only Linux can check the client's answer to the request.
    """
    peer = OpenSsl("-tls1_3", "-msg")
    linux = os.name != "nt"
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(client, peer.port, size=4, idle=2)
        for command in (b"k\n", b"K\n", b"k\n", pattern(4)):
            time.sleep(0.3)
            peer.process.stdin.write(command)
            peer.process.stdin.flush()
        time.sleep(1.5)
        peer.process.stdin.close()
        code, output, _ = running.result(30)
    text = peer.finish()
    sent = text.count(">>> TLS 1.3, Handshake [length 0005], KeyUpdate")
    answered = text.count("<<< TLS 1.3, Handshake [length 0005], KeyUpdate")
    ok = code == 0 and output[:5] == [GOOD, "sent=4", "idle=true", "sent=1", "shutdown"] and sent >= 2
    return "openssl KeyUpdate", ok and (answered == 1 or not linux), f"{output} sent={sent} answered={answered}"


def client_certificate_request():
    peer = OpenSsl("-tls1_3", "-verify", "1", "-rev")
    code, output, _ = client(peer.port, size=16)
    text = peer.finish()
    return "optional client certificate", code == 0 and output[0] == GOOD and "sent=16" in output, f"{output} {text[-300:]}"


def reuse(label, action, answer):
    def serve(secure):
        data = exactly(secure, 100)
        secure.sendall(data)
        action(secure)
        time.sleep(1.2)
        try:
            secure.unwrap()
        except (OSError, ssl.SSLError):
            pass
    peer = Server(serve)
    code, output, _ = client(peer.port, size=100, idle=1)
    return "idle " + label, code == 0 and f"idle={answer}" in output, str(output)


def record_edit(position):
    def change(direction, offset, data):
        if direction == "down" and offset <= position < offset + len(data):
            data = bytearray(data)
            data[position - offset] ^= 1
        return bytes(data)
    return change


def cut(position, result, direction="down"):
    def change(way, offset, data):
        return result if way == direction and offset + len(data) > position else data
    return change


def broken_body(label, result, reason, wait=15000, limit=None):
    """Fails after the handshake, inside the echoed body."""
    size = 200000
    peer = Server(echo(size, 5000))
    port = Relay(peer.port, cut(60000, result) if result != "flip" else record_edit(60000)).port
    code, output, seconds = client(port, size=size, wait=wait)
    ok = (code == 0 and output[:2] == [GOOD, f"sent={size}"] and output[2].startswith("received=")
          and output[2].endswith("same=true") and output[3:] == [f"read-error={reason}", "again=closed", "done", ""])
    return label, ok and (not limit or limit[0] <= seconds <= limit[1]), f"{output} {seconds:.1f}s"


def plaintext_alert():
    listener = socket.create_server(("127.0.0.1", 0))

    def serve():
        raw, _ = listener.accept()
        raw.recv(65536)
        raw.sendall(bytes([21, 3, 3, 0, 2, 2, 40]))
        time.sleep(0.3)
        raw.close()
    threading.Thread(target=serve, daemon=True).start()
    return expect("plaintext alert", client(listener.getsockname()[1]), ["connect-error=peer 40", "done", ""])


def garbage(label, data, reason):
    listener = socket.create_server(("127.0.0.1", 0))
    seen = []

    def serve():
        raw, _ = listener.accept()
        raw.settimeout(5)
        raw.recv(65536)
        raw.sendall(data)
        try:
            seen.append(raw.recv(100))
        except OSError:
            seen.append(b"")
        raw.close()
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    result = client(listener.getsockname()[1])
    thread.join(10)
    alert = seen and seen[0][:5] == bytes([21, 3, 3, 0, 2])
    return expect(label, result, [f"connect-error={reason}", "done", ""], bool(alert) or repr(seen))


def sni(host, expected):
    peer = Server(echo(10))
    client(peer.port, host=host, size=10)
    peer.join(5)
    return f"sni host {host}", peer.sni == expected, repr(peer.sni)


def no_alpn():
    peer = Server(echo(10), alpn=())
    result = client(peer.port, size=10)
    return expect("no alpn", result, ["connected http=false absent=true"] + complete(10)[1:])


MIB = 1 << 20
CASES = [
    lambda: positive("p256 chain"),
    lambda: positive("rsa chain", server={"name": "rsa"}),
    lambda: positive("ed25519 chain", server={"name": "ed25519"}),
    lambda: positive("p256 share", group=1),
    lambda: positive("hello retry", server={"groups": "prime256v1"}),
    lambda: positive("one byte", size=1),
    lambda: positive("one record", size=16384),
    lambda: positive("one byte more", size=16385),
    lambda: positive("one MiB", size=MIB, wait=40000),
    lambda: positive("own KeyUpdate", size=200000, rekey=3, server={"chunk": 5000}, wait=40000),
    lambda: positive("one-byte segments", size=1500, relay=(lambda d, o, b: b, 1)),
    lambda: suite("TLS_AES_128_GCM_SHA256"),
    lambda: suite("TLS_AES_256_GCM_SHA384"),
    lambda: suite("TLS_CHACHA20_POLY1305_SHA256"),
    key_updates, client_certificate_request, no_alpn, plaintext_alert,
    lambda: sni(0, "peer.test"),
    lambda: sni(2, None),
    lambda: failure("wrong host", "local 42", host=1, peer_alert="BAD_CERTIFICATE"),
    lambda: failure("address host", "local 42", host=2, peer_alert="BAD_CERTIFICATE"),
    lambda: failure("unknown root", "local 48", trust="other", peer_alert="UNKNOWN_CA"),
    lambda: failure("expired leaf", "local 45", trust="expired", server={"name": "expired"}, peer_alert="CERTIFICATE_EXPIRED"),
    lambda: failure("tls 1.2 only", "peer 70", server={"version": ssl.TLSVersion.TLSv1_2}),
    lambda: failure("flipped handshake", "local 20", relay=(record_edit(300),), peer_alert="BAD_RECORD_MAC"),
    lambda: failure("cut handshake", "truncated", relay=(cut(200, None),)),
    lambda: failure("stalled handshake", "timed-out", relay=(cut(0, False),), wait=1500, limit=(1.3, 4)),
    lambda: failure("cancelled", "cancelled", cancelled=1),
    lambda: broken_body("flipped body", "flip", "local 20"),
    lambda: broken_body("cut body", None, "truncated"),
    lambda: broken_body("stalled body", False, "timed-out", wait=6000, limit=(5.5, 12)),
    lambda: garbage("not tls", b"HTTP/1.1 400 Bad Request\r\n\r\n" + bytes(2000), "local 10"),
    # Read as a record header, this banner announces 11,570 more bytes.
    lambda: garbage("another protocol's banner", b"SSH-2.0-server\r\n", "local 10"),
    lambda: garbage("oversized record", bytes([22, 3, 3, 255, 255]) + bytes(200), "local 22"),
    lambda: garbage("empty handshake record", bytes([22, 3, 3, 0, 0]), "local 10"),
    lambda: garbage("compatibility flood", bytes([20, 3, 3, 0, 1, 1]) * 40, "local 10"),
    lambda: scripted("scripted echo", after_echo(lambda p: p.send(21, b"\1\0")),
                     lambda o, p: o == complete(100) and (21, b"\1\0") in p.seen),
    lambda: scripted("close announces the end", after_echo(lambda p: None),
                     lambda o, p: o == [GOOD, "sent=100", "done", ""] and p.seen[-1] == (21, b"\1\0"), idle=4),
    lambda: scripted("one outstanding request", unanswered,
                     lambda o, p: p.updates() == [KEY_UPDATE_REQUEST], rekey=3, wait=2500),
    lambda: scripted("requests again under a new key", answered,
                     lambda o, p: p.updates() == [KEY_UPDATE_REQUEST] * 2 and "shutdown" in o, rekey=3, wait=2500),
    lambda: scripted("no request after the end", ended_first,
                     lambda o, p: o == complete(100) and not p.updates(), rekey=1),
    lambda: scripted("answers one request", after_echo(lambda p: (p.send(22, KEY_UPDATE_REQUEST), p.writer.update())),
                     lambda o, p: p.updates() == [KEY_UPDATE] and "idle=true" in o, idle=2, wait=2500),
    lambda: scripted("bytes after KeyUpdate", spoiled,
                     lambda o, p: read_failure(10, 50)(o, p) and p.seen[-1] == (21, bytes([2, 10]))),
    lambda: scripted("ticket for a week", after_echo(lambda p: p.send(22, TICKET(604800))), idle_is("true"), idle=1, wait=2500),
    lambda: scripted("ticket beyond a week", after_echo(lambda p: p.send(22, TICKET(604801))), read_failure(47)),
    lambda: scripted("ticket lifetime top bit", after_echo(lambda p: p.send(22, TICKET(0x80000001))), read_failure(47)),
    lambda: scripted("partial record", after_echo(lambda p: p.raw.sendall(p.seal(22, TICKET(60))[:20])), idle_is("false"), idle=1),
    lambda: scripted("partial message", after_echo(lambda p: p.send(22, TICKET(60)[:9])), idle_is("false"), idle=1),
    lambda: scripted("unread plaintext", after_echo(lambda p: p.send(21, b"\1\0")),
                     lambda o, p: o[2:4] == ["first=7 idle=false", "shutdown"] and o[4] == "idle=false", idle=3),
    lambda: scripted("empty record flood", flood, read_failure(10, 0)),
    lambda: scripted("tls 1.2 hello alone", None, refused(70), hello=old_hello(False)),
    lambda: scripted("tls 1.2 flight in one record", None, refused(70), hello=old_hello(True)),
    lambda: scripted("flight after compatibility record", after_echo(lambda p: p.send(21, b"\1\0")),
                     lambda o, p: o == complete(100), noise=CCS * 2),
    lambda: scripted("compatibility flood in the flight", None,
                     lambda o, p: o == ["connect-error=local 10", "done", ""], noise=CCS * 5000),
    lambda: scripted("peer that never reads", never_reads,
                     lambda o, p: "send-error=timed-out" in o and "again=closed" in o, size=16 * MIB, wait=2000),
    lambda: garbage("record above 16,384 bytes", plain(22, bytes([2, 0, 80, 0]) + bytes(16400)), "local 22"),
    lambda: reuse("tickets only", lambda s: None, "true"),
    lambda: reuse("unasked data", lambda s: s.sendall(b"x"), "false"),
    lambda: reuse("peer closed", lambda s: s.unwrap(), "false"),
]


def guarded(case):
    # A failed side condition is reported as text in place of True.
    try:
        name, ok, detail = case()
        return name, ok is True, detail or repr(ok)
    except Exception as error:
        return getattr(case, "__name__", "case"), False, repr(error)


try:
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(guarded, CASES))
finally:
    shutil.rmtree(ROOT, ignore_errors=True)
for name, ok, detail in results:
    if not ok:
        print(f"FAIL {name}: {detail}")
print(f"{sum(ok for _, ok, _ in results)}/{len(results)} passed")
sys.exit(0 if all(ok for _, ok, _ in results) else 1)
