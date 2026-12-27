"""Certificates, processes and the parallel run of the cases, for `quic-server` and `http3-server`.

The clients run on Windows or in WSL. A Windows server listens on 127.0.0.1 only, so that no firewall
rule is needed; clients in WSL reach it through a relay of this runner. A Linux server runs in WSL and
listens on all of its addresses, which are visible on this computer only.
"""
import argparse, atexit, base64, collections, ctypes, datetime, functools, hashlib, itertools, json, os, pathlib, queue, shutil, socket
import struct, subprocess, sys, tempfile, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID

HERE = pathlib.Path(__file__).resolve().parent
DISTRIBUTION = os.environ.get("PEER_WSL", "Ubuntu")


def above(name):
    """The nearest folder above this file that contains `name`."""
    return next(folder / name for folder in HERE.parents if (folder / name).exists())


# Builds stay in this folder of the working copy, which git ignores; the files of a run are removed at its end.
OUTPUT = above(".git").parent / "artifacts/active/http/peers"
OUTPUT.mkdir(parents=True, exist_ok=True)
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="run-", dir=OUTPUT))
atexit.register(shutil.rmtree, ROOT, True)
# The static secret of all servers of this run.
SECRET = os.urandom(32)
# Memory that a server may use at its peak in any case.
MEMORY_LIMIT = 512 << 20


# Certificates

def certificate(subject, issuer, key, signer, ca, padding=0):
    """A certificate that is valid from yesterday for ten days. `padding` octets make it longer."""
    now = datetime.datetime.now(datetime.timezone.utc)
    subject, issuer = (x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)]) for text in (subject, issuer))
    builder = (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
               .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
               .not_valid_after(now + datetime.timedelta(days=9)).add_extension(x509.BasicConstraints(ca, None), True))
    if not ca:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName("peer.test")]), False)
    if padding:
        builder = builder.add_extension(x509.UnrecognizedExtension(x509.ObjectIdentifier("1.3.6.1.4.1.55555.1"), os.urandom(padding)), False)
    return builder.sign(signer, None if isinstance(signer, ed25519.Ed25519PrivateKey) else hashes.SHA256())


class Identity:
    """A leaf certificate for peer.test, its key and the root that clients trust. `kind` is 1 for Ed25519."""

    def __init__(self, name, kind=0, intermediate=False, padding=0):
        self.kind, self.folder = kind, ROOT / name
        self.folder.mkdir()
        generate = ed25519.Ed25519PrivateKey.generate if kind else lambda: ec.generate_private_key(ec.SECP256R1())
        signer, issuer, chain = generate(), "Test root", []
        root = certificate(issuer, issuer, signer, signer, True)
        if intermediate:
            middle = generate()
            chain.append(certificate("Test intermediate", issuer, middle, signer, True))
            signer, issuer = middle, "Test intermediate"
        self.key = generate()
        self.leaf = certificate("peer.test", issuer, self.key, signer, False, padding)
        self.chain = [item.public_bytes(serialization.Encoding.DER) for item in [self.leaf, *chain]]
        self.root = self.folder / "root.pem"
        self.root.write_bytes(root.public_bytes(serialization.Encoding.PEM))

    def fingerprint(self):
        """The SHA-256 of the public key in base64, by which a browser recognizes the certificate."""
        data = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return base64.b64encode(hashlib.sha256(data).digest()).decode()

    def write(self, folder):
        """Writes the files that the server programs read."""
        key = self.key.private_bytes_raw() if self.kind else self.key.private_numbers().private_value.to_bytes(32, "big")
        (folder / "key.bin").write_bytes(key)
        (folder / "chain.bin").write_bytes(b"".join(struct.pack("<I", len(item)) + item for item in self.chain))
        (folder / "secret.bin").write_bytes(SECRET)


# `direct` has no intermediate certificate, because .NET on Windows does not see that of a QUIC server.
KINDS = {"p256": dict(intermediate=True), "direct": {}, "large": dict(padding=8000), "huge": dict(padding=20_000), "ed25519": dict(kind=1)}
IDENTITIES, IDENTITY_LOCK = {}, threading.Lock()


def identity(name):
    """One of KINDS, made at its first use."""
    with IDENTITY_LOCK:
        if name not in IDENTITIES:
            IDENTITIES[name] = Identity(name, **KINDS[name])
        return IDENTITIES[name]


