# Independent model of the two messages on a request stream (RFC 9114 section 4.1) for
# scripts/probes/http3-exchange. It judges complete streams, while the library reads
# them in pieces, and uses the models of ../http3-message and ../http3-qpack for the
# sections. It prints what verify.slg has to print: python model.py > verify.stdout.txt
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = open(os.path.join(HERE, 'verify.slg'), encoding='utf-8').read()
SPEC = importlib.util.spec_from_file_location('message', os.path.join(HERE, '..', 'http3-message', 'model.py'))
message = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(message)
qpack = message.qpack

LIMITS = (200, 400, 8)
DATA, HEADERS, PUSH_PROMISE, UNKNOWN = 0, 1, 5, 0x21
# CANCEL_PUSH, SETTINGS, GOAWAY, MAX_PUSH_ID and four types of HTTP/2.
FORBIDDEN = {3, 4, 7, 13, 2, 6, 8, 9}
FRAME_UNEXPECTED, FRAME_ERROR, EXCESSIVE_LOAD, ID_ERROR = 0x105, 0x106, 0x107, 0x108
REQUEST_INCOMPLETE, MESSAGE_ERROR, DECOMPRESSION_FAILED = 0x10d, 0x10e, 0x200


class Refused(Exception):
    def __init__(self, code, connection=True):
        self.code, self.connection = code, connection


class TooLarge(Exception):
    pass


def number(data, position):
    """An integer of RFC 9000 section 16 and the position behind it."""
    if position < len(data):
        length = 1 << (data[position] >> 6)
        if position + length <= len(data):
            return int.from_bytes(data[position:position + length], 'big') % (1 << 8 * length - 2), position + length
    raise Refused(FRAME_ERROR)


def write(value):
    form = next(form for form in range(4) if value < 1 << (8 << form) - 2)
    return (value | form << (8 << form) - 2).to_bytes(1 << form, 'big')


def frame(kind, payload):
    return write(kind) + write(len(payload)) + payload


def pattern(length):
    return bytes(index % 251 for index in range(length))


def checksum(octets, start=1):
    for octet in octets:
        start = (start * 31 + octet) % 1000003
    return start


def lines(fields):
    return b''.join(b' ' + name + b'=' + value for name, value in fields)


class Message:
    """What a client reads for a request with this method, or what a server reads for '-'."""

    def __init__(self, method, carried=0):
        self.method, self.client = method, method != '-'
        self.log, self.content, self.trailers = b'', b'', None
        self.expected, self.skipped = None, carried
        self.has_head = self.tunnel = self.malformed = False

    def read(self, data):
        """The whole stream. Returns the outcome."""
        try:
            self.frames(data)
            self.finish()
        except TooLarge:
            self.log += b' too large'
            return 'too large'
        except Refused as error:
            self.log += b' error %d of the %s' % (error.code, b'connection' if error.connection else b'stream')
            # Both show only at the end of the stream.
            if error.code in (FRAME_ERROR, MESSAGE_ERROR) and self.has_head and not self.malformed and self.missing():
                self.log += b' missing=%d' % self.missing()
            return 'closed' if error.connection else 'reset'
        self.log += b' end'
        return 'ended'

    def text(self):
        text = self.log
        if not self.malformed:
            text += b' content=%d:%d' % (len(self.content), checksum(self.content)) if self.has_head else b''
            text += b' skipped=%d' % self.skipped if self.skipped else b''
        return text if self.trailers is None else text + b' trailers' + lines(self.trailers)

    def missing(self):
        return max((self.expected or 0) - len(self.content), 0)

    def frames(self, data):
        position = 0
        while position < len(data):
            kind, start = number(data, position)
            length, start = number(data, start)
            payload = data[start:start + length]
            self.frame(kind, length, payload)
            if len(payload) < length:
                raise Refused(FRAME_ERROR)
            position = start + length

    def frame(self, kind, length, payload):
        if kind == DATA:
            if not self.has_head or self.trailers is not None:
                raise Refused(FRAME_UNEXPECTED)
            if payload:
                self.content += payload
                self.skipped = 0
                if self.expected is not None and len(self.content) > self.expected:
                    self.refuse_message()
            elif length == 0:
                self.skip()
        elif kind == HEADERS:
            if self.trailers is not None or self.tunnel:
                raise Refused(FRAME_UNEXPECTED)
            if length > LIMITS[0]:
                self.too_large()
            if len(payload) == length:
                self.section(payload)
        elif kind == PUSH_PROMISE and self.client and not self.tunnel:
            raise Refused(ID_ERROR)
        elif kind in FORBIDDEN or kind == PUSH_PROMISE:
            raise Refused(FRAME_UNEXPECTED)
        else:
            self.skip()

    def skip(self):
        """An element without any effect (RFC 9114 section 10.5)."""
        if self.skipped == 4096:
            raise Refused(EXCESSIVE_LOAD)
        self.skipped += 1

    def too_large(self):
        raise Refused(EXCESSIVE_LOAD, connection=False) if self.has_head else TooLarge

    def refuse_message(self):
        # How much content the program has got until then depends on the pieces.
        self.malformed = self.has_head
        raise Refused(MESSAGE_ERROR, connection=False)

    def section(self, payload):
        try:
            fields = qpack.decode(payload, 0, len(payload), LIMITS)
        except qpack.TooLarge:
            self.too_large()
        except qpack.Refused as error:
            raise Refused(DECOMPRESSION_FAILED, error.connection)
        try:
            if self.has_head:
                self.trailers = message.trailers(fields)
            else:
                self.skipped = 0
                self.reply(fields) if self.client else self.request(fields)
        except message.Malformed:
            self.refuse_message()

    def head(self, name, length, fields):
        self.log += b' %s%s' % (name, b' any length' if length is None else b' length=%d' % length) + lines(fields)

    def request(self, fields):
        method, *_, length, others = message.request(fields)
        self.has_head, self.tunnel, self.expected = True, method == b'CONNECT', length
        self.head(method, length, others)

    def reply(self, fields):
        status, _, length, tunnel = message.reply(self.method, fields)
        self.has_head, self.tunnel, self.expected = status >= 200, tunnel, length
        self.head(b'%d' % status, length, fields[1:])

    def finish(self):
        if not self.has_head:
            raise Refused(MESSAGE_ERROR if self.client else REQUEST_INCOMPLETE, connection=False)
        if self.expected is not None and len(self.content) < self.expected:
            raise Refused(MESSAGE_ERROR, connection=False)


