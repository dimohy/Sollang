"""A small TLS 1.3 server for tests. It can break the protocol, and it records what the client sent."""
import hashlib, hmac, os, socket, struct, threading
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, x25519
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def exactly(stream, count):
    data = bytearray()
    while len(data) < count:
        part = stream.recv(min(65536, count - len(data)))
        if not part:
            raise EOFError(len(data))
        data += part
    return bytes(data)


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
RETRY = bytes.fromhex("cf21ad74e59a6111be1d8c021e65b891c2a211167abb8c5e079e09e2c8a8339c")
# How a TLS 1.3 server ends its random value in a hello of TLS 1.2 or of an older version.
DOWNGRADED = [b"r" * 24 + bytes.fromhex("444f574e475244") + last for last in (b"\1", b"\0")]


def server_hello(session, share, version=b"\3\4", legacy=b"\3\3", compression=b"\0", extra=(), random=None, block=True):
    items = ([(43, version)] if version else []) + [(51, share)] + list(extra)
    extensions = b"".join(struct.pack(">HH", kind, len(data)) + data for kind, data in items)
    return message(2, legacy + (random or os.urandom(32)) + bytes([len(session)]) + session + b"\x13\x01" + compression
                   + (struct.pack(">H", len(extensions)) + extensions if block else b""))


class Scripted(threading.Thread):
    """A TLS_AES_128_GCM_SHA256 and X25519 server with an ECDSA certificate.

    `hello` may replace the ServerHello, and `noise`, which may be a function of
    the peer, precedes the encrypted flight. `split` is the size of the records
    with the hello and the flight, `between` separates them, and `version` is
    the one of later records.
    `eager(peer)` returns records with application keys that follow the flight at
    once. `serve(peer)` runs after the handshake; `seen` collects (content type,
    content) of every client record. `folder` holds leaf.pem and key.pem."""

    def __init__(self, folder, serve, hello=None, noise=b"", split=16384, version=b"\3\3", legacy=b"\3\3", between=b"", eager=None):
        super().__init__(daemon=True)
        self.folder, self.serve, self.hello, self.noise, self.eager = folder, serve, hello, noise, eager
        self.split, self.version, self.legacy, self.between = split, version, legacy, between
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
        answer = server_hello(session, struct.pack(">HH", 29, 32) + share, legacy=self.legacy)
        if self.hello:
            self.raw.sendall(self.hello(session))
            self.after()
            self.serve = lambda _: None
            return
        self.raw.sendall(self.between.join(plain(22, part) for part in self.parts(answer)))
        digest = lambda data: hashlib.sha256(data).digest()
        transcript = first + answer
        shared = private.exchange(x25519.X25519PublicKey.from_public_bytes(first[shares:shares + 32]))
        early = extract(bytes(32), bytes(32))
        secret = extract(expand(early, b"derived", digest(b""), 32), shared)
        self.reader = Keys(expand(secret, b"c hs traffic", digest(transcript), 32))
        self.writer = Keys(expand(secret, b"s hs traffic", digest(transcript), 32))
        pem = x509.load_pem_x509_certificate((self.folder / "leaf.pem").read_bytes())
        der = pem.public_bytes(serialization.Encoding.DER)
        key = serialization.load_pem_private_key((self.folder / "key.pem").read_bytes(), None)
        entry = len(der).to_bytes(3, "big") + der + b"\0\0"
        flight = message(8, b"\x00\x0f\x00\x10\x00\x0b\x00\x09\x08http/1.1") + message(11, b"\0" + len(entry).to_bytes(3, "big") + entry)
        signed = b" " * 64 + b"TLS 1.3, server CertificateVerify\0" + digest(transcript + flight)
        signature = key.sign(signed, ec.ECDSA(hashes.SHA256()))
        flight += message(15, b"\x04\x03" + struct.pack(">H", len(signature)) + signature)
        flight += message(20, hmac.new(expand(self.writer.secret, b"finished", b"", 32), digest(transcript + flight), hashlib.sha256).digest())
        noise = self.noise(self) if callable(self.noise) else self.noise
        sent = noise + self.between.join(self.seal(22, part) for part in self.parts(flight))
        transcript += flight
        master = extract(expand(secret, b"derived", digest(b""), 32), bytes(32))
        self.writer = Keys(expand(master, b"s ap traffic", digest(transcript), 32))
        # Sent at once: what a refusing client leaves unread would reset the connection.
        self.raw.sendall(sent + (self.eager(self) if self.eager else b""))
        if self.serve is None:
            self.serve = lambda _: None
            self.after()
            return
        while True:
            header, body = self.record()
            if header[0] == 23:
                break
        kind, finished = self.open(header, body)
        assert kind == 22 and finished[0] == 20
        self.reader = Keys(expand(master, b"c ap traffic", digest(transcript), 32))

    def parts(self, data):
        return [data[at:at + self.split] for at in range(0, len(data), self.split)]

    def seal(self, kind, content):
        header = b"\x17" + self.version + struct.pack(">H", len(content) + 17)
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
