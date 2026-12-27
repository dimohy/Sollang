"""Independent model of QUIC transport parameters (RFC 9000 18 and 7.4, RFC 9221 3, RFC 9368).

python model.py > verify.stdout.txt    writes the expected output of verify.slg
python model.py --aioquic              also compares every server encoding with aioquic
"""
import hashlib
import sys

NEVER = (1 << 64) - 1
HIGHEST = (1 << 62) - 1
STREAMS = 1 << 60
V1, V2 = 0x00000001, 0x6B3343CF

# Integers: field, value when absent, lowest and highest value on the wire (RFC 9000 18.2 and 4.6, RFC 9221 3).
INTEGERS = {
    0x01: ("idle", 0, 0, HIGHEST), 0x03: ("udp", 65527, 1200, HIGHEST), 0x04: ("data", 0, 0, HIGHEST),
    0x05: ("local", 0, 0, HIGHEST), 0x06: ("remote", 0, 0, HIGHEST), 0x07: ("unidirectional", 0, 0, HIGHEST),
    0x08: ("streams", 0, 0, STREAMS), 0x09: ("streams_unidirectional", 0, 0, STREAMS), 0x0A: ("exponent", 3, 0, 20),
    0x0B: ("ack_delay", 25, 0, (1 << 14) - 1), 0x0E: ("identifiers", 2, 2, HIGHEST), 0x20: ("datagram", 0, 0, HIGHEST)}
SERVER_ONLY = (0x00, 0x02, 0x0D, 0x10)
MIGRATION, SOURCE, VERSIONS = 0x0C, 0x0F, 0x11
FIELDS = ("idle udp data local remote unidirectional streams streams_unidirectional exponent ack_delay migration "
          "identifiers source versions datagram").split()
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

    def value(self):
        """Small, spread over all sizes, or close to a limit."""
        choice = self.below(8)
        if choice == 0:
            return self.below(4)
        if choice == 2:
            return self.below(1 << 14)
        if choice == 3:
            return self.below(1 << 30)
        if choice == 4:
            return self.below(1 << 30) << 32 | self.below(1 << 30) << 2 | self.below(4)
        if choice == 5:
            return HIGHEST - self.below(3)
        if choice == 6:
            return STREAMS - 1 + self.below(3)
        return self.below(64)


class Refused(Exception):
    """A TRANSPORT_PARAMETER_ERROR."""


def least(value):
    return next(size for size in (1, 2, 4, 8) if value < 1 << 8 * size - 2)


def integer(value, size=None):
    size = size or least(value)
    return (value | {1: 0, 2: 1, 4: 2, 8: 3}[size] << 8 * size - 2).to_bytes(size, "big")


def read_integer(data):
    """An integer and the bytes after it."""
    size = 1 << (data[0] >> 6) if data else 1
    if len(data) < size:
        raise Refused
    return int.from_bytes(data[:size], "big") & (1 << 8 * size - 2) - 1, data[size:]


def split(data):
    """The parameters as pairs of ID and value."""
    pairs = []
    while data:
        identifier, data = read_integer(data)
        length, data = read_integer(data)
        if length > len(data):
            raise Refused
        pairs.append((identifier, data[:length]))
        data = data[length:]
    return pairs


def decode(data):
    pairs = split(data)
    values = dict(pairs)
    if len(values) != len(pairs) or SOURCE not in values or any(key in values for key in SERVER_ONLY):
        raise Refused
    result = {"migration": MIGRATION in values, "source": values[SOURCE], "versions": None}
    for identifier, (name, absent, lowest, highest) in INTEGERS.items():
        number, rest = read_integer(values[identifier]) if identifier in values else (absent, b"")
        if rest or not lowest <= number <= highest:
            raise Refused
        result[name] = number
    result["idle"] = result["idle"] * 1000 if 0 < result["idle"] * 1000 <= NEVER else NEVER
    result["ack_delay"] *= 1000
    if len(result["source"]) > 20 or values.get(MIGRATION):
        raise Refused
    if VERSIONS in values:
        information = values[VERSIONS]
        if len(information) % 4 or not information:
            raise Refused
        chosen, *available = [int.from_bytes(information[at:at + 4], "big") for at in range(0, len(information), 4)]
        if 0 in available or chosen not in available:
            raise Refused
        result["versions"] = (chosen, *available)
    return result


