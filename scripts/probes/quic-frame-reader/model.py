"""Independent model of QUIC frames (RFC 9000 12.4 and 19, RFC 9221).

python model.py > verify.stdout.txt    writes the expected output of verify.slg
"""
import hashlib
import sys

FRAME_ENCODING_ERROR, PROTOCOL_VIOLATION = 7, 10
HIGHEST = (1 << 62) - 1
STREAMS = 1 << 60

# The frames that consist of integers only, with their fields in the order of RFC 9000 19.
INTEGERS = {
    0x04: "id value offset", 0x05: "id value", 0x10: "value", 0x11: "id value", 0x12: "value", 0x13: "value",
    0x14: "value", 0x15: "id value", 0x16: "value", 0x17: "value", 0x19: "id"}

# Table 3 of RFC 9000 12.4 and RFC 9221 4: the packets that may carry a type, and N for "not ack-eliciting".
PACKETS = {
    (0x00,): "IH01 N", (0x01,): "IH01", (0x02, 0x03): "IH1 N", (0x04,): "01", (0x05,): "01", (0x06,): "IH1",
    (0x07,): "1", tuple(range(0x08, 0x10)): "01", (0x10,): "01", (0x11,): "01", (0x12, 0x13): "01", (0x14,): "01",
    (0x15,): "01", (0x16, 0x17): "01", (0x18,): "01", (0x19,): "01", (0x1A,): "01", (0x1B,): "1", (0x1C,): "IH01 N",
    (0x1D,): "01 N", (0x1E,): "1", (0x30, 0x31): "01"}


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


class Journal:
    def __init__(self):
        self.hash = hashlib.sha256()

    def note(self, *values):
        for value in values:
            self.hash.update(value.to_bytes(8, "big"))


class Refused(Exception):
    pass


class Cursor:
    def __init__(self, data, position):
        self.data, self.position = data, position

    def take(self, count):
        start = self.position
        if count > len(self.data) - start:
            raise Refused(FRAME_ENCODING_ERROR)
        self.position += count
        return start

    def integer(self):
        start = self.take(1)
        size = 1 << (self.data[start] >> 6)
        self.take(size - 1)
        return int.from_bytes(self.data[start:start + size], "big") & (1 << 8 * size - 2) - 1


def parse(payload, position):
    """The fields of the frame at `position` and the ranges of an ACK."""
    cursor = Cursor(payload, position)
    frame = dict(kind=cursor.integer(), id=0, offset=0, value=0, delay=0, start=0, length=0, fin=0)
    kind, ranges, sound = frame["kind"], [], True
    if kind < 64 and cursor.position != position + 1:
        raise Refused(PROTOCOL_VIOLATION)

    def data(length):
        frame.update(start=cursor.take(length), length=length)

    if kind == 0x00:
        while cursor.position < len(payload) and payload[cursor.position] == 0:
            cursor.position += 1
        frame.update(start=position, length=cursor.position - position)
    elif kind in (0x02, 0x03):
        largest, frame["delay"], count = cursor.integer(), cursor.integer(), cursor.integer()
        frame.update(value=largest, start=cursor.position)
        smallest = largest - cursor.integer()
        ranges.append((smallest, largest + 1))
        while count and smallest >= 0:
            largest = smallest - cursor.integer() - 2
            smallest = largest - cursor.integer()
            ranges.append((smallest, largest + 1))
            count -= 1
        sound = smallest >= 0
        frame["length"] = cursor.position - frame["start"]
        for _ in range(3 if kind == 0x03 else 0):
            cursor.integer()
    elif kind in INTEGERS:
        for name in INTEGERS[kind].split():
            frame[name] = cursor.integer()
        sound = kind not in (0x12, 0x13, 0x16, 0x17) or frame["value"] <= STREAMS
    elif kind == 0x06:
        frame["offset"] = cursor.integer()
        data(cursor.integer())
    elif kind == 0x07:
        data(cursor.integer())
        sound = frame["length"] > 0
    elif 0x08 <= kind <= 0x0F:
        frame["id"] = cursor.integer()
        frame["offset"] = cursor.integer() if kind & 4 else 0
        data(cursor.integer() if kind & 2 else len(payload) - cursor.position)
        frame["fin"] = kind & 1
    elif kind == 0x18:
        frame["id"], frame["value"] = cursor.integer(), cursor.integer()
        data(payload[cursor.take(1)])
        cursor.take(16)
        sound = 1 <= frame["length"] <= 20 and frame["value"] <= frame["id"]
    elif kind in (0x1A, 0x1B):
        data(8)
    elif kind in (0x1C, 0x1D):
        frame["value"] = cursor.integer()
        frame["id"] = cursor.integer() if kind == 0x1C else 0
        data(cursor.integer())
    elif kind in (0x30, 0x31):
        data(cursor.integer() if kind == 0x31 else len(payload) - cursor.position)
    elif kind not in (0x01, 0x1E):
        raise Refused(FRAME_ENCODING_ERROR)
    if (kind == 0x06 or 0x08 <= kind <= 0x0F) and frame["offset"] + frame["length"] > HIGHEST:
        sound = False
    if not sound:
        raise Refused(FRAME_ENCODING_ERROR)
    return [*frame.values(), cursor.position], ranges


