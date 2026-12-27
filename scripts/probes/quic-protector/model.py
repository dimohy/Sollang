"""Independent model of QUIC packets (RFC 9000 17, RFC 9001 5 and 6, RFC 9369 3).

python model.py > verify.stdout.txt    writes the expected output of verify.slg
python model.py --aioquic              repeats every packet with aioquic instead
"""
import hashlib
import hmac
import sys

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

V1, V2 = 0x00000001, 0x6B3343CF
INITIAL, ZERO_RTT, HANDSHAKE, RETRY, NEGOTIATION, ONE_RTT, UNSUPPORTED = range(7)
TYPES = {V1: (INITIAL, ZERO_RTT, HANDSHAKE, RETRY), V2: (RETRY, INITIAL, ZERO_RTT, HANDSHAKE)}
SALT = {V1: "38762cf7f55934b34d179ae6a4c80cadccbb7f0a", V2: "0dede3def700a6db819381be6e269dcbf9bd2ed9"}
PREFIX = {V1: "quic", V2: "quicv2"}
NUMBERS = 1 << 62
NEVER = (1 << 64) - 1
CLIENT_HELLO = bytes.fromhex(
    "060040f1010000ed0303ebf8fa56f12939b9584a3896472ec40bb863cfd3e86804fe3a47f06a2b69484c000004130113020100"
    "00c000000010000e00000b6578616d706c652e636f6dff01000100000a00080006001d00170018001000070005"
    "04616c706e000500050100000000003300260024001d00209370b2c9caa47fbabaf4559fedba753de171fa71f50f1ce15d43"
    "e994ec74d748002b0003020304000d0010000e0403050306030203080408050806002d00020101001c000240010039003204"
    "08ffffffffffffffff05048000ffff07048000ffff0801100104800075300901100f088394c8f03e51570806048000ffff")
SERVER_HELLO = bytes.fromhex(
    "02000000000600405a020000560303eefce7f7b37ba1d1632e96677825ddf73988cfc79825df566dc5430b9a045a12001301"
    "00002e00330024001d00209d3c940d89690b84d08a60993c144eca684d1081287c834d5311bcf32bb9da1a002b00020304")
AIOQUIC = "--aioquic" in sys.argv
checked = 0


class Random:
    def __init__(self, seed):
        self.state = seed

    def below(self, limit):
        self.state = self.state * 48271 % 2147483647
        return self.state % limit

    def bytes(self, count):
        return bytes(self.below(256) for _ in range(count))


class Journal:
    def __init__(self):
        self.hash = hashlib.sha256()

    def note(self, *values):
        for value in values:
            self.hash.update(value.to_bytes(8, "big"))

    def data(self, value):
        self.note(len(value))
        self.hash.update(value)


def expand(secret, label, length):
    label = b"tls13 " + label.encode()
    info = length.to_bytes(2, "big") + bytes([len(label)]) + label + b"\0"
    return hmac.digest(secret, info + b"\1", "sha256")[:length]


class Keys:
    def __init__(self, version, secret, header=None):
        prefix = PREFIX[version]
        self.version, self.secret = version, secret
        self.gcm = AESGCM(expand(secret, prefix + " key", 16))
        self.iv = int.from_bytes(expand(secret, prefix + " iv", 12), "big")
        self.header = header or expand(secret, prefix + " hp", 16)

    def following(self):
        """The next key phase. The header protection key stays (RFC 9001 6.1)."""
        return Keys(self.version, expand(self.secret, PREFIX[self.version] + " ku", 32), self.header)

    def nonce(self, number):
        return (self.iv ^ number).to_bytes(12, "big")

    def mask(self, sample):
        cipher = Cipher(algorithms.AES(self.header), modes.ECB()).encryptor()
        return cipher.update(sample)[:5]


def initial_keys(version, identifier):
    secret = hmac.digest(bytes.fromhex(SALT[version]), identifier, "sha256")
    return [Keys(version, expand(secret, side + " in", 32)) for side in ("client", "server")]


def seal(keys, header, number_length, number, payload):
    """`header` ends with the packet number."""
    if number_length + len(payload) < 4:
        payload = payload + bytes(4 - number_length - len(payload))
    body = keys.gcm.encrypt(keys.nonce(number), payload, header)
    sample = (header[-number_length:] + body)[4:20]
    mask = keys.mask(sample)
    packet = bytearray(header + body)
    packet[0] ^= mask[0] & (0x0F if packet[0] & 0x80 else 0x1F)
    for index in range(number_length):
        packet[len(header) - number_length + index] ^= mask[1 + index]
    if AIOQUIC:
        check_seal(keys, header, payload, number, bytes(packet))
    return bytes(packet)


