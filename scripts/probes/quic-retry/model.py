"""Independent model of Retry packets, address tokens, version negotiation and stateless resets
(RFC 9000 8.1, 10.3 and 17.2, RFC 9001 5.8, RFC 9369 3.3.3).

python model.py > verify.stdout.txt    writes the expected output of verify.slg
python model.py --aioquic              also compares every packet with aioquic
"""
import hashlib
import hmac
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

V1, V2 = 0x00000001, 0x6B3343CF
KEYS = {V1: ("be0c690b9f66575a1d766b54e368c84e", "461599d35d632bf2239825bb"),
        V2: ("8fb4b01b56ac48e260fbcbcead7ccc92", "d86969bc2d7c6d9990efb04a")}
LIFETIME = 10_000_000
NEVER = (1 << 64) - 1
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


def counted(data):
    return bytes([len(data)]) + data


def retry(version, original, destination, source, token):
    """`original` is the destination connection ID of the answered packet."""
    global checked
    # The type is 3 in version 1 and 0 in version 2 (RFC 9369 3.2), the unused bits are set.
    packet = bytes([0xFF if version == V1 else 0xCF]) + version.to_bytes(4, "big")
    packet += counted(destination) + counted(source) + token
    key, nonce = map(bytes.fromhex, KEYS[version])
    packet += AESGCM(key).encrypt(nonce, b"", counted(original) + packet)
    if AIOQUIC:
        from aioquic.quic.packet import encode_quic_retry, get_retry_integrity_tag

        assert get_retry_integrity_tag(packet[:-16], original, version) == packet[-16:]
        assert encode_quic_retry(version, source, destination, original, token, unused=15) == packet
        checked += 1
    return packet


def issue(secret, client, version, original, source, now):
    body = b"R" + now.to_bytes(8, "big") + counted(original)
    return body + hmac.digest(secret, body + client + version.to_bytes(4, "big") + source, "sha256")[:16]


def check(secret, client, version, source, token, now):
    """`source` is the connection ID that the client has from the Retry packet."""
    if not 26 <= len(token) <= 46 or token[:1] != b"R" or token[9] != len(token) - 26:
        return "Foreign", b""
    issued, original = int.from_bytes(token[1:9], "big"), token[10:-16]
    if not 0 <= now - issued <= LIFETIME or token != issue(secret, client, version, original, source, issued):
        return "Invalid", b""
    return "Valid", original


def examples():
    """RFC 9001 A.4 and RFC 9369 A.4, and a token with its limits."""
    original, source = bytes.fromhex("8394c8f03e515708"), bytes.fromhex("f067a5502a4262b5")
    for version in (V1, V2):
        print(retry(version, original, b"", source, b"token").hex())
    secret, client = bytes(range(32)), bytes([4, 192, 0, 2, 1]) + (4433).to_bytes(2, "big")
    token = issue(secret, client, V1, original, source, 1_000_000)
    print(token.hex())
    for name, now in (("now", 0), ("last", LIFETIME), ("late", LIFETIME + 1), ("early", -1)):
        result, identifier = check(secret, client, V1, source, token, 1_000_000 + now)
        print(name, result, *([identifier.hex()] if identifier else []))


def random_client(random):
    """Address and port as they are authenticated, with a mark for the family."""
    if random.below(2) == 0:
        return b"\4" + random.bytes(4) + random.below(65536).to_bytes(2, "big")
    parts = b"".join(random.below(65536).to_bytes(2, "big") for _ in range(9))
    random.below(1 << 30)  # for the flow and the scope, which are not authenticated
    return b"\6" + parts


def random_time(random):
    choice = random.below(3)
    if choice == 0:
        return random.below(1000)
    if choice == 1:
        return random.below(1 << 30) << 32 | random.below(1 << 30)
    return NEVER - random.below(20_000_000)


def random_delay(random):
    choice = random.below(12)
    return (0, 1, LIFETIME - 1, LIFETIME, LIFETIME + 1, -1)[choice] if choice < 6 else random.below(LIFETIME)


def bump(data, position, size):
    """The big-endian number of `size` bytes at `position` plus one, without a carry out of it."""
    number = (int.from_bytes(data[position:position + size], "big") + 1) % (1 << 8 * size)
    return data[:position] + number.to_bytes(size, "big") + data[position + size:]


