# Independent model of HTTP/3 frames and unidirectional streams (RFC 9114 sections
# 4.1, 6.2 and 7, RFC 9204 sections 4.2 to 4.4) for scripts/probes/http3-frame. It
# judges complete inputs, while the library reads them in pieces. It prints what
# verify.slg has to print: python model.py > verify.stdout.txt
import os
import re
import sys

SOURCE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'verify.slg'), encoding='utf-8').read()

DATA, HEADERS, CANCEL_PUSH, SETTINGS, PUSH_PROMISE, GOAWAY, MAX_PUSH_ID = 0, 1, 3, 4, 5, 7, 13
# The last four are types of HTTP/2 that HTTP/3 forbids (RFC 9114 section 7.2.8).
KNOWN = {DATA, HEADERS, CANCEL_PUSH, SETTINGS, PUSH_PROMISE, GOAWAY, MAX_PUSH_ID, 2, 6, 8, 9}

STREAM_CREATION, CLOSED_CRITICAL_STREAM, FRAME_UNEXPECTED, FRAME_ERROR = 0x103, 0x104, 0x105, 0x106
EXCESSIVE_LOAD, ID_ERROR, SETTINGS_ERROR, MISSING_SETTINGS = 0x107, 0x108, 0x109, 0x10a
REQUEST_INCOMPLETE, MESSAGE_ERROR = 0x10d, 0x10e
ENCODER_STREAM_ERROR, DECODER_STREAM_ERROR = 0x201, 0x202

SERVER, CLIENT = 'server', 'client'
NO_LIMIT = 2 ** 64 - 1
LARGEST = 2 ** 62 - 1


class Refused(Exception):
    def __init__(self, code, connection=True):
        self.code, self.connection = code, connection
        # Stream errors are negative, as in verify.slg.
        self.result = code if connection else -code


def number(data, position):
    """An integer of RFC 9000 section 16 and the position behind it, or None if it is cut."""
    if position >= len(data):
        return None
    length = 1 << (data[position] >> 6)
    if position + length > len(data):
        return None
    return int.from_bytes(data[position:position + length], 'big') % (1 << 8 * length - 2), position + length


def write(value, form=0):
    while value >= 1 << (8 << form) - 2:
        form += 1
    return (value | form << (8 << form) - 2).to_bytes(1 << form, 'big')


def frame(data, position):
    """The type, the length and the start of the payload, or None if the header is cut."""
    kind = number(data, position)
    length = number(data, kind[1]) if kind else None
    return (kind[0], *length) if length else None


def request(role, data, limit, connects, events):
    """Appends the events of a complete request stream that `role` reads to `events`. With
    `connects` it becomes a tunnel as soon as its final header section was read. For a
    client a header section whose first octet is 1 modulo 4 is an interim one, so another
    one follows."""
    position = sections = 0
    tunnel = False
    while position < len(data):
        header = frame(data, position)
        if header is None:
            raise Refused(FRAME_ERROR)
        kind, length, start = header
        payload = data[start:start + length]
        if kind == DATA:
            if sections != 1:
                raise Refused(FRAME_UNEXPECTED)
            if payload:
                events.append(('content', payload))
            elif length == 0:
                events.append(('skipped', b''))
        elif kind == HEADERS:
            if sections == 2 or tunnel:
                raise Refused(FRAME_UNEXPECTED)
            sections += 1
            if length > limit:
                events.append(('too large', b''))
            elif len(payload) == length:
                events.append(('headers' if sections == 1 else 'trailers', payload))
                if role == CLIENT and sections == 1 and payload and payload[0] % 4 == 1:
                    sections = 0
                elif sections == 1:
                    tunnel = connects
        elif kind == PUSH_PROMISE and role == CLIENT and not tunnel:
            raise Refused(ID_ERROR)
        elif kind in KNOWN:
            raise Refused(FRAME_UNEXPECTED)
        else:
            events.append(('skipped', b''))
        if len(payload) < length:
            raise Refused(FRAME_ERROR)
        position = start + length
    if sections == 0:
        raise Refused(MESSAGE_ERROR if role == CLIENT else REQUEST_INCOMPLETE, connection=False)