def integer(value, size=None):
    size = size or next(s for s in (1, 2, 4, 8) if value < 1 << (8 * s - 2))
    return (value | {1: 0, 2: 1, 4: 2, 8: 3}[size] << (8 * size - 2)).to_bytes(size, "big")


def seal_long(keys, kind, version, destination, source, token, number, number_length, payload, reserved=0):
    length = number_length + max(len(payload), 4 - number_length) + 16
    header = bytes([0xC0 | TYPES[version].index(kind) << 4 | reserved << 2 | number_length - 1])
    header += version.to_bytes(4, "big") + bytes([len(destination)]) + destination + bytes([len(source)]) + source
    if kind == INITIAL:
        header += integer(len(token)) + token
    header += integer(length, 2) + (number % 256**number_length).to_bytes(number_length, "big")
    return seal(keys, header, number_length, number, payload)


def seal_short(keys, phase, destination, number, number_length, payload, reserved=0):
    header = bytes([0x40 | reserved << 3 | phase << 2 | number_length - 1]) + destination
    return seal(keys, header + (number % 256**number_length).to_bytes(number_length, "big"), number_length, number, payload)


class Refused(Exception):
    pass


class Reader:
    def __init__(self, data, position):
        self.data, self.position = data, position

    def skip(self, count):
        start = self.position
        if start + count > len(self.data):
            raise Refused
        self.position += count
        return start

    def integer(self, count):
        start = self.skip(count)
        return int.from_bytes(self.data[start:start + count], "big")

    def variable(self):
        start = self.skip(1)
        self.position = start
        size = 1 << (self.data[start] >> 6)
        return self.integer(size) & (1 << (8 * size - 2)) - 1


def parse(data, start, local):
    """(kind, version, destination, source, token, number start, end) with (start, length) parts, or None."""
    try:
        if not 0 <= start < len(data):
            raise Refused
        reader = Reader(data, start)
        first = reader.integer(1)
        if first < 0x80:
            if first < 0x40 or local < 0:
                raise Refused
            destination = (reader.skip(local), local)
            if reader.position == len(data):
                raise Refused
            return ONE_RTT, 0, destination, None, None, reader.position, len(data)
        version = reader.integer(4)
        size = reader.integer(1)
        destination = (reader.skip(size), size)
        size = reader.integer(1)
        source = (reader.skip(size), size)
        rest = (reader.position, len(data) - reader.position)
        if version == 0:
            if rest[1] == 0 or rest[1] % 4:
                raise Refused
            return NEGOTIATION, version, destination, source, rest, len(data), len(data)
        if version not in TYPES:
            return UNSUPPORTED, version, destination, source, None, len(data), len(data)
        if not first & 0x40 or max(destination[1], source[1]) > 20:
            raise Refused
        kind, token = TYPES[version][first >> 4 & 3], None
        if kind == RETRY:
            if rest[1] <= 16:
                raise Refused
            return kind, version, destination, source, (rest[0], rest[1] - 16), len(data), len(data)
        if kind == INITIAL:
            size = reader.variable()
            token = (reader.skip(size), size)
        size = reader.variable()
        number = reader.skip(size)
        return kind, version, destination, source, token, number, number + size
    except Refused:
        return None


def restore(expected, truncated, size):
    """RFC 9000 A.3."""
    window = 1 << 8 * size
    candidate = expected & ~(window - 1) | truncated
    if candidate <= expected - window // 2 and candidate < NUMBERS - window:
        return candidate + window
    if candidate > expected + window // 2 and candidate >= window:
        return candidate - window
    return candidate


def unseal(keys, data, start, number_start, end, expected):
    """(number, reserved, payload, first byte) or None."""
    if number_start + 20 > end:
        return None
    mask = keys.mask(data[number_start + 4:number_start + 20])
    first = data[start] ^ mask[0] & (0x0F if data[start] & 0x80 else 0x1F)
    size = (first & 3) + 1
    truncated = bytes(data[number_start + index] ^ mask[1 + index] for index in range(size))
    number = restore(expected, int.from_bytes(truncated, "big"), size)
    if number >= NUMBERS:
        return None
    header = bytes([first]) + data[start + 1:number_start] + truncated
    try:
        payload = keys.gcm.decrypt(keys.nonce(number), data[number_start + size:end], header)
    except InvalidTag:
        return None
    return number, int(first & (0x0C if first & 0x80 else 0x18) != 0), payload, first