# Programs and addresses

# The program of OpenSSL 3.5 or later, whose library has a QUIC client.
OPENSSL = os.environ.get("PEER_OPENSSL") or shutil.which("openssl")


def wsl(*command):
    """The command line that runs a program in WSL."""
    return ["wsl.exe", "-d", DISTRIBUTION, "--exec", *map(str, command)]


def linux_path(path):
    path = pathlib.Path(path).resolve()
    return f"/mnt/{path.drive[0].lower()}{path.as_posix()[2:]}"


def words_of(*command):
    """The words that a program in WSL prints. A busy WSL sometimes loses them."""
    for _ in range(5):
        words = subprocess.run(wsl(*command), capture_output=True, text=True, errors="replace", timeout=60).stdout.split()
        if words:
            return words
        time.sleep(1)
    raise AssertionError(f"{' '.join(command)} printed nothing in WSL")


@functools.cache
def linux_address():
    """The address of WSL as seen from Windows."""
    return words_of("hostname", "-I")[0]


@functools.cache
def windows_address():
    """The address of Windows as seen from WSL."""
    words = words_of("ip", "route", "show", "default")
    return words[words.index("via") + 1]


class Forked:
    """A program that `forker.py` runs, with the methods of `Popen` that this file needs."""

    def __init__(self, host, number):
        self.host, self.number, self.stdout, self.stderr = host, number, Stream(), Stream()
        self.returncode, self.peak, self.ended = None, 0, threading.Event()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if not self.ended.wait(timeout):
            raise subprocess.TimeoutExpired("a forked program", timeout)
        return self.returncode

    def kill(self):
        self.host.tell(self.number, "kill")

    def receive(self, name, value):
        if name == "exit":
            self.returncode, self.peak = value
            self.stdout.end()
            self.stderr.end()
            self.ended.set()
        else:
            (self.stdout if name == "out" else self.stderr).add(value)


class Stream:
    """Lines that arrive in pieces; iterating waits for the next one until the end."""

    def __init__(self):
        self.lines, self.rest = queue.Queue(), ""

    def add(self, text):
        *lines, self.rest = (self.rest + text).split("\n")
        for line in lines:
            self.lines.put(line)

    def end(self):
        if self.rest:
            self.lines.put(self.rest)
        self.lines.put(None)

    def __iter__(self):
        return iter(self.lines.get, None)


class Forker:
    """`forker.py` in WSL, which starts all programs there. Its Python has aioquic: that in PEER_PYTHON or that of
    the environment in the artifacts of the repository."""

    def __init__(self):
        python = os.environ.get("PEER_PYTHON") or linux_path(above("artifacts/aioquic-venv-linux")) + "/bin/python"
        self.process = subprocess.Popen(wsl(python, "-B", linux_path(HERE / "forker.py")), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        text=True, encoding="utf-8")
        self.children, self.lock = {}, threading.Lock()
        assert self.process.stdout.readline() == '["ready"]\n', "forker.py did not start in WSL"
        threading.Thread(target=self.follow, daemon=True).start()
        atexit.register(self.process.stdin.close)

    def tell(self, *values):
        with self.lock:
            self.process.stdin.write(json.dumps(values) + "\n")
            self.process.stdin.flush()

    def follow(self):
        for line in self.process.stdout:
            number, name, value = json.loads(line)
            self.children[number].receive(name, value)

    def start(self, program, folder, arguments):
        with self.lock:
            number = len(self.children)
            child = self.children[number] = Forked(self, number)
        self.tell(number, "start", linux_path(program), linux_path(folder), [str(word) for word in arguments])
        return child


FORKER_LOCK, forker_once = threading.Lock(), functools.cache(Forker)


def forker():
    with FORKER_LOCK:
        return forker_once()


BUILDS = threading.Lock()


