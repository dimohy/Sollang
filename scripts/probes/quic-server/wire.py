"""A QUIC client in which every octet can be chosen, for tests only.

By default it follows RFC 9000 and RFC 9001: `Client(address).handshake()` gives an authenticated
connection whose streams can be used. Every step can also be done wrong on purpose: the ClientHello,
the transport parameters, headers, packet numbers, frames, acknowledgements and key updates. It
shares no code with another QUIC implementation, so a server is not measured against its own errors.

Limits: versions 1 and 2, TLS_AES_128_GCM_SHA256, key exchange with X25519 and P-256, no congestion
control, no 0-RTT and no resumption. It is meant for a few packets, not for bulk data.
"""
import hmac, hashlib, os, socket, struct, time
from collections import namedtuple
from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, x25519
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

V1, V2 = 0x00000001, 0x6B3343CF
INITIAL, HANDSHAKE, APPLICATION = 0, 1, 2
SALTS = {V1: bytes.fromhex("38762cf7f55934b34d179ae6a4c80cadccbb7f0a"),
         V2: bytes.fromhex("0dede3def700a6db819381be6e269dcbf9bd2ed9")}
LABELS = {V1: b"quic ", V2: b"quicv2 "}
# Long header types by version: Initial, 0-RTT, Handshake, Retry.
TYPES = {V1: (0, 1, 2, 3), V2: (1, 2, 3, 0)}
RETRY = {V1: ("be0c690b9f66575a1d766b54e368c84e", "461599d35d632bf2239825bb"),
         V2: ("8fb4b01b56ac48e260fbcbcead7ccc92", "d86969bc2d7c6d9990efb04a")}

X25519, P256 = 0x001D, 0x0017
SERVER_NAME, GROUPS, SIGNATURES, ALPN, VERSIONS, COOKIE, KEY_SHARE, PARAMETERS = 0, 10, 13, 16, 43, 44, 51, 57
RETRY_RANDOM = bytes.fromhex("cf21ad74e59a6111be1d8c021e65b891c2a211167abb8c5e079e09e2c8a8339c")

# Names of the transport parameters that the tests change (RFC 9000 18.2, RFC 9368 3).
ORIGINAL_ID, IDLE, RESET_TOKEN, PAYLOAD_SIZE, MAX_DATA, DATA_LOCAL, DATA_REMOTE, DATA_UNI, STREAMS_BIDI, STREAMS_UNI, \
    ACK_EXPONENT, ACK_DELAY, NO_MIGRATION, PREFERRED, ID_LIMIT, SOURCE_ID, RETRY_ID, VERSION_INFO = *range(17), 0x11


def number(value, size=0):
    """Encodes a variable-length integer, in `size` octets when that is given."""
    for power in range(4):
        length = 1 << power
        if value < 1 << 8 * length - 2 and size in (0, length):
            return (value | power << 8 * length - 2).to_bytes(length, "big")
    raise ValueError(value)


class Reader:
    """Reads values from octets; running over the end is an IndexError."""

    def __init__(self, data):
        self.data, self.at = bytes(data), 0

    def left(self):
        return len(self.data) - self.at

    def take(self, count):
        if count > self.left():
            raise IndexError(count)
        self.at += count
        return self.data[self.at - count:self.at]

    def integer(self, size):
        return int.from_bytes(self.take(size), "big")

    def number(self):
        size = 1 << (self.data[self.at] >> 6)
        return self.integer(size) & (1 << 8 * size - 2) - 1

    def opaque(self, size):
        return self.take(self.integer(size))


def opaque(size, data):
    return len(data).to_bytes(size, "big") + data


# Frames. Each function returns the octets of one frame.
PADDING, PING, HANDSHAKE_DONE = b"\0", b"\x01", b"\x1e"


def ack(largest, first=0, ranges=(), delay=0, counts=None):
    head = number(2 if counts is None else 3) + number(largest) + number(delay) + number(len(ranges)) + number(first)
    return head + b"".join(number(gap) + number(size) for gap, size in ranges) + b"".join(map(number, counts or ()))


def reset(identifier, code, size):
    return b"\x04" + number(identifier) + number(code) + number(size)


def stop(identifier, code):
    return b"\x05" + number(identifier) + number(code)


def crypto(offset, data):
    return b"\x06" + number(offset) + number(len(data)) + data


def new_token(token):
    return b"\x07" + number(len(token)) + token


def stream(identifier, data=b"", offset=0, fin=False):
    return bytes([0x0E | fin]) + number(identifier) + number(offset) + number(len(data)) + data


def max_data(value):
    return b"\x10" + number(value)


def max_stream_data(identifier, value):
    return b"\x11" + number(identifier) + number(value)


def max_streams(value, bidirectional=True):
    return (b"\x12" if bidirectional else b"\x13") + number(value)


def data_blocked(value):
    return b"\x14" + number(value)


def stream_data_blocked(identifier, value):
    return b"\x15" + number(identifier) + number(value)


def streams_blocked(value, bidirectional=True):
    return (b"\x16" if bidirectional else b"\x17") + number(value)


