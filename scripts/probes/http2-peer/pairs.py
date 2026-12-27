"""Cases with two real sides: two probes, and one probe with an independent implementation."""
import functools, os, shutil, socket, subprocess, threading
import h2.config, h2.connection, h2.events
from support import *
from servers import expect

LOCK = threading.Lock()


# ---- Two probes

def together(jobs, results, server=None, client=None):
    """The jobs of a client against the server of the other probe."""
    def case():
        with Program(True, exe=PROGRAM[1], **(server or {})) as serving:
            with Program(False, jobs, port=serving.port, **(client or {})) as program:
                lines = [line for line in program.finish(60) if line != "cancelled"]
                expect(lines.pop(), "stopped=finished")
                expect(sorted(lines), sorted(results))
            lines = [line for line in serving.finish() if line != "cancelled"]
            expect(lines, ["stopped=peer 0", f"requests={len(jobs)} cancelled=0 open=0"])
    return case


def complete(jobs, status=200):
    """The result lines of jobs whose content comes back."""
    return [f"{index} {status} 0 {size} right{' trailers' if 't' in letters or '/stream/' in target else ''} complete"
            for index, (_, target, size, letters) in enumerate(jobs)]


def echoes(count, size, letters):
    jobs = [("POST", "/echo", size, letters)] * count
    return jobs, complete(jobs)


MIX = [("GET", "/bytes/0", 0, ""), ("GET", "/bytes/100000", 0, ""), ("GET", "/stream/70000", 0, ""), ("HEAD", "/bytes/500", 0, ""),
       ("POST", "/echo", 90_000, "ut"), ("POST", "/echo", 0, ""), ("CONNECT", "far.test:443", 40_000, "k"), ("GET", "/status/204", 0, ""),
       ("GET", "/info", 0, "")]
MIXED = ["0 200 0 0 right complete", "1 200 0 100000 right complete", "2 200 0 70000 right trailers complete", "3 200 0 0 right complete",
         "4 200 0 90000 right trailers complete", "5 200 0 0 right complete", "6 200 0 40000 right complete", "7 204 0 0 right complete",
         "8 says Sollang!", "8 200 1 8 right complete"]


def few_streams():
    """Requests that leave before the client knows the limit of the server can be sent again."""
    with Program(True, exe=PROGRAM[1], streams=7) as serving:
        with Program(False, echoes(300, 2_000, "")[0], port=serving.port) as program:
            lines = program.finish(60)
        done = [line for line in lines if line.endswith(" 200 0 2000 right complete")]
        early = [line for line in lines if line.endswith(" unprocessed")]
        assert len(done) + len(early) == 300 and len(early) < 100 and lines[-1] == "stopped=finished", lines
        expect(serving.finish(), ["stopped=peer 0", f"requests={len(done)} cancelled=0 open=0"])


def shutdown_between():
    """The server ends in two steps while the client opens many requests. None gets lost."""
    jobs = [("GET", "/bytes/1000", 0, "")] * 100 + [("GET", "/shutdown/5000", 0, "")] + [("GET", "/bytes/1000", 0, "")] * 100
    with Program(True, exe=PROGRAM[1]) as serving:
        with Program(False, jobs, port=serving.port) as program:
            lines = program.finish(60)
        done = [line for line in lines if line.endswith(" complete")]
        kept = [line for line in lines if line.endswith((" unprocessed", " leaving"))]
        kept += ["never asked"] * int(lines[-1][5:] if lines[-1].startswith("left=") else 0)
        assert len(done) >= 101 and len(done) + len(kept) == 201 and "goaway" in lines and "stopped=finished" in lines, lines
        expect(serving.finish()[-1], f"requests={len(done)} cancelled=0 open=0")


def slow_line(jobs, results):
    """100 messages share a line that needs much longer than the limit for a stalled request. The line is always busy.
    The window of the connection is small, because neither side can see what waits in the buffers of a kernel."""
    options = {"stall": 600, "millis": 60000, "window": 65535, "total": 65535}

    def case():
        with Program(True, exe=PROGRAM[1], **options) as serving:
            with SlowLine(serving.port, 800_000) as line, Program(False, jobs, port=line.port, **options) as program:
                lines = program.finish(60)
                expect(sorted(lines), sorted(results + ["stopped=finished"]))
                expect(serving.finish(), ["stopped=peer 0", f"requests={len(jobs)} cancelled=0 open=0"])
    return case


