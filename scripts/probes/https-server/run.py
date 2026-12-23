"""Runs the HTTPS server probe against independent HTTP clients.

usage: run.py <server executable> [Sollang HTTPS client executable]

Peers are Python's http.client and ssl modules, Node.js, curl when it is
installed, and the Sollang client of ../https-client. Raw requests over
Python's TLS cover pipelining, broken messages and shutdown.
"""
import http.client, os, pathlib, shutil, socket, ssl, struct, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tls-server"))
from peer import CURRENT, ROOT, Identity, free_port, p256, pattern, run

EXE = os.path.abspath(sys.argv[1])
CLIENT = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else None
IDENTITY = Identity("https", p256, 0, True)
MIB = 1 << 20


class Server:
    """One run of the probe, whose output lines can be awaited."""

    def __init__(self, alpn=0, wait=20000, drain=20000, head=2048, connections=1, cancelled=0):
        self.port = free_port()
        self.folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        (self.folder / "case.bin").write_bytes(struct.pack("<8I", self.port, 0, alpn, wait, drain, head, connections, cancelled))
        IDENTITY.write(self.folder)
        self.process = subprocess.Popen([EXE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=self.folder)
        CURRENT.server = self
        self.lines, self.changed, self.ended = [], threading.Condition(), False
        threading.Thread(target=self.follow, daemon=True).start()
        assert self.wait_for("listening"), self.lines

    def follow(self):
        for line in self.process.stdout:
            with self.changed:
                self.lines.append(line.rstrip("\n"))
                self.changed.notify_all()
        with self.changed:
            self.ended = True
            self.changed.notify_all()

    def wait_for(self, line, timeout=15):
        with self.changed:
            self.changed.wait_for(lambda: line in self.lines or self.ended, timeout)
            return line in self.lines

    def finish(self):
        try:
            code = self.process.wait(30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            return self.lines + ["hung"]
        with self.changed:
            self.changed.wait_for(lambda: self.ended, 10)
        return self.lines[1:] + ([f"exit {code}"] if code else [])


def context(alpn=("http/1.1",)):
    result = ssl.create_default_context(cafile=str(IDENTITY.root))
    if alpn:
        result.set_alpn_protocols(list(alpn))
    return result


class Raw:
    """A TLS connection that reports an end without close_notify as `cut`."""

    def __init__(self, server, alpn=("http/1.1",)):
        self.plain = socket.create_connection(("127.0.0.1", server.port), 20)
        self.secure = context(alpn).wrap_socket(self.plain, server_hostname="peer.test", suppress_ragged_eofs=False)
        self.buffer, self.state = b"", "open"

    def send(self, data, size=0):
        for at in range(0, len(data), size or len(data) or 1):
            self.secure.sendall(data[at:at + (size or len(data))])

    def more(self):
        if self.state != "open":
            return False
        try:
            part = self.secure.recv(65536)
            self.buffer += part
            if not part:
                self.state = "closed"
        except ssl.SSLEOFError:
            self.state = "cut"
        except OSError as error:
            self.state = "cut" if isinstance(error, ssl.SSLError) and "EOF" in str(error) else "reset"
        return self.state == "open"

    def response(self, bodiless=False):
        """Returns (status, fields, body) or None when the stream ends first."""
        while b"\r\n\r\n" not in self.buffer:
            if not self.more():
                return None
        head, _, self.buffer = self.buffer.partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        fields = {name.lower(): value.strip() for name, _, value in (line.partition(":") for line in lines[1:])}
        body = b""
        if fields.get("transfer-encoding") == "chunked":
            while True:
                while b"\r\n" not in self.buffer:
                    if not self.more():
                        return int(lines[0].split()[1]), fields, None
                line, _, self.buffer = self.buffer.partition(b"\r\n")
                size = int(line, 16)
                while len(self.buffer) < size + 2:
                    if not self.more():
                        return int(lines[0].split()[1]), fields, None
                assert self.buffer[size:size + 2] == b"\r\n"
                body, self.buffer = body + self.buffer[:size], self.buffer[size + 2:]
                if size == 0:
                    break
        elif not bodiless:
            size = int(fields["content-length"])
            while len(self.buffer) < size:
                if not self.more():
                    return int(lines[0].split()[1]), fields, None
            body, self.buffer = self.buffer[:size], self.buffer[size:]
        return int(lines[0].split()[1]), fields, body

    def rest(self):
        while self.more():
            pass
        return self.state

    def end(self):
        """Sends close_notify and waits for the server's."""
        try:
            self.secure.unwrap()
        except OSError:
            pass
        self.plain.close()

    def drop(self, reset=False):
        """Closes TCP without close_notify."""
        if reset:
            self.secure.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
        self.secure.close()


def request(method, target, body=None, fields=()):
    lines = [f"{method} {target} HTTP/1.1", "Host: peer.test", *fields]
    if body is not None:
        lines.append(f"Content-Length: {len(body)}")
    return ("\r\n".join(lines) + "\r\n\r\n").encode() + (body or b"")


def case(label, act, expected, **options):
    """`act` uses one server and returns whether the client saw what it should."""
    def once():
        server = Server(**options)
        began, seen = time.monotonic(), None
        try:
            seen = act(server)
        except Exception as error:
            seen = f"{type(error).__name__} {error} line {error.__traceback__.tb_next.tb_lineno}"
        output = server.finish()
        wanted = expected if isinstance(expected, list) else None
        ok = seen is True and (output == wanted if wanted is not None else expected(output)) and time.monotonic() - began < 40
        return label, ok, f"{seen} {output}"
    return once


def raw(label, act, expected, **options):
    def once(server):
        return act(Raw(server))
    return case(label, once, expected, **options)


def python_keep_alive(server):
    link = http.client.HTTPSConnection("127.0.0.1", server.port, timeout=20, context=context())
    link._create_connection = lambda address, *rest: socket.create_connection(("127.0.0.1", server.port), 20)
    link.host = "peer.test"
    data, first = pattern(70000), None
    for method, target, body, answer in (("POST", "/echo", data, data), ("GET", "/bytes/5000", None, pattern(5000)),
                                         ("GET", "/chunks/25000", None, pattern(25000)), ("HEAD", "/bytes/40", None, b""),
                                         ("PUT", "/echo", iter([data[:9], data[9:30000], data[30000:]]), data)):
        link.request(method, target, body, encode_chunked=hasattr(body, "__next__"),
                     headers={"Transfer-Encoding": "chunked"} if hasattr(body, "__next__") else {})
        first = first or link.sock
        reply = link.getresponse()
        got = reply.read()
        if reply.status != 200 or got != answer or link.sock is not first:
            return f"{method} {target} {reply.status} {len(got)} {link.sock is first}"
    link.close()
    return True


KEPT = lambda *steps: [line for step in steps for line in (*step, "kept")]


def pipelined(size):
    def act(peer):
        peer.send(request("GET", "/bytes/10") + request("POST", "/echo", b"hello") + request("GET", "/chunks/12000")
                  + request("POST", "/echo", b"") + request("GET", "/close"), size)
        got = [peer.response()[2] for _ in range(5)]
        return got == [pattern(10), b"hello", pattern(12000), b"", b""] and peer.rest() == "closed" and not peer.buffer
    return act


PIPELINED = ["accepted", *KEPT(["GET /bytes/10 fields=1"], ["POST /echo fields=2", "body=5"], ["GET /chunks/12000 fields=1"], ["POST /echo fields=2"]),
             "GET /close fields=1", "closed", "done"]


def large(target, size):
    def act(peer):
        peer.send(request("GET", target))
        status, _, body = peer.response()
        peer.end()
        return (status, body) == (200, pattern(size))
    return act


def early(peer):
    """The server refuses a body that is still being sent."""
    data = bytes(700000)
    peer.send(request("POST", "/early", fields=[f"Content-Length: {len(data)}"]))
    status, fields, _ = peer.response()
    peer.send(data[:400000], 16000)
    ended = peer.rest()
    peer.drop()
    return (status, fields["connection"], ended) == (413, "close", "closed") or f"{status} {fields} {ended}"


def answers(data, outcome, response=None):
    """Sends raw bytes and expects at most one response before `outcome`."""
    def act(peer):
        peer.send(data)
        got = peer.response() if response else None
        ended = peer.rest()
        peer.drop()
        return (not response or got[0] == response) and ended == outcome or f"{got} {ended} {peer.buffer[:80]}"
    return act


def cut(peer):
    peer.send(request("GET", "/cut"))
    status, fields, body = peer.response()
    return (status, fields["content-length"], body, peer.buffer, peer.state) == (200, "100", None, pattern(50), "cut")


def leaves(data, notify, reset=False):
    def act(peer):
        peer.send(data)
        peer.end() if notify else peer.drop(reset)
        return True
    return act


def slow_head(peer):
    peer.send(b"GET /echo HTTP/1.1\r\n")
    ended = peer.rest()
    return ended == "cut" or ended


def slow_reader(peer):
    peer.send(request("GET", "/bytes/15000000"))
    time.sleep(2.5)
    status, _, body = peer.response()
    return (status, body, peer.state) == (200, None, "cut") or f"{status} {peer.state}"


def next_client(first):
    """After `first` failed, the same server answers another client."""
    def act(server):
        early = first(server)
        if early is not True:
            return early
        peer = Raw(server)
        peer.send(request("GET", "/bytes/3"))
        got = peer.response()
        peer.end()
        return got[2] == pattern(3) or repr(got)
    return act


NEXT = ["accepted", "GET /bytes/3 fields=1", "kept", "read-error=peer-closed", "done"]


def without_http(*alpn):
    """Older OpenSSL has no name for the alert, whose number the probe prints."""
    def first(server):
        try:
            Raw(server, alpn)
            return "no error"
        except ssl.SSLEOFError as error:
            return f"no alert: {error}"
        except ssl.SSLError:
            return True
    return first


def cleartext(server):
    with socket.create_connection(("127.0.0.1", server.port), 20) as peer:
        peer.sendall(b"GET / HTTP/1.1\r\nHost: peer.test\r\n\r\n")
        got = peer.recv(100)
    return got == bytes([21, 3, 3, 0, 2, 2, 10]) or repr(got)


def silent(server):
    with socket.create_connection(("127.0.0.1", server.port), 20) as peer:
        return server.wait_for("arrive-error=timed-out") and peer.recv(100) == b""


def refused(port):
    try:
        socket.create_connection(("127.0.0.1", port), 5).close()
        return False
    except OSError:
        return True


def shutdown(target, size, more=b""):
    """The listener is closed while a response is still being sent."""
    def act(server):
        peer = Raw(server)
        peer.send(request("GET", target) + more)
        if not server.wait_for("shutdown"):
            return "no shutdown"
        closed = refused(server.port)
        status, _, body = peer.response()
        ended = peer.rest()
        peer.drop()
        return closed and (status, body, ended) == (200, pattern(size), "closed") or f"{closed} {status} {len(body or b'')} {ended}"
    return act


def abandoned(server):
    peer = Raw(server)
    peer.send(request("GET", "/shutdown/15000000"))
    late = server.wait_for("drain-error=timed-out")
    status, _, body = peer.response()
    return late and (status, body, peer.state) == (200, None, "cut") or f"{late} {status} {peer.state}"


NODE = """
const https=require('https'),fs=require('fs');const agent=new https.Agent({keepAlive:true,maxSockets:1,ca:fs.readFileSync(process.argv[2])});
const sockets=new Set();const call=(method,path,body)=>new Promise((done,fail)=>{const r=https.request({host:'127.0.0.1',servername:'peer.test',port:+process.argv[1],
path,method,agent,ALPNProtocols:['http/1.1']},a=>{sockets.add(a.socket);const parts=[];a.on('data',d=>parts.push(d));a.on('end',()=>done([a.statusCode,Buffer.concat(parts)]));a.on('error',fail)});
r.on('error',fail);r.end(body)});
(async()=>{const data=Buffer.alloc(200000,9);const got=[await call('POST','/echo',data),await call('GET','/chunks/300000'),await call('HEAD','/bytes/9'),await call('GET','/bytes/70000')];
console.log(got.map(g=>g[0]+':'+g[1].length).join(' '),got[0][1].equals(data),sockets.size);agent.destroy()})().catch(e=>{console.log('error',e.code||e);process.exit(3)});
"""


def node(server):
    done = subprocess.run(["node", "-e", NODE, str(server.port), str(IDENTITY.root)], capture_output=True, text=True, timeout=30)
    return done.stdout.strip() == "200:200000 200:300000 200:0 200:70000 true 1" or f"{done.stdout} {done.stderr[-300:]}"


def curl(server):
    data = server.folder / "body.bin"
    data.write_bytes(pattern(50000))
    base = f"https://peer.test:{server.port}"
    common = ["curl", "-sS", "--http1.1", "--tlsv1.3", "--cacert", str(IDENTITY.root), "--resolve", f"peer.test:{server.port}:127.0.0.1",
              "-w", "%{http_code}/%{num_connects} ", *(["--ssl-no-revoke"] if os.name == "nt" else [])]
    done = subprocess.run([*common, "--data-binary", f"@{data}", "-o", str(server.folder / "one"), base + "/echo", "--next", *common[1:],
                           "-o", str(server.folder / "two"), base + "/chunks/400000", "-o", str(server.folder / "three"), base + "/close"],
                          capture_output=True, text=True, timeout=30)
    same = [(server.folder / name).read_bytes() if (server.folder / name).exists() else None for name in ("one", "two", "three")]
    return (done.stdout.split() == ["200/1", "200/0", "200/0"] and same == [pattern(50000), pattern(400000), b""]) or f"{done.stdout} {done.stderr[-300:]}"


def kept_lines(*steps):
    return ["accepted", *KEPT(*steps), "read-error=peer-closed", "done"]


GET = request("GET", "/bytes/3")
cases = [
    case("python keep-alive", python_keep_alive, lambda lines: lines[-2:] == ["read-error=peer-closed", "done"] and lines.count("kept") == 5
         and lines.count("accepted") == 1 and lines.count("body=70000") == 2),
    raw("pipelined", pipelined(0), PIPELINED), raw("pipelined in small records", pipelined(7), PIPELINED),
    raw("fixed 15 MB", large("/bytes/15000000", 15000000), kept_lines(["GET /bytes/15000000 fields=1"])),
    raw("chunked 8 MiB", large("/chunks/8388608", 8 * MIB), kept_lines(["GET /chunks/8388608 fields=1"])),
    raw("early refusal", early, ["accepted", "POST /early fields=2", "closed", "done"]),
    raw("body left unread", answers(request("POST", "/unread", b"abc"), "cut"), ["accepted", "POST /unread fields=2", "answer-error=body-not-complete", "done"]),
    raw("wrong response length", answers(request("POST", "/wrong", b"abc"), "cut"), ["accepted", "POST /wrong fields=2", "body=3", "answer-error=body-length", "done"]),
    raw("aborted response", cut, ["accepted", "GET /cut fields=1", "closed", "done"]),
    raw("head cut by TCP", leaves(GET[:20], False), ["accepted", "read-error=truncated", "done"]),
    raw("head ended by close_notify", leaves(GET[:20], True), ["accepted", "read-error=peer-closed", "done"]),
    raw("no request, TCP end", leaves(b"", False), ["accepted", "read-error=peer-closed", "done"]),
    raw("body cut by TCP", leaves(request("POST", "/echo", b"abcdef")[:-3], False), ["accepted", "POST /echo fields=2", "answer-error=truncated", "done"]),
    raw("body ended by close_notify", leaves(request("POST", "/echo", b"abcdef")[:-3], True), ["accepted", "POST /echo fields=2", "answer-error=peer-closed", "done"]),
    raw("oversized head", answers(request("GET", "/echo", fields=[f"X-{at}: {'a' * 200}" for at in range(12)]), "cut"), ["accepted", "read-error=http", "done"]),
    raw("malformed head", answers(b"GET /echo\r\n\r\n", "cut"), ["accepted", "read-error=http", "done"]),
    raw("two framings", answers(request("POST", "/echo", b"abc", ["Transfer-Encoding: chunked"]), "cut"), ["accepted", "POST /echo fields=3", "answer-error=http", "done"]),
    raw("bad chunk", answers(request("POST", "/echo", fields=["Transfer-Encoding: chunked"]) + b"zz\r\n", "cut"), ["accepted", "POST /echo fields=2", "answer-error=http", "done"]),
    raw("chunks for HTTP/1.0", answers(b"GET /chunks/5 HTTP/1.0\r\n\r\n", "cut"), ["accepted", "GET /chunks/5 fields=0", "answer-error=http", "done"]),
    raw("slow head", slow_head, ["accepted", "read-error=timed-out", "done"], wait=1500),
    raw("client that never reads", slow_reader, ["accepted", "GET /bytes/15000000 fields=1", "answer-error=timed-out", "done"], wait=1500),
    raw("client resets", leaves(request("GET", "/bytes/15000000"), False, True), lambda lines: lines[-2:] == ["answer-error=tls", "done"]),
    case("only h2", next_client(without_http("h2")), ["arrive-error=local 120", *NEXT], connections=2),
    case("no alpn", next_client(without_http()), ["arrive-error=local 120", *NEXT], connections=2),
    case("plain HTTP", next_client(cleartext), ["arrive-error=local 10", *NEXT], connections=2),
    case("silent client", next_client(silent), ["arrive-error=timed-out", *NEXT], connections=2, wait=2500),
    case("no client", lambda server: True, ["arrive-error=timed-out", "done"], wait=300),
    case("cancelled", lambda server: True, ["arrive-error=cancelled", "done"], cancelled=1),
    case("shutdown finishes the response", shutdown("/shutdown/9000000", 9000000), ["accepted", "GET /shutdown/9000000 fields=1", "shutdown", "drained", "done"]),
    case("shutdown finishes the chunks", shutdown("/shutdown-chunks/9000000", 9000000), ["accepted", "GET /shutdown-chunks/9000000 fields=1", "shutdown", "drained", "done"]),
    case("shutdown drops a pipelined request", shutdown("/shutdown/3000000", 3000000, GET * 20), ["accepted", "GET /shutdown/3000000 fields=1", "shutdown", "drained", "done"]),
    case("shutdown deadline", abandoned, ["accepted", "GET /shutdown/15000000 fields=1", "shutdown", "drain-error=timed-out", "done"], drain=1000),
    case("absent alpn allowed", next_client(lambda server: True), NEXT, alpn=1),
]
if shutil.which("node"):
    cases.append(case("node keep-alive", node, lambda lines: lines.count("accepted") == 1 and lines.count("kept") == 4))
if shutil.which("curl"):
    cases.append(case("curl", curl, lambda lines: lines[-2:] == ["closed", "done"] and lines.count("accepted") == 1))
run(cases, 16)