def new_id(sequence, identifier, retire=0, token=None):
    return b"\x18" + number(sequence) + number(retire) + opaque(1, identifier) + (token or os.urandom(16))


def retire_id(sequence):
    return b"\x19" + number(sequence)


def challenge(data):
    return b"\x1a" + data


def response(data):
    return b"\x1b" + data


def close(code, reason=b"", frame=0, application=False):
    return (b"\x1d" if application else b"\x1c") + number(code) + (b"" if application else number(frame)) \
        + number(len(reason)) + reason


# Frames that a client acknowledges but never repeats, and those that need no acknowledgement.
SILENT = {0x00, 0x02, 0x03, 0x1C, 0x1D}


class Frame:
    """One received frame: its type without flags, its space and packet number, and its fields."""

    def __init__(self, kind, **fields):
        self.kind = kind
        self.__dict__.update(fields)

    def __repr__(self):
        return "Frame(%s)" % ", ".join(f"{name}={value!r}" for name, value in self.__dict__.items())


def frames(payload):
    """Splits a payload into frames; a run of PADDING is left out."""
    reader = Reader(payload)
    while reader.left():
        kind = reader.number()
        if kind == 0x00:
            continue
        if kind in (0x01, 0x1E):
            yield Frame(kind)
        elif kind in (0x02, 0x03):
            largest, delay, count, first = (reader.number() for _ in range(4))
            ranges = [(largest - first, largest)]
            for _ in range(count):
                gap, size = reader.number(), reader.number()
                top = ranges[-1][0] - gap - 2
                ranges.append((top - size, top))
            assert ranges[-1][0] >= 0, "the server acknowledged a negative packet number"
            yield Frame(0x02, ranges=ranges, delay=delay, counts=[reader.number() for _ in range(3)] if kind == 3 else None)
        elif kind == 0x04:
            yield Frame(kind, stream=reader.number(), code=reader.number(), size=reader.number())
        elif kind == 0x05:
            yield Frame(kind, stream=reader.number(), code=reader.number())
        elif kind == 0x06:
            yield Frame(kind, offset=reader.number(), data=reader.take(reader.number()))
        elif kind == 0x07:
            yield Frame(kind, token=reader.take(reader.number()))
        elif 0x08 <= kind <= 0x0F:
            identifier = reader.number()
            offset = reader.number() if kind & 4 else 0
            yield Frame(0x08, stream=identifier, offset=offset, fin=bool(kind & 1),
                        data=reader.take(reader.number() if kind & 2 else reader.left()))
        elif kind in (0x10, 0x12, 0x13, 0x14, 0x16, 0x17, 0x19):
            yield Frame(kind, value=reader.number())
        elif kind in (0x11, 0x15):
            yield Frame(kind, stream=reader.number(), value=reader.number())
        elif kind == 0x18:
            yield Frame(kind, sequence=reader.number(), retire=reader.number(), identifier=reader.opaque(1), token=reader.take(16))
        elif kind in (0x1A, 0x1B):
            yield Frame(kind, data=reader.take(8))
        elif kind in (0x1C, 0x1D):
            code = reader.number()
            yield Frame(kind, code=code, frame=reader.number() if kind == 0x1C else 0, reason=reader.take(reader.number()))
        else:
            raise AssertionError(f"the server sent a frame of the unknown type {kind:#x}")


def extract(salt, secret):
    return hmac.digest(salt, secret, "sha256")


