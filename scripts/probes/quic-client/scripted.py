"""A QUIC server for one connection in which every octet can be chosen, for tests only.

By default it follows RFC 9000 and RFC 9001: `Server(identity).handshake()` gives a connection whose streams
can be used. Every step can also be done wrong on purpose: the version, Retry, the TLS messages, the transport
parameters, headers, packet numbers, frames and key updates. It is built from the parts of `wire.py`, the client
that does the same for servers, and has the same limits.
"""
import hashlib, hmac, os, select, socket, struct, time
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
import wire
from wire import ALPN, APPLICATION, COOKIE, GROUPS, HANDSHAKE, INITIAL, KEY_SHARE, P256, PARAMETERS, SERVER_NAME, SIGNATURES, V1, V2, \
    VERSIONS, X25519, Keys, Reader, Space, expand, extract, message, number, opaque

CLIENT_HELLO, SERVER_HELLO, TICKET, EXTENSIONS, CERTIFICATE, REQUEST, VERIFY, FINISHED, KEY_UPDATE = 1, 2, 4, 8, 11, 13, 15, 20, 24


def extension(kind, data):
    return struct.pack(">H", kind) + opaque(2, data)


def list_of(extensions):
    """The list of extensions as TLS messages carry it."""
    return opaque(2, b"".join(extension(kind, data) for kind, data in extensions))


def certificates(chain, context=b""):
    return opaque(1, context) + opaque(3, b"".join(opaque(3, item) + b"\0\0" for item in chain))


def ticket(extensions=(), lifetime=7200, value=None):
    """A NewSessionTicket message."""
    body = struct.pack(">II", lifetime, 7) + opaque(1, b"n") + opaque(2, os.urandom(32) if value is None else value) + list_of(extensions)
    return message(TICKET, body)


