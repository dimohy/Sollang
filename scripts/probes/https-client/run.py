"""Runs the HTTPS client probe against independent servers.

usage: run.py <client executable> [node executable]

A scripted Python server produces every response form and records connections
and requests. Node supplies an unrelated HTTP/1.1 server and one that speaks
only HTTP/2.
"""
import datetime as dt, os, pathlib, shutil, socket, ssl, struct, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

EXE = os.path.abspath(sys.argv[1])
NODE = sys.argv[2] if len(sys.argv) > 2 else shutil.which("node")
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="https-client-"))
UTC = dt.timezone.utc
VALID = (dt.datetime(2026, 1, 1, tzinfo=UTC), dt.datetime(2036, 1, 1, tzinfo=UTC))


def identity():
    name = lambda text: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])
    root, leaf = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())

    def make(subject, key, ca):
        builder = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name("Root"))
                   .public_key(key.public_key()).serial_number(x509.random_serial_number())
                   .not_valid_before(VALID[0]).not_valid_after(VALID[1])
                   .add_extension(x509.BasicConstraints(ca, None), True))
        if not ca:
            names = [x509.DNSName("peer.test"), x509.DNSName("other.test")]
            builder = builder.add_extension(x509.SubjectAlternativeName(names), False)
        return builder.sign(root, hashes.SHA256())
    (ROOT / "root.der").write_bytes(make("Root", root, True).public_bytes(serialization.Encoding.DER))
    (ROOT / "leaf.pem").write_bytes(make("peer.test", leaf, False).public_bytes(serialization.Encoding.PEM))
    (ROOT / "key.pem").write_bytes(leaf.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


identity()
PATHS = ["/fixed", "/chunked", "/until-close", "/large", "/empty", "/close", "/echo", "/stall-head",
         "/stall-body", "/cut-body", "/long-head", "/extra", "/early-hints", "/cut-until-close"]
METHODS = {"GET": 0, "HEAD": 1, "POST": 2}


def pattern(size):
    return bytes((i * 7 + i // 251) % 256 for i in range(size))


LARGE = pattern(8 << 20)


def client(port, path="/fixed", policy=0, host=0, authority=0, idle=4, wait=15000, count=1, method="GET",
           body=0, pause=0, cancel=1000, read=1000, group=0):
    folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
    shutil.copy(ROOT / "root.der", folder)
    (folder / "case.bin").write_bytes(struct.pack(
        "<14I", port, policy, host, authority, idle, wait, PATHS.index(path), count, METHODS[method], body,
        pause, cancel, read, group))
    began = time.monotonic()
    done = subprocess.run([EXE], capture_output=True, text=True, cwd=folder, timeout=50)
    return done.returncode, done.stdout.split("\n")[:-1], time.monotonic() - began


class Server:
    def __init__(self, alpn=("http/1.1",), idle_action=None):
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(ROOT / "leaf.pem", ROOT / "key.pem")
        if alpn:
            self.context.set_alpn_protocols(list(alpn))
        self.listener = socket.create_server(("127.0.0.1", 0), backlog=16)
        self.port = self.listener.getsockname()[1]
        self.connections, self.requests, self.closed, self.idle_action = 0, [], 0, idle_action
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            raw, _ = self.listener.accept()
            self.connections += 1
            threading.Thread(target=self.run, args=(raw,), daemon=True).start()

    def run(self, raw):
        raw.settimeout(20)
        try:
            secure = self.context.wrap_socket(raw, server_side=True, suppress_ragged_eofs=False)
            data = b""
            while True:
                while b"\r\n\r\n" not in data:
                    part = secure.recv(65536)
                    if not part:
                        self.closed += 1
                        return
                    data += part
                head, data = data.split(b"\r\n\r\n", 1)
                lines = head.decode().split("\r\n")
                method, path, _ = lines[0].split(" ")
                fields = {k.lower(): v.strip() for k, v in (l.split(":", 1) for l in lines[1:])}
                size = int(fields.get("content-length", 0))
                while len(data) < size:
                    data += secure.recv(65536)
                body, data = data[:size], data[size:]
                self.requests.append((method, path, fields.get("host"), body))
                if self.respond(secure, method, path, body) is False:
                    return
                if self.idle_action:
                    self.idle_action(secure)
        except (OSError, ssl.SSLError):
            pass
        finally:
            raw.close()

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
                s.unwrap()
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
            s.unwrap()
            return False
        elif path == "/long-head":
            s.sendall(b"HTTP/1.1 200 OK\r\nX: " + b"a" * 5000 + b"\r\n\r\n")
        elif path == "/extra":
            s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 3\r\n\r\n" + pattern(3) + b"HTTP/1.1 200 OK\r\n\r\n")
        elif path == "/early-hints":
            s.sendall(b"HTTP/1.1 103 Early Hints\r\n\r\n")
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


class Node:
    def __init__(self, kind):
        (ROOT / "server.js").write_text(NODE_SERVER)
        self.process = subprocess.Popen([NODE, str(ROOT / "server.js"), str(ROOT), kind],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.port = int(self.process.stdout.readline().split()[1])

    def finish(self):
        time.sleep(0.2)
        self.process.kill()
        return self.process.stdout.read()


def check(label, result, lines, server, connections, requests, limit=None):
    code, output, seconds = result
    time.sleep(0.1)
    actual = (code, output, server.connections, len(server.requests))
    ok = actual == (0, lines, connections, requests) and (not limit or limit[0] <= seconds <= limit[1])
    return label, ok, f"{actual} expected {(lines, connections, requests)} {seconds:.1f}s"


def ok(size, idle=1, status=200, kept=True):
    return [f"status={status} bytes={size} same=true", f"kept={'true' if kept else 'false'} idle={idle}"]


def simple(label, lines, connections=1, requests=1, server=None, limit=None, idle_after=None, **options):
    peer = Server(**(server or {}))
    end = idle_after if idle_after is not None else sum(line.startswith("kept=true") for line in lines[-1:])
    return check(label, client(peer.port, **options), lines + [f"end idle={end}"], peer, connections, requests, limit)


def reuse(path, size, method="GET", status=200, body=0):
    peer = Server()
    result = client(peer.port, path=path, count=3, method=method, body=body)
    name, good, detail = check(f"reuse {method} {path}", result, ok(size, status=status) * 3 + ["end idle=1"], peer, 1, 3)
    bodies = all(r[3] == pattern(body) and r[2] == "peer.test" for r in peer.requests)
    return name, good and bodies and peer.closed == 1, detail + f" closed={peer.closed}"


def stale(label, action, server=None):
    """The server ends or dirties the idle connection; the next request must open a new one."""
    peer = Server(idle_action=action)
    result = client(peer.port, count=2, pause=300)
    return check("stale " + label, result, ok(2500) * 2 + ["end idle=1"], peer, 2, 2)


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


CASES = [
    lambda: reuse("/fixed", 2500), lambda: reuse("/chunked", 5000), lambda: reuse("/empty", 0, status=204),
    lambda: reuse("/fixed", 0, method="HEAD"), lambda: reuse("/echo", 70000, method="POST", body=70000),
    lambda: simple("large body", ok(8 << 20), path="/large", wait=40000),
    lambda: simple("large body by record", ok(8 << 20), path="/large", read=16384, wait=40000),
    lambda: simple("until close", ok(3000, idle=0, kept=False), path="/until-close"),
    lambda: simple("server close", ok(10, idle=0, kept=False) * 2, connections=2, requests=2, path="/close", count=2),
    lambda: simple("no idle allowed", ok(2500, idle=0, kept=False) * 2, connections=2, requests=2, idle=0, count=2),
    lambda: simple("p256 share", ok(2500), group=1),
    lambda: simple("case-insensitive host", ok(2500), host=2),
    lambda: simple("authority port", ok(2500), authority=3),
    lambda: simple("no alpn refused", ["send-error=protocol-not-selected"], requests=0, server={"alpn": ()}),
    lambda: simple("no alpn allowed", ok(2500), server={"alpn": ()}, policy=1),
    lambda: simple("host mismatch", ["send-error=host-mismatch"], connections=0, requests=0, authority=1),
    lambda: simple("host prefix", ["send-error=host-mismatch"], connections=0, requests=0, authority=4),
    lambda: simple("wrong certificate", ["send-error=local 42"], requests=0, host=5, authority=5),
    lambda: simple("cut body", ["partial=2000 same=true", "body-error=peer-closed"], path="/cut-body"),
    lambda: simple("cut until close", ["partial=3000 same=true", "body-error=truncated"], path="/cut-until-close"),
    lambda: simple("stalled head", ["receive-error=timed-out"], path="/stall-head", wait=1500, limit=(1.3, 3.5)),
    lambda: simple("stalled body", ["partial=2000 same=true", "body-error=timed-out"], path="/stall-body", wait=1500, limit=(1.3, 3.5)),
    lambda: simple("long head", ["receive-error=http"], path="/long-head"),
    lambda: simple("extra bytes", ["status=200 bytes=3 same=true", "finish-error=unexpected-bytes"], path="/extra"),
    lambda: simple("early hints", ["receive-error=informational"], path="/early-hints"),
    lambda: simple("cancelled before use", ok(2500) + ["send-error=cancelled"], count=2, cancel=1, idle_after=1),
    lambda: stale("closed", lambda s: s.unwrap()),
    lambda: stale("cut", lambda s: s.shutdown(socket.SHUT_RDWR)),
    lambda: stale("unasked data", lambda s: s.sendall(b"HTTP/1.1 408 Request Timeout\r\n\r\n")),
    node_http1, node_http2,
]


def guarded(case):
    try:
        name, good, detail = case()
        return name, good is True, detail
    except Exception as error:
        return "case", False, repr(error)


try:
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(guarded, CASES))
finally:
    shutil.rmtree(ROOT, ignore_errors=True)
for name, good, detail in results:
    if not good:
        print(f"FAIL {name}: {detail}")
print(f"{sum(r[1] for r in results)}/{len(results)} passed")
sys.exit(0 if all(r[1] for r in results) else 1)
