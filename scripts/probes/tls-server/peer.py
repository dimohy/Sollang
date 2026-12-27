"""Certificates, ports and the case loop shared by the TLS and HTTPS server runs.

Everything is created in one temporary directory that `run` removes.
"""
import datetime as dt, itertools, os, pathlib, shutil, socket, struct, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
from cryptography import x509
from cryptography.x509 import ocsp
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from cryptography.x509.oid import NameOID

ROOT = pathlib.Path(tempfile.mkdtemp(prefix="tls-server-"))
VALID = (dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), dt.datetime(2036, 1, 1, tzinfo=dt.timezone.utc))
RAW, DER, PEM = serialization.Encoding.Raw, serialization.Encoding.DER, serialization.Encoding.PEM


def certificate(subject, issuer, key, signer, ca, padding=0, extra=()):
    name = lambda text: x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, text)])
    builder = (x509.CertificateBuilder().subject_name(name(subject)).issuer_name(name(issuer))
               .public_key(key.public_key()).serial_number(x509.random_serial_number())
               .not_valid_before(VALID[0]).not_valid_after(VALID[1])
               .add_extension(x509.BasicConstraints(ca, None), True))
    if not ca:
        names = ["peer.test"] + ["%040d.padding.test" % at for at in range(padding)]
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(text) for text in names]), False)
    for value in extra:
        builder = builder.add_extension(value, False)
    return builder.sign(signer, None if isinstance(signer, ed25519.Ed25519PrivateKey) else hashes.SHA256())


def version_one(der):
    """The certificate as X.509 version 1, which has neither a version field nor extensions."""
    def split(data):
        size, start = data[1], 2
        if size & 128:
            start += size & 127
            size = int.from_bytes(data[2:start], "big")
        return data[start:start + size], data[start + size:]
    tbs, rest = split(split(der)[0])
    fields = []
    while tbs:
        after = split(tbs)[1]
        fields.append(tbs[:len(tbs) - len(after)])
        tbs = after
    sequence = lambda data: b"\x30" + (b"\x81" + bytes([len(data)]) if len(data) < 256 else b"\x82" + struct.pack(">H", len(data))) + data
    return sequence(sequence(b"".join(fields[1:7])) + rest)


class Identity:
    """`intermediate` is True for one with the same kind of key, or makes its key."""

    def __init__(self, name, make, kind, intermediate=False, padding=0):
        self.kind, self.folder = kind, ROOT / name
        self.folder.mkdir()
        root, middle, leaf = make(), intermediate() if callable(intermediate) else make(), make()
        ca = certificate("Root " + name, "Root " + name, root, root, True)
        chain = []
        issuer, signer = "Root " + name, root
        if intermediate:
            chain, issuer, signer = [certificate("Middle", "Root " + name, middle, root, True)], "Middle", middle
        chain.insert(0, certificate("peer.test", issuer, leaf, signer, False, padding))
        self.chain = [item.public_bytes(DER) for item in chain]
        self.private, self.authority, self.leaf = leaf, (ca, root), chain[0]
        self.root = self.folder / "root.pem"
        self.root.write_bytes(ca.public_bytes(PEM))
        (self.folder / "root.der").write_bytes(ca.public_bytes(DER))
        self.key = leaf.private_numbers().private_value.to_bytes(32, "big") if kind == 0 else leaf.private_bytes(
            RAW, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        (self.folder / "leaf.pem").write_bytes(chain[0].public_bytes(PEM))
        (self.folder / "key.pem").write_bytes(leaf.private_bytes(PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    def write(self, folder, chain=None, key=None, staple=None):
        """Writes the files from which the probe servers load their identity."""
        (folder / "key.bin").write_bytes(self.key if key is None else key)
        chain = self.chain if chain is None else chain
        (folder / "chain.bin").write_bytes(b"".join(struct.pack("<I", len(item)) + item for item in chain))
        if staple:
            (folder / "staple.bin").write_bytes(staple)

    def other_leaf(self, *extra):
        """Another certificate for the leaf's key, with further extensions."""
        return certificate("peer.test", "Root", self.private, p256(), False, 0, extra).public_bytes(DER)

    def staple(self):
        """The status_request extension of the leaf: a CertificateStatus with an OCSP response."""
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        issuer, signer = self.authority
        response = (ocsp.OCSPResponseBuilder().add_response(
            cert=self.leaf, issuer=issuer, algorithm=hashes.SHA256(), cert_status=ocsp.OCSPCertStatus.GOOD,
            this_update=now - dt.timedelta(hours=1), next_update=now + dt.timedelta(days=3), revocation_time=None, revocation_reason=None)
            .responder_id(ocsp.OCSPResponderEncoding.HASH, issuer).sign(signer, hashes.SHA256()).public_bytes(DER))
        return b"\1" + len(response).to_bytes(3, "big") + response


p256 = lambda: ec.generate_private_key(ec.SECP256R1())


PORTS = itertools.count(21000 + os.getpid() % 7000)
HELD = []


def free_port():
    """A port below the ranges that outgoing connections take. Its number stays
    taken on 127.0.0.2 until the suite ends, so that suites can run side by side."""
    while True:
        port, held = next(PORTS), socket.socket()
        try:
            held.bind(("127.0.0.2", port))
            with socket.socket() as trial:
                trial.bind(("127.0.0.1", port))
        except OSError:
            held.close()
            continue
        HELD.append(held)
        return port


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


# The probe server that the running case started, for its output after an exception.
CURRENT = threading.local()


def guarded(case):
    began = time.monotonic()
    CURRENT.server = None
    try:
        label, ok, detail = case()
    except Exception as error:
        names = dict(zip(case.__code__.co_freevars, (cell.cell_contents for cell in case.__closure__ or ())))
        label, ok = f"{names.get('label', 'case')} raised", False
        detail = f"{type(error).__name__} {error} line {error.__traceback__.tb_next.tb_lineno}"
        if CURRENT.server:
            detail += f" {CURRENT.server.finish()}"
    if not ok or os.environ.get("VERBOSE"):
        # One write per line, because the cases finish on many threads.
        sys.stdout.write(f"{'PASS' if ok else 'FAIL'} {label} {time.monotonic() - began:.1f}s {'' if ok else detail}\n")
        sys.stdout.flush()
    return ok


def run(cases, workers=24):
    """Runs all cases, which return (label, passed, detail), and exits."""
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(guarded, cases))
    shutil.rmtree(ROOT, ignore_errors=True)
    print(f"{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)