class Tally:
    """Digests what a payload contains up to its end or to the first refusal."""

    def __init__(self):
        self.journal, self.payloads = Journal(), 0
        self.results = {"frames": 0, FRAME_ENCODING_ERROR: 0, PROTOCOL_VIOLATION: 0}

    def decide(self, payload):
        self.payloads += 1
        position = 0
        while position < len(payload):
            try:
                fields, ranges = parse(payload, position)
            except Refused as refusal:
                self.results[refusal.args[0]] += 1
                self.journal.note(refusal.args[0])
                return
            self.results["frames"] += 1
            self.journal.note(*fields)
            for start, end in ranges:
                self.journal.note(start, end)
            position = fields[-1]

    def show(self, name):
        print(name, self.payloads, "payloads", *self.results.values(), self.journal.hash.hexdigest())


def least(value):
    return next(size for size in (1, 2, 4, 8) if value < 1 << 8 * size - 2)


def integer(value, size=None):
    size = size or least(value)
    return (value | {1: 0, 2: 1, 4: 2, 8: 3}[size] << 8 * size - 2).to_bytes(size, "big")


def spread(random, value):
    """An integer in its shortest encoding or in a longer one."""
    size = least(value)
    while size < 8 and random.below(4) == 0:
        size *= 2
    return integer(value, size)


def counted(random, data):
    """Data behind its length, which is sometimes wrong."""
    return spread(random, random.value() if random.below(16) == 0 else len(data)) + data


def acknowledgement(random, kind):
    result = spread(random, random.value()) + spread(random, random.value())
    count = random.below(6)
    result += spread(random, random.value() if random.below(16) == 0 else count)
    for _ in range(2 * count + 1):
        result += spread(random, random.value() if random.below(8) == 0 else random.below(4))
    for _ in range(3 if kind == 3 else 0):
        result += spread(random, random.value())
    return result


def connection_id(random):
    sequence, retire = random.value(), random.value()
    if retire > sequence and random.below(4) > 0:
        retire = sequence
    result = spread(random, sequence) + spread(random, retire)
    length = random.below(256) if random.below(8) == 0 else 1 + random.below(20)
    return result + bytes([length]) + random.bytes(min(length, 22)) + random.bytes(16)


def random_kind(random):
    choice = random.below(40)
    if choice < 31:
        return choice
    if choice < 35:
        return 48 + choice % 2
    if choice < 38:
        return (2, 3, 24)[choice - 35]
    return 31 + random.below(17) if choice == 38 else 50 + random.below(100)


def random_frame(random):
    kind = random_kind(random)
    result = integer(kind, 2 << random.below(3)) if random.below(32) == 0 else integer(kind)
    if kind == 0x00:
        return result + bytes(random.below(20))
    if kind in (0x02, 0x03):
        return result + acknowledgement(random, kind)
    if kind in INTEGERS:
        for _ in INTEGERS[kind].split():
            result += spread(random, random.value())
        return result
    if kind == 0x18:
        return result + connection_id(random)
    if kind in (0x1A, 0x1B):
        return result + random.bytes(8)
    if kind in (0x01, 0x1E):
        return result
    if kind in (0x06, 0x1D) or 0x08 <= kind <= 0x0F:
        result += spread(random, random.value())
    if kind == 0x1C or 0x0C <= kind <= 0x0F:
        result += spread(random, random.value())
    if kind == 0x1C:
        result += spread(random, random.value())
    data = random.bytes(random.below(12))
    if kind in (0x06, 0x07, 0x0A, 0x0B, 0x0E, 0x0F, 0x1C, 0x1D, 0x31):
        return result + counted(random, data)
    return result + data


def valid(count):
    """Payloads of one to four frames."""
    random, tally = Random(5), Tally()
    for _ in range(count):
        tally.decide(b"".join(random_frame(random) for _ in range(1 + random.below(4))))
    tally.show("frames")


def damaged(count):
    """Every beginning of a payload of one frame, and two changes of every byte."""
    random, tally = Random(6), Tally()
    for _ in range(count):
        payload = random_frame(random)
        for length in range(len(payload)):
            tally.decide(payload[:length])
        for position in range(len(payload)):
            for _ in range(2):
                changed = bytearray(payload)
                changed[position] ^= 1 + random.below(255)
                tally.decide(bytes(changed))
    tally.show("damaged")


def noise(count):
    """Random bytes, most of them small so that they often mean something."""
    random, tally = Random(7), Tally()
    for _ in range(count):
        length = random.below(40)
        tally.decide(bytes(random.below((4, 64, 50, 256)[random.below(4)]) for _ in range(length)))
    tally.show("noise")