def octets_of(text):
    """The method and the octets of a stream that is written in words."""
    method, *words = text.split(' ')
    data = b''
    for word in words:
        kind, rest = word[0], word[1:]
        if kind == 'H':
            data += frame(HEADERS, message.encoded(message.parse(rest)))
        elif kind == 'X':
            data += bytes.fromhex(rest)
        elif kind in 'NE':
            data += frame(UNKNOWN if kind == 'N' else DATA, b'') * int(rest)
        else:
            data += frame(DATA if kind == 'D' else UNKNOWN, pattern(int(rest)))
    return method, data


def calls(function):
    return re.findall(r'^    %s\("([^"]*)"\)$' % re.escape(function), SOURCE, re.M)


def show(text):
    method, data = octets_of(text)
    found = Message(method)
    found.read(data)
    print(f'{text} ->{found.text().decode()}')
    return len(data)


def streams():
    runs = 0
    for text in re.findall(r'^    showStream\(splits!, "([^"]*)"\)$', SOURCE, re.M):
        length = show(text)
        runs += (length + 1) * max(length, 1)
    print(f'other pieces: runs={runs} different=0')


def content():
    for text in calls('pieces'):
        show(text)
        print('pieces of 1 to 4096: runs=4096 different=0')


def damage(random, data):
    more = random.below(3)
    for _ in range(1 + more):
        kind, at, value = random.below(8), random.below(len(data) + 1), random.below(256)
        head, rest = data[:at], data[at:]
        if kind < 4:
            data = head + bytes([value]) + rest[1:]
        elif kind == 4:
            data = head + bytes([value]) + rest
        elif kind == 5:
            data = head + rest[1 + value % 4:]
        elif kind == 6:
            data = head + rest[:value] + rest
        else:
            data = head
    return data


def changes(label, name, rounds, seed):
    body = SOURCE.split(f'\n{name}: ', 1)[1].split('\n}\n', 1)[0]
    samples = [octets_of(text) for text in re.findall(r'push\("([^"]*)"\)', body)]
    random, outcomes, total = qpack.Random(seed), dict.fromkeys(('ended', 'reset', 'closed', 'too large'), 0), 1
    for round in range(1, rounds + 1):
        method, data = samples[random.below(len(samples))]
        found = Message(method)
        outcomes[found.read(damage(random, data))] += 1
        total = (checksum(found.text(), total) * 31 + 256) % 1000003
        if round % 20000 == 0:
            print(f'{round} {label}:', *(f'{key}={value}' for key, value in outcomes.items()), f'different=0 checksum={total}')


def yes(value):
    return 'yes' if value else 'no'


def sent(section, length, parts, answers):
    """The octets of a message with those of the parts that the length permits. Tells after
    each part whether it was permitted, and whether the message is complete."""
    data, left = frame(HEADERS, section), None if length < 0 else length
    answers.append(not left)
    for part in parts:
        permitted = left is None or part <= left
        if permitted:
            data += frame(DATA, pattern(part))
            left = None if left is None else left - part
        answers.append((part, permitted, not left))
    return data


def sending():
    for length, parts in re.findall(r'^    send\((-?\d+), "([\d ]*)"\)$', SOURCE, re.M):
        answers = []
        data = sent(pattern(3), int(length), [int(part) for part in parts.split()], answers)
        words = [f'{part} {yes(permitted)} {yes(complete)}' for part, permitted, complete in answers[1:]]
        print(f'length {length}: no head {yes(answers[0])}', *words, 'octets', data.hex())


def random_messages():
    random, complete, refused, total = qpack.Random(9110), 0, 0, 1
    for _ in range(20000):
        section, length = pattern(random.below(100)), random.below(4000) - 1000
        answers = []
        # An interim head first.
        data = frame(HEADERS, pattern(9)) if length % 5 == 0 else b''
        data += sent(section, length, [random.below(1500) for _ in range(random.below(6))], answers)
        refused += sum(not permitted for _, permitted, _ in answers[1:])
        complete += answers[-1][2] if len(answers) > 1 else answers[0]
        total = (checksum(data, total) * 31 + 256) % 1000003
    print(f'random messages: complete={complete} refused={refused} not sound=0 checksum={total}')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    streams()
    content()
    changes('changed responses', 'responses', 100000, 9114)
    changes('changed requests', 'requests', 20000, 9204)
    sending()
    random_messages()
    for carried, text in re.findall(r'^    crowd\((\d+), "([^"]*)"\)$', SOURCE, re.M):
        method, data = octets_of(text)
        found = Message(method, int(carried))
        found.read(data)
        print(f'{carried} before {text} ->{found.text().decode()}')
        print('other pieces: runs=8 different=0')