def encode_server(values, original, retry, token):
    """In the order of the IDs, without what the client assumes anyway."""
    entries = {0x00: original, 0x02: token, SOURCE: values["source"]}
    for identifier, (name, absent, _, highest) in INTEGERS.items():
        value = values[name]
        if name == "idle":
            value = 0 if value == NEVER else (value + 999) // 1000
        if name == "ack_delay":
            value = (value + 999) // 1000
        if min(value, highest) != absent:
            entries[identifier] = integer(min(value, highest))
    if values["migration"]:
        entries[MIGRATION] = b""
    if retry:
        entries[0x10] = retry
    if values["versions"]:
        entries[VERSIONS] = b"".join(version.to_bytes(4, "big") for version in values["versions"])
    result = b"".join(integer(key) + integer(len(entries[key])) + entries[key] for key in sorted(entries))
    if AIOQUIC:
        compare(entries, result)
    return result


def compare(entries, encoded):
    """aioquic must write the same bytes for the same values, and read back what it was given."""
    global checked
    from aioquic.buffer import Buffer
    from aioquic.quic import packet

    names = {key: name for key, (name, _) in packet.PARAMS.items()}
    given = packet.QuicTransportParameters()
    for key, value in entries.items():
        if key in INTEGERS:
            value = read_integer(value)[0]
        elif key == MIGRATION:
            value = True
        elif key == VERSIONS:
            chosen, *available = [int.from_bytes(value[at:at + 4], "big") for at in range(0, len(value), 4)]
            value = packet.QuicVersionInformation(chosen_version=chosen, available_versions=available)
        setattr(given, names[key], value)
    buffer = Buffer(capacity=4096)
    packet.push_quic_transport_parameters(buffer, given)
    assert sorted(split(buffer.data)) == sorted(split(encoded))
    assert packet.pull_quic_transport_parameters(Buffer(data=encoded)) == given
    checked += 1


class Journal:
    def __init__(self):
        self.hash, self.accepted, self.refused = hashlib.sha256(), 0, 0

    def note(self, *values):
        for value in values:
            self.hash.update(value.to_bytes(8, "big"))

    def data(self, value):
        self.note(len(value))
        self.hash.update(value)

    def decide(self, data):
        try:
            values = decode(data)
        except Refused:
            self.refused += 1
            self.note(8)
            return
        self.accepted += 1
        for name in FIELDS:
            if name == "source":
                self.data(values[name])
            elif name == "versions":
                self.note(len(values[name] or ()), *(values[name] or ()))
            else:
                self.note(int(values[name]))

    def show(self, name):
        print(name, self.accepted, self.refused, self.hash.hexdigest())