def settings(payload, complete):
    found, position = {}, 0
    while (name := number(payload, position)) and (value := number(payload, name[1])):
        if name[0] in (0, 2, 3, 4, 5) or name[0] in found:
            raise Refused(SETTINGS_ERROR)
        if len(found) == 64:
            raise Refused(EXCESSIVE_LOAD)
        found[name[0]], position = value
    if complete and position < len(payload):
        raise Refused(FRAME_ERROR)
    return found


def control(role, data, state):
    """Stores the size limit of the SETTINGS frame, the last GOAWAY and the number of
    frames without effect in `state`: those of unknown types and repeated values."""
    limit, position, push = None, 0, 0
    state.goaway, state.frames = NO_LIMIT, 0
    while header := frame(data, position):
        kind, length, start = header
        payload = data[start:start + length]
        complete = len(payload) == length
        if limit is None:
            if kind != SETTINGS:
                raise Refused(MISSING_SETTINGS)
            found = settings(payload, complete)
            if complete:
                limit = state.limit = found.get(6, NO_LIMIT)
        elif kind == MAX_PUSH_ID and role == CLIENT:
            raise Refused(FRAME_UNEXPECTED)
        elif kind in (CANCEL_PUSH, GOAWAY, MAX_PUSH_ID):
            value = number(payload, 0)
            if length > 8 or (value[1] < len(payload) if value else complete):
                raise Refused(FRAME_ERROR)
            if complete:
                if kind == CANCEL_PUSH or kind == GOAWAY and value[0] > state.goaway or kind == MAX_PUSH_ID and value[0] < push:
                    raise Refused(ID_ERROR)
                # The lowest two bits of a request stream are 0 (RFC 9000 section 2.1).
                if kind == GOAWAY and role == CLIENT and value[0] & 3:
                    raise Refused(ID_ERROR)
                state.frames += value[0] == (state.goaway if kind == GOAWAY else push)
                if kind == GOAWAY:
                    state.goaway = value[0]
                if kind == MAX_PUSH_ID:
                    push = value[0]
        elif kind in KNOWN:
            raise Refused(FRAME_UNEXPECTED)
        else:
            state.frames += 1
        if not complete:
            break
        position = start + length


def encoder_stream(data, state):
    """Only a capacity of 0 is possible, which is a space. It has no effect."""
    state.capacities = len(data) - len(data.lstrip(b' '))
    if state.capacities < len(data):
        raise Refused(ENCODER_STREAM_ERROR)


def decoder_stream(data, state):
    """Only cancellations are possible. They have no effect."""
    position = state.cancellations = 0
    while position < len(data):
        if data[position] >> 6 != 1:
            raise Refused(DECODER_STREAM_ERROR)
        value, more = data[position] & 63, data[position] & 63 == 63
        position += 1
        shift = 0
        while more and position < len(data):
            value, more = value + ((data[position] & 127) << shift), data[position] >> 7
            position, shift = position + 1, shift + 7
            # Nine more octets can hold every value of 62 bits.
            if value > LARGEST or more and shift == 63:
                raise Refused(DECODER_STREAM_ERROR)
        state.cancellations += not more


class Peer:
    """The unidirectional streams that `role` reads. Every piece judges its stream again from the first octet."""

    def __init__(self, role):
        self.role, self.octets, self.types, self.unknown = role, {}, {}, set()
        # Written by control(), encoder_stream() and decoder_stream().
        self.limit, self.goaway, self.frames, self.capacities, self.cancellations = None, NO_LIMIT, 0, 0, 0
        # Streams that ended before their type.
        self.typeless = 0

    def skipped(self):
        return len(self.unknown) + self.typeless + self.frames + self.capacities + self.cancellations

    def receive(self, stream, piece):
        """Whether the type of the stream is known or still cut."""
        data = self.octets[stream] = self.octets.get(stream, b'') + piece
        if number(data, 0) is None:
            return True
        kind, position = number(data, 0)
        if kind > 3:
            self.unknown.add(stream)
            return False
        if kind == 1 and self.role == CLIENT:
            raise Refused(ID_ERROR)
        if kind == 1 or self.types.setdefault(kind, stream) != stream:
            raise Refused(STREAM_CREATION)
        if kind == 0:
            control(self.role, data[position:], self)
        if kind == 2:
            encoder_stream(data[position:], self)
        if kind == 3:
            decoder_stream(data[position:], self)
        return True

    def close(self, stream):
        kind = number(self.octets.get(stream, b''), 0)
        if kind and kind[0] <= 3:
            raise Refused(CLOSED_CRITICAL_STREAM)
        self.typeless += kind is None