# aioquic

def context(keys):
    from aioquic.quic.crypto import CryptoContext
    from aioquic.tls import CipherSuite
    result = CryptoContext()
    result.setup(cipher_suite=CipherSuite.AES_128_GCM_SHA256, secret=keys.secret, version=keys.version)
    if keys.header != expand(keys.secret, PREFIX[keys.version] + " hp", 16):
        from aioquic._crypto import HeaderProtection
        result.hp = HeaderProtection(b"aes-128-ecb", keys.header)
    return result


def check_seal(keys, header, payload, number, packet):
    global checked
    if len(packet) > 1500:
        return  # the buffer of aioquic
    peer = context(keys)
    peer.key_phase = header[0] >> 2 & 1 if header[0] < 0x80 else 0
    assert peer.encrypt_packet(header, payload, number) == packet
    checked += 1
    size = (header[0] & 3) + 1
    if size == 4 and header[-4] > 127:
        return  # aioquic 1.3 reads such a number as negative and cannot open its own packet
    plain_header, plain, decoded, _ = peer.decrypt_packet(packet, len(header) - size, number)
    assert (plain_header, plain, decoded) == (header, payload, number)


# The groups of verify.slg

class Session:
    """The receiver of a datagram: the keys that open its packets."""

    def __init__(self, version, initial, traffic, application, local):
        self.version, self.initial, self.traffic, self.application, self.local = version, initial, traffic, application, local


def note_packet(journal, position, packet):
    kind, version, destination, source, token, number_start, end = packet
    journal.note(kind, version, position, *destination, *(source or ()), *(token or ()), number_start, end)


def walk(session, data, expected, journal):
    """Notes every packet of a datagram and returns what was opened."""
    opened, index, position = [], 0, 0
    while position < len(data):
        packet = parse(data, position, session.local)
        if packet is None:
            journal.note(99)
            break
        kind, _, _, _, _, number_start, end = packet
        note_packet(journal, position, packet)
        keys = {INITIAL: session.initial, ZERO_RTT: session.traffic, HANDSHAKE: session.traffic,
                ONE_RTT: session.application}.get(kind)
        if keys:
            guess = expected[index] if index < len(expected) else 0
            result = unseal(keys, data, position, number_start, end, guess)
            if result and kind == ONE_RTT and result[3] & 4:
                result = None
            journal.note(result is not None)
            if result:
                journal.note(result[0], result[1])
                journal.data(result[2])
                opened.append((kind, result[0], result[2]))
        position = end
        index += 1
    return opened


def show(name, *values):
    print(name, *values)


def examples():
    """RFC 9001 A.2, A.3 and RFC 9369 A.2, A.3; the labels of a key update from A.5 of both."""
    secret = bytes.fromhex("9ac312a7f877468ebe69422748ad00a15443f18203a07d6060f688f30f21632b")
    assert Keys(V1, secret).following().secret.hex() == "1223504755036d556342ee9361d253421a826c9ecdf3c7148684b36b714881f9"
    assert Keys(V2, secret).following().secret.hex() == "c69374c49e3d2a9466fa689e49d476db5d0dfbc87d32ceeaa6343fd0ae4c7d88"
    identifier, chosen = bytes.fromhex("8394c8f03e515708"), bytes.fromhex("f067a5502a4262b5")
    for version in (V1, V2):
        client, server = initial_keys(version, identifier)
        hello = CLIENT_HELLO + bytes(1162 - len(CLIENT_HELLO))
        for keys, packet in (
                (client, seal_long(client, INITIAL, version, identifier, b"", b"", 2, 4, hello)),
                (server, seal_long(server, INITIAL, version, b"", chosen, b"", 1, 2, SERVER_HELLO))):
            print(packet.hex())
            journal = Journal()
            session = Session(version, keys, None, None, 0)
            show("opened", len(walk(session, packet, [0], journal)), journal.hash.hexdigest())


def random_number(random):
    choice = random.below(5)
    if choice == 0:
        return random.below(4)
    if choice == 1:
        return random.below(70000)
    if choice == 2:
        return random.below(2147483646)
    if choice == 3:
        return NUMBERS - 1 - random.below(300)
    high = random.below(2147483646)
    return high * 2147483648 + random.below(2147483646)