# ---- python-h2

def tls(role, connection):
    if role == "client":
        context = ssl.create_default_context(cafile=str(IDENTITY.root))
        context.set_alpn_protocols(["h2"])
        return context.wrap_socket(connection, server_hostname="peer.test")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(IDENTITY.folder / "leaf.pem", IDENTITY.folder / "key.pem")
    context.set_alpn_protocols(["h2"])
    return context.wrap_socket(connection, server_side=True)


class Engine:
    """python-h2 with content that waits for the windows."""

    def __init__(self, role, connection):
        self.sock = tls(role, connection)
        self.sock.settimeout(10)
        self.link = h2.connection.H2Connection(h2.config.H2Configuration(client_side=role == "client", header_encoding="utf-8"))
        self.link.initiate_connection()
        self.waiting, self.trailers = {}, {}
        self.flush()

    def flush(self):
        for sid in list(self.waiting):
            while sid in self.waiting:
                body = self.waiting[sid]
                size = min(len(body), self.link.local_flow_control_window(sid), self.link.max_outbound_frame_size)
                if body and size <= 0:
                    break
                self.waiting[sid] = body[size:]
                if self.waiting[sid]:
                    self.link.send_data(sid, body[:size])
                    continue
                del self.waiting[sid]
                fields = self.trailers.pop(sid, None)
                self.link.send_data(sid, body[:size], end_stream=not fields)
                if fields:
                    self.link.send_headers(sid, fields, end_stream=True)
        self.sock.sendall(self.link.data_to_send())

    def events(self):
        octets = self.sock.recv(65536)
        events = self.link.receive_data(octets) if octets else [None]
        for event in events:
            if isinstance(event, h2.events.DataReceived):
                self.link.acknowledge_received_data(event.flow_controlled_length, event.stream_id)
        return events


def python_client():
    with Program(True) as program:
        engine = Engine("client", socket.create_connection(("127.0.0.1", program.port), timeout=10))
        content = pattern(400_000)
        asked = {}
        for index in range(30):
            sid = engine.link.get_next_available_stream_id()
            method, target = ("POST", "/echo") if index % 3 == 0 else ("GET", "/stream/50000")
            asked[sid] = content if method == "POST" else pattern(50_000)
            engine.link.send_headers(sid, [(":method", method), (":scheme", "https"), (":authority", "peer.test"), (":path", target)],
                                     end_stream=method == "GET")
            if method == "POST":
                engine.waiting[sid] = content
        bodies, ended = dict.fromkeys(asked, b""), 0
        while ended < len(asked):
            engine.flush()
            for event in engine.events():
                assert event is not None and not isinstance(event, (h2.events.StreamReset, h2.events.ConnectionTerminated)), event
                if isinstance(event, h2.events.DataReceived):
                    bodies[event.stream_id] += event.data
                ended += isinstance(event, h2.events.StreamEnded)
        assert bodies == asked, {sid: len(body) for sid, body in bodies.items()}
        engine.link.close_connection()
        engine.flush()
        engine.sock.unwrap().close()
        expect(program.finish(), ["stopped=peer 0", "requests=30 cancelled=0 open=0"])


def python_server():
    jobs = [("GET", "/stream/100000", 0, ""), ("POST", "/echo", 300_000, ""), ("POST", "/echo", 1000, "ut")] * 10
    with Program(False, jobs) as program:
        engine = Engine("server", program.listener.accept()[0])
        bodies, targets = {}, {}
        while True:
            engine.flush()
            events = engine.events()
            for event in events:
                if isinstance(event, h2.events.RequestReceived):
                    bodies[event.stream_id], targets[event.stream_id] = b"", dict(event.headers)[":path"]
                elif isinstance(event, h2.events.DataReceived):
                    bodies[event.stream_id] += event.data
                elif isinstance(event, h2.events.StreamEnded):
                    sid = event.stream_id
                    engine.link.send_headers(sid, [(":status", "200"), ("server", "python-h2")])
                    engine.waiting[sid] = bodies.pop(sid) if targets[sid] == "/echo" else pattern(100_000)
                    if targets[sid] != "/echo":
                        engine.trailers[sid] = [("x-result", "complete")]
            if events == [None]:
                break
        engine.sock.close()
        results = [f"{index} 200 0 {size or 100_000} right{'' if target == '/echo' else ' trailers'} complete" for index, (_, target, size, _) in enumerate(jobs)]
        lines = program.finish()
        expect((sorted(lines[:-1]), lines[-1]), (sorted(results), "stopped=finished"))