def expand(secret, label, context=b"", length=32):
    """HKDF-Expand-Label of TLS 1.3 with SHA-256."""
    info = struct.pack(">H", length) + opaque(1, b"tls13 " + label) + opaque(1, context)
    block = output = b""
    while len(output) < length:
        block = hmac.digest(secret, block + info + bytes([len(output) // 32 + 1]), "sha256")
        output += block
    return output[:length]


class Keys:
    """Packet protection of one direction and one encryption level (RFC 9001 5)."""

    def __init__(self, secret, version, header=None):
        label = LABELS[version]
        self.secret, self.version = secret, version
        self.iv = int.from_bytes(expand(secret, label + b"iv", length=12), "big")
        self.aead = AESGCM(expand(secret, label + b"key", length=16))
        self.header = header or Cipher(algorithms.AES(expand(secret, label + b"hp", length=16)), modes.ECB()).encryptor()

    def next(self):
        """The keys after a key update; header protection stays the same."""
        return Keys(expand(self.secret, LABELS[self.version] + b"ku"), self.version, self.header)

    def seal(self, header, size, packet_number, payload):
        """Protects a packet whose header ends with the packet number in `size` octets."""
        nonce = (self.iv ^ packet_number).to_bytes(12, "big")
        packet = bytearray(header + self.aead.encrypt(nonce, payload, header))
        start = len(header) - size
        mask = self.header.update(bytes(packet[start + 4:start + 20]))
        packet[0] ^= mask[0] & (0x0F if packet[0] & 0x80 else 0x1F)
        for at in range(size):
            packet[start + at] ^= mask[1 + at]
        return bytes(packet)

    def open(self, packet, start, expected):
        """Returns (first octet, packet number, payload), or None when the packet is not authentic."""
        if len(packet) < start + 20:
            return None
        mask = self.header.update(packet[start + 4:start + 20])
        first = packet[0] ^ mask[0] & (0x0F if packet[0] & 0x80 else 0x1F)
        size = (first & 3) + 1
        plain = bytes(a ^ b for a, b in zip(packet[start:start + size], mask[1:]))
        # RFC 9000 A.3: the value closest to the expected number.
        window = 1 << 8 * size
        candidate = expected & ~(window - 1) | int.from_bytes(plain, "big")
        if candidate <= expected - window // 2 and candidate < (1 << 62) - window:
            candidate += window
        elif candidate > expected + window // 2 and candidate >= window:
            candidate -= window
        try:
            nonce = (self.iv ^ candidate).to_bytes(12, "big")
            payload = self.aead.decrypt(nonce, packet[start + size:], bytes([first]) + packet[1:start] + plain)
        except InvalidTag:
            return None
        return first, candidate, payload


def initial_keys(version, identifier):
    secret = extract(SALTS[version], identifier)
    return Keys(expand(secret, b"client in"), version), Keys(expand(secret, b"server in"), version)


def retry_tag(version, original, packet):
    key, nonce = map(bytes.fromhex, RETRY[version])
    return AESGCM(key).encrypt(nonce, b"", opaque(1, original) + packet)


def parameters(values):
    """Encodes transport parameters. A value is an integer or octets; None leaves the parameter out."""
    output = b""
    for identifier, value in values.items():
        if value is not None:
            value = number(value) if isinstance(value, int) else value
            output += number(identifier) + number(len(value)) + value
    return output


def read_parameters(data):
    reader, values = Reader(data), {}
    while reader.left():
        identifier, value = reader.number(), reader.take(reader.number())
        assert identifier not in values, f"the server sent transport parameter {identifier:#x} twice"
        values[identifier] = value
    return values


class Hello:
    """A ClientHello whose fields can be changed before it is encoded."""

    def __init__(self, extensions, suites):
        self.version, self.random, self.session, self.compression = 0x0303, os.urandom(32), b"", b"\0"
        self.suites, self.extensions = list(suites), list(extensions)

    def set(self, kind, data):
        """Replaces an extension in its place, or appends it."""
        for at, (known, _) in enumerate(self.extensions):
            if known == kind:
                self.extensions[at] = (kind, data)
                return
        self.extensions.append((kind, data))

    def remove(self, kind):
        self.extensions = [item for item in self.extensions if item[0] != kind]

    def body(self):
        suites = b"".join(struct.pack(">H", suite) for suite in self.suites)
        extensions = b"".join(struct.pack(">H", kind) + opaque(2, data) for kind, data in self.extensions)
        return struct.pack(">H", self.version) + self.random + opaque(1, self.session) + opaque(2, suites) \
            + opaque(1, self.compression) + opaque(2, extensions)


def message(kind, body):
    return bytes([kind]) + opaque(3, body)


def key_shares(shares):
    return opaque(2, b"".join(struct.pack(">H", group) + opaque(2, public) for group, public in shares))


# P-384, X448, ffdhe2048 and X25519MLKEM768: groups that this client only offers, and the sizes of their shares.
P384, X448, FFDHE, HYBRID = 0x0018, 0x001E, 0x0100, 0x11EC
SHARES = {P384: 97, X448: 56, FFDHE: 256, HYBRID: 1216}


class Exchange:
    """An ephemeral key for one named group. A group without support here gets a share of random octets."""

    def __init__(self, group):
        self.group = group
        if group == X25519:
            self.private = x25519.X25519PrivateKey.generate()
            self.public = self.private.public_key().public_bytes_raw()
        elif group == P256:
            self.private = ec.generate_private_key(ec.SECP256R1())
            self.public = self.private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        else:
            self.public = os.urandom(SHARES[group])

    def shared(self, peer):
        if self.group == X25519:
            return self.private.exchange(x25519.X25519PublicKey.from_public_bytes(peer))
        return self.private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), peer))


# `level` is the space of the packet that carried the close; a stateless reset has the kind "reset".
Close = namedtuple("Close", "kind code frame reason level")


class Failure(Exception):
    """A stream or connection ended in another way than the caller expected."""


class Incoming:
    """The server's side of one stream or CRYPTO sequence."""

    def __init__(self):
        self.data, self.parts, self.size, self.reset, self.stopped = bytearray(), {}, None, None, None

    def add(self, offset, data, fin=False):
        end = offset + len(data)
        if fin:
            assert self.size in (None, end), "the server changed the final size of a stream"
            self.size = end
        assert self.size is None or end <= self.size, "the server sent data beyond the final size"
        if end > len(self.data) and len(data) > len(self.parts.get(offset, b"")):
            self.parts[offset] = data
        while self.parts:
            start = min(self.parts)
            if start > len(self.data):
                return
            part = self.parts.pop(start)
            self.data += part[len(self.data) - start:]

    def complete(self):
        return self.size is not None and len(self.data) == self.size