def random_expected(random, number, size):
    """The largest and smallest values that still restore the number, or the number."""
    half = 1 << 8 * size - 1
    choice = random.below(3)
    if choice == 0:
        return number
    if choice == 1:
        return number - half if number >= half else 0
    return min(number + half - 1, NUMBERS)


def random_length(random):
    choice = random.below(6)
    if choice == 0:
        return random.below(4)
    if choice == 1:
        return 1000 + random.below(400)
    return random.below(70)


def random_session(random):
    version = V1 if random.below(2) == 0 else V2
    pair = initial_keys(version, random.bytes(random.below(21)))
    side = random.below(2)
    traffic = Keys(version, random.bytes(32))
    application = Keys(version, random.bytes(32))
    return Session(version, pair[side], traffic, application, random.below(21))


def random_datagram(random, session):
    """A datagram of up to four packets, what they carry, and what the receiver expects."""
    destination = random.bytes(session.local)
    source = random.bytes(random.below(21))
    data, contents, expected = b"", [], []
    for _ in range(1 + random.below(4)):
        kind = random.below(4)
        number = random_number(random)
        size = 1 + random.below(4)
        expected.append(random_expected(random, number, size))
        payload = random.bytes(random_length(random))
        full = payload + bytes(max(0, 4 - size - len(payload)))
        if kind == 3:
            data += seal_short(session.application, 0, destination, number, size, payload)
            contents.append((ONE_RTT, number, full))
            break
        token = random.bytes((0, 3, 63, 64, 300)[random.below(5)])
        keys = session.initial if kind == INITIAL else session.traffic
        data += seal_long(keys, kind, session.version, destination, source, token, number, size, payload)
        contents.append((kind, number, full))
    return data, contents, expected


def coalesced(rounds):
    random, journal, packets, size = Random(9001), Journal(), 0, 0
    for _ in range(rounds):
        session = random_session(random)
        data, contents, expected = random_datagram(random, session)
        journal.data(data)
        assert walk(session, data, expected, journal) == contents
        packets += len(contents)
        size += len(data)
    show("coalesced", packets, "packets", size, "bytes", journal.hash.hexdigest())


def gathered(count):
    """Many packets in one array. The probe adds a remark when the array moved for every packet."""
    keys = Keys(V1, bytes([7] * 32))
    data = b"".join(seal_long(keys, HANDSHAKE, V1, b"\1\2", b"", b"", number, 2, b"\1\2\3\4") for number in range(count))
    show("gathered", count, "packets", len(data), "bytes", hashlib.sha256(data).hexdigest())


def reserved():
    """Authentic packets with reserved bits, which only a wrong peer sends."""
    secret = bytes(range(32))
    for version in (V1, V2):
        keys = Keys(version, secret)
        for bits in (1, 2, 3):
            packet = seal_long(keys, HANDSHAKE, version, b"\1\2", b"", b"", 5, 1, b"\1" * 4, bits)
            packet += seal_short(keys, 0, b"\1\2", 6, 2, b"\1" * 4, bits)
            journal = Journal()
            session = Session(version, None, keys, keys, 2)
            assert len(walk(session, packet, [5, 6], journal)) == 2
            if "--packets" in sys.argv:
                print(packet.hex())
            show("reserved bits", bits, journal.hash.hexdigest())


def hostile_datagram(version, local):
    """Initial, Handshake and 1-RTT packet, or 0-RTT and 1-RTT with an empty ID."""
    keys = initial_keys(version, bytes(range(8)))[0]
    traffic, application = Keys(version, bytes([1] * 32)), Keys(version, bytes([2] * 32))
    session = Session(version, keys, traffic, application, local)
    destination = bytes(range(10, 10 + local))
    if local:
        data = seal_long(keys, INITIAL, version, destination, b"\7\7\7", b"\5\6", 7, 1, bytes(range(8)))
        data += seal_long(traffic, HANDSHAKE, version, destination, b"\7\7\7", b"", 300, 2, bytes(range(5)))
    else:
        data = seal_long(traffic, ZERO_RTT, version, destination, b"\7\7\7", b"", 70000, 3, bytes(range(9)))
    data += seal_short(application, 0, destination, 90000, 2, bytes(range(6)))
    return session, data, [7, 300, 90000] if local else [70000, 90000]