# ---- Other programs

def tool(name, test=lambda path: True):
    path = shutil.which(name)
    if not path:
        raise Skip(f"{name} is not installed")
    reason = test(path)
    if reason is not True:
        raise Skip(reason)
    return path


def output(command, **options):
    return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=options.pop("timeout", 60), stdin=subprocess.DEVNULL, **options)


class Other:
    """A server of another implementation, which says when it is ready."""

    def __init__(self, command, environment=None):
        self.port = peer.free_port()
        self.process = subprocess.Popen([*command, "server", str(self.port), str(IDENTITY.folder)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True, errors="replace", env=environment)
        line = self.process.stdout.readline().strip()
        if line != "ready":
            # It may go on to run and say nothing more.
            self.process.kill()
            raise AssertionError(f"not ready: {line} {self.process.communicate()[0][:2000]}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        # Closing its input ends it.
        try:
            self.process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.communicate()


def node():
    return [tool("node"), str(HERE / "node.cjs")]


def dotnet_environment():
    return os.environ | {"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1", "MSBUILDDISABLENODEREUSE": "1", "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1"}


@functools.lru_cache(None)
def build_dotnet():
    """The command of the built program, or the reason why there is none."""
    source = peer.ROOT / "dotnet"
    source.mkdir(exist_ok=True)
    shutil.copy(HERE / "dotnet.cs", source)
    # The settings of the repository do not concern this program.
    (source / "global.json").write_text("{}")
    for name in ("Directory.Build.props", "Directory.Build.targets", "Directory.Packages.props"):
        (source / name).write_text("<Project />")

    def recent(path):
        version = output([path, "--version"], cwd=source).stdout.strip()
        return version.split(".")[0].isdigit() and int(version.split(".")[0]) >= 10 or f"dotnet {version or 'without an SDK'} cannot build a single file"
    try:
        path = tool("dotnet", recent)
    except Skip as skip:
        return None, str(skip)
    built = output([path, "build", str(source / "dotnet.cs"), "-o", str(source / "out"), "--disable-build-servers", "-p:UseSharedCompilation=false"],
                   env=dotnet_environment(), cwd=source, timeout=180)
    assert built.returncode == 0, built.stdout[-2000:] + built.stderr[-2000:]
    return [path, str(source / "out/dotnet.dll")], ""


def dotnet():
    with LOCK:
        command, reason = build_dotnet()
    if not command:
        raise Skip(reason)
    return command


def other_client(command, expected, requests, environment=None):
    def case():
        base = command()
        with Program(True, millis=60000) as program:
            result = output([*base, "client", str(program.port), str(IDENTITY.folder)], env=environment and environment())
            expect((result.stdout + result.stderr).splitlines(), expected)
            lines = program.finish()
            assert lines[-1].startswith(f"requests={requests} "), lines
            assert any(line.startswith("stopped=") for line in lines), lines
    return case


def other_server(command, jobs, environment=None):
    def case():
        with Other(command(), environment and environment()) as other:
            with Program(False, jobs, port=other.port) as program:
                lines = program.finish(60)
                results = [f"{index} 200 0 {size if method in ('POST', 'CONNECT') else 0 if method == 'HEAD' else int(target.rsplit('/', 1)[1])} right"
                           f"{' trailers' if '/stream/' in target else ''} complete" for index, (method, target, size, _) in enumerate(jobs)]
                expect((sorted(lines[:-1]), lines[-1]), (sorted(results), "stopped=finished"))
    return case


OTHERS = [("GET", "/bytes/3000000", 0, ""), ("HEAD", "/bytes/10", 0, ""), ("GET", "/stream/100000", 0, ""), ("POST", "/echo", 2_000_000, ""),
          ("POST", "/echo", 30_000, "u")] + [("GET", "/bytes/1000", 0, "")] * 120


# ---- curl

def curl():
    return tool("curl", lambda path: "HTTP2" in output([path, "--version"]).stdout or "curl has no HTTP/2")


def curl_command(program, *arguments):
    return [curl(), "-sS", "--http2", "--noproxy", "*", "--cacert", str(IDENTITY.root), "--resolve", f"peer.test:{program.port}:127.0.0.1", *arguments]


def curl_download():
    curl()
    with Program(True, connections=3) as program:
        target = program.folder / "download"
        for size, limit in ((3_000_000, "3M"), (3_000_000, "0"), (0, "0")):
            result = output(curl_command(program, "--limit-rate", limit, "-o", str(target), "-w", "%{http_code} %{http_version} %{size_download}",
                                         f"https://peer.test:{program.port}/bytes/{size}"))
            expect((result.stdout, result.stderr), (f"200 2 {size}", ""))
            assert size == 0 or target.read_bytes() == pattern(size)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"] * 3)


def curl_upload():
    curl()
    with Program(True) as program:
        body, target = program.folder / "body", program.folder / "echo"
        body.write_bytes(pattern(3_000_000))
        result = output(curl_command(program, "--data-binary", f"@{body}", "-o", str(target), "-w", "%{http_code} %{size_upload}", f"https://peer.test:{program.port}/echo"))
        expect((result.stdout, result.stderr), ("200 3000000", ""))
        assert target.read_bytes() == pattern(3_000_000)
        expect(program.finish(), ["stopped=peer 0", "requests=1 cancelled=0 open=0"])


def curl_reuse():
    """Several requests on one connection."""
    curl()
    with Program(True) as program:
        base = f"https://peer.test:{program.port}"
        result = output(curl_command(program, "-w", " %{http_code} %{num_connects}\n", f"{base}/", f"{base}/missing", f"{base}/status/204"))
        expect((result.stdout, result.stderr), ("Sollang! 200 1\nSollang! 404 0\n 204 0\n", ""))
        expect(program.finish(), ["stopped=peer 0", "requests=3 cancelled=0 open=0"])


SMALL_WINDOWS = {"window": 1000, "total": 65535, "held": 700, "heldtotal": 3000}
# The least that `connect` and `accept` take.
SMALLEST = {"window": 1, "total": 65535, "held": 1, "heldtotal": 1, "streams": 1}
ONCE = {"flags": 64}
ONE = {"window": 1, "total": 65535}
CASES = {
    "pair: mixed requests": together(MIX, MIXED),
    "pair: mixed requests in pieces": together(MIX, MIXED, {"slice": 1, "flags": 32}, {"slice": 1, "flags": 48}),
    "pair: mixed requests with one read for each event": together(MIX, MIXED, ONCE, ONCE),
    "pair: 100 parallel echoes": together(*echoes(100, 60_000, "")),
    "pair: 100 parallel echoes with one read for each event": together(*echoes(100, 60_000, ""), ONCE, ONCE),
    "pair: downloads over a slow line": slow_line([("GET", "/bytes/20000", 0, "")] * 100, [f"{index} 200 0 20000 right complete" for index in range(100)]),
    "pair: uploads over a slow line": slow_line([("POST", "/count", 20_000, "s")] * 100,
                                                [line for index in range(100) for line in (f"{index} says 20000 right", f"{index} 200 0 11 right complete")]),
    "pair: 300 requests above the stream limit": few_streams,
    "pair: small windows": together(*echoes(20, 60_000, "u"), SMALL_WINDOWS, SMALL_WINDOWS),
    "pair: smallest options": together(*echoes(2, 300, "q"), SMALLEST, SMALLEST),
    "pair: windows of one octet": together(*echoes(1, 10_000, ""), ONE, ONE),
    "pair: large contents in both directions": together(*echoes(3, 20_000_000, "")),
    "pair: large heads": together([("GET", "/large/60000", 0, "b")] * 5, [line for index in range(5) for line in (f"{index} says Sollang!", f"{index} 200 0 8 right complete")],
                                  {"octets": 70_000}, {"octets": 70_000}),
    "pair: shutdown": shutdown_between,
    "python-h2: client": python_client,
    "python-h2: server": python_server,
    "node: client": other_client(node, ["small answers fast", "download true", "echo true", "trailers true complete", "parallel 250 true"], 293),
    "node: server": other_server(node, OTHERS + [("CONNECT", "far.test:443", 100_000, "k")]),
    ".NET: HttpClient": other_client(dotnet, ["download True", "upload 3000000 right", "chunked True", "trailers True complete", "parallel True 300", "cancelled True"], 325, dotnet_environment),
    ".NET: Kestrel": other_server(dotnet, OTHERS, dotnet_environment),
    "curl: requests": curl_reuse,
    "curl: downloads": curl_download,
    "curl: upload": curl_upload,
}