def dotnet(source):
    """Builds a C# program of one file once for its content; returns the command that runs it.

    `dotnet` itself is the process, for which Windows already has its firewall rules.
    """
    source = pathlib.Path(source)
    folder = OUTPUT / f"{source.stem}-{hashlib.sha256(source.read_bytes()).hexdigest()[:16]}"
    library = folder / f"{source.stem}.dll"
    with BUILDS:
        if not library.exists():
            print(f"building {source.name}", flush=True)
            # No build server may stay behind. With a file as its project, `dotnet` does not accept -nodeReuse:false.
            result = subprocess.run(["dotnet", "build", str(source), "-o", str(folder), "--disable-build-servers", "-p:UseSharedCompilation=false"],
                                    env={**os.environ, "MSBUILDDISABLENODEREUSE": "1", "DOTNET_CLI_UI_LANGUAGE": "en"},
                                    capture_output=True, text=True, errors="replace", timeout=600)
            assert result.returncode == 0 and library.exists(), result.stdout[-3000:]
    return ["dotnet", str(library)]


PORTS = itertools.count(21000 + os.getpid() % 9000)


def free_port():
    """A UDP port below the ranges from which systems take ports for clients."""
    while True:
        port = next(PORTS)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as plain:
            try:
                plain.bind(("127.0.0.1", port))
                return port
            except OSError:
                pass


