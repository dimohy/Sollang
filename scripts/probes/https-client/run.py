"""Runs the HTTPS client probe against independent servers.

usage: run.py <client executable> [node executable]

A scripted Python server produces every response form and records connections,
requests and the close_notify alerts of the client. The TLS server of
../tls-stream-client sends data before the first request. Node supplies an
unrelated HTTP/1.1 server and one that speaks only HTTP/2.
"""
import datetime as dt, os, pathlib, shutil, socket, ssl, struct, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

PROBES = pathlib.Path(__file__).resolve().parent.parent
sys.path += [str(PROBES / "http-client-peer"), str(PROBES / "tls-stream-client")]
from early import CONTINUE, EARLY, answer_early, answer_rest, pattern
from scripted import Scripted

EXE = os.path.abspath(sys.argv[1])
NODE = sys.argv[2] if len(sys.argv) > 2 else shutil.which("node")
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="https-client-"))
UTC = dt.timezone.utc
VALID = (dt.datetime(2026, 1, 1, tzinfo=UTC), dt.datetime(2036, 1, 1, tzinfo=UTC))


def identity():
    name = lambda text: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])
    root, other, leaf = (ec.generate_private_key(ec.SECP256R1()) for _ in range(3))

    def make(subject, key, ca, issuer, signer):
        builder = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer))
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(VALID[0]).not_valid_after(VALID[1])
                   .add_extension(x509.BasicConstraints(ca, None), True))
        if not ca:
            names = [x509.DNSName("peer.test"), x509.DNSName("other.test")]
            builder = builder.add_extension(x509.SubjectAlternativeName(names), False)
        return builder.sign(signer, hashes.SHA256())
    for file, subject, key in (("root.der", "Root", root), ("other.der", "Other", other)):
        (ROOT / file).write_bytes(make(subject, key, True, subject, key).public_bytes(serialization.Encoding.DER))
    (ROOT / "leaf.pem").write_bytes(make("peer.test", leaf, False, "Root", root).public_bytes(serialization.Encoding.PEM))
    (ROOT / "key.pem").write_bytes(leaf.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


identity()
PATHS = ["/fixed", "/chunked", "/until-close", "/large", "/empty", "/close", "/echo", "/stall-head",
         "/stall-body", "/cut-body", "/long-head", "/extra", "/interim", "/cut-until-close", "/split", "/many-interim",
         "/too-many-interim", "/switch", "/two-lengths", "/bad-chunk", "/continue", *EARLY]
METHODS = {"GET": 0, "HEAD": 1, "POST": 2}


LARGE = pattern(8 << 20)
INTERIM = CONTINUE + b"HTTP/1.1 103 Early Hints\r\nLink: </style.css>;\r\n rel=preload\r\n\r\n"
FOLDED = b"X-Fold: a\r\n  b\r\n\tc\r\n"
SPLIT = INTERIM + b"HTTP/1.1 200 OK\r\n" + FOLDED + b"Transfer-Encoding: chunked\r\n\r\n3\r\n" + pattern(3) + b"\r\n0\r\nX: 1\r\n\r\n"
# Each line end with the blanks around it becomes spaces.
FOLD = "fold=[a    b   c]"


def client(port, path="/fixed", policy=0, host=0, authority=0, idle=4, wait=15000, count=1, method="GET",
           body=0, pause=0, cancel=1000, read=1000, group=0, expects=0, body_control=0, foreign=0):
    folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
    shutil.copy(ROOT / "root.der", folder)
    shutil.copy(ROOT / "other.der", folder)
    (folder / "case.bin").write_bytes(struct.pack(
        "<17I", port, policy, host, authority, idle, wait, PATHS.index(path), count, METHODS[method], body,
        pause, cancel, read, group, expects, body_control, foreign))
    began = time.monotonic()
    done = subprocess.run([EXE], capture_output=True, text=True, cwd=folder, timeout=50)
    return done.returncode, done.stdout.split("\n")[:-1], time.monotonic() - began


class Server:
    def __init__(self, alpn=("http/1.1",), idle_action=None, tickets=2):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.num_tickets = tickets
        self.context.load_cert_chain(ROOT / "leaf.pem", ROOT / "key.pem")
        if alpn:
            self.context.set_alpn_protocols(list(alpn))
        self.listener = socket.create_server(("127.0.0.1", 0), backlog=16)
        self.port = self.listener.getsockname()[1]
        # `closed` holds the numbers of the connections that ended with close_notify.
        self.connections, self.requests, self.closed, self.idle_action = 0, [], [], idle_action
        # The time between each request head and the end of its content.
        self.waits = []
        # The content that a server which has refused it has received.
        self.unwanted = [0]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            raw, _ = self.listener.accept()
            self.connections += 1
            threading.Thread(target=self.run, args=(raw, self.connections), daemon=True).start()

    def run(self, raw, number):
        raw.settimeout(20)
        # Linux would keep the last small part of a refusal until the client has confirmed the one before.
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            secure = self.context.wrap_socket(raw, server_side=True, suppress_ragged_eofs=False)
            data = b""
            while True:
                while b"\r\n\r\n" not in data:
                    part = secure.recv(65536)
                    if not part:
                        self.closed.append(number)
                        return
                    data += part
                head, data = data.split(b"\r\n\r\n", 1)
                lines = head.decode().split("\r\n")
                method, path, _ = lines[0].split(" ")
                fields = {k.lower(): v.strip() for k, v in (l.split(":", 1) for l in lines[1:])}
                size = int(fields.get("content-length", 0))
                if fields.get("expect") == "100-continue":
                    secure.sendall(CONTINUE)
                if path in EARLY:
                    self.unwanted[0] = len(data)
                    if not answer_early(secure, path, self.unwanted):
                        return
                began, parts = time.monotonic(), [data]
                while sum(map(len, parts)) < size:
                    parts.append(secure.recv(65536))
                self.waits.append(time.monotonic() - began)
                data = b"".join(parts)
                body, data = data[:size], data[size:]
                self.requests.append((method, path, fields.get("host"), body))
                if (answer_rest(secure, path) if path in EARLY else self.respond(secure, method, path, body)) is False:
                    return
                if self.idle_action:
                    self.idle_action(secure)
        except (OSError, ssl.SSLError):
            pass
        finally:
            raw.close()

    def end(self, s):
        """Sends close_notify and waits for the client's."""
        s.unwrap()
        self.closed.append(self.connections)

    def respond(self, s, method, path, body):
        fixed = lambda data, extra="": s.sendall(
            f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\n{extra}\r\n".encode() + (b"" if method == "HEAD" else data))
        if path == "/fixed":
            fixed(pattern(2500))
        elif path == "/chunked":
            data = pattern(5000)
            s.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
            for at in range(0, 5000, 700):
                part = data[at:at + 700]
                s.sendall(b"%x\r\n" % len(part))
                s.sendall(part + b"\r\n")
            s.sendall(b"0\r\nX-Trailer: 1\r\n\r\n")
        elif path in ("/until-close", "/cut-until-close"):
            s.sendall(b"HTTP/1.1 200 OK\r\n\r\n" + pattern(3000))
            if path == "/until-close":
                self.end(s)
            return False
        elif path == "/large":
            fixed(LARGE)
        elif path == "/empty":
            s.sendall(b"HTTP/1.1 204 No Content\r\n\r\n")
        elif path == "/close":
            fixed(pattern(10), "Connection: close\r\n")
        elif path == "/echo":
            fixed(body)
        elif path == "/stall-head":
            s.sendall(b"HTTP/1.1 200 OK\r\nContent-")
            time.sleep(4)
            return False
        elif path == "/stall-body":
            s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\n" + pattern(2000))
            time.sleep(4)
            return False
        elif path == "/cut-body":
            s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5000\r\n\r\n" + pattern(2000))
            self.end(s)
            return False
        elif path == "/long-head":
            s.sendall(b"HTTP/1.1 200 OK\r\nX: " + b"a" * 5000 + b"\r\n\r\n")
        elif path == "/extra":
            s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n" + pattern(3) + b"HTTP/1.1 200 OK\r\n\r\n")
        elif path == "/interim":
            s.sendall(INTERIM + b"HTTP/1.1 200 OK\r\n" + FOLDED + b"Content-Length: 2500\r\n\r\n" + pattern(2500))
        elif path == "/split":
            at = len(self.requests)
            s.sendall(SPLIT[:at])
            s.sendall(SPLIT[at:])
        elif path in ("/many-interim", "/too-many-interim"):
            count = 32 if path == "/many-interim" else 33
            if len(self.requests) % 2:
                s.sendall(CONTINUE * count)
            else:
                for _ in range(count):
                    s.sendall(CONTINUE)
            if count == 32:
                fixed(pattern(10))
        elif path == "/switch":
            s.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: x\r\nConnection: upgrade\r\n\r\n")
        elif path == "/two-lengths":
            fixed(pattern(10), "Content-Length: 11\r\n")
        elif path == "/bad-chunk":
            s.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n")
        elif path == "/continue":
            fixed(body)
        return True


NODE_SERVER = r"""
const fs = require('fs'), dir = process.argv[2], h2 = process.argv[3] === 'h2';
const options = {key: fs.readFileSync(dir + '/key.pem'), cert: fs.readFileSync(dir + '/leaf.pem')};
const pattern = n => Buffer.from(Array.from({length: n}, (_, i) => (i * 7 + Math.floor(i / 251)) % 256));
let connections = 0;
const handler = (request, response) => {
  const parts = [];
  request.on('data', part => parts.push(part)).on('end', () => {
    console.log('request ' + request.method + ' ' + request.url + ' ' + connections);
    if (request.url === '/chunked') { response.write(pattern(5000).subarray(0, 1234)); response.end(pattern(5000).subarray(1234)); return; }
    const body = request.url === '/echo' ? Buffer.concat(parts) : pattern(2500);
    response.setHeader('Content-Length', body.length);
    response.end(body);
  });
};
const server = h2 ? require('http2').createSecureServer({...options, allowHTTP1: false}, handler)
                  : require('https').createServer({...options, ALPNProtocols: ['http/1.1']}, handler);
server.on('secureConnection', () => connections++);
server.on('tlsClientError', error => console.log('tls-error ' + error.code));
server.listen(0, '127.0.0.1', () => console.log('port ' + server.address().port));
"""


# Both cases start concurrently. A temporary directory inside the repository
# inherits its "type": "module", while the independent server uses require().
NODE_SCRIPT = ROOT / "server.cjs"


class Node:
    def __init__(self, kind):
        self.process = subprocess.Popen([NODE, str(NODE_SCRIPT), str(ROOT), kind],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        ready = self.process.stdout.readline().strip()
        label, _, number = ready.partition(" ")
        if label != "port" or not number.isdigit() or not 0 < int(number) < 65536:
            self.process.kill()
            log, _ = self.process.communicate(timeout=5)
            raise RuntimeError(f"Node {kind} did not start: {ready} {log[:300]}")
        self.port = int(number)

    def finish(self):
        time.sleep(0.2)
        self.process.kill()
        log, _ = self.process.communicate(timeout=5)
        return log


def check(label, result, lines, server, connections, requests, limit=None, closed=None):
    """`closed` is the number of connections that the client ends with close_notify."""
    code, output, seconds = result
    time.sleep(0.1)
    for _ in range(40):
        if closed is None or len(server.closed) >= closed:
            break
        time.sleep(0.05)
    actual = (code, output, server.connections, len(server.requests), closed if closed is None else len(server.closed))
    ok = actual == (0, lines, connections, requests, closed) and (not limit or limit[0] <= seconds <= limit[1])
    return label, ok, f"{actual} expected {(lines, connections, requests, closed)} {seconds:.1f}s"


def ok(size, idle=1, status=200, kept=True):
    return [f"status={status} bytes={size} same=true", f"kept={'true' if kept else 'false'} idle={idle}"]


def simple(label, lines, connections=1, requests=1, server=None, limit=None, idle_after=None, closed=None, **options):
    peer = Server(**(server or {}))
    end = idle_after if idle_after is not None else sum(line.startswith("kept=true") for line in lines[-1:])
    return check(label, client(peer.port, **options), lines + [f"end idle={end}"], peer, connections, requests, limit, closed)


def reuse(path, size, method="GET", status=200, body=0, count=3, before=(), **options):
    peer = Server()
    result = client(peer.port, path=path, count=count, method=method, body=body, **options)
    lines = ([*before] + ok(size, status=status)) * count + ["end idle=1"]
    name, good, detail = check(f"reuse {method} {path}", result, lines, peer, 1, count, closed=1)
    bodies = all(r[3] == pattern(body) and r[2] == "peer.test" for r in peer.requests)
    return name, good and bodies and peer.closed == [1], detail + f" closed={peer.closed}"


def prompt():
    """The content of a request does not wait until the server has acknowledged the head."""
    peer = Server()
    result = client(peer.port, path="/echo", count=20, method="POST", body=20)
    name, good, detail = check("content at once", result, ok(20) * 20 + ["end idle=1"], peer, 1, 20)
    wait = sorted(peer.waits)[len(peer.waits) // 2]
    return name, good and wait < 0.02, f"{detail}, the content arrived {wait * 1000:.1f} ms after the head"


def stale(label, action, heard=True):
    """The server ends or dirties the idle connection; the next request must open a new one.
    The client sends close_notify on the old one. `heard` tells whether the server must see it."""
    peer = Server(idle_action=action)
    result = client(peer.port, count=2, pause=300)
    name, good, detail = check("stale " + label, result, ok(2500) * 2 + ["end idle=1"], peer, 2, 2)
    return name, good and (1 in peer.closed or not heard), detail + f" closed={peer.closed}"


def refused(path, body, most):
    """The server does not want the content, of which it receives at most `most` octets."""
    peer = Server()
    code, output, seconds = client(peer.port, path=path, method="POST", body=body)
    lines = ["status=413 bytes=10 same=true", "kept=false idle=0", "end idle=0"]
    actual = (code, output, peer.connections, len(peer.requests))
    good = actual == (0, lines, 1, 0) and peer.unwanted[0] <= most and seconds <= 2
    return f"{path} {body}", good, f"{actual} expected {lines}, {peer.unwanted[0]} octets received, {seconds:.1f}s"


def accepted(path, status, size, kept):
    """The server answers early and then reads the content."""
    peer = Server()
    result = client(peer.port, path=path, method="POST", body=8 << 20, count=2)
    last = f"kept={'true' if kept else 'false'} idle={int(kept)}"
    for _ in range(40):
        if len(peer.requests) == 2:
            break
        time.sleep(0.05)
    name, good, detail = check(path, result, [f"status={status} bytes={size} same=true", last] * 2 + [f"end idle={int(kept)}"], peer, 1 if kept else 2, 2)
    return name, good and all(request[3] == LARGE for request in peer.requests), detail


def greeted(label, records, error):
    """What follows the server's flight at once is not an answer to the first request, which is not sent."""
    peer = Scripted(ROOT, lambda p: p.after(), eager=records)
    code, output, seconds = client(peer.port)
    peer.join(10)
    good = (code, output) == (0, [f"send-error={error}", "end idle=0"]) and peer.error is None and all(kind == 21 for kind, _ in peer.seen)
    return label, good, f"{output} {peer.error!r} {[(kind, content[:20]) for kind, content in peer.seen]} {seconds:.1f}s"


def node_http1():
    peer = Node("h1")
    result = client(peer.port, path="/chunked", count=3)
    log = peer.finish()
    good = result[1] == ok(5000) * 3 + ["end idle=1"] and log.count("request GET /chunked 1") == 3
    return "node https", good, f"{result[1]} {log}"


def node_http2():
    peer = Node("h2")
    result = client(peer.port, policy=1)
    log = peer.finish()
    good = result[1] == ["send-error=peer 120", "end idle=0"] and "request" not in log
    return "node http2 only", good, f"{result[1]} {log}"


NOT_COMPLETE = "finish-error=body-not-complete"
CASES = [
    lambda: reuse("/fixed", 2500), lambda: reuse("/chunked", 5000), lambda: reuse("/empty", 0, status=204),
    lambda: reuse("/fixed", 0, method="HEAD"), lambda: reuse("/echo", 70000, method="POST", body=70000),
    lambda: reuse("/interim", 2500, before=[FOLD]), lambda: reuse("/split", 3, count=len(SPLIT) - 1, before=[FOLD]),
    lambda: reuse("/many-interim", 10, count=2), lambda: reuse("/continue", 70000, method="POST", body=70000, expects=1),
    prompt,
    lambda: simple("large body", ok(8 << 20), path="/large", wait=40000),
    lambda: simple("large body by record", ok(8 << 20), path="/large", read=16384, wait=40000),
    lambda: simple("until close", ok(3000, idle=0, kept=False), path="/until-close"),
    lambda: simple("server close", ok(10, idle=0, kept=False) * 2, connections=2, requests=2, path="/close", count=2),
    lambda: simple("no idle allowed", ok(2500, idle=0, kept=False) * 2, connections=2, requests=2, idle=0, count=2),
    lambda: simple("p256 share", ok(2500), group=1),
    lambda: simple("case-insensitive host", ok(2500), host=2),
    lambda: simple("authority port", ok(2500), authority=3),
    # Unread session tickets would turn the end of the connection into a reset.
    lambda: simple("no alpn refused", ["send-error=protocol-not-selected"], requests=0, server={"alpn": (), "tickets": 0}, closed=1),
    lambda: simple("no alpn allowed", ok(2500), server={"alpn": ()}, policy=1),
    lambda: simple("host mismatch", ["send-error=host-mismatch"], connections=0, requests=0, authority=1),
    lambda: simple("host prefix", ["send-error=host-mismatch"], connections=0, requests=0, authority=4),
    lambda: simple("wrong certificate", ["send-error=local 42"], requests=0, host=5, authority=5),
    lambda: simple("cut body", ["partial=2000 same=true", "body-error=peer-closed", NOT_COMPLETE], path="/cut-body", closed=1),
    lambda: simple("cut until close", ["partial=3000 same=true", "body-error=truncated", NOT_COMPLETE], path="/cut-until-close"),
    lambda: simple("stalled head", ["receive-error=timed-out"], path="/stall-head", wait=1500, limit=(1.3, 3.5)),
    lambda: simple("stalled body", ["partial=2000 same=true", "body-error=timed-out", NOT_COMPLETE], path="/stall-body", wait=1500, limit=(1.3, 3.5)),
    lambda: simple("long head", ["receive-error=http"], path="/long-head", closed=1),
    lambda: simple("extra bytes", ["status=200 bytes=3 same=true", "finish-error=unexpected-bytes"], path="/extra", closed=1),
    lambda: simple("33 interim responses", ["receive-error=informational"], path="/too-many-interim", closed=1),
    lambda: simple("switching protocols", ["receive-error=informational"], path="/switch", closed=1),
    lambda: simple("two lengths", ["open-error=http"], path="/two-lengths", closed=1),
    lambda: simple("bad chunk", ["partial=0 same=true", "body-error=http", NOT_COMPLETE], path="/bad-chunk", closed=1),
    lambda: simple("cancelled body read", ["partial=0 same=true", "body-error=cancelled", NOT_COMPLETE], body_control=1, closed=1),
    lambda: simple("expired body read", ["partial=0 same=true", "body-error=timed-out", NOT_COMPLETE], body_control=2, closed=1),
    lambda: simple("pool with other trust", ok(2500, idle=0, kept=False) + ["send-error=local 48"], connections=2, foreign=1, closed=1),
    lambda: simple("cancelled before use", ok(2500) + ["send-error=cancelled"], count=2, cancel=1, idle_after=1),
    lambda: stale("closed", lambda s: s.unwrap()),
    lambda: stale("half closed", lambda s: s.shutdown(socket.SHUT_WR)),
    # Linux still delivers what arrives after this. Windows answers it with a reset.
    lambda: stale("cut", lambda s: s.shutdown(socket.SHUT_RDWR), heard=False),
    lambda: stale("unasked data", lambda s: s.sendall(b"HTTP/1.1 408 Request Timeout\r\n\r\n")),
    # A server that reads on while the client looks for its answer receives some of the content.
    lambda: refused("/refuse", 8 << 20, 6 << 20), lambda: refused("/refuse", 20, 20),
    lambda: refused("/refuse-deaf", 8 << 20, 65536), lambda: refused("/refuse-deaf", 20, 20),
    lambda: refused("/refuse-late", 8 << 20, 2 << 20), lambda: refused("/refuse-parts", 8 << 20, 8 << 20),
    # Windows drops what it has received when the reset arrives that a closed socket sends.
    *([lambda: refused("/refuse-cut", 8 << 20, 1 << 20)] if os.name != "nt" else []),
    lambda: accepted("/warn", 413, 10, True), lambda: accepted("/early", 200, 900, False),
    lambda: greeted("response before the first request",
                    lambda p: p.seal(23, b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nforged"), "unexpected-bytes"),
    lambda: greeted("closed before the first request", lambda p: p.seal(21, b"\1\0"), "peer-closed"),
    node_http1, node_http2,
]


def guarded(case):
    try:
        name, good, detail = case()
        return name, good is True, detail
    except Exception as error:
        return "case", False, repr(error)


try:
    NODE_SCRIPT.write_text(NODE_SERVER, encoding="utf-8")
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(guarded, CASES))
finally:
    shutil.rmtree(ROOT, ignore_errors=True)
for name, good, detail in results:
    if not good:
        print(f"FAIL {name}: {detail}")
print(f"{sum(r[1] for r in results)}/{len(results)} passed")
sys.exit(0 if all(r[1] for r in results) else 1)