class Random:
    def __init__(self, seed):
        self.state = seed

    def below(self, limit):
        self.state = self.state * 48271 % 2147483647
        return self.state % limit

    def octets(self, count):
        return bytes(self.below(256) for _ in range(count))

    def number(self, value):
        """The shortest form of an integer, or in three of eight cases a longer one."""
        choice = self.below(8)
        return write(value, choice + 1 if choice < 3 else 0)


class Totals:
    def __init__(self):
        self.valid = self.resets = self.refused = self.skipped = 0
        self.checksum = 1

    def add(self, reading):
        result, skipped, checksum = reading
        self.skipped += skipped
        self.valid += result == 0
        self.resets += result < 0
        self.refused += result > 0
        for value in (result + 1000, checksum):
            self.checksum = (self.checksum * 31 + value) % 1000003

    def show(self, label, role):
        print(f'{label}, {role}: valid={self.valid} resets={self.resets} refused={self.refused}'
              f' different=0 skipped={self.skipped} checksum={self.checksum}')


def checksum_of(values):
    checksum = 1
    for value in values:
        checksum = (checksum * 31 + value) % 1000003
    return checksum


def read_request(role, data, limit, tunnel):
    events, result = [], 0
    try:
        request(role, data, limit, tunnel, events)
    except Refused as error:
        result = error.result
    values, skipped = [], [name for name, _ in events].count('skipped')
    for name, octets in events:
        if name == 'skipped':
            continue
        if name == 'content':
            values += octets
        else:
            values += [{'headers': 300, 'trailers': 301, 'too large': 302}[name], *octets, 303]
    return result, skipped, checksum_of(values)


def read_peer(role, data):
    peer, result, values = Peer(role), 0, []
    try:
        values = [int(peer.receive(1, data)), peer.goaway % 1000, int(peer.limit is not None)]
        values += [] if peer.limit is None else peer.limit.to_bytes(8, 'big')
    except Refused as error:
        result = error.result
    return result, peer.skipped(), checksum_of(values)


def failure(error):
    return f"error {error.code} of the {'connection' if error.connection else 'stream'}"


def words_of_request(role, data, limit, tunnel):
    events, end, words, skipped = [], 'end', [], 0
    try:
        request(role, data, limit, tunnel, events)
    except Refused as error:
        end = failure(error)
    for name, octets in [*events, ('end', b'')]:
        if name == 'skipped':
            skipped += 1
            continue
        if skipped:
            words.append(f'skipped={skipped}')
            skipped = 0
        if name != 'end':
            words.append(f'{name}({octets.hex()})')
    return [*words, end]


def show(label, words_of, *arguments):
    """The answer of a server, and that of a client if it is another one."""
    server, client = (words_of(role, *arguments) for role in (SERVER, CLIENT))
    print(f'{label}:', *server)
    if client != server:
        print('    client:', *client)


def requests():
    runs = 0
    for label, text, limit, tunnel in re.findall(r'request\(splits!, "([^"]*)", "(\w*)", (\d+), (\w+)\)', SOURCE):
        data = bytes.fromhex(text)
        show(label, words_of_request, data, int(limit), tunnel == 'true')
        runs += 2 * (len(data) + 1) * max(len(data), 1)
    print(f'other pieces: runs={runs} different=0')