class Space:
    """Packet numbers and CRYPTO data of one packet number space."""

    def __init__(self):
        self.next, self.largest, self.received, self.due = 0, -1, [], False
        self.waiting, self.acknowledged = {}, set()
        self.written, self.crypto, self.messages = 0, Incoming(), 0

    def add(self, received):
        """Records a packet number; returns False for a duplicate. Ranges are kept in ascending order."""
        self.largest = max(self.largest, received)
        for at in range(len(self.received) - 1, -1, -1):
            low, high = self.received[at]
            if low <= received <= high:
                return False
            if received == high + 1:
                self.received[at] = (low, received)
                if at + 1 < len(self.received) and self.received[at + 1][0] == received + 1:
                    self.received[at] = (low, self.received.pop(at + 1)[1])
                return True
            if received > high:
                if at + 1 < len(self.received) and self.received[at + 1][0] == received + 1:
                    self.received[at + 1] = (received, self.received[at + 1][1])
                else:
                    self.received.insert(at + 1, (received, received))
                return True
        if self.received and self.received[0][0] == received + 1:
            self.received[0] = (received, self.received[0][1])
        else:
            self.received.insert(0, (received, received))
        return True

    def ack(self):
        ranges = self.received[:-33:-1]
        gaps = [(ranges[at][0] - high - 2, high - low) for at, (low, high) in enumerate(ranges[1:])]
        return ack(ranges[0][1], ranges[0][1] - ranges[0][0], gaps)