class Hello:
    """What a ClientHello offers."""

    def __init__(self, whole):
        reader = Reader(whole[4:])
        assert reader.integer(2) == 0x0303, "legacy_version"
        self.random, self.session = reader.take(32), reader.opaque(1)
        suites, self.compression = Reader(reader.opaque(2)), reader.opaque(1)
        self.suites = [suites.integer(2) for _ in range(suites.left() // 2)]
        inner, self.extensions = Reader(reader.opaque(2)), {}
        assert not reader.left(), "octets after the ClientHello"
        while inner.left():
            kind = inner.integer(2)
            assert kind not in self.extensions, f"extension {kind} twice"
            self.extensions[kind] = inner.opaque(2)
        shares, self.shares = Reader(Reader(self.extensions[KEY_SHARE]).opaque(2)), {}
        while shares.left():
            group = shares.integer(2)
            self.shares[group] = shares.opaque(2)
        self.groups = self.numbers(GROUPS)
        self.parameters = wire.read_parameters(self.extensions[PARAMETERS])

    def numbers(self, kind):
        inner = Reader(Reader(self.extensions[kind]).opaque(2))
        return [inner.integer(2) for _ in range(inner.left() // 2)]

    def protocols(self):
        inner, names = Reader(Reader(self.extensions[ALPN]).opaque(2)), []
        while inner.left():
            names.append(inner.opaque(1).decode())
        return names

    def name(self):
        """The host in the server_name extension, None without it."""
        if SERVER_NAME not in self.extensions:
            return None
        inner = Reader(Reader(self.extensions[SERVER_NAME]).opaque(2))
        assert inner.integer(1) == 0
        return inner.opaque(2).decode()

    def parameter(self, identifier, default=0):
        return Reader(self.parameters[identifier]).number() if identifier in self.parameters else default


class Server(wire.Client):
    """One connection. The inherited methods for packets, frames and streams work for both sides; what differs is
    here. The names of `wire.Client` stay: `write` and `read` are the keys of this side.

    `change` overrides transport parameters, `edit` maps types of TLS messages to functions that get and return a
    body, `order` lists the types of the Handshake messages, `alpn` is the chosen protocol, and `switch` a version
    of the client's list in which the server answers."""

    def __init__(self, identity, listen="127.0.0.1", alpn="echo", change=None, edit=None, order=(EXTENSIONS, CERTIFICATE, VERIFY, FINISHED),
                 switch=None, source=None, group=X25519):
        self.identity, self.alpn, self.change, self.edit, self.order = identity, alpn, change or {}, edit or {}, order
        self.switch_to, self.group = switch, group
        self.source = os.urandom(8) if source is None else source
        self.socket = socket.socket(socket.AF_INET6 if ":" in listen else socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 22)
        self.socket.bind((listen, 0))
        self.address = self.socket.getsockname()
        self.sources, self.used, self.token = {self.source}, None, b""
        self.sizes, self.datagrams, self.initials, self.refused = [], [], [], set()
        # What a Retry packet has told: the connection ID and the token that the next attempt has to have.
        self.retried, self.expected_token = None, b""
        self.requests = 0
        # False when a damaged ServerHello can give the client other keys.
        self.shares_keys = True
        self.reset_state()

    def reset_state(self):
        """Forgets everything about the attempt of the client."""
        self.destination = self.original = None
        self.spaces = [Space(), Space(), Space()]
        self.write, self.read = [None] * 3, [None] * 3
        self.initial_read = {}
        self.previous = self.following = None
        self.write_phase = self.read_phase = self.updates = 0
        self.closes, self.versions, self.frames, self.early = [], [], [], []
        self.streams, self.offsets, self.opened, self.credit = {}, {}, [0, 0], {}
        self.identifiers, self.tokens = {}, set()
        self.established = self.confirmed = False
        self.answering = self.acknowledging = self.completing = True
        self.secrets, self.transcript, self.offer, self.version = {}, hashlib.sha256(), None, None
        self.hellos, self.presented = [], None

    # Receiving

    def handle(self, datagram):
        self.datagrams.append(datagram)
        try:
            super().handle(datagram)
        except AssertionError as error:
            # The parts of wire.py speak about a server.
            raise AssertionError(str(error).replace("the server", "the client")) from None

    def begin(self, timeout=10):
        """Waits for the first Initial packet of an attempt, without an answer to it."""
        self.socket.settimeout(timeout)
        while self.original is None:
            datagram, address = self.socket.recvfrom(65536)
            # From now on the socket receives from this client only.
            self.client = address
            self.socket.connect(address)
            self.sizes.append(len(datagram))
            self.acknowledging, before = False, self.acknowledging
            self.handle(datagram)
            self.acknowledging = before
        return self

    def handle_long(self, packet):
        """Handles the first packet of the octets and returns its size."""
        reader = Reader(packet)
        first, version = reader.integer(1), reader.integer(4)
        destination, source = reader.opaque(1), reader.opaque(1)
        assert version in wire.TYPES, f"the client used version {version:#x}"
        assert first & 0x40, "the fixed bit is zero"
        kind = wire.TYPES[version].index(first >> 4 & 3)
        assert kind in (0, 2), f"the client sent a packet of the type {kind}"
        token = reader.take(reader.number()) if kind == 0 else None
        length = reader.number()
        end = reader.at + length
        assert end <= len(packet), "the client's packet is longer than its datagram"
        if kind == 0:
            # RFC 9000 14.1: every datagram with an Initial packet, also one with nothing but an acknowledgement.
            assert self.sizes[-1] >= 1200, f"an Initial packet in a datagram of {self.sizes[-1]} octets"
            if destination in self.refused:
                return end
            if self.original is None:
                self.attempt(version, destination, source, token)
            assert version in (self.first_version, self.version), "the client used a third version"
            assert token == self.expected_token, "the token of an Initial packet"
            self.initials.append((version, destination, source, token))
        elif destination in self.refused:
            return end
        assert source == self.destination, "the client changed its connection ID during the handshake"
        assert destination in (self.first, self.source), "the client used an unknown destination connection ID"
        space = {0: INITIAL, 2: HANDSHAKE}[kind]
        keys = self.initial_read.get(version) if kind == 0 else self.read[HANDSHAKE] if version == self.version else None
        if not keys:
            return end
        opened = keys.open(packet[:end], reader.at, self.spaces[space].largest + 1)
        if not opened:
            assert not self.shares_keys, "a packet of the client that is not authentic"
            return end
        if kind == 2:
            assert destination == self.source, "a Handshake packet for the first connection ID"
            # RFC 9001 4.9.1.
            self.write[INITIAL], self.initial_read = None, {}
        self.handle_payload(space, opened, 0x0C)
        if self.spaces[space].acknowledged:
            assert (version, destination) == (self.version, self.source), "the client did not take over the version or the connection ID"
        return end

    def handle_frame(self, space, frame):
        frame.time = time.monotonic()
        assert frame.kind not in (0x07, 0x1E), f"the client sent a frame of the type {frame.kind:#x}"
        super().handle_frame(space, frame)

    def attempt(self, version, destination, source, token):
        """Takes the first Initial packet of an attempt."""
        assert self.retried is not None or len(destination) >= 8, "the first destination connection ID is too short"
        assert self.retried in (None, destination), "the client did not use the connection ID of the Retry packet"
        self.first_version = self.version = version
        self.original, self.destination = destination if self.retried is None else self.retry_original, source
        self.first = destination
        self.initial_read[version], self.write[INITIAL] = wire.initial_keys(version, destination)
        if self.switch_to and self.switch_to != version:
            self.version = self.switch_to
            self.initial_read[self.version], self.write[INITIAL] = wire.initial_keys(self.version, destination)

    # Packets without keys

    def negotiate(self, versions, destination=None, source=None):
        """Refuses the attempt with a Version Negotiation packet; the client has to begin another one."""
        packet = bytes([0x80 | os.urandom(1)[0]]) + bytes(4) + opaque(1, self.destination if destination is None else destination) \
            + opaque(1, self.original if source is None else source) + b"".join(struct.pack(">I", version) for version in versions)
        self.transmit(packet)

    def renew(self):
        """Waits for another attempt and ignores the packets of the last one."""
        self.refused.add(self.first)
        self.reset_state()
        self.begin()

    def retry_packet(self, source=None, token=b"a token", version=None, original=None, tag=None):
        version = version or self.first_version
        source = os.urandom(8) if source is None else source
        packet = bytes([0xC0 | wire.TYPES[version][3] << 4 | 0x0F]) + struct.pack(">I", version) + opaque(1, self.destination) \
            + opaque(1, source) + token
        return packet + (tag or wire.retry_tag(version, self.original if original is None else original, packet))

    def retry(self, token=b"a token", source=None):
        """Sends a Retry packet and takes the next attempt."""
        source = self.source if source is None else source
        packet, original, numbers, hello = self.retry_packet(source, token), self.original, self.spaces[INITIAL].largest, self.whole_hello()
        self.transmit(packet)
        self.refused.add(self.first)
        self.reset_state()
        self.retried, self.retry_original, self.expected_token = source, original, token
        self.begin()
        assert self.spaces[INITIAL].received[0][0] > numbers, "the packet numbers began again after the Retry packet"
        assert self.whole_hello() == hello, "another ClientHello after the Retry packet"

    def whole_hello(self):
        """The ClientHello, which can need several datagrams."""
        self.wait(lambda: self.hellos)
        assert self.hellos, "the ClientHello is not complete"
        return self.hellos[-1]

    # TLS

    def handle_message(self, space, kind, whole):
        assert (space, kind) in ((INITIAL, CLIENT_HELLO), (HANDSHAKE, CERTIFICATE), (HANDSHAKE, FINISHED)), f"TLS message {kind} at level {space}"
        if kind == CLIENT_HELLO:
            assert len(self.hellos) <= self.requests, "another ClientHello"
            self.offer = Hello(whole)
            self.hellos.append(whole)
        elif kind == CERTIFICATE:
            assert REQUEST in self.order, "a certificate that nobody has asked for"
            self.presented = whole
            self.transcript.update(whole)
        else:
            expected = hmac.digest(expand(self.secrets["client"], b"finished"), self.transcript.digest(), "sha256")
            assert whole[4:] == expected, "the client's Finished message"
            self.established = True
            if self.completing:
                self.complete_handshake()

    def complete_handshake(self):
        """Confirms the handshake and drops its keys."""
        self.confirmed = True
        self.send(APPLICATION, wire.HANDSHAKE_DONE)
        self.write[HANDSHAKE] = self.read[HANDSHAKE] = None

    def build(self, kind, body):
        """One TLS message after `edit`, which can also leave it out by returning None."""
        body = self.edit[kind](body) if kind in self.edit else body
        whole = b"" if body is None else message(kind, body)
        self.transcript.update(whole)
        return whole

    def hello_body(self, extensions, random=None, suite=0x1301, version=0x0303, session=b"", compression=0):
        return struct.pack(">H", version) + (random or os.urandom(32)) + opaque(1, session) + struct.pack(">HB", suite, compression) \
            + list_of(extensions)

    def request_hello(self, group=None, cookie=None, **header):
        """Sends a HelloRetryRequest and waits for the second ClientHello."""
        extensions = [(VERSIONS, b"\x03\x04")] + ([(KEY_SHARE, struct.pack(">H", group))] if group else []) \
            + ([(COOKIE, opaque(2, cookie))] if cookie else [])
        whole = message(SERVER_HELLO, self.hello_body(extensions, wire.RETRY_RANDOM, **header))
        first = self.whole_hello()
        self.transcript = hashlib.sha256(message(254, hashlib.sha256(first).digest()) + whole)
        self.requests += 1
        self.send_crypto(INITIAL, whole)
        self.wait(lambda: len(self.hellos) == 2 or self.closes)

    def answer_hello(self):
        """Makes the handshake keys and returns the ServerHello."""
        self.whole_hello()
        self.transcript.update(self.hellos[-1])
        exchange = wire.Exchange(self.group)
        secret = exchange.shared(self.offer.shares[self.group])
        whole = self.build(SERVER_HELLO, self.hello_body([(VERSIONS, b"\x03\x04"), (KEY_SHARE, struct.pack(">H", self.group) + opaque(2, exchange.public))]))
        self.master = extract(expand(extract(bytes(32), bytes(32)), b"derived", hashlib.sha256().digest()), secret)
        for side in ("client", "server"):
            self.secrets[side] = expand(self.master, side[:1].encode() + b" hs traffic", self.transcript.digest())
        self.read[HANDSHAKE], self.write[HANDSHAKE] = (Keys(self.secrets[side], self.version) for side in ("client", "server"))
        return whole

    def values(self):
        """The transport parameters with the changes of the case."""
        versions = b"".join(struct.pack(">I", version) for version in (self.version, V1, V2))
        return {wire.ORIGINAL_ID: self.original, wire.IDLE: 30_000, wire.PAYLOAD_SIZE: 1472, wire.MAX_DATA: 1 << 24,
                wire.DATA_LOCAL: 1 << 20, wire.DATA_REMOTE: 1 << 20, wire.DATA_UNI: 1 << 20, wire.STREAMS_BIDI: 100,
                wire.STREAMS_UNI: 100, wire.ID_LIMIT: 4, wire.SOURCE_ID: self.source, wire.RETRY_ID: self.retried,
                wire.VERSION_INFO: versions, **self.change}

    def sign(self, signature_scheme=0x0403, key=None):
        content = b" " * 64 + b"TLS 1.3, server CertificateVerify\0" + self.transcript.digest()
        return struct.pack(">H", signature_scheme) + opaque(2, (key or self.identity.key).sign(content, ec.ECDSA(hashes.SHA256())))

    def flight(self):
        """The Handshake messages in the order of the case; makes the 1-RTT keys, whose secrets need the Finished message."""
        bodies = {EXTENSIONS: lambda: list_of([(ALPN, opaque(2, opaque(1, self.alpn.encode()))), (PARAMETERS, wire.parameters(self.values()))]),
                  REQUEST: lambda: opaque(1, b"") + list_of([(SIGNATURES, opaque(2, b"\x04\x03"))]),
                  CERTIFICATE: lambda: certificates(self.identity.chain), VERIFY: self.sign,
                  FINISHED: lambda: hmac.digest(expand(self.secrets["server"], b"finished"), self.transcript.digest(), "sha256")}
        whole = b"".join(self.build(kind, bodies[kind]()) for kind in self.order)
        master = extract(expand(self.master, b"derived", hashlib.sha256().digest()), bytes(32))
        for side in ("client", "server"):
            self.secrets[side + " application"] = expand(master, side[:1].encode() + b" ap traffic", self.transcript.digest())
        self.read[APPLICATION] = Keys(self.secrets["client application"], self.version)
        self.write[APPLICATION] = Keys(self.secrets["server application"], self.version)
        self.following = self.read[APPLICATION].next()
        return whole

    # Whole operations

    def respond(self):
        """Sends the ServerHello and the flight."""
        self.send_crypto(INITIAL, self.answer_hello())
        self.send_crypto(HANDSHAKE, self.flight())
        return self

    def handshake(self, timeout=10.0):
        self.begin()
        self.respond()
        return self.complete(timeout)

    def complete(self, timeout=10.0):
        self.wait(lambda: self.confirmed and not self.spaces[APPLICATION].waiting or self.closes, timeout)
        assert not self.closes and self.confirmed and not self.spaces[APPLICATION].waiting, \
            f"no handshake: {self.closes[:1] or 'time is over'}, received {[space.received for space in self.spaces]}, " \
            f"not acknowledged {[sorted(space.waiting) for space in self.spaces]}"
        return self

    def open_stream(self, bidirectional=False):
        return super().open_stream(bidirectional) + 1

    def serve(self, identifier=0, timeout=10.0):
        """Reads a request of `client.slg`, the line `echo` and data, and returns the data."""
        whole = self.answer(identifier, timeout)
        self.write_stream(identifier, whole[5:], True)
        return whole[5:]

    def silent(self, seconds):
        """Whether the client sends nothing for so long. Repetitions that this side owes it are left out."""
        return not select.select([self.socket], [], [], seconds)[0]
