"""Runs the TLS server probe against independent TLS clients.

usage: run.py <server executable> [openssl executable] [Sollang client executable]

Peers are Python's ssl module, `openssl s_client`, Node.js and curl when they
are installed, the Sollang client of ../tls-stream-client, and `Scripted`, a
small TLS 1.3 client that can break the protocol. All certificates are created
for the run and removed with its temporary directory.
"""
import hashlib, hmac, os, pathlib, shutil, socket, ssl, struct, subprocess, sys, tempfile, time
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from peer import CURRENT, RAW, ROOT, Identity, exactly, free_port, p256, pattern, run

EXE = os.path.abspath(sys.argv[1])
OPENSSL = (sys.argv[2] if len(sys.argv) > 2 else "") or shutil.which("openssl")
CLIENT = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else None
ALPN = b"\x08http/1.1"
IDS = {"p256": Identity("p256", p256, 0), "chain": Identity("chain", p256, 0, True),
       "ed25519": Identity("ed25519", ed25519.Ed25519PrivateKey.generate, 1),
       "long": Identity("long", p256, 0, True, 330)}


class Server:
    """One run of the probe. alpn: 0 requires, 1 allows absence, 2 names no protocol."""

    def __init__(self, name="p256", alpn=0, rekey=1048576, wait=15000, cancelled=0, mode=0, limit=0, chain=None, key=None, kind=None):
        identity = IDS[name]
        self.port = free_port()
        folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        kind = identity.kind if kind is None else kind
        (folder / "case.bin").write_bytes(struct.pack("<8I", self.port, kind, alpn, rekey, wait, cancelled, mode, limit))
        identity.write(folder, chain, key)
        self.process = subprocess.Popen([EXE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=folder)
        CURRENT.server = self
        self.first = self.process.stdout.readline().strip()

    def finish(self):
        try:
            output, _ = self.process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            return ["hung"]
        return output.split("\n") + ([f"exit {self.process.returncode}"] if self.process.returncode else [])


def python_client(server, trust="p256", size=5000, alpn=("http/1.1",), version=None, ciphers=None, chunk=8192, resume=False):
    context = ssl.create_default_context(cafile=str(IDS[trust].root))
    if alpn:
        context.set_alpn_protocols(list(alpn))
    if version:
        context.maximum_version = version
    with socket.create_connection(("127.0.0.1", server.port), 20) as raw:
        with context.wrap_socket(raw, server_hostname="peer.test") as secure:
            data, back = pattern(size), b""
            for at in range(0, size, chunk):
                part = data[at:at + chunk]
                secure.sendall(part)
                back += exactly(secure, len(part))
            details = secure.version(), secure.cipher()[0], secure.selected_alpn_protocol()
            secure.unwrap()
            return back == data, details


def ended(size, http="true", absent="false"):
    return [f"accepted http={http} absent={absent}", f"end received={size}", "shutdown", "done", ""]


def python_case(label, name="p256", size=5000, alpn=("http/1.1",), chosen="http/1.1", policy=0, ciphers=None, lines=None, **options):
    def run():
        server = Server(name, policy, **options)
        same, details = python_client(server, name, size, alpn)
        output = server.finish()
        expected = lines or ended(size, "true" if chosen == "http/1.1" else "false", "false" if chosen else "true")
        return label, same and details[0] == "TLSv1.3" and details[2] == chosen and output == expected, f"{same} {details} {output}"
    return run


def refused_python(label, result, alpn, policy=0, version=None, name="p256"):
    def run():
        server, error = Server(name, policy), None
        try:
            python_client(server, name, 100, alpn, version)
        except (ssl.SSLError, OSError) as failure:
            error = str(failure)
        output = server.finish()
        return label, error is not None and output == [result, "done", ""], f"{error} {output}"
    return run


def openssl_case(label, options, name="p256", expect=(), text=b"hello over tls\n", lines=None):
    """On Windows, s_client polls its input once a second and takes everything
    after a command letter as part of the command, so the lines are spaced."""
    def run():
        server = Server(name)
        command = [OPENSSL, "s_client", "-connect", f"127.0.0.1:{server.port}", "-CAfile", str(IDS[name].root), "-servername",
                   "peer.test", "-verify_return_error", "-alpn", "http/1.1", "-tls1_3", *options]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        for line in text.splitlines(True):
            time.sleep(1.3)
            process.stdin.write(line)
            process.stdin.flush()
        time.sleep(1.3)
        shown, _ = process.communicate(b"Q\n", timeout=20)
        output = server.finish()
        ok = all(item.encode() in shown for item in expect) and output[:1] == ["accepted http=true absent=false"]
        ok = ok and (lines(output) if lines else output == ended(len(text)))
        return label, ok, f"{output} {shown[-600:]!r}"
    return run


def tool(label, command, check, name="p256", **options):
    def run():
        server = Server(name, **options)
        done = subprocess.run(command(server.port, IDS[name]), capture_output=True, timeout=25)
        output = server.finish()
        return label, check(done, output), f"{done.returncode} {done.stdout[-200:]!r} {done.stderr[-300:]!r} {output}"
    return run


NODE = """
const tls=require('tls'),fs=require('fs');const size=300000;const data=Buffer.alloc(size,7);let got=0;
const s=tls.connect({port:+process.argv[1],host:'127.0.0.1',servername:'peer.test',ca:fs.readFileSync(process.argv[2]),ALPNProtocols:['http/1.1'],minVersion:'TLSv1.3'},()=>{
console.log(s.getProtocol(),s.alpnProtocol,s.authorized);let at=0;const push=()=>{if(at<size){s.write(data.subarray(at,at+10000));at+=10000}};s.on('data',d=>{got+=d.length;if(got===at)push();if(got===size){console.log('echoed',got);s.end()}});push()});
s.on('error',e=>{console.log('error',e.code);process.exit(3)});
"""


def expand(secret, label, context, length):
    name = b"tls13 " + label
    info = struct.pack(">HB", length, len(name)) + name + bytes([len(context)]) + context
    return hmac.new(secret, info + b"\1", hashlib.sha256).digest()[:length]


def extract(salt, key):
    return hmac.new(salt, key, hashlib.sha256).digest()


class Keys:
    def __init__(self, secret):
        self.secret, self.sequence = secret, 0
        self.aead, self.iv = AESGCM(expand(secret, b"key", b"", 16)), expand(secret, b"iv", b"", 12)

    def nonce(self):
        value = int.from_bytes(self.iv, "big") ^ self.sequence
        self.sequence += 1
        return value.to_bytes(12, "big")

    def update(self):
        self.__init__(expand(self.secret, b"traffic upd", b"", 32))


def message(kind, body):
    return bytes([kind]) + len(body).to_bytes(3, "big") + body


def plain(kind, body):
    return bytes([kind, 3, 3]) + struct.pack(">H", len(body)) + body


def extension(kind, data):
    return struct.pack(">HH", kind, len(data)) + data


def listed(data):
    return struct.pack(">H", len(data)) + data


class Scripted:
    """A client whose hello and flight each case can change."""

    def __init__(self, port):
        self.raw = socket.create_connection(("127.0.0.1", port), 20)
        self.private = x25519.X25519PrivateKey.generate()
        self.share = self.private.public_key().public_bytes(RAW, serialization.PublicFormat.Raw)
        self.random, self.session = os.urandom(32), os.urandom(32)
        self.transcript = b""

    def hello(self, versions=b"\x02\x03\x04", suites=b"\x13\x01", groups=b"\x00\x1d\x00\x17", schemes=b"\x04\x03\x08\x07",
              shares=None, alpn=ALPN, extra=(), drop=(), last=(), session=None, compression=b"\1\0"):
        shares = extension(29, self.share) if shares is None else shares
        items = [(43, versions), (10, listed(groups)), (13, listed(schemes)), (51, listed(shares)), (16, listed(alpn) if alpn else b"")]
        items = [item for item in items if item[0] not in drop and item[1] != b""] + list(extra) + list(last)
        session = self.session if session is None else session
        return message(1, b"\x03\x03" + self.random + bytes([len(session)]) + session + listed(suites) + compression
                       + listed(b"".join(extension(*item) for item in items)))

    def record(self):
        header = exactly(self.raw, 5)
        return header, exactly(self.raw, int.from_bytes(header[3:], "big"))

    def start(self, hello=None, split=0, before=b""):
        hello = hello or self.hello()
        self.transcript += hello
        parts = [hello[at:at + split] for at in range(0, len(hello), split)] if split else [hello]
        self.raw.sendall(before + b"".join(plain(22, part) for part in parts))
        header, body = self.record()
        assert header[0] == 22 and body[0] == 2, (header, body[:4])
        return body

    def retried(self, second, before=b"", first=None):
        """Expects a retry for X25519 and sends `second`."""
        retry = self.start(first or self.hello(shares=b""))
        assert retry[6:14] == bytes.fromhex("cf21ad74e59a6111") and extension(51, b"\0\x1d") in retry, retry
        self.transcript = message(254, hashlib.sha256(self.transcript).digest()) + retry
        assert self.record() == (b"\x14\3\3\0\1", b"\1")
        return self.start(second, before=before)

    def keys(self, answer):
        self.transcript += answer
        share = answer[answer.index(b"\x00\x33\x00\x24\x00\x1d\x00\x20") + 8:][:32]
        digest = lambda data: hashlib.sha256(data).digest()
        early = extract(bytes(32), bytes(32))
        secret = extract(expand(early, b"derived", digest(b""), 32), self.private.exchange(x25519.X25519PublicKey.from_public_bytes(share)))
        self.writer = Keys(expand(secret, b"c hs traffic", digest(self.transcript), 32))
        self.reader = Keys(expand(secret, b"s hs traffic", digest(self.transcript), 32))
        flight = b""
        while True:
            kind, content = self.receive()
            if kind == 20:
                continue
            assert kind == 22, (kind, content)
            flight += content
            messages, at = [], 0
            while at + 4 <= len(flight) and at + 4 + int.from_bytes(flight[at + 1:at + 4], "big") <= len(flight):
                messages.append(flight[at])
                at += 4 + int.from_bytes(flight[at + 1:at + 4], "big")
            if messages[-1:] == [20]:
                break
        assert messages == [8, 11, 15, 20] and at == len(flight), messages
        self.transcript += flight
        master = extract(expand(secret, b"derived", digest(b""), 32), bytes(32))
        self.reader = Keys(expand(master, b"s ap traffic", digest(self.transcript), 32))
        self.next = Keys(expand(master, b"c ap traffic", digest(self.transcript), 32))

    def finished(self):
        return message(20, hmac.new(expand(self.writer.secret, b"finished", b"", 32), hashlib.sha256(self.transcript).digest(), hashlib.sha256).digest())

    def establish(self):
        self.keys(self.start())
        self.send(22, self.finished())
        self.writer = self.next

    def seal(self, kind, content):
        header = bytes([23, 3, 3]) + struct.pack(">H", len(content) + 17)
        return header + self.writer.aead.encrypt(self.writer.nonce(), content + bytes([kind]), header)

    def send(self, kind, content):
        self.raw.sendall(self.seal(kind, content))

    def receive(self):
        header, body = self.record()
        if header[0] != 23 or not hasattr(self, "reader"):
            return header[0], body
        inner = self.reader.aead.decrypt(self.reader.nonce(), body, header).rstrip(b"\0")
        return inner[-1], inner[:-1]

    def rest(self):
        seen = []
        try:
            while True:
                seen.append(self.receive())
        except (EOFError, OSError):
            return seen


def scripted(label, action, result, alert=None, **options):
    """`action` returns the last records seen by the client."""
    def run():
        server = Server(**options)
        began = time.monotonic()
        peer = Scripted(server.port)
        error, seen = None, []
        try:
            seen = action(peer) or []
        except Exception as failure:
            error = failure
        if not peer.raw._closed:
            seen += peer.rest()
        peer.raw.close()
        output = server.finish()
        ok = output == [*result, "done", ""] and (alert is None or (21, bytes([2, alert])) in seen) and time.monotonic() - began < 12
        return label, ok, f"{output} {seen[-3:]} {error!r}"
    return run


def refuses(label, alert, hello, **options):
    """The server answers this first hello with one plaintext alert."""
    def action(peer):
        try:
            peer.start(hello(peer))
        except AssertionError as failure:
            header, body = failure.args[0]
            return [(header[0], body)]
    return scripted(label, action, [f"accept-error=local {alert}"], alert, **options)


def after_flight(label, alert, act, **options):
    def action(peer):
        peer.keys(peer.start())
        act(peer)
    return scripted(label, action, [f"accept-error=local {alert}"], alert, **options)


def established(label, act, result, alert=None, **options):
    def action(peer):
        peer.establish()
        return act(peer)
    return scripted(label, action, ["accepted http=true absent=false", *result], alert, **options)


def echo_after(prepare):
    """Completes a handshake that `prepare` shaped, then echoes and closes."""
    def action(peer):
        prepare(peer)
        peer.send(22, peer.finished())
        peer.writer = peer.next
        peer.send(23, b"ping")
        assert peer.receive() == (23, b"ping")
        peer.send(21, b"\1\0")
    return action


OK = ["accepted http=true absent=false", "end received=4", "shutdown"]


def retry_then(change=lambda peer: peer.hello(), before=b"", first=lambda peer: peer.hello(shares=b"")):
    return lambda peer: peer.keys(peer.retried(change(peer), before, first(peer)))


def refused_retry(label, change, alert=47):
    def action(peer):
        try:
            peer.retried(change(peer))
        except AssertionError as failure:
            if not failure.args or not isinstance(failure.args[0], tuple):
                raise
            header, body = failure.args[0]
            return [(header[0], body)]
    return scripted(label, action, [f"accept-error=local {alert}"], alert)


def silent(peer):
    peer.raw.sendall(plain(22, peer.hello())[:40])


def trickle(peer):
    data = plain(22, peer.hello())
    for at in range(0, 40):
        peer.raw.sendall(data[at:at + 1])
        time.sleep(0.05)


def vanish(peer):
    peer.raw.sendall(plain(22, peer.hello()))
    peer.raw.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii" if os.name != "nt" else "hh", 1, 0))
    peer.raw.close()


def leave(peer):
    peer.keys(peer.start())
    peer.raw.shutdown(socket.SHUT_WR)


def key_update(request):
    def act(peer):
        peer.send(22, message(24, bytes([request])))
        peer.writer.update()
        peer.send(23, b"ping")
        if request:
            assert peer.receive() == (22, message(24, b"\0"))
            peer.reader.update()
        assert peer.receive() == (23, b"ping")
        peer.send(21, b"\1\0")
    return act


def asked_to_rekey(peer):
    """The server asks for new keys after four records in each direction."""
    asked = 0
    for _ in range(12):
        peer.send(23, b"ping")
        while True:
            kind, content = peer.receive()
            if kind == 23:
                assert content == b"ping"
                break
            assert kind == 22 and content[:4] == b"\x18\0\0\1", (kind, content)
            peer.reader.update()
            if content[4] == 1:
                asked += 1
                peer.send(22, message(24, b"\0"))
                peer.writer.update()
    assert asked >= 2, asked
    peer.send(21, b"\1\0")


def fixed_identity(label, result, **options):
    def run():
        server = Server(**options)
        server.process.wait(10)
        return label, server.first == f"setup-error={result}", server.first
    return run


def sollang(label, name, group):
    def run():
        server = Server(name)
        folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        shutil.copy(IDS[name].folder / "root.der", folder)
        (folder / "case.bin").write_bytes(struct.pack("<8I", server.port, 0, group, 1048576, 100000, 0, 15000, 0))
        done = subprocess.run([CLIENT], capture_output=True, text=True, cwd=folder, timeout=30)
        output = server.finish()
        lines = done.stdout.split("\n")
        return label, output == ended(100000) and "end received=100000 same=true" in lines, f"{lines} {output}"
    return run


GREASE = [(0x2A2A, b""), (0xFAFA, b"\0")]
P256_SHARE = lambda: extension(23, p256().public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
PSK = (41, listed(listed(b"ticket") + bytes(4)) + listed(b"\x20" + bytes(32)))
EARLY = plain(23, os.urandom(5000)) + plain(23, os.urandom(5000))

cases = [
    python_case("python p256"), python_case("python ed25519", "ed25519"), python_case("python intermediate", "chain"),
    python_case("python 24 KiB chain", "long"), python_case("python empty", size=0), python_case("python 2 MiB", size=2 << 20),
    python_case("second protocol", alpn=("other",), chosen="other"),
    python_case("server preference", alpn=("other", "http/1.1")),
    python_case("absent alpn allowed", alpn=(), chosen=None, policy=1),
    python_case("server without alpn", alpn=("http/1.1",), chosen=None, policy=2),
    python_case("rekeys often", size=300000, rekey=3),
    refused_python("absent alpn required", "accept-error=local 120", ()),
    refused_python("unknown alpn", "accept-error=local 120", ("h2",)),
    refused_python("unknown alpn, absence allowed", "accept-error=local 120", ("h2",), 1),
    refused_python("tls 1.2 client", "accept-error=local 70", ("http/1.1",), version=ssl.TLSVersion.TLSv1_2),
    fixed_identity("empty chain", "empty-chain", chain=[]),
    fixed_identity("nine certificates", "chain-too-long", chain=IDS["p256"].chain * 9),
    fixed_identity("damaged certificate", "invalid-certificate", chain=[IDS["p256"].chain[0][:-9]]),
    fixed_identity("damaged intermediate", "invalid-certificate", chain=[IDS["p256"].chain[0], b"\x30\x03\1\2\3"]),
    fixed_identity("wrong scalar", "key-mismatch", key=(7).to_bytes(32, "big")),
    fixed_identity("wrong key kind", "key-mismatch", kind=1),
    fixed_identity("ed25519 leaf with p256 key", "key-mismatch", chain=IDS["ed25519"].chain),
    scripted("scripted echo", echo_after(lambda peer: peer.keys(peer.start())), OK),
    scripted("hello split over records", echo_after(lambda peer: peer.keys(peer.start(split=50))), OK),
    scripted("no session id", echo_after(lambda peer: peer.keys(peer.start(peer.hello(session=b"")))), OK),
    scripted("unknown extensions, suites and groups", echo_after(lambda peer: peer.keys(peer.start(peer.hello(
        versions=b"\x06\x5a\x5a\x03\x04\x03\x03", suites=b"\x1a\x1a\xc0\x2f\x13\x01", groups=b"\xba\xba\x11\xec\0\x1d", extra=GREASE,
        shares=extension(0xBABA, b"\0") + extension(29, peer.share))))), OK),
    scripted("unusable ticket", echo_after(lambda peer: peer.keys(peer.start(peer.hello(extra=[(45, b"\1\1")], last=[PSK])))), OK),
    scripted("change cipher spec before finished", echo_after(lambda peer: (peer.keys(peer.start()), peer.raw.sendall(plain(20, b"\1")))), OK),
    scripted("early data refused", echo_after(lambda peer: (peer.keys(peer.start(peer.hello(extra=[(45, b"\1\1"), (42, b"")], last=[PSK]))), peer.raw.sendall(EARLY))), OK),
    scripted("retry", echo_after(retry_then()), OK),
    scripted("retry with early data", echo_after(retry_then(lambda peer: peer.hello(extra=[(45, b"\1\1")], last=[PSK]), EARLY,
                                                             lambda peer: peer.hello(shares=b"", extra=[(45, b"\1\1"), (42, b"")], last=[PSK]))), OK),
    scripted("retry with padding and change cipher spec", echo_after(retry_then(lambda peer: peer.hello(extra=[(21, bytes(40))]), plain(20, b"\1"))), OK),
    refused_retry("retry without a share", lambda peer: peer.hello(shares=b"")),
    refused_retry("retry with another share", lambda peer: peer.hello(shares=P256_SHARE())),
    refused_retry("retry with two shares", lambda peer: peer.hello(shares=extension(29, peer.share) + P256_SHARE())),
    refused_retry("retry changes suites", lambda peer: peer.hello(suites=b"\x13\x01\x13\x02")),
    refused_retry("retry changes schemes", lambda peer: peer.hello(schemes=b"\x04\x03")),
    refused_retry("retry adds an extension", lambda peer: peer.hello(extra=[(45, b"\1\1")])),
    refused_retry("retry drops alpn", lambda peer: peer.hello(alpn=b"")),
    refused_retry("retry changes the session id", lambda peer: peer.hello(session=bytes(32))),
    refused_retry("retry invents a cookie", lambda peer: peer.hello(extra=[(44, b"\0\1x")])),
    refuses("no common suite", 40, lambda peer: peer.hello(suites=b"\x13\x04\xc0\x2f")),
    refuses("no common group", 40, lambda peer: peer.hello(groups=b"\0\x18", shares=extension(24, b"\4" + bytes(96)))),
    refuses("no common scheme", 40, lambda peer: peer.hello(schemes=b"\x08\x07\x08\x04")),
    refuses("ed25519 not offered", 40, lambda peer: peer.hello(schemes=b"\x04\x03"), name="ed25519"),
    refuses("missing schemes", 109, lambda peer: peer.hello(drop=(13,))),
    refuses("missing groups", 109, lambda peer: peer.hello(drop=(10,))),
    refuses("missing key shares", 109, lambda peer: peer.hello(drop=(51,))),
    refuses("share for an unlisted group", 47, lambda peer: peer.hello(groups=b"\0\x17")),
    refuses("two shares for one group", 47, lambda peer: peer.hello(shares=extension(29, peer.share) * 2)),
    refuses("all-zero share", 47, lambda peer: peer.hello(shares=extension(29, bytes(32)))),
    refuses("short share", 47, lambda peer: peer.hello(shares=extension(29, bytes(31)))),
    refuses("point off the curve", 47, lambda peer: peer.hello(groups=b"\0\x17", shares=extension(23, b"\4" + bytes(64)))),
    refuses("compression", 47, lambda peer: peer.hello(compression=b"\2\0\1")),
    refuses("pre-shared key not last", 47, lambda peer: peer.hello(extra=[PSK, (45, b"\1\1")])),
    refuses("early data without a key", 47, lambda peer: peer.hello(extra=[(42, b"")])),
    refuses("duplicate extension", 47, lambda peer: peer.hello(extra=[(10, listed(b"\0\x1d"))])),
    refuses("malformed alpn", 50, lambda peer: peer.hello(alpn=b"\x09http/1.1")),
    refuses("bytes after the hello", 10, lambda peer: peer.hello() + b"\x14"),
    refuses("not a hello", 10, lambda peer: message(2, bytes(40))),
    scripted("garbage", lambda peer: peer.raw.sendall(b"GET / HTTP/1.1\r\n\r\n"), ["accept-error=local 10"], None),
    scripted("change cipher spec first", lambda peer: peer.raw.sendall(plain(20, b"\1")), ["accept-error=local 10"], 10),
    scripted("application data first", lambda peer: peer.raw.sendall(plain(23, bytes(30))), ["accept-error=local 10"], 10),
    after_flight("wrong finished", 51, lambda peer: peer.send(22, message(20, bytes(32)))),
    after_flight("short finished", 51, lambda peer: peer.send(22, message(20, bytes(31)))),
    after_flight("certificate instead of finished", 10, lambda peer: peer.send(22, message(11, bytes(4)))),
    after_flight("finished with a trailing byte", 10, lambda peer: peer.send(22, peer.finished() + b"\0")),
    after_flight("data before finished", 10, lambda peer: peer.send(23, b"x")),
    after_flight("unreadable record", 20, lambda peer: peer.raw.sendall(plain(23, bytes(60)))),
    after_flight("bad change cipher spec", 10, lambda peer: peer.raw.sendall(plain(20, b"\2"))),
    after_flight("change cipher spec inside finished", 10, lambda peer: (peer.send(22, peer.finished()[:9]), peer.raw.sendall(plain(20, b"\1")))),
    scripted("too much early data", lambda peer: (peer.keys(peer.start(peer.hello(extra=[(45, b"\1\1"), (42, b"")], last=[PSK]))), peer.raw.sendall(EARLY * 2)) and None, ["accept-error=local 10"], 10),
    scripted("plaintext alert", lambda peer: (peer.start(), peer.raw.sendall(plain(21, b"\2\x2a"))) and None, ["accept-error=peer 42"]),
    scripted("encrypted alert", lambda peer: (peer.keys(peer.start()), peer.send(21, b"\2\x30")) and None, ["accept-error=peer 48"]),
    scripted("alert first", lambda peer: peer.raw.sendall(plain(21, b"\2\x50")), ["accept-error=peer 80"]),
    scripted("client leaves after the flight", leave, ["accept-error=truncated"]),
    scripted("client resets", vanish, ["accept-error=socket"]),
    scripted("stalled hello", silent, ["accept-error=timed-out"], wait=700),
    scripted("trickled hello", trickle, ["accept-error=timed-out"], wait=700),
    scripted("stalled finished", lambda peer: peer.keys(peer.start()), ["accept-error=timed-out"], wait=1500),
    scripted("cancelled", lambda peer: None, ["accept-error=cancelled"], cancelled=1),
    scripted("invalid record limit", lambda peer: None, ["accept-error=invalid-options"], rekey=0),
    established("key update", key_update(0), ["end received=4", "shutdown"]),
    established("key update requested", key_update(1), ["end received=4", "shutdown"]),
    established("server asks for new keys", asked_to_rekey, ["end received=48", "shutdown"], rekey=4),
    established("ticket from a client", lambda peer: peer.send(22, message(4, bytes(9) + b"\0\1x\0\0")), ["received=0", "read-error=local 10", "shutdown-error=closed"], 10),
    established("certificate after the handshake", lambda peer: peer.send(22, message(11, bytes(4))), ["received=0", "read-error=local 10", "shutdown-error=closed"], 10),
    established("second hello", lambda peer: peer.send(22, peer.hello()), ["received=0", "read-error=local 10", "shutdown-error=closed"], 10),
    established("truncated by the client", lambda peer: peer.raw.shutdown(socket.SHUT_WR), ["received=0", "read-error=truncated", "shutdown-error=closed"]),
    established("server closes first", lambda peer: peer.send(23, b"ping") or [peer.receive(), peer.receive()], ["shutdown"], mode=1, limit=4),
]
for suite in ("TLS_AES_128_GCM_SHA256", "TLS_AES_256_GCM_SHA384", "TLS_CHACHA20_POLY1305_SHA256"):
    cases.append(openssl_case("openssl " + suite, ["-ciphersuites", suite], expect=(suite, "Verify return code: 0", "ALPN protocol: http/1.1")))
cases += [
    openssl_case("openssl p-256", ["-groups", "P-256"], expect=("Verify return code: 0",)),
    openssl_case("openssl retry", ["-groups", "P-384:P-256"], expect=("Verify return code: 0",)),
    openssl_case("openssl ed25519", [], "ed25519", expect=("Verify return code: 0", "ed25519")),
    openssl_case("openssl key updates", [], text=b"first\nK\nsecond\nk\nthird\n", expect=("KEYUPDATE", "second", "third"), lines=lambda output: output == ended(19)),
]
if shutil.which("node"):
    cases.append(tool("node", lambda port, identity: ["node", "-e", NODE, str(port), str(identity.root)],
                      lambda done, output: b"TLSv1.3 http/1.1 true" in done.stdout and b"echoed 300000" in done.stdout and output == ended(300000)))
if CLIENT:
    cases += [sollang(f"sollang {name} group {group}", name, group) for name in ("p256", "ed25519", "chain") for group in (0, 1)]

run(cases)
