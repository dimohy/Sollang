"""Runs the plain HTTP client probe against a scripted server.

usage: run.py <client executable>

Every response form takes all five ways of the client: a Pool, a Pool with a
deadline, the asynchronous client, and the returned Client without and with a
deadline. The server records its connections and the requests on them.
"""
import os, pathlib, shutil, signal, socket, struct, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from early import CONTINUE, EARLY, answer_early, answer_rest, pattern

EXE = os.path.abspath(sys.argv[1])
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="http-client-"))
PATHS = ["/fixed", "/interim", "/split", "/many-interim", "/too-many-interim", "/switch", "/echo", "/long-interim",
         "/first-line-folded", "/bad-chunk", "/slow-interim", "/held", *EARLY]
MODES = ["pool", "pool with deadline", "async", "client", "client with deadline"]
POOLS, ASYNC, CLIENTS, TIMED = (0, 1), 2, (3, 4), (1, 4)
FAR = 2**31 - 1


INTERIM = CONTINUE + b"HTTP/1.1 103 Early Hints\r\nLink: </style.css>;\r\n rel=preload\r\n\r\n"
FOLDED = b"X-Fold: a\r\n  b\r\n\tc\r\n"
CHUNKS = b"Transfer-Encoding: chunked\r\n\r\n3\r\n" + pattern(3) + b"\r\n0\r\nX: 1\r\n\r\n"
SPLIT = INTERIM + b"HTTP/1.1 200 OK\r\n" + FOLDED + CHUNKS
# Each line end with the blanks around it becomes spaces.
FOLD = "fold=[a    b   c]"
ERRORS = {
    "/switch": (b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: x\r\nConnection: upgrade\r\n\r\n", "informational"),
    "/long-interim": (b"HTTP/1.1 103 Early Hints\r\n" + b"X: " + b"a" * 200 + b"\r\nY: " + b"a" * 200 + b"\r\nZ: " + b"a" * 200, "http"),
    "/first-line-folded": (b"HTTP/1.1 200 OK\r\n X: a\r\nContent-Length: 0\r\n\r\n", "http"),
    "/bad-chunk": (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\n", "http"),
}


def reset(s):
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
    s.close()


def forge(s):
    s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 6\r\n\r\nforged")


class Server:
    """`greeting` acts on every new connection, `interruption` when a request head has arrived, and
    `idle_action` after each response."""

    def __init__(self, idle_action=None, greeting=None, interruption=None):
        self.listener = socket.create_server(("127.0.0.1", 0), backlog=16)
        # A small window makes a client wait that sends more than it can buffer.
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
        self.port = self.listener.getsockname()[1]
        # `waits` holds the time between each request head and the end of its content.
        self.connections, self.requests, self.waits = 0, [], []
        self.idle_action, self.greeting, self.interruption = idle_action, greeting, interruption
        # The content that a server which has refused it has received.
        self.unwanted = [0]
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            s, _ = self.listener.accept()
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.connections += 1
            threading.Thread(target=self.run, args=(s,), daemon=True).start()

    def run(self, s):
        s.settimeout(20)
        try:
            if self.greeting:
                self.greeting(s)
            data = b""
            while True:
                while b"\r\n\r\n" not in data:
                    part = s.recv(65536)
                    if not part:
                        return
                    data += part
                head, data = data.split(b"\r\n\r\n", 1)
                lines = head.decode().split("\r\n")
                fields = {k.lower(): v.strip() for k, v in (line.split(":", 1) for line in lines[1:])}
                if fields.get("expect") == "100-continue":
                    s.sendall(CONTINUE)
                size = int(fields.get("content-length", 0))
                path = lines[0].split(" ")[1]
                if self.interruption:
                    self.interruption(s)
                    return
                if path == "/held":
                    self.hold()
                if path in EARLY:
                    self.unwanted[0] = len(data)
                    if not answer_early(s, path, self.unwanted):
                        return
                began, parts = time.monotonic(), [data]
                while sum(map(len, parts)) < size:
                    parts.append(s.recv(1 << 20))
                    if not parts[-1]:
                        return
                self.waits.append(time.monotonic() - began)
                data = b"".join(parts)
                body, data = data[:size], data[size:]
                self.requests.append(body)
                if path not in EARLY:
                    self.respond(s, path, body)
                elif not answer_rest(s, path):
                    return
                if self.idle_action:
                    # The client has read the whole response by then.
                    time.sleep(0.3)
                    self.idle_action(s)
        except OSError:
            pass
        finally:
            s.close()

    def hold(self):
        """Lets the client wait, and stops and resumes it meanwhile. On Linux that ends a timed socket
        call. A send first returns what it has already accepted, and only a later one fails."""
        for name in ("SIGSTOP", "SIGCONT") * 5:
            time.sleep(0.08)
            self.process.send_signal(getattr(signal, name))
        time.sleep(0.08)

    def respond(self, s, path, body):
        fixed = lambda data: s.sendall(f"HTTP/1.1 200 OK\r\nContent-Length: {len(data)}\r\n\r\n".encode() + data)
        if path in ERRORS:
            s.sendall(ERRORS[path][0])
        elif path == "/interim":
            s.sendall(INTERIM + b"HTTP/1.1 200 OK\r\n" + FOLDED + b"Content-Length: 900\r\n\r\n" + pattern(900))
        elif path == "/split":
            at = len(self.requests)
            s.sendall(SPLIT[:at])
            time.sleep(0.002)
            s.sendall(SPLIT[at:])
        elif path in ("/many-interim", "/too-many-interim"):
            s.sendall(CONTINUE * (32 if path == "/many-interim" else 33))
            fixed(pattern(10))
        elif path == "/slow-interim":
            for _ in range(30):
                s.sendall(CONTINUE)
                time.sleep(0.1)
        elif path == "/held":
            self.hold()
            s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 900\r\n\r\n")
            self.hold()
            s.sendall(pattern(900))
        else:
            fixed(body if path == "/echo" else pattern(900))


def client(peer, mode, path, count, body, expects, pause, wait):
    folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
    (folder / "case.bin").write_bytes(struct.pack("<8I", peer.port, mode, PATHS.index(path), count, body, expects, pause, wait))
    began = time.monotonic()
    peer.process = subprocess.Popen([EXE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=folder)
    try:
        output, _ = peer.process.communicate(timeout=50)
    finally:
        peer.process.kill()
    return peer.process.returncode, output.split("\n")[:-1], time.monotonic() - began


def check(label, mode, path, lines, connections, requests, idle_action=None, greeting=None, interruption=None, count=1, body=0, expects=0, pause=0, wait=15000,
          limit=None, prompt=False):
    peer = Server(idle_action, greeting, interruption)
    code, output, seconds = client(peer, mode, path, count, body, expects, pause, wait)
    for _ in range(40):
        # A server that has answered early still reads the last content.
        if len(peer.requests) >= requests:
            break
        time.sleep(0.05)
    actual = (code, output, peer.connections, len(peer.requests))
    good = (actual == (0, lines + ["end"], connections, requests) and all(item == pattern(body) for item in peer.requests)
            and (not limit or limit[0] <= seconds <= limit[1]))
    if prompt:
        # The content must not wait until this side has acknowledged the head.
        wait = sorted(peer.waits)[len(peer.waits) // 2]
        return f"{label} at once, {MODES[mode]}", good and wait < 0.02, f"{actual}, the content arrived {wait * 1000:.1f} ms after the head"
    return f"{label}, {MODES[mode]}", good, f"{actual} expected {(lines, connections, requests)} {seconds:.1f}s"


def answered(mode, size, before=()):
    last = "done" if mode == ASYNC else "reusable" if mode in CLIENTS else "kept=true idle=1"
    return [*before, f"status=200 bytes={size} same=true", last]


def whole(path, size, count=1, before=(), modes=range(5), **options):
    """Complete responses. All requests share a connection, except the asynchronous ones."""
    return [lambda mode=mode: check(path, mode, path, answered(mode, size, before) * count, count if mode == ASYNC else 1, count, count=count, **options)
            for mode in modes]


def failing(path, error, modes=range(5), **options):
    return [lambda mode=mode: check(path, mode, path, [f"error={error}"], 1, 1, **options) for mode in modes]


def idle(label, action, error):
    """The server acts on the idle connection. A Pool opens another one, and the returned Client reports `error`."""
    return ([lambda mode=mode: check(label, mode, "/fixed", answered(mode, 900) * 2, 2, 2, action, count=2, pause=800) for mode in POOLS]
            + [lambda mode=mode: check(label, mode, "/fixed", answered(mode, 900) + [f"error={error}"] + answered(mode, 900), 2, 2, action, count=3, pause=800)
               for mode in CLIENTS])


def greeted(label, greeting, error):
    """The server acts on a new connection before the first request, which is then not sent."""
    return [lambda mode=mode: check(label, mode, "/fixed", [f"{'begin-' * (mode == ASYNC)}error={error}"], 1, 0, greeting=greeting, pause=500)
            for mode in (ASYNC, *CLIENTS)]


def refused(path, body, most, limit=(0, 2), modes=TIMED):
    """The server does not want the content, of which it receives at most `most` octets."""
    def run(mode):
        lines = ["status=413 bytes=10 same=true", "closed" if mode in CLIENTS else "kept=false idle=0", "end"]
        peer = Server()
        code, output, seconds = client(peer, mode, path, 1, body, 0, 0, 15000)
        actual = (code, output, peer.connections, len(peer.requests))
        good = actual == (0, lines, 1, 0) and peer.unwanted[0] <= most and limit[0] <= seconds <= limit[1]
        return f"{path} {body}, {MODES[mode]}", good, f"{actual} expected {lines}, {peer.unwanted[0]} octets received, {seconds:.1f}s"
    return [lambda mode=mode: run(mode) for mode in modes]


def accepted(path, status, size, last, count, connections):
    """The server answers early and then reads the content."""
    lines = lambda mode: [f"status={status} bytes={size} same=true", last[0] if mode in CLIENTS else last[1]] * count
    return [lambda mode=mode: check(path, mode, path, lines(mode), connections, count, count=count, body=8 << 20) for mode in TIMED]


def interrupted(label, interruption, error, **options):
    """The server ends the connection when it has read the request head."""
    return [lambda mode=mode: check(label, mode, "/fixed", [f"error={error}"], 1, 0, interruption=interruption, **options) for mode in range(5)]


CASES = [
    *whole("/interim", 900, count=3, before=[FOLD]),
    *whole("/split", 3, count=len(SPLIT) - 1, before=[FOLD]),
    *whole("/many-interim", 10, count=2),
    *whole("/echo", 70000, count=2, body=70000, expects=1),
    *whole("/echo", 20, count=20, body=20, prompt=True, modes=POOLS + CLIENTS),
    *whole("/fixed", 900, count=2, wait=FAR, modes=TIMED),
    *(whole("/held", 900, body=8 << 20, modes=TIMED) if hasattr(signal, "SIGSTOP") else []),
    *failing("/too-many-interim", "informational"),
    *failing("/slow-interim", "timed-out", wait=1000, limit=(0.9, 2.5), modes=TIMED),
    *[case for path, (_, error) in ERRORS.items() for case in failing(path, error)],
    *idle("idle connection closed", lambda s: s.close(), "peer-closed"),
    *idle("idle connection reset", reset, "socket"),
    *idle("response without a request", forge, "unexpected-bytes"),
    *greeted("response before the first request", forge, "unexpected-bytes"),
    *greeted("closed before the first request", lambda s: s.close(), "peer-closed"),
    *interrupted("closed before the response", lambda s: s.close(), "peer-closed"),
    *interrupted("reset during the content", reset, "socket", body=8 << 20),
    # A server that reads on while the client looks for its answer receives some of the content.
    *refused("/refuse", 8 << 20, 6 << 20),
    *refused("/refuse", 20, 20),
    *refused("/refuse-deaf", 8 << 20, 65536),
    *refused("/refuse-deaf", 20, 20),
    *refused("/refuse-late", 8 << 20, 2 << 20),
    *refused("/refuse-parts", 8 << 20, 8 << 20),
    # Windows drops what it has received when the reset arrives that a closed socket sends.
    *(refused("/refuse-cut", 8 << 20, 1 << 20) if os.name != "nt" else []),
    *accepted("/warn", 413, 10, ("reusable", "kept=true idle=1"), 2, 1),
    *accepted("/early", 200, 900, ("closed", "kept=false idle=0"), 2, 2),
]


def guarded(case):
    try:
        return case()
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