CYCLE = bytes((i * 7 + i // 251) % 256 for i in range(251 * 256))


def pattern(size):
    """The first octets of the pattern that the servers send."""
    return (CYCLE * (size // len(CYCLE) + 1))[:size]


class Program:
    """A server program and the address under which clients on Windows reach it. The command is a list of words, or
    the path of the program or Python script that `Forker` starts. A server in .NET cannot present an intermediate
    certificate and cannot name transport errors."""

    def __init__(self, command, linux, dotnet=False):
        self.command, self.linux, self.dotnet = command, linux, dotnet

    @staticmethod
    def of(path):
        """The program in a file: a Windows executable starts with MZ, a Linux one with ELF."""
        path = pathlib.Path(path).resolve()
        with open(path, "rb") as file:
            return Program(path, True) if file.read(4) == b"\x7fELF" else Program([str(path)], False)

    @property
    def address(self):
        return linux_address() if self.linux else "127.0.0.1"

    def start(self, folder, options):
        words = [f"{name}={value}" for name, value in options.items()]
        if self.linux:
            return forker().start(self.command, folder, ["any=1", *words])
        return subprocess.Popen([*self.command, *words], cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, errors="replace")


class Lines:
    """The output lines of a process, which can be awaited."""

    def __init__(self, stream):
        self.items, self.changed, self.ended = [], threading.Condition(), False
        threading.Thread(target=self.follow, args=(stream,), daemon=True).start()

    def follow(self, stream):
        for line in stream:
            with self.changed:
                self.items.append(line.rstrip("\r\n"))
                self.changed.notify_all()
        with self.changed:
            self.ended = True
            self.changed.notify_all()

    def wait(self, test, timeout=10):
        """The first line for which `test` holds, or None when the output or the time ends before."""
        with self.changed:
            self.changed.wait_for(lambda: self.ended or any(map(test, self.items)), timeout)
            return next(filter(test, self.items), None)

    def wait_end(self, timeout):
        with self.changed:
            return self.changed.wait_for(lambda: self.ended, timeout)


class Memory(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("faults", ctypes.c_uint32), ("peak", ctypes.c_size_t), ("others", ctypes.c_size_t * 7)]


class Server:
    """One run of the server program."""

    def __init__(self, program, identity, options, folder=None, port=None):
        self.program, self.folder = program, folder or pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        identity.write(self.folder)
        for attempt in range(3):
            self.port = port or free_port()
            self.process = program.start(self.folder, {"port": self.port, "seconds": 90, "kind": int(identity.kind), **options})
            self.lines, self.errors = Lines(self.process.stdout), Lines(self.process.stderr)
            if self.lines.wait(lambda line: line == f"listening {self.port}", 60):
                break
            self.stop()
            # Another program may have taken the port in the meantime.
            assert attempt < 2 and self.lines.items[:1] and self.lines.items[0].startswith("failed"), f"no start: {self.report()}"
        self.address = (program.address, self.port)

    def wait(self, *words, timeout=10):
        """Waits for a line that starts with these words and returns the other words of it."""
        words = [str(word) for word in words]
        line = self.lines.wait(lambda line: line.split(" ")[:len(words)] == words, timeout)
        assert line, f"the server did not print {' '.join(words)!r}: {self.report()}"
        return line.split(" ")[len(words):]

    def finish(self, timeout=20):
        """Checks the end of the program after it was asked to quit; returns its peak memory."""
        assert self.lines.wait_end(timeout), f"the server did not end: {self.report()}"
        code = self.process.wait(10)
        self.errors.wait_end(10)
        assert (code, self.lines.items[-1:], self.errors.items) == (0, ["done"], []), f"end of the server: exit code {code}, {self.report()}"
        return self.peak()

    def peak(self):
        if self.program.linux:
            return self.process.peak
        memory = Memory(ctypes.sizeof(Memory))
        ctypes.windll.kernel32.K32GetProcessMemoryInfo(ctypes.c_void_p(int(self.process._handle)), ctypes.byref(memory), memory.size)
        return memory.peak

    def stop(self):
        """Ends the program at once."""
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(10)

    def report(self):
        return " | ".join(self.lines.items[-6:] + self.errors.items[-12:]) or "no output"


# Faults on the way, and the octets that a client should transfer in each direction to meet them all.
FAULTS = {
    "2 percent loss": (2 << 20, dict(loss=0.02)),
    "10 percent loss": (1 << 20, dict(loss=0.1)),
    "20 percent loss": (300_000, dict(loss=0.2)),
    "bursts of losses": (1 << 20, dict(burst=0.005, length=40)),
    "duplicates": (2 << 20, dict(duplicate=0.3)),
    "reordering": (1 << 20, dict(reorder=0.1, hold=5)),
    "damaged datagrams": (1 << 20, dict(corrupt=0.1)),
    "a slow line": (1 << 20, dict(delay=20, jitter=5, rate=1_000_000, queue=40_000)),
    "all faults together": (500_000, dict(loss=0.03, burst=0.002, duplicate=0.05, reorder=0.05, corrupt=0.03, delay=3)),
}
# The names under which the relay counts what it has done.
REPORTED = {"loss": "loss", "burst": "burst", "duplicate": "duplicated", "reorder": "reordered", "corrupt": "corrupted"}


class Relay:
    """`relay.py` in front of a server, for clients on this side or in WSL."""

    def __init__(self, address, linux_client=False, **settings):
        self.settings = settings
        listen = windows_address() if linux_client else "127.0.0.1"
        command = [sys.executable, "-B", str(HERE / "relay.py"), listen, address[0], str(address[1])]
        self.process = subprocess.Popen(command + [f"{name}={value}" for name, value in settings.items()],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.address = (listen, int(self.process.stdout.readline().split()[1]))
        self.summary = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.finish()

    def tell(self, command):
        """Sends one command and returns the answer line."""
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()
        return self.process.stdout.readline().strip()

    def finish(self):
        """Ends the relay and returns its report."""
        if self.summary is None:
            self.summary = json.loads(self.process.communicate("quit\n", timeout=20)[0].splitlines()[-1])
        return self.summary

    def check(self):
        """Every fault that the settings name must have happened."""
        for setting in self.settings.keys() & REPORTED.keys():
            count = sum(self.finish()[side].get(REPORTED[setting], 0) for side in ("client", "server"))
            assert count, f"the relay has not made any {setting}: {self.summary}"


def error_line(lines):
    """The line that names the error of a client: the first one of .NET, the last one of Python."""
    return next((line for line in lines if line.startswith("Unhandled exception")), lines[-1] if lines else "no output")


def kill(process):
    """Ends a client program, on this side with all programs that it has started."""
    if isinstance(process, Forked):
        process.kill()
    else:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)


def run_client(command, *words, timeout=100, **options):
    """Runs a client program to its end. It must print `ok` as its last line; returns the lines before.
    The command is a list of words or the path of a Python script for `Forker`."""
    words = [str(word) for word in words] + [f"{name}={value}" for name, value in options.items()]
    if isinstance(command, pathlib.Path):
        process = forker().start(command, HERE, words)
    else:
        process = subprocess.Popen([*command, *words], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, errors="replace")
    output, errors = Lines(process.stdout), Lines(process.stderr)
    ended = output.wait_end(timeout)
    if not ended:
        kill(process)
    code = process.wait(10)
    errors.wait_end(10)
    report = f"{error_line(errors.items)} (after {output.items})"
    assert ended, f"the client did not end within {timeout} s: {report}"
    assert code == 0 and output.items[-1:] == ["ok"], f"client: {report}"
    return output.items[:-1]


# Cases

Case = collections.namedtuple("Case", "name action options")
CASES = []


def case(name, **options):
    """Registers a function as a case. It gets the `World` that the options describe. Cases with a high `cost`
    are started first, and `linux` tells that a case needs `Forker`."""
    def register(action):
        assert name not in {item.name for item in CASES}, name
        CASES.append(Case(name, action, options))
        return action
    return register


def attempt(world, program, item, reason, verbose):
    """Runs one case; returns whether its result is as expected."""
    began, peak, problem = time.perf_counter(), 0, None
    try:
        peak = world(program, item.options).run(item.action)
        assert peak < MEMORY_LIMIT, f"the server used {peak >> 20} MiB"
    except Exception as error:
        place = traceback.extract_tb(error.__traceback__)[-1]
        problem = f"{str(error) or type(error).__name__} [{pathlib.Path(place.filename).name}:{place.lineno}]"
        if verbose:
            problem += "\n" + traceback.format_exc()
    seconds = time.perf_counter() - began
    if reason and (problem or not reason.startswith("sometimes")):
        state, text = ("known", f": {reason}") if problem else ("FAIL ", ": passed, but is listed as a difference")
        text += f"\n      {problem}" if problem and verbose else ""
    else:
        state, text = ("FAIL ", f": {problem}") if problem else ("ok   ", f"  {peak >> 20} MiB" if peak and verbose else "")
    # One write per line, because the cases end on many threads.
    sys.stdout.write(f"{state} {seconds:5.1f} s  {item.name}{text}\n")
    sys.stdout.flush()
    return state != "FAIL "


def main(world, references, differences, description):
    """Runs the cases of the command line and ends the program. `differences` lists for each reference
    server the reasons why it is known to fail, with the names of the cases that each reason affects. A name
    that ends with a colon stands for a whole group, and a reason that begins with "sometimes" permits a pass."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("server", nargs="?", help="the server program: a Windows executable or a Linux one, which runs in WSL")
    parser.add_argument("--reference", choices=sorted(references), help="test a reference server instead")
    parser.add_argument("--only", action="append", help="run the cases whose name contains this text; can be repeated")
    parser.add_argument("--without", action="append", default=[], metavar="GROUP",
                        help="leave out the cases whose name begins with this word, for a server without that function; can be repeated")
    parser.add_argument("--list", action="store_true", help="show the names of the cases")
    parser.add_argument("--workers", type=int, default=12, help="cases at the same time")
    parser.add_argument("--verbose", action="store_true", help="show the peak memory, and where an error was found")
    options = parser.parse_args()
    if unknown := set(options.without) - {item.name.split(":")[0] for item in CASES}:
        parser.error(f"no case belongs to {', '.join(sorted(unknown))}")
    chosen = [item for item in CASES if (not options.only or any(text in item.name for text in options.only))
              and item.name.split(":")[0] not in options.without]
    if options.list:
        print("\n".join(item.name for item in chosen))
        return
    if bool(options.server) == bool(options.reference):
        parser.error("name either a server program or a reference")
    known = {}
    for reason, names in differences.get(options.reference, {}).items():
        for name in names:
            affected = [item.name for item in CASES if item.name == name or name.endswith(":") and item.name.startswith(name)]
            assert affected and not known.keys() & affected, f"the list of differences is wrong at {name!r}"
            known |= dict.fromkeys(affected, reason)
    program = references[options.reference]() if options.reference else Program.of(options.server)
    began = time.perf_counter()
    if program.linux or any(item.options.get("linux") for item in chosen):
        # What all cases share is looked up once; the start of the forker can take longer than a server waits.
        linux_address(), windows_address(), forker()
    # The slowest cases first, so that none of them runs alone at the end.
    chosen.sort(key=lambda item: -item.options.get("cost", 0))
    with ThreadPoolExecutor(options.workers) as pool:
        results = list(pool.map(lambda item: attempt(world, program, item, known.get(item.name), options.verbose), chosen))
    left_out = f", without the cases of {', '.join(options.without)}" if options.without else ""
    print(f"{sum(results)}/{len(results)} passed in {time.perf_counter() - began:.0f} s{left_out}")
    sys.exit(0 if results and all(results) else 1)