def frame_types(role):
    for label, before in (('first', ''), ('second', '0101aa'), ('third', '0101dd 2100'), ('fourth', '0101aa 000101 0101bb')):
        results = [read_request(role, bytes.fromhex(before) + write(kind) + b'\x01\xcc', 64, False)[0] for kind in range(70)]
        print(f'{label} frame of type 0 to 69, {role}:', *results)


def section_limits(role):
    totals = Totals()
    for length in (0, 1, 63, 64, 16383, 16384, 16385):
        data = write(HEADERS) + write(length) + bytes(i % 251 for i in range(length)) + bytes.fromhex('0001ff')
        for limit in range(max(length - 1, 0), length + 2):
            totals.add(read_request(role, data, limit, False))
    totals.show('section limits', role)


def samples(name):
    return [bytes.fromhex(text) for text in re.findall(r'push\("(\w+)"\)', SOURCE.split(f'\n{name}: ', 1)[1].split('\n}\n', 1)[0])]


def changes(data):
    for position in range(len(data)):
        for value in range(256):
            yield data[:position] + bytes([value]) + data[position + 1:]


def request_changes(role):
    totals = Totals()
    for data in samples('requestSamples'):
        for changed in changes(data):
            totals.add(read_request(role, changed, 4, False))
            totals.add(read_request(role, changed, 4, True))
    totals.show('changed octets of requests', role)


def random_requests(role):
    totals, random = Totals(), Random(9114)
    for _ in range(20000):
        data = b''
        for index in range(random.below(6)):
            choice = random.below(12)
            if index == 0 and choice < 9:
                kind = HEADERS
            elif choice < 4:
                kind = DATA
            elif choice < 7:
                kind = HEADERS
            elif choice < 11:
                kind = random.below(70)
            else:
                kind = 33 + 31 * random.below(500)
            data += random.number(kind)
            length = random.below(12)
            data += random.number(length)
            data += random.octets(length)
        if random.below(4) == 0:
            data = data[:random.below(len(data) + 1)]
        limit, tunnel = random.below(16), random.below(4) == 0
        random.below(len(data) + 1), random.below(8)
        totals.add(read_request(role, data, limit, tunnel))
    totals.show('random requests', role)


def words_of_script(role, text):
    peer, words = Peer(role), []
    try:
        for token in text.split():
            if token[1:] == '!':
                peer.close(token[0])
                words.append('closed')
            else:
                words.append('ok' if peer.receive(token[0], bytes.fromhex(token[2:])) else 'unknown')
        words.append('no settings' if peer.limit is None else f'settings={peer.limit}')
        if peer.goaway != NO_LIMIT:
            words.append(f'goaway={peer.goaway}')
        if peer.skipped():
            words.append(f'skipped={peer.skipped()}')
    except Refused as error:
        words.append(failure(error))
    return words


def scripts():
    found = re.findall(r'peers\(splits!, "([^"]*)", "([^"]*)"\)', SOURCE)
    for label, text in found:
        show(label, words_of_script, text)
    runs = 8 * len(found) + 2 * sum((len(data) + 1) * len(data) for data in samples('peerSamples'))
    print(f'other pieces: runs={runs} different=0')


def peer_changes(role):
    totals = Totals()
    for data in samples('peerSamples'):
        for changed in changes(data):
            totals.add(read_peer(role, changed))
    totals.show('changed octets of unidirectional streams', role)


def setting_counts():
    for count in range(63, 67):
        for last in (64 + count, 65):
            payload = b''.join(write(name) + b'\x05' for name in [*range(65, 64 + count), last])
            print(f'{count} settings, the last is {last}: {read_peer(CLIENT, bytes([0, 4]) + write(len(payload)) + payload)[0]}')


def skipped_counts():
    for counts in re.findall(r'^    showSkipped\((\d+), (\d+), (\d+)\)$', SOURCE, re.M):
        total = sum(map(int, counts))
        result = f' {total}' if total <= 4096 else f' error {EXCESSIVE_LOAD} of the connection'
        print('%s before, %s frames, %s streams:' % counts + 4 * result)


