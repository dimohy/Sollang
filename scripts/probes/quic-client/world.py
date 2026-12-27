"""The surroundings of one case: the client program under test, and the server that it talks to."""
import contextlib, datetime, functools, hashlib, ipaddress, pathlib, subprocess, tempfile, threading, time
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
import support, scripted
from support import ROOT, pattern


def digest(data):
    """The words of the client for received data."""
    return f"{len(data)} {hashlib.sha256(data).hexdigest()}"


class Addresses(support.Identity):
    """An identity whose certificate names addresses, and the text of another address as if it were a DNS name."""

    def __init__(self):
        self.kind, self.folder = 0, ROOT / "address"
        self.folder.mkdir()
        signer, self.key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
        root = support.certificate("Test root", "Test root", signer, signer, True)
        self.root = self.folder / "root.pem"
        self.root.write_bytes(root.public_bytes(serialization.Encoding.PEM))
        names = [x509.IPAddress(ipaddress.ip_address(text)) for text in ("127.0.0.1", "::1", "2001:db8::a:1")] + [x509.DNSName("127.0.0.2")]
        builder = x509.CertificateBuilder().subject_name(root.subject).issuer_name(root.subject).public_key(self.key.public_key())
        builder = builder.serial_number(x509.random_serial_number()).not_valid_before(root.not_valid_before_utc).not_valid_after(root.not_valid_after_utc)
        self.leaf = builder.add_extension(x509.SubjectAlternativeName(names), False).sign(signer, hashes.SHA256())
        self.chain = [self.leaf.public_bytes(serialization.Encoding.DER)]


ADDRESS_LOCK, addresses = threading.Lock(), functools.cache(Addresses)


def identity(name):
    """One of `support.KINDS`, or `address`."""
    if name != "address":
        return support.identity(name)
    with ADDRESS_LOCK:
        return addresses()


class Client(support.Server):
    """One run of the client program with the lines `steps` as its script."""

    def __init__(self, program, address, root, steps, options):
        self.program, self.folder = program, pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        certificate = x509.load_pem_x509_certificate(root.read_bytes())
        (self.folder / "root.der").write_bytes(certificate.public_bytes(serialization.Encoding.DER))
        (self.folder / "script.txt").write_text("".join(f"{step}\n" for step in steps), newline="\n")
        words = [f"{name}={value}" for name, value in {"host": address[0], "port": address[1], "now": int(time.time()), **options}.items()]
        if program.linux:
            self.process = support.forker().start(program.command, self.folder, words)
        else:
            self.process = subprocess.Popen([*program.command, *words], cwd=self.folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, text=True, errors="replace")
        self.lines, self.errors = support.Lines(self.process.stdout), support.Lines(self.process.stderr)

    def wait(self, *words, timeout=10):
        line = self.lines.wait(lambda line: line.split(" ")[:len(words)] == [str(word) for word in words], timeout)
        assert line, f"the client did not print {' '.join(map(str, words))!r}: {self.report()}"
        return line.split(" ")[len(words):]

    def finish(self, *expected, timeout=30):
        """Checks the end of the program and all of its lines. Those of streams can come in any order."""
        assert self.lines.wait_end(timeout), f"the client did not end: {self.report()}"
        code = self.process.wait(10)
        self.errors.wait_end(10)
        lines, last = self.lines.items, ["done"] if expected[-1:] == ("done",) else [expected[-1]]
        assert sorted(lines) == sorted(expected) and lines[-1:] == last and not self.errors.items, \
            f"exit code {code}, {self.report()}, expected {' | '.join(expected[-6:])}"
        assert code == (0 if last == ["done"] else 1), f"exit code {code}"
        return self.peak()


    def gone(self, timeout=10):
        """Checks that the program has ended in one of the two ways that it knows, and returns its lines."""
        assert self.lines.wait_end(timeout), f"the client did not end: {self.report()}"
        code = self.process.wait(10)
        self.errors.wait_end(10)
        lines = self.lines.items
        assert not self.errors.items and lines and (code, lines[-1].split(" ")[0]) in ((0, "done"), (1, "failed")), f"exit code {code}, {self.report()}"
        return lines


class World:
    """One case. `identity` in the options names the certificate, the others are for the order of the cases."""

    def __init__(self, program, options):
        self.program, self.options = program, options
        self.identity = identity(options.get("identity", "p256"))
        self.clients, self.servers = [], []

    def run(self, action):
        try:
            action(self)
            return max((client.peak() for client in self.clients), default=0)
        except AssertionError as error:
            # What the client says explains many a failure that its server has found.
            said = self.clients[-1].report() if self.clients else ""
            if said not in str(error):
                error.args = (f"{error}; the client: {said}",)
            raise
        finally:
            for item in self.clients + self.servers:
                item.stop() if isinstance(item, support.Server) else item.socket.close()

    @property
    def listen(self):
        """The address of this side that the client program reaches."""
        return support.windows_address() if self.program.linux else "127.0.0.1"

    def scripted(self, **options):
        """A server whose every octet the case chooses."""
        server = scripted.Server(self.identity, options.pop("listen", self.listen), **options)
        self.servers.append(server)
        return server

    def server(self, program, **options):
        server = support.Server(program, self.identity, options)
        self.servers.append(server)
        return server

    @contextlib.contextmanager
    def route(self, server, faults=None):
        """The address under which the client program finds a server, and the relay on the way. There is one for
        faults, and for clients in WSL when the server listens on this side only."""
        if faults is None and (server.program.linux or not self.program.linux):
            yield server.address, None
            return
        with support.Relay(server.address, self.program.linux, **(faults or {})) as relay:
            yield relay.address, relay

    def client(self, address, *steps, root=None, **options):
        """Starts the client program. `root` names another identity whose root it trusts."""
        client = Client(self.program, address, (identity(root) if root else self.identity).root, steps, options)
        self.clients.append(client)
        return client

    def connected(self, server, *steps, **options):
        """A client of a scripted server with a complete handshake."""
        client = self.client(server.address, *steps, **options)
        server.handshake()
        client.wait("connected", 1 if server.version == scripted.V1 else 2)
        return client


def days(count):
    """The option that sets the clock of the client forward."""
    return int((datetime.datetime.now() + datetime.timedelta(days=count)).timestamp())