def edges():
    """Both sides of every limit. All but the first ones contain a source connection ID."""
    source = b"\x0F\0"
    long = bytes(range(21))
    several = b"".join(version.to_bytes(4, "big") for version in (V1, V2, V1, 0x1A2A3A4A))
    for data in (
            # The source connection ID has to be there, with at most 20 bytes.
            b"", source, b"\x0F\x14" + long[:20], b"\x0F\x15" + long, b"\x0F", b"\x0F\1", b"\x0F" + integer(HIGHEST),
            # What only a server sends.
            *(source + case for case in (
                b"\0\0", b"\0\1\xAA", b"\2\x10" + long[:16], b"\x0D\0", b"\x10\0",
                # max_idle_timeout: none for 0 and for more microseconds than there are.
                b"\1\1\0", b"\1\1\1", b"\1\x08" + integer(NEVER // 1000), b"\1\x08" + integer(NEVER // 1000 + 1),
                b"\1\x08" + integer(HIGHEST),
                # max_udp_payload_size from 1,200, ack_delay_exponent to 20, max_ack_delay below 2^14.
                b"\3\2" + integer(1199), b"\3\2" + integer(1200), b"\3\4" + integer(65528), b"\3\x08" + integer(HIGHEST),
                b"\x0A\1\x14", b"\x0A\1\x15", b"\x0B\1\0", b"\x0B\2" + integer(16383), b"\x0B\4" + integer(16384),
                # Flow control has no limit, streams end at 2^60.
                b"\4\x08" + integer(HIGHEST), b"\5\x08" + integer(HIGHEST), b"\6\x08" + integer(HIGHEST),
                b"\7\x08" + integer(HIGHEST), b"\x08\x08" + integer(STREAMS), b"\x08\x08" + integer(STREAMS + 1),
                b"\x09\x08" + integer(STREAMS), b"\x09\x08" + integer(STREAMS + 1),
                # disable_active_migration is empty, active_connection_id_limit at least 2.
                b"\x0C\0", b"\x0C\1\0", b"\x0E\1\1", b"\x0E\1\2", b"\x0E\x08" + integer(HIGHEST),
                b"\x20\4" + integer(65535), b"\x20\x08" + integer(HIGHEST),
                # Version information: whole versions, none of them 0, the chosen one among the others.
                b"\x11\0", b"\x11\4" + several[:4], b"\x11\x08" + several[:8], b"\x11\x0C" + several[:12],
                b"\x11\x10" + several, b"\x11\x0E" + several[:14], b"\x11\x08" + bytes(8),
                b"\x11\x0C" + several[:4] + bytes(4) + several[:4],
                # An integer fills its parameter exactly, in any encoding.
                b"\4\0", b"\4\2\5\0", b"\4\1\x40\5", b"\4\x08" + integer(5, 8), b"\4\2\5",
                # No parameter twice, known or not, and unknown ones are ignored.
                source, b"\4\1\5\4\1\5", b"\4\1\5" + integer(4, 2) + b"\1\6", b"\x1B\0", b"\x1B\3\xAA\xBB\xCC\x1B\0",
                integer(0x2AB2) + b"\0" + integer(HIGHEST) + b"\1\xAA"))):
        try:
            values = decode(data)
            values["source"] = values["source"].hex() or "-"
            values["versions"] = ",".join(map(str, values["versions"] or ())) or "-"
            result = [int(values[name]) if name == "migration" else values[name] for name in FIELDS]
        except Refused:
            result = ["error 8"]
        print(data.hex() or "-", *result)


def spread(random, value):
    """An integer in its shortest encoding or in a longer one."""
    size = least(value)
    while size < 8 and random.below(4) == 0:
        size *= 2
    return integer(value, size)


def some_version(random):
    choice = random.below(64)
    if choice < 2:
        return choice * 4096
    return 1 + random.below(1 << 30) if choice < 20 else V1 if choice < 42 else V2


def random_versions(random):
    """The chosen version and up to four available ones, which include it most of the time."""
    versions = [some_version(random) for _ in range(1 + random.below(5))]
    if random.below(8) > 0:
        versions.append(versions[0])
    data = b"".join(version.to_bytes(4, "big") for version in versions)
    return data[:-1] if random.below(32) == 0 else data


def random_entry(random, identifier):
    """A parameter, most of the time with a value that is allowed."""
    if identifier in INTEGERS:
        lowest, highest = INTEGERS[identifier][2:]
        value = random.value()
        if random.below(16) > 0:
            value = min(max(value, lowest), highest)
        data = spread(random, value)
    elif identifier == SOURCE:
        data = random.bytes(random.below(21 if random.below(16) > 0 else 24))
    elif identifier == VERSIONS:
        data = random_versions(random)
    elif identifier == MIGRATION:
        data = bytes(1 if random.below(32) == 0 else 0)
    else:
        data = random.bytes(random.below(20))
    length = random.value() if random.below(128) == 0 else len(data)
    return spread(random, identifier) + spread(random, length) + data


KNOWN = (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 17, 32, 27)


def random_parameters(random):
    """About half of the known parameters in some order, rarely one that must not be there."""
    start = random.below(16)
    result = b""
    for step in range(16):
        identifier = KNOWN[(start + 7 * step) % 16]
        if random.below(32) < (31 if identifier == SOURCE else 16):
            result += random_entry(random, identifier)
    if random.below(4) == 0:
        result += random_entry(random, 31 * (1 + random.below(1 << 20)) + 27)
    if random.below(24) == 0:
        result += random_entry(random, SERVER_ONLY[random.below(4)])
    if random.below(24) == 0:
        result += random_entry(random, KNOWN[random.below(16)])
    return result


def valid(count):
    random, journal = Random(11), Journal()
    for _ in range(count):
        journal.decide(random_parameters(random))
    journal.show("parameters")


def damaged(count):
    """Every beginning, and a change of every byte."""
    random, journal = Random(12), Journal()
    for _ in range(count):
        data = random_parameters(random)
        for length in range(len(data)):
            journal.decide(data[:length])
        for position in range(len(data)):
            changed = bytearray(data)
            changed[position] ^= 1 + random.below(255)
            journal.decide(bytes(changed))
    journal.show("damaged")


def noise(count):
    """Random bytes behind a source connection ID, most of them small."""
    random, journal = Random(13), Journal()
    for _ in range(count):
        length = random.below(16)
        journal.decide(b"\x0F\0" + bytes(random.below((4, 18, 64, 256)[random.below(4)]) for _ in range(length)))
    journal.show("noise")


def many(count):
    """As many unknown parameters as fit, and the same with one of them repeated."""
    data = b"\x0F\0" + b"".join(integer(1 << 20 | index * 7919 % 16384, 4) + b"\0" for index in range(count))
    for name, case in (("many", data), ("repeated", data + data[2:7])):
        journal = Journal()
        journal.decide(case)
        journal.show(f"{len(case)} bytes, {name}")


def server(count):
    """Encodings of random server parameters, the first ones in full."""
    random, journal = Random(14), Journal()
    for index in range(count):
        values = {name: INTEGERS[key][1] for key, (name, *_) in INTEGERS.items()}
        values.update(idle=NEVER, ack_delay=25000, migration=random.below(2) == 1, versions=None)
        for name in ("idle", "udp", "data", "local", "remote", "unidirectional", "streams", "streams_unidirectional",
                     "exponent", "ack_delay", "identifiers", "datagram"):
            if random.below(4) == 0:
                continue
            value = random.value()
            if name == "udp":
                value = 1200 + value % 64400
            if name == "exponent":
                value %= 21
            if name == "ack_delay":
                value %= 16383001
            if name == "identifiers":
                value = max(value, 2)
            if name == "data" and random.below(16) == 0:
                value = NEVER
            values[name] = value
        values["source"] = random.bytes(random.below(21))
        original, retry = random.bytes(random.below(21)), random.bytes(random.below(2) * (1 + random.below(20)))
        if random.below(2) == 1:
            values["versions"] = (V2, V1, V2) if random.below(2) == 1 else (V1, V2, V1)
        data = encode_server(values, original, retry, random.bytes(16))
        if index < 3:
            print("server", data.hex())
        journal.data(data)
    print("server", count, journal.hash.hexdigest())


def main():
    sys.stdout.reconfigure(newline="\n")
    edges()
    valid(40000)
    damaged(400)
    noise(40000)
    many(12999)
    server(20000)


main()
if AIOQUIC:
    print("aioquic wrote and read", checked, "server encodings with the same content")