def flows(count):
    """Initial packet, Retry packet, and the next Initial packet with something changed in most cases."""
    random, journal = Random(21), Journal()
    results = {"Valid": 0, "Invalid": 0, "Foreign": 0}
    for _ in range(count):
        first = 100 * random.below(2)
        secret = bytes(range(first, first + 32))
        client = random_client(random)
        version = V1 if random.below(2) == 0 else V2
        original, local = random.bytes(random.below(21)), random.bytes(random.below(21))
        source = random.bytes(1 + random.below(20))
        now = random_time(random)
        token = issue(secret, client, version, original, source, now)
        journal.data(retry(version, original, local, source, token))
        now = min(max(now + random_delay(random), 0), NEVER)
        change = random.below(16)
        if change == 6:
            position = random.below(len(token))
            token = token[:position] + bytes([token[position] ^ (1 << random.below(8))]) + token[position + 1:]
        if change == 7:
            token = token[:random.below(len(token))]
        if change == 8:
            token += random.bytes(1)
        if change == 9:
            secret = bump(secret, 31, 1)
        if change == 10:
            client = bump(client, 4, 1) if client[0] == 4 else bump(client, 15, 2)
        if change == 11:
            client = bump(client, len(client) - 2, 2)
        if change == 12:
            version = V2 if version == V1 else V1
        if change == 13:
            source = bump(source, len(source) - 1, 1)
        if change == 14:
            source = source[:-1]
        if change == 15:
            token = random.bytes(random.below(60))
            if token and random.below(2) == 0:
                token = b"R" + token[1:]
        result, identifier = check(secret, client, version, source, token, now)
        results[result] += 1
        journal.note(list(results).index(result))
        journal.data(identifier)
    print("flows", count, *results.values(), journal.hash.hexdigest())


def negotiations(count):
    """Answers to other versions, whose connection IDs can have up to 255 bytes."""
    global checked
    random, journal = Random(22), Journal()
    for _ in range(count):
        limit = 21 if random.below(2) == 0 else 256
        destination, source = random.bytes(random.below(limit)), random.bytes(random.below(limit))
        versions = [0xFF000000 + random.below(40) if random.below(4) == 0 else 1 + random.below(1 << 30)
                    for _ in range(random.below(6))]
        packet = bytes([0xC0 | random.below(64)]) + bytes(4) + counted(source) + counted(destination)
        packet += b"".join(version.to_bytes(4, "big") for version in versions)
        if AIOQUIC and limit == 21:
            from aioquic.buffer import Buffer
            from aioquic.quic.packet import QuicPacketType, encode_quic_version_negotiation, pull_quic_header

            header = pull_quic_header(Buffer(data=packet))
            assert header.packet_type == QuicPacketType.VERSION_NEGOTIATION and header.version == 0
            assert (header.destination_cid, header.source_cid) == (source, destination)
            assert header.supported_versions == versions
            assert encode_quic_version_negotiation(destination, source, versions)[1:] == packet[1:]
            checked += 1
        journal.data(packet)
    print("negotiations", count, journal.hash.hexdigest())


def reset(token, received, unpredictable):
    """One byte shorter than what it answers, with 21 to 42 bytes, or nothing."""
    size = min(received - 1, 42)
    if size < 21 or len(unpredictable) < size - 16:
        return b""
    return bytes([0x40 | unpredictable[0] & 0x3F]) + unpredictable[1:size - 16] + token


def resets():
    journal = Journal()
    key, identifier = bytes(range(32)), bytes(range(200, 212))
    print("token", hmac.digest(key, identifier, "sha256")[:16].hex())
    random = Random(23)
    for length in range(21):
        journal.data(hmac.digest(key, random.bytes(length), "sha256")[:16])
    token = random.bytes(16)
    received = [*range(48), 1200, 65527]
    print("sizes", *(len(reset(token, size, bytes(26))) for size in received))
    for size in received:
        unpredictable = random.bytes(26)
        for available in (26, 25, 5, 4, 0):
            packet = reset(token, size, unpredictable[:available])
            journal.note(1 if packet else 0)
            journal.data(packet)
    print("resets", journal.hash.hexdigest())
    # Any datagram of at least 21 bytes that ends with the token is a reset, and no other one.
    print("detected", "".join("1" if length >= 21 else "0" for length in range(16, 26)), "0" * 16)


def main():
    sys.stdout.reconfigure(newline="\n")
    examples()
    flows(20000)
    negotiations(5000)
    resets()


main()
if AIOQUIC:
    print("aioquic wrote and read", checked, "packets with the same bytes")