class Client:
    """One connection. All waiting is done by `poll`, `wait` and the functions that are built on them."""

    def __init__(self, address, alpn=("echo",), version=V1, source=None, destination=None, groups=(X25519, P256),
                 shares=(X25519,), suites=(0x1301,), change=None, edit=None, again=None, chain=None, name="peer.test"):
        """`change` overrides transport parameters, `edit` changes the Hello before it is encoded, `again` the
        one after a HelloRetryRequest, and `chain` holds the certificates that the server must present."""
        self.address, self.version, self.original_version = address, version, version
        self.source = os.urandom(8) if source is None else source
        self.destination = self.original = os.urandom(8) if destination is None else destination
        self.token, self.retried, self.chain, self.alpn, self.again = b"", None, chain, alpn, again
        # Every connection ID under which the server may send to this client, and the one that it used last.
        self.sources, self.used = {self.source}, self.source
        self.spaces = [Space(), Space(), Space()]
        self.write = [None, None, None]
        self.read = [None, None, None]
        self.write[INITIAL], self.read[INITIAL] = initial_keys(version, self.destination)
        self.previous = self.following = None
        self.write_phase = self.read_phase = self.updates = 0
        self.closes, self.versions, self.frames, self.sizes, self.early = [], [], [], [], []
        self.streams, self.offsets, self.opened = {}, {}, [0, 0]
        # The server's limits by frame type; those of single streams under (0x11, stream).
        self.credit = {}
        self.identifiers, self.tokens, self.peer = {}, set(), {}
        self.established = self.confirmed = False
        self.answering = self.acknowledging = self.finishing = True
        self.secrets, self.transcript, self.presented = {}, hashlib.sha256(), []
        self.exchanges = {group: Exchange(group) for group in shares}
        self.groups, self.group, self.repeated = groups, None, False
        self.values = {IDLE: 30_000, PAYLOAD_SIZE: 1472, MAX_DATA: 1 << 30, DATA_LOCAL: 1 << 29, DATA_REMOTE: 1 << 29,
                       DATA_UNI: 1 << 29, STREAMS_BIDI: 100, STREAMS_UNI: 100, ID_LIMIT: 4, SOURCE_ID: self.source, **(change or {})}
        self.offer = Hello(self.extensions(name), suites)
        if edit:
            edit(self.offer)
        self.hello = message(1, self.offer.body())
        self.socket = self.connect()

    def connect(self):
        plain = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        plain.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
        plain.connect(self.address)
        return plain

    def extensions(self, name):
        signatures = (0x0403, 0x0807, 0x0804, 0x0401)
        protocols = b"".join(opaque(1, item.encode()) for item in self.alpn)
        return [(SERVER_NAME, opaque(2, b"\0" + opaque(2, name.encode()))),
                (GROUPS, opaque(2, b"".join(struct.pack(">H", group) for group in self.groups))),
                (SIGNATURES, opaque(2, b"".join(struct.pack(">H", item) for item in signatures))),
                (ALPN, opaque(2, protocols)), (VERSIONS, b"\x02\x03\x04"),
                (KEY_SHARE, key_shares((group, item.public) for group, item in self.exchanges.items())),
                (PARAMETERS, parameters(self.values))]

    # Sending

    def packet(self, space, payload=b"", packet_number=None, number_size=2, pad=0, reserved=0, phase=None, keys=None,
               destination=None, source=None, token=None, version=None, kind=None, length=None, fixed=True):
        """Returns one protected packet. `pad` is the size that PADDING frames fill it up to, `kind` is an
        index of TYPES for another long header type and `length` a false value of the Length field."""
        state = self.spaces[space]
        if packet_number is None:
            packet_number = state.next
        state.next = max(state.next, packet_number + 1)
        destination = self.destination if destination is None else destination
        first = (0x40 if fixed else 0) | number_size - 1
        if space == APPLICATION and kind is None:
            phase = self.write_phase & 1 if phase is None else phase
            head = bytes([first | reserved << 3 | phase << 2]) + destination
            overhead = len(head) + number_size + 16
        else:
            version = self.version if version is None else version
            kind = (0, 2, 1)[space] if kind is None else kind
            head = bytes([0x80 | first | TYPES.get(version, TYPES[V1])[kind] << 4 | reserved << 2]) + struct.pack(">I", version) \
                + opaque(1, destination) + opaque(1, self.source if source is None else source)
            if kind == 0:
                token = self.token if token is None else token
                head += number(len(token)) + token
            overhead = len(head) + 2 + number_size + 16
        payload += bytes(max(0, pad - overhead - len(payload)))
        if head[0] & 0x80:
            head += number(number_size + len(payload) + 16 if length is None else length, 2)
        head += (packet_number & (1 << 8 * number_size) - 1).to_bytes(number_size, "big")
        return (keys or self.write[space]).seal(head, number_size, packet_number, payload)

    def transmit(self, *packets):
        """Sends one datagram. Errors of earlier datagrams, which Windows reports here, do not matter."""
        try:
            self.socket.send(b"".join(packets))
        except OSError:
            pass

    def send(self, space, *content, repeat=True, pause=0.25, **header):
        """Sends frames in one packet and, if `repeat` is set, again until they are acknowledged. The pause before
        that doubles each time, because a slow server would otherwise drown in repetitions."""
        payload = b"".join(content)
        if space == INITIAL:
            header.setdefault("pad", 1200)
        elif len(payload) < 3:
            payload += PADDING * 3
        header.setdefault("packet_number", self.spaces[space].next)
        packet = self.packet(space, payload, **header)
        if repeat:
            self.spaces[space].waiting[header["packet_number"]] = (time.monotonic() + pause, pause, payload)
        self.transmit(packet)

    def send_crypto(self, space, data, packets=None, before=b"", **header):
        """Appends to the CRYPTO sequence. `packets` lists for each packet the parts (start, end) of the data,
        `before` holds frames that go first in each packet."""
        base = self.spaces[space].written
        self.spaces[space].written += len(data)
        for parts in packets or [[(at, at + 1000)] for at in range(0, len(data), 1000)]:
            self.send(space, before, *(crypto(base + start, data[start:end]) for start, end in parts), **header)

    def send_hello(self, packets=None, before=b"", **header):
        self.transcript.update(self.hello)
        self.send_crypto(INITIAL, self.hello, packets, before, **header)

    def write_stream(self, identifier, data=b"", fin=False):
        """Appends to a stream without looking at the server's limits."""
        start = self.offsets.get(identifier, 0)
        for at in range(0, max(len(data), 1), 1100):
            part = data[at:at + 1100]
            self.send(APPLICATION, stream(identifier, part, start + at, fin and at + 1100 >= len(data)))
        self.offsets[identifier] = start + len(data)

    def open_stream(self, bidirectional=True):
        identifier = self.opened[not bidirectional] * 4 + (0 if bidirectional else 2)
        self.opened[not bidirectional] += 1
        return identifier

    def repeat(self, everything=False):
        """Sends the content of packets again that were not acknowledged in time."""
        now = time.monotonic()
        for space, state in enumerate(self.spaces):
            if self.write[space]:
                old = [key for key, (due, _, _) in state.waiting.items() if everything or now >= due][:32]
                for _, pause, payload in [state.waiting.pop(key) for key in old]:
                    self.send(space, payload, pause=min(2 * pause, 2))

    # Receiving

    def poll(self, timeout=0.2):
        """Handles one datagram; returns False when none arrived in time."""
        try:
            self.socket.settimeout(max(timeout, 0.001))
            datagram = self.socket.recv(65536)
        except OSError:
            return False
        self.sizes.append(len(datagram))
        self.handle(datagram)
        if self.acknowledging and not self.closes:
            for space, state in enumerate(self.spaces):
                if state.due and self.write[space]:
                    self.send(space, state.ack(), repeat=False)
                    state.due = False
        return True

    def wait(self, condition, timeout=5.0):
        """Handles datagrams until the condition holds, the time is over or a closed connection is silent;
        returns the last value of the condition."""
        end = time.monotonic() + timeout
        while not (value := condition()) and (left := end - time.monotonic()) > 0:
            if not self.poll(min(0.1, left)) and self.closes:
                return condition()
            self.repeat()
        return value

    def rest(self, seconds):
        """Handles datagrams for a while; returns the sizes of those that arrived."""
        before, end = len(self.sizes), time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.poll(left)
        return self.sizes[before:]

    def handle(self, datagram):
        keys, at = self.read[HANDSHAKE:], 0
        while at < len(datagram):
            packet = datagram[at:]
            at += self.handle_long(packet) if packet[0] & 0x80 else self.handle_short(packet)
        if self.early and self.read[HANDSHAKE:] != keys:
            early, self.early = self.early, []
            for packet in early:
                self.handle(packet)

    def handle_long(self, packet):
        """Handles the first packet of the octets and returns its size."""
        reader = Reader(packet)
        first, version = reader.integer(1), reader.integer(4)
        destination, source = reader.opaque(1), reader.opaque(1)
        if version == 0:
            assert (destination, source) == (self.source, self.original), "connection IDs of the version negotiation packet"
            assert reader.left() % 4 == 0, "length of the version negotiation packet"
            self.versions.append([reader.integer(4) for _ in range(reader.left() // 4)])
            return len(packet)
        assert version in TYPES, f"the server used version {version:#x}"
        assert destination in self.sources, "the server used another destination connection ID"
        kind = TYPES[version].index(first >> 4 & 3)
        if kind == 3:
            self.handle_retry(packet, version, source)
            return len(packet)
        if kind == 0:
            assert not reader.opaque(1), "the server's Initial packet has a token"
        length = reader.number()
        end = reader.at + length
        assert end <= len(packet), "the server's packet is longer than its datagram"
        space = {0: INITIAL, 2: HANDSHAKE}[kind]
        if version != self.version and space == INITIAL:
            self.switch(version)
        if not self.read[space]:
            if not self.established:
                self.early.append(packet[:end])
            return end
        opened = self.read[space].open(packet[:end], reader.at, self.spaces[space].largest + 1)
        if opened:
            if not self.spaces[space].received and space == INITIAL:
                self.destination, self.identifiers[0] = source, source
            assert source == self.identifiers[0], "the server changed its connection ID during the handshake"
            self.handle_payload(space, opened, 0x0C)
        return end

    def switch(self, version):
        """The server chose another version (RFC 9368 2.3); its Initial keys use the same connection ID."""
        self.version = version
        self.write[INITIAL], self.read[INITIAL] = initial_keys(version, self.retried or self.original)

    def handle_retry(self, packet, version, source):
        assert version == self.original_version, "the Retry packet has another version"
        if self.retried is not None or self.spaces[INITIAL].received:
            return  # RFC 9000 17.2.5.2: the server may send one for each datagram without a token.
        assert packet[-16:] == retry_tag(version, self.original, packet[:-16]), "integrity tag of the Retry packet"
        assert source != self.original, "the Retry packet repeats the client's connection ID"
        head = 7 + len(self.source) + len(source)
        self.token, self.destination, self.retried = packet[head:-16], source, source
        assert self.token, "the Retry packet has no token"
        self.write[INITIAL], self.read[INITIAL] = initial_keys(version, source)
        self.repeat(True)

    def handle_short(self, packet):
        start = 1 + len(self.source)
        state = self.spaces[APPLICATION]
        opened = None
        if not self.read[APPLICATION]:
            self.early.append(packet)
        elif packet[1:start] in self.sources:
            opened = self.read[APPLICATION].open(packet, start, state.largest + 1)
            if not opened:
                opened = self.following.open(packet, start, state.largest + 1)
                if opened:
                    self.follow_update()
            if not opened and self.previous:
                opened = self.previous.open(packet, start, state.largest + 1)
        if opened:
            self.used = packet[1:start]
            self.handle_payload(APPLICATION, opened, 0x18)
        elif packet[-16:] in self.tokens:
            self.closes.append(Close("reset", 0, 0, b"", APPLICATION))
        return len(packet)

    def handle_payload(self, space, opened, reserved):
        first, packet_number, payload = opened
        state = self.spaces[space]
        assert not first & reserved, "the server set reserved bits"
        assert payload, "the server sent a packet without frames"
        if not state.add(packet_number):
            state.due = True
            return
        eliciting = False
        for frame in frames(payload):
            frame.space, frame.packet = space, packet_number
            eliciting = eliciting or frame.kind not in SILENT
            state.due = state.due or eliciting
            self.handle_frame(space, frame)
        # RFC 9000 14.1. `sizes` ends with the datagram that carried this packet.
        assert space != INITIAL or not eliciting or self.sizes[-1] >= 1200, "a small datagram with an Initial packet"

    def handle_frame(self, space, frame):
        state = self.spaces[space]
        if frame.kind == 0x02:
            for low, high in frame.ranges:
                assert high < state.next, "the server acknowledged a packet that was not sent"
                for key in [key for key in state.waiting if low <= key <= high]:
                    del state.waiting[key]
                state.acknowledged.update(range(max(low, high - 100_000), high + 1))
        elif frame.kind == 0x06:
            state.crypto.add(frame.offset, frame.data)
            self.handle_messages(space)
        elif frame.kind == 0x08:
            self.incoming(frame.stream).add(frame.offset, frame.data, frame.fin)
            frame.data = len(frame.data)
        elif frame.kind == 0x04:
            self.incoming(frame.stream).reset = frame.code
        elif frame.kind == 0x05:
            self.incoming(frame.stream).stopped = frame.code
        elif frame.kind in (0x10, 0x11, 0x12, 0x13):
            key = (0x11, frame.stream) if frame.kind == 0x11 else frame.kind
            self.credit[key] = max(self.credit.get(key, 0), frame.value)
        elif frame.kind == 0x18:
            assert self.identifiers.setdefault(frame.sequence, frame.identifier) == frame.identifier, "a connection ID changed"
            self.tokens.add(frame.token)
        elif frame.kind == 0x1A and self.answering:
            self.send(space, response(frame.data), repeat=False, pad=1200)
        elif frame.kind in (0x1C, 0x1D):
            self.closes.append(Close("transport" if frame.kind == 0x1C else "application", frame.code, frame.frame, frame.reason, space))
        elif frame.kind == 0x1E:
            self.confirmed = True
            self.write[HANDSHAKE] = self.read[HANDSHAKE] = None
        self.frames.append(frame)

    def incoming(self, identifier):
        return self.streams.setdefault(identifier, Incoming())

    # TLS

    def handle_messages(self, space):
        state = self.spaces[space]
        while len(state.crypto.data) >= state.messages + 4:
            size = int.from_bytes(state.crypto.data[state.messages + 1:state.messages + 4], "big")
            end = state.messages + 4 + size
            if len(state.crypto.data) < end:
                return
            whole = bytes(state.crypto.data[state.messages:end])
            state.messages = end
            self.handle_message(space, whole[0], whole)

    def handle_message(self, space, kind, whole):
        reader = Reader(whole[4:])
        assert (space, kind) in ((INITIAL, 2), (HANDSHAKE, 8), (HANDSHAKE, 11), (HANDSHAKE, 15), (HANDSHAKE, 20), (APPLICATION, 4)), \
            f"TLS message {kind} at level {space}"
        if kind == 2 and whole[6:38] == RETRY_RANDOM:
            self.retry_hello(reader, whole)
            return
        if kind == 2:
            self.handle_server_hello(reader, whole)
        elif kind == 8:
            extensions = self.read_extensions(reader)
            names = Reader(extensions[ALPN])
            names.take(2)
            assert names.opaque(1).decode() in self.alpn, "the server chose a protocol that was not offered"
            self.peer = read_parameters(extensions[PARAMETERS])
            self.check_parameters()
            self.credit = {0x10: self.limit(MAX_DATA), 0x12: self.limit(STREAMS_BIDI), 0x13: self.limit(STREAMS_UNI), **self.credit}
        elif kind == 11:
            reader.opaque(1)
            entries = Reader(reader.opaque(3))
            while entries.left():
                self.presented.append(entries.opaque(3))
                entries.opaque(2)
            assert self.chain in (None, self.presented), "the server sent another certificate chain"
        elif kind == 15:
            self.verify(reader.integer(2), reader.opaque(2))
        elif kind == 20:
            expected = hmac.digest(expand(self.secrets["server"], b"finished"), self.transcript.digest(), "sha256")
            assert whole[4:] == expected, "the server's Finished message"
        if kind != 4:
            self.transcript.update(whole)
        if kind == 20:
            self.finish()

    def read_extensions(self, reader):
        inner, output = Reader(reader.opaque(2)), {}
        while inner.left():
            kind = inner.integer(2)
            assert kind not in output, f"the server sent extension {kind} twice"
            output[kind] = inner.opaque(2)
        return output

    def read_hello(self, reader):
        assert reader.integer(2) == 0x0303
        reader.take(32)
        choice = (reader.opaque(1), reader.integer(2), reader.integer(1))
        assert choice == (self.offer.session, 0x1301, 0), "the ServerHello does not match the offer"
        extensions = self.read_extensions(reader)
        assert extensions[VERSIONS] == b"\x03\x04", "the server chose another TLS version"
        return extensions

    def handle_server_hello(self, reader, whole):
        share = Reader(self.read_hello(reader)[KEY_SHARE])
        self.group = share.integer(2)
        secret = self.exchanges[self.group].shared(share.opaque(2))
        early = extract(bytes(32), bytes(32))
        self.master = extract(expand(early, b"derived", hashlib.sha256().digest()), secret)
        digest = self.transcript.copy()
        digest.update(whole)
        for side in ("client", "server"):
            self.secrets[side] = expand(self.master, side[:1].encode() + b" hs traffic", digest.digest())
        self.write[HANDSHAKE], self.read[HANDSHAKE] = (Keys(self.secrets[side], self.version) for side in ("client", "server"))

    def retry_hello(self, reader, whole):
        """Answers a HelloRetryRequest (RFC 8446 4.1.4): the first hello becomes a hash in the transcript."""
        assert not self.repeated, "a second HelloRetryRequest"
        self.repeated = True
        extensions = self.read_hello(reader)
        self.transcript = hashlib.sha256(message(254, hashlib.sha256(self.hello).digest()) + whole)
        if KEY_SHARE in extensions:
            group = int.from_bytes(extensions[KEY_SHARE], "big")
            assert group in self.groups and group not in self.exchanges, "the server asked for a useless group"
            self.exchanges = {group: Exchange(group)}
            self.offer.set(KEY_SHARE, key_shares([(group, self.exchanges[group].public)]))
        if COOKIE in extensions:
            self.offer.set(COOKIE, extensions[COOKIE])
        if self.again:
            self.again(self.offer)
        self.hello = message(1, self.offer.body())
        self.send_hello()

    def verify(self, scheme, signature):
        content = b" " * 64 + b"TLS 1.3, server CertificateVerify\0" + self.transcript.digest()
        key = x509.load_der_x509_certificate(self.presented[0]).public_key()
        assert scheme == (0x0807 if isinstance(key, ed25519.Ed25519PublicKey) else 0x0403), "the signature scheme"
        key.verify(signature, content) if scheme == 0x0807 else key.verify(signature, content, ec.ECDSA(hashes.SHA256()))

    def check_parameters(self):
        """The connection IDs that RFC 9000 7.3 authenticates."""
        assert self.peer.get(ORIGINAL_ID) == self.original, "original_destination_connection_id"
        assert self.peer.get(SOURCE_ID) == self.identifiers[0], "initial_source_connection_id"
        assert self.peer.get(RETRY_ID) == self.retried, "retry_source_connection_id"
        if VERSION_INFO in self.peer:
            assert self.peer[VERSION_INFO][:4] == struct.pack(">I", self.version), "the chosen version of version_information"
        if RESET_TOKEN in self.peer:
            assert len(self.peer[RESET_TOKEN]) == 16
            self.tokens.add(self.peer[RESET_TOKEN])

    def limit(self, identifier):
        """The value of an integer transport parameter of the server, or its default."""
        if identifier in self.peer:
            return Reader(self.peer[identifier]).number()
        return {ID_LIMIT: 2, ACK_EXPONENT: 3, ACK_DELAY: 25, PAYLOAD_SIZE: 65527}.get(identifier, 0)

    def finish(self):
        """Installs the 1-RTT keys and sends the Finished message."""
        master = extract(expand(self.master, b"derived", hashlib.sha256().digest()), bytes(32))
        for side in ("client", "server"):
            self.secrets[side + " application"] = expand(master, side[:1].encode() + b" ap traffic", self.transcript.digest())
        self.final = message(20, hmac.digest(expand(self.secrets["client"], b"finished"), self.transcript.digest(), "sha256"))
        self.write[APPLICATION] = Keys(self.secrets["client application"], self.version)
        self.read[APPLICATION] = Keys(self.secrets["server application"], self.version)
        self.following = self.read[APPLICATION].next()
        self.established = True
        if self.finishing:
            self.send_finished()

    def send_finished(self, data=None, packets=None):
        """The first Handshake packet ends the use of Initial keys (RFC 9001 4.9.1)."""
        self.write[INITIAL] = self.read[INITIAL] = None
        self.send_crypto(HANDSHAKE, self.final if data is None else data, packets)

    # Whole operations

    def handshake(self, timeout=10.0):
        """Completes the handshake up to HANDSHAKE_DONE and returns the client."""
        self.send_hello()
        return self.complete(timeout)

    def complete(self, timeout=10.0):
        self.wait(lambda: self.confirmed or self.closes, timeout)
        if self.closes or not self.confirmed:
            raise Failure(f"no handshake: {self.closes[:1] or 'time is over'} established={self.established}")
        return self

    def update(self):
        """Starts a key update (RFC 9001 6.1) and keeps the previous read keys for late packets."""
        self.write[APPLICATION] = self.write[APPLICATION].next()
        self.write_phase += 1
        self.advance_read()

    def advance_read(self):
        self.previous, self.read[APPLICATION] = self.read[APPLICATION], self.following
        self.following = self.following.next()
        self.read_phase += 1

    def follow_update(self):
        """The server used the next keys: it started an update, so the client's keys follow."""
        self.advance_read()
        self.updates += 1
        if self.write_phase < self.read_phase:
            self.write[APPLICATION] = self.write[APPLICATION].next()
            self.write_phase += 1

    def request(self, data, timeout=10.0):
        """Sends a whole stream and returns the whole answer."""
        identifier = self.open_stream()
        self.write_stream(identifier, data, True)
        return self.answer(identifier, timeout)

    def answer(self, identifier, timeout=10.0):
        incoming = self.incoming(identifier)
        self.wait(lambda: incoming.complete() or incoming.reset is not None or self.closes, timeout)
        if not incoming.complete():
            raise Failure(f"stream {identifier}: {len(incoming.data)} of {incoming.size} octets, reset {incoming.reset}, {self.closes[:1]}")
        return bytes(incoming.data)

    def closed(self, timeout=5.0):
        """Waits for the end of the connection; returns the first Close or None."""
        self.wait(lambda: self.closes, timeout)
        return self.closes[0] if self.closes else None

    def offer_ids(self):
        """Gives the server spare connection IDs, which it needs to answer from another address (RFC 9000 9.5)."""
        for sequence in range(1, self.limit(ID_LIMIT)):
            fresh = os.urandom(8)
            self.sources.add(fresh)
            self.send(APPLICATION, new_id(sequence, fresh))
        self.wait(lambda: not self.spaces[APPLICATION].waiting)

    def rebind(self):
        """Continues from a new local port, as after a change of a NAT binding; returns the old socket."""
        old, self.socket = self.socket, self.connect()
        return old

    def leave(self, code=0):
        """Closes the connection for the application and the socket."""
        if self.write[APPLICATION] and not self.closes:
            self.send(APPLICATION, close(code, application=True), repeat=False)
        self.socket.close()