def hostile():
    for version in (V1, V2):
        for local in (6, 0):
            session, data, expected = hostile_datagram(version, local)
            journal, original = Journal(), walk(session, data, expected, Journal())
            assert len(original) == (3 if local else 2)
            cases = accepted = 0
            for length in range(len(data)):
                opened = walk(session, data[:length], expected, journal)
                assert all(entry in original for entry in opened)
                cases, accepted = cases + 1, accepted + len(opened)
            for position in range(len(data)):
                for change in range(1, 256):
                    changed = bytearray(data)
                    changed[position] ^= change
                    opened = walk(session, bytes(changed), expected, journal)
                    assert all(entry in original for entry in opened) and len(opened) < len(original)
                    cases, accepted = cases + 1, accepted + len(opened)
            show("hostile", len(data), "bytes", cases, "cases", accepted, "opened", journal.hash.hexdigest())


def random_field(random):
    """A length in any encoding, often outside every datagram."""
    choice = random.below(7)
    if choice == 0:
        value = 0
    elif choice == 1:
        value = NUMBERS - 1 - random.below(3)
    elif choice == 2:
        value = 2147483646 + random.below(5)
    elif choice == 3:
        value = 4294967296 + random.below(20)
    else:
        value = random.below(30)
    smallest = 0 if value < 64 else 2 if value < 1073741824 else 3
    return integer(value, 1 << smallest + random.below(4 - smallest)), value


def random_identifier(random):
    choice = random.below(12)
    if choice == 0:
        length = 21
    elif choice == 1:
        length = 22 + random.below(234)
    else:
        length = random.below(21)
    present = random.below(length + 1) if random.below(12) == 0 else length
    return bytes([length]) + random.bytes(present)


def random_header(random):
    first = random.below(256)
    version = random.below(8)
    if version == 0:
        version = 0
    elif version == 1:
        version = random.below(65536) * 65536 + random.below(65536)
    else:
        version = V1 if version < 5 else V2
        first = first | 192 if random.below(16) else first
    data = bytes([first]) + version.to_bytes(4, "big") + random_identifier(random) + random_identifier(random)
    for _ in range(random.below(3)):
        encoded, value = random_field(random)
        data += encoded + random.bytes(value if value < 30 and random.below(8) else random.below(8))
    data += random.bytes(random.below(24))
    return data[:random.below(len(data) + 1)] if random.below(6) == 0 else data


def headers(rounds):
    random, journal = Random(8999), Journal()
    found = [0] * 8
    for _ in range(rounds):
        data = random_header(random)
        local = random.below(23) - 1
        position = 0
        while True:
            packet = parse(data, position, local)
            if packet is None:
                journal.note(99)
                found[7] += 1
                break
            note_packet(journal, position, packet)
            found[packet[0]] += 1
            position = packet[-1]
    show("headers", *found, journal.hash.hexdigest())


def noise(rounds):
    """Random bytes in the form of every kind of packet, with keys to try."""
    random, journal, accepted = Random(4242), Journal(), 0
    session, _, _ = hostile_datagram(V1, 6)
    for _ in range(rounds):
        data = bytearray(random.bytes(random.below(90)))
        if len(data) > 7 and random.below(2) == 0:
            data[0] |= 192
            data[1:5] = V1.to_bytes(4, "big")
            data[5] %= 9
        accepted += len(walk(session, bytes(data), [0, 0], journal))
    assert accepted == 0
    show("noise", rounds, "datagrams", journal.hash.hexdigest())


class Side:
    """One endpoint: what it sends with, and what the rules say about receiving."""

    def __init__(self, version, sending, receiving):
        self.keys, self.count, self.sealed = sending, 0, 0
        self.phase, self.received = 0, 0
        self.previous_until = 0
        self.number, self.expected, self.rejected = 0, 0, 0
        self.flight = []