def large():
    """The payloads that ask for most work within 65,000 bytes."""
    start = b"\2" + integer(HIGHEST) + integer(0, 2)
    for name, payload in (
            ("padding", bytes(65000)),
            ("pings", b"\1" * 65000),
            ("ranges", start + integer(32492) + bytes(64985)),
            ("endless", start + integer(HIGHEST) + bytes(64981))):
        assert len(payload) == 65000
        tally = Tally()
        tally.decide(payload)
        tally.show(name)


def edges():
    """Both sides of every limit."""
    token = bytes(range(16))
    full, most = integer(HIGHEST), integer(STREAMS)
    for payload in (
            # Types: the shortest encoding only, and no unknown ones.
            b"\1", integer(1, 2), integer(1, 4), integer(1, 8), b"\x1F", b"\x2F", b"\x32", integer(64), integer(64, 8),
            b"\x40", full, b"\x1E", bytes(3), bytes(3) + b"\1",
            # ACK: ranges end at packet 0, and the count is that of the ranges.
            b"\2\5\0\0\5", b"\2\5\0\0\6", b"\2\5\0\1\0\3\0", b"\2\5\0\1\0\4\0", b"\2\5\0\1\0\3\1", b"\2\5\0\1\5\0\0",
            b"\2\5\0\2\0\0\0", b"\2\5\0\1\0\0", b"\2\5\0\0", b"\2" + full + b"\0\0" + full, b"\2" + full + full + b"\0\0",
            b"\2" + full + b"\0\1\0" + full + b"\0", b"\2" + full + b"\0\1\0\0" + full, b"\2\5\0" + full + b"\0\0\0",
            b"\3\5\0\0\0\1\2\3", b"\3\5\0\0\0\1\2",
            # Data ends below 2^62 and inside the payload.
            b"\6" + full + b"\0", b"\6" + full + b"\1\xAA", b"\6" + integer(HIGHEST - 1) + b"\1\xAA", b"\6\0\2\xAA",
            b"\6\0" + full, b"\x08\4", b"\x09\4\xAA\xBB", b"\x0A\4\1\xAA\xBB", b"\x0A\4\2\xAA", b"\x0B\4\0",
            b"\x0C\4" + full, b"\x0C\4" + full + b"\xAA", b"\x0F\4" + full + b"\0", b"\x0E\4" + full + b"\1\xAA",
            b"\x0F\4" + integer(HIGHEST - 1) + b"\1\xAA", b"\x30", b"\x30\xAA\xBB", b"\x31\1\xAA\xBB", b"\x31\3\xAA\xBB",
            # At least one byte of token, at most 2^60 streams.
            b"\7\0", b"\7\1\xAA", b"\x10" + full, b"\x12" + most, b"\x12" + integer(STREAMS + 1), b"\x13" + most,
            b"\x13" + integer(STREAMS + 1), b"\x16" + most, b"\x16" + integer(STREAMS + 1), b"\x17" + most,
            b"\x17" + integer(STREAMS + 1), b"\x14" + full, b"\x11\4" + full, b"\x15\4" + full, b"\4\1\2\3", b"\5\1\2",
            # Connection IDs of 1 to 20 bytes, and nothing newer than itself retired.
            b"\x18\5\5\1\xAA" + token, b"\x18\5\6\1\xAA" + token, b"\x18\5\0\0" + token,
            b"\x18\5\0\x14" + bytes(20) + token, b"\x18\5\0\x15" + bytes(21) + token, b"\x18\5\0\1\xAA" + token[1:],
            b"\x18\5\0", b"\x19" + full, b"\x1A" + token[:8], b"\x1A" + token[:7], b"\x1B" + token[:8],
            b"\x1C\7\x18\2no", b"\x1C\7\x18\3no", b"\x1D\7\2no", b"\x1D\7"):
        try:
            fields, ranges = parse(payload, 0)
            result = [*fields, *(f"{start}-{end}" for start, end in ranges)]
        except Refused as refusal:
            result = ["error", refusal.args[0]]
        print(payload.hex(), *result)


def permissions():
    """For the types 0 to 63: the packet kinds that may carry them, and which are ack-eliciting."""
    names = {kind: packets for kinds, packets in PACKETS.items() for kind in kinds}
    for packet in "I0H..1.":
        print(packet, "".join("1" if packet in names.get(kind, "") else "0" for kind in range(64)))
    print("E", "".join("0" if "N" in names.get(kind, "") else "1" for kind in range(64)))


def codes():
    """The transport error codes 0x00 to 0x10 in the order of RFC 9000 20.1, VERSION_NEGOTIATION_ERROR
    of RFC 9368, and CRYPTO_ERROR with the smallest and the largest alert."""
    print("codes", *range(0x12), 0x100, 0x1FF)


def main():
    sys.stdout.reconfigure(newline="\n")
    codes()
    edges()
    permissions()
    valid(60000)
    damaged(3000)
    noise(60000)
    large()


main()