def cancellation_counts():
    for begun, count in re.findall(r'^    showCancellations\((\d+), (\d+)\)$', SOURCE, re.M):
        useless = max(int(count) - int(begun), 0)
        print(f'{begun} requests, {count} stream cancellations:',
              useless if useless <= 4096 else f'error {EXCESSIVE_LOAD} of the connection')


def number_frame(random, kind):
    payload = random.number(random.below(20))
    choice = random.below(16)
    if choice == 0:
        payload += b'\0'
    if choice == 1:
        payload = payload[:-1]
    return random.number(kind) + random.number(len(payload)) + payload


def settings_frame(random):
    payload = b''
    for _ in range(random.below(6)):
        choice = random.below(12)
        if choice < 8:
            name = (1, 6, 7, 8, 51)[random.below(5)]
        elif choice < 10:
            name = 33 + 31 * random.below(4)
        else:
            name = random.below(70)
        payload += random.number(name)
        payload += random.number(random.below(20000 if random.below(2) == 0 else 100))
    if random.below(16) == 0:
        payload += random.octets(1)
    return random.number(SETTINGS) + random.number(len(payload)) + payload


def control_stream(random):
    data = random.number(0)
    if random.below(16) > 0:
        data += settings_frame(random)
    for _ in range(random.below(6)):
        choice = random.below(24)
        if choice < 8:
            data += number_frame(random, GOAWAY)
        elif choice < 16:
            data += number_frame(random, MAX_PUSH_ID)
        elif choice == 16:
            data += number_frame(random, CANCEL_PUSH)
        elif choice == 17:
            data += settings_frame(random)
        else:
            data += random.number(random.below(70) if choice == 18 else 33 + 31 * random.below(500))
            length = random.below(9)
            data += random.number(length)
            data += random.octets(length)
    return data


def random_peers(role):
    totals, random = Totals(), Random(9204)
    for _ in range(20000):
        choice = random.below(8)
        if choice < 5:
            data = control_stream(random)
        else:
            other = random.below(200)
            data = random.number(choice - 3 if choice < 7 else other)
            for _ in range(random.below(12)):
                kind = random.below(20)
                if kind == 0:
                    data += random.octets(1)
                elif choice == 5:
                    data += b' '
                else:
                    data += bytes([(64 + random.below(63)) if kind < 12 else 127])
                    if kind >= 12:
                        for _ in range(random.below(8)):
                            data += bytes([128 + random.below(128)])
                        data += bytes([random.below(128)])
        if random.below(4) == 0:
            data = data[:random.below(len(data) + 1)]
        random.below(len(data) + 1), random.below(8)
        totals.add(read_peer(role, data))
    totals.show('random unidirectional streams', role)


def writers():
    for value in (0, 63, 64, 16383, 16384, 2 ** 30 - 1, 2 ** 30, LARGEST):
        start = bytes([0, 4]) + write(len(write(value)) + 3) + b'\x06' + write(value) + b'\x21\0'
        goaway = bytes([7]) + write(len(write(value))) + write(value)
        print(f'{value}: data {(b"%c" % DATA + write(value)).hex()} goaway {goaway.hex()} control {start.hex()} settings={value} goaway={value}')
    for length in (0, 1, 63, 64):
        section = bytes(i % 251 for i in range(length))
        print(f'section of {length}: {(bytes([HEADERS]) + write(length) + section).hex()}')


def error_codes():
    # RFC 9114 section 8.1 and RFC 9204 section 6 number their codes without gaps.
    print('error codes:', *range(0x100, 0x111), *range(0x200, 0x203))


if __name__ == '__main__':
    sys.stdout.reconfigure(newline='\n')
    error_codes()
    requests()
    scripts()
    setting_counts()
    skipped_counts()
    cancellation_counts()
    print('memory follows the octets that have arrived: yes')
    for side in (SERVER, CLIENT):
        frame_types(side)
        section_limits(side)
        request_changes(side)
        random_requests(side)
        peer_changes(side)
        random_peers(side)
    writers()