def updates(version, rounds, seed):
    """Two endpoints that update their keys while packets are reordered, lost and changed.

    What a receiver must answer follows from the phase in which a packet was sealed."""
    random, journal = Random(seed), Journal()
    retention, now = 30000, 0
    secrets = [random.bytes(32), random.bytes(32)]
    sides = [Side(version, Keys(version, secrets[0]), None), Side(version, Keys(version, secrets[1]), None)]
    results = [0, 0, 0, 0]
    acknowledged = [False, False]
    for _ in range(rounds):
        now += random.below(400)
        index = random.below(2)
        side, peer = sides[index], sides[1 - index]
        action = random.below(20)
        if action < 9:
            size = 2 + random.below(3)
            payload = bytes([side.received % 256]) + random.bytes(random.below(30))
            payload += bytes(max(0, 4 - size - len(payload)))
            packet = seal_short(side.keys, side.phase % 2, b"\4\4\4\4", side.number, size, payload)
            journal.data(packet)
            side.sealed += 1
            peer.flight.append((packet, side.phase, side.number, payload))
            side.number += 1 + random.below(3)
        elif action < 18:
            if not side.flight:
                continue
            chosen = random.below(len(side.flight))
            side.flight[chosen], side.flight[-1] = side.flight[-1], side.flight[chosen]
            packet, phase, number, payload = side.flight.pop()
            changed = random.below(12) == 0
            position, change = random.below(len(packet)), 1 + random.below(255)
            distance = phase - side.received
            if changed:
                form = random.below(3)
                if form == 0:
                    position, change = 0, 4  # the protected Key Phase bit
                rest = packet[position + 1:] if form < 2 else b""
                packet = packet[:position] + (bytes([packet[position] ^ change]) if form < 2 else b"") + rest
            form = parse(packet, 0, 4)
            if form is None or form[0] != ONE_RTT:
                result = 3  # for no 1-RTT key
            elif changed or distance > 1 or distance < -1 or distance == -1 and now >= side.previous_until:
                result = 2
                side.rejected += 1
            else:
                result = 1 if distance == 1 else 0
                journal.note(number)
                journal.data(payload)
                side.expected = max(side.expected, number + 1)
                acknowledged[index] = acknowledged[index] or payload[0] == side.phase % 256
                if result == 1:
                    side.received = phase
                    side.previous_until = now + retention
                    if side.received > side.phase:
                        side.phase += 1
                        side.keys, side.sealed = side.keys.following(), 0
                        acknowledged[index] = False
            results[result] += 1
            journal.note(result, side.received % 2, side.rejected)
        elif action == 18 and random.below(8) == 0 and acknowledged[index]:
            side.phase += 1
            side.keys, side.sealed = side.keys.following(), 0
            acknowledged[index] = False
        journal.note(side.phase % 2, side.sealed)
    show("updates", sides[0].phase, sides[1].phase, "phases", *results, journal.hash.hexdigest())


def retention():
    """When a packet of the old phase no longer opens. The update is at `start` with packet 6, the
    caller drops old keys at `expired`, and the packet arrives at `arrival`, both counted from the
    update. A packet that was sent before the update has a lower number than 6."""
    results = []
    for number, start, allowed, expired, arrival in (
            (5, 100, 3_000_000, 0, 2_999_999), (5, 100, 3_000_000, 0, 3_000_000), (5, 100, 5, 0, 4),
            (5, 100, 5, 0, 5), (5, 100, 5, 4, 4), (5, 100, 5, 5, 4), (5, NEVER - 3, 5, 0, 2),
            (5, NEVER - 3, 5, 0, 3), (6, 100, 5, 0, 4), (7, 100, 5, 0, 4)):
        end = min(start + allowed, NEVER)
        results.append(0 if number < 6 and start + max(expired, arrival) < end else 2)
    show("retention", *results)


def limits():
    """The largest packet with a long header, whose Length field stays below 2^14."""
    packet = seal_long(Keys(V1, bytes(32)), HANDSHAKE, V1, b"", b"", b"", 0, 1, bytes(16366))
    show("impossible", 0, "bytes, largest", len(packet), hashlib.sha256(packet).hexdigest())
    # RFC 9001 6.6 for AEAD_AES_128_GCM.
    show("limits", 1 << 23, 1 << 52)
    # First byte, version, two empty IDs, token with its length, Length field, number and tag.
    show("overheads", *(1 + 4 + 2 + len(integer(token)) + token + 2 + 1 + 16 for token in (0, 63, 64, 16383, 16384)))


def main():
    sys.stdout.reconfigure(newline="\n")
    examples()
    limits()
    coalesced(2000)
    gathered(3000)
    reserved()
    hostile()
    headers(60000)
    noise(20000)
    updates(V1, 12000, 61)
    updates(V2, 12000, 62)
    retention()


main()
if AIOQUIC:
    print("aioquic sealed and opened", checked, "packets with the same bytes")
