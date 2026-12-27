# Independent model of QPACK without a dynamic table (RFC 9204, RFC 7541 sections
# 5.1 and 5.2) for scripts/probes/http3-qpack. It prints what verify.slg has to
# print: python model.py > verify.stdout.txt
#
# Both tables come from the RFC texts (RFC 7541 Appendix B: code word in hex and its
# length for each octet and the end of the string; RFC 9204 Appendix A) and were
# confirmed with pylsqpack. The sections of a real encoder are read from verify.slg.
import os
import re
import sys

HUFFMAN = """
1ff8/13 7fffd8/23 fffffe2/28 fffffe3/28 fffffe4/28 fffffe5/28 fffffe6/28 fffffe7/28 fffffe8/28 ffffea/24
3ffffffc/30 fffffe9/28 fffffea/28 3ffffffd/30 fffffeb/28 fffffec/28 fffffed/28 fffffee/28 fffffef/28 ffffff0/28
ffffff1/28 ffffff2/28 3ffffffe/30 ffffff3/28 ffffff4/28 ffffff5/28 ffffff6/28 ffffff7/28 ffffff8/28 ffffff9/28
ffffffa/28 ffffffb/28 14/6 3f8/10 3f9/10 ffa/12 1ff9/13 15/6 f8/8 7fa/11 3fa/10 3fb/10 f9/8 7fb/11 fa/8 16/6
17/6 18/6 0/5 1/5 2/5 19/6 1a/6 1b/6 1c/6 1d/6 1e/6 1f/6 5c/7 fb/8 7ffc/15 20/6 ffb/12 3fc/10 1ffa/13 21/6 5d/7
5e/7 5f/7 60/7 61/7 62/7 63/7 64/7 65/7 66/7 67/7 68/7 69/7 6a/7 6b/7 6c/7 6d/7 6e/7 6f/7 70/7 71/7 72/7 fc/8
73/7 fd/8 1ffb/13 7fff0/19 1ffc/13 3ffc/14 22/6 7ffd/15 3/5 23/6 4/5 24/6 5/5 25/6 26/6 27/6 6/5 74/7 75/7 28/6
29/6 2a/6 7/5 2b/6 76/7 2c/6 8/5 9/5 2d/6 77/7 78/7 79/7 7a/7 7b/7 7ffe/15 7fc/11 3ffd/14 1ffd/13 ffffffc/28
fffe6/20 3fffd2/22 fffe7/20 fffe8/20 3fffd3/22 3fffd4/22 3fffd5/22 7fffd9/23 3fffd6/22 7fffda/23 7fffdb/23
7fffdc/23 7fffdd/23 7fffde/23 ffffeb/24 7fffdf/23 ffffec/24 ffffed/24 3fffd7/22 7fffe0/23 ffffee/24 7fffe1/23
7fffe2/23 7fffe3/23 7fffe4/23 1fffdc/21 3fffd8/22 7fffe5/23 3fffd9/22 7fffe6/23 7fffe7/23 ffffef/24 3fffda/22
1fffdd/21 fffe9/20 3fffdb/22 3fffdc/22 7fffe8/23 7fffe9/23 1fffde/21 7fffea/23 3fffdd/22 3fffde/22 fffff0/24
1fffdf/21 3fffdf/22 7fffeb/23 7fffec/23 1fffe0/21 1fffe1/21 3fffe0/22 1fffe2/21 7fffed/23 3fffe1/22 7fffee/23
7fffef/23 fffea/20 3fffe2/22 3fffe3/22 3fffe4/22 7ffff0/23 3fffe5/22 3fffe6/22 7ffff1/23 3ffffe0/26 3ffffe1/26
fffeb/20 7fff1/19 3fffe7/22 7ffff2/23 3fffe8/22 1ffffec/25 3ffffe2/26 3ffffe3/26 3ffffe4/26 7ffffde/27
7ffffdf/27 3ffffe5/26 fffff1/24 1ffffed/25 7fff2/19 1fffe3/21 3ffffe6/26 7ffffe0/27 7ffffe1/27 3ffffe7/26
7ffffe2/27 fffff2/24 1fffe4/21 1fffe5/21 3ffffe8/26 3ffffe9/26 ffffffd/28 7ffffe3/27 7ffffe4/27 7ffffe5/27
fffec/20 fffff3/24 fffed/20 1fffe6/21 3fffe9/22 1fffe7/21 1fffe8/21 7ffff3/23 3fffea/22 3fffeb/22 1ffffee/25
1ffffef/25 fffff4/24 fffff5/24 3ffffea/26 7ffff4/23 3ffffeb/26 7ffffe6/27 3ffffec/26 3ffffed/26 7ffffe7/27
7ffffe8/27 7ffffe9/27 7ffffea/27 7ffffeb/27 ffffffe/28 7ffffec/27 7ffffed/27 7ffffee/27 7ffffef/27 7fffff0/27
3ffffee/26 3fffffff/30
"""

STATIC = [
    (':authority', ''),
    (':path', '/'),
    ('age', '0'),
    ('content-disposition', ''),
    ('content-length', '0'),
    ('cookie', ''),
    ('date', ''),
    ('etag', ''),
    ('if-modified-since', ''),
    ('if-none-match', ''),
    ('last-modified', ''),
    ('link', ''),
    ('location', ''),
    ('referer', ''),
    ('set-cookie', ''),
    (':method', 'CONNECT'),
    (':method', 'DELETE'),
    (':method', 'GET'),
    (':method', 'HEAD'),
    (':method', 'OPTIONS'),
    (':method', 'POST'),
    (':method', 'PUT'),
    (':scheme', 'http'),
    (':scheme', 'https'),
    (':status', '103'),
    (':status', '200'),
    (':status', '304'),
    (':status', '404'),
    (':status', '503'),
    ('accept', '*/*'),
    ('accept', 'application/dns-message'),
    ('accept-encoding', 'gzip, deflate, br'),
    ('accept-ranges', 'bytes'),
    ('access-control-allow-headers', 'cache-control'),
    ('access-control-allow-headers', 'content-type'),
    ('access-control-allow-origin', '*'),
    ('cache-control', 'max-age=0'),
    ('cache-control', 'max-age=2592000'),
    ('cache-control', 'max-age=604800'),
    ('cache-control', 'no-cache'),
    ('cache-control', 'no-store'),
    ('cache-control', 'public, max-age=31536000'),
    ('content-encoding', 'br'),
    ('content-encoding', 'gzip'),
    ('content-type', 'application/dns-message'),
    ('content-type', 'application/javascript'),
    ('content-type', 'application/json'),
    ('content-type', 'application/x-www-form-urlencoded'),
    ('content-type', 'image/gif'),
    ('content-type', 'image/jpeg'),
    ('content-type', 'image/png'),
    ('content-type', 'text/css'),
    ('content-type', 'text/html; charset=utf-8'),
    ('content-type', 'text/plain'),
    ('content-type', 'text/plain;charset=utf-8'),
    ('range', 'bytes=0-'),
    ('strict-transport-security', 'max-age=31536000'),
    ('strict-transport-security', 'max-age=31536000; includesubdomains'),
    ('strict-transport-security', 'max-age=31536000; includesubdomains; preload'),
    ('vary', 'accept-encoding'),
    ('vary', 'origin'),
    ('x-content-type-options', 'nosniff'),
    ('x-xss-protection', '1; mode=block'),
    (':status', '100'),
    (':status', '204'),
    (':status', '206'),
    (':status', '302'),
    (':status', '400'),
    (':status', '403'),
    (':status', '421'),
    (':status', '425'),
    (':status', '500'),
    ('accept-language', ''),
    ('access-control-allow-credentials', 'FALSE'),
    ('access-control-allow-credentials', 'TRUE'),
    ('access-control-allow-headers', '*'),
    ('access-control-allow-methods', 'get'),
    ('access-control-allow-methods', 'get, post, options'),
    ('access-control-allow-methods', 'options'),
    ('access-control-expose-headers', 'content-length'),
    ('access-control-request-headers', 'content-type'),
    ('access-control-request-method', 'get'),
    ('access-control-request-method', 'post'),
    ('alt-svc', 'clear'),
    ('authorization', ''),
    ('content-security-policy', "script-src 'none'; object-src 'none'; base-uri 'none'"),
    ('early-data', '1'),
    ('expect-ct', ''),
    ('forwarded', ''),
    ('if-range', ''),
    ('origin', ''),
    ('purpose', 'prefetch'),
    ('server', ''),
    ('timing-allow-origin', '*'),
    ('upgrade-insecure-requests', '1'),
    ('user-agent', ''),
    ('x-forwarded-for', ''),
    ('x-frame-options', 'deny'),
    ('x-frame-options', 'sameorigin'),
]

CODES = [(int(word, 16), int(length)) for word, length in (entry.split('/') for entry in HUFFMAN.split())]
SYMBOLS = {(length, word): symbol for symbol, (word, length) in enumerate(CODES)}
END = 256
SOURCE = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'verify.slg'), encoding='utf-8').read()


class TooLarge(Exception):
    pass


class Refused(Exception):
    def __init__(self, connection=True):
        self.connection = connection


def unhuffman(data, maximum):
    out, word, length = bytearray(), 0, 0
    for octet in data:
        for bit in range(7, -1, -1):
            word, length = word * 2 + (octet >> bit & 1), length + 1
            symbol = SYMBOLS.get((length, word))
            if symbol is None:
                continue
            if symbol == END:
                raise Refused
            if len(out) == maximum:
                raise TooLarge
            out.append(symbol)
            word = length = 0
    if length > 7 or word != (1 << length) - 1:
        raise Refused
    return bytes(out)


def huffman(data):
    bits = ''.join(format(CODES[symbol][0], 'b').zfill(CODES[symbol][1]) for symbol in data)
    bits += '1' * (-len(bits) % 8)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))


class Reader:
    def __init__(self, data, start, end, room):
        self.data, self.position, self.end, self.room = data, start, end, room

    def integer(self, mask):
        if self.position >= self.end:
            raise Refused
        value = self.data[self.position] & mask
        self.position += 1
        if value < mask:
            return value
        # Nine octets of seven bits hold every value of 62 bits.
        for shift in range(0, 63, 7):
            if self.position >= self.end:
                raise Refused
            octet = self.data[self.position]
            self.position += 1
            value += (octet & 127) << shift
            if octet < 128:
                if value >> 62:
                    raise Refused(connection=False)
                return value
        raise Refused(connection=False)

    def take(self, octets):
        if len(octets) > self.room:
            raise TooLarge
        self.room -= len(octets)
        return octets

    def literal(self, mask):
        if self.position >= self.end:
            raise Refused
        coded = self.data[self.position] & (mask + 1)
        length = self.integer(mask)
        if length > self.end - self.position:
            raise Refused
        octets = self.data[self.position:self.position + length]
        self.position += length
        return self.take(unhuffman(octets, self.room) if coded else octets)

    def static(self, mask):
        index = self.integer(mask)
        if index >= len(STATIC):
            raise Refused
        return [part.encode() for part in STATIC[index]]


def decode(data, start, end, limits):
    encoded, size, count = limits
    if end - start > encoded:
        raise TooLarge
    reader = Reader(data, start, end, size)
    if reader.integer(255) != 0 or reader.position < end and data[reader.position] & 128:
        raise Refused
    reader.integer(127)
    fields = []
    while reader.position < end:
        if len(fields) == count or reader.room < 32:
            raise TooLarge
        reader.room -= 32
        first = data[reader.position]
        if first >> 6 == 3:
            name, value = reader.static(63)
            fields.append((reader.take(name), reader.take(value)))
        elif first >> 6 == 1 and first & 16:
            name = reader.take(reader.static(15)[0])
            fields.append((name, reader.literal(127)))
        elif first >> 5 == 1:
            name = reader.literal(7)
            fields.append((name, reader.literal(127)))
        else:
            raise Refused
    return fields


def integer(flags, mask, value):
    if value < mask:
        return bytes([flags | value])
    out, value = bytearray([flags | mask]), value - mask
    while value >= 128:
        out.append(value % 128 | 128)
        value //= 128
    return bytes(out + bytes([value]))


NAME = rb":?[!#$%&'*+\-.^_`|~0-9a-z]+"
VISIBLE = rb'[!-~\x80-\xff]'


def refusal(name, value):
    """The kind and the position of the first error, or None."""
    if not re.fullmatch(NAME, name):
        start = 1 if name[:1] == b':' else 0
        rest = [i for i in range(start, len(name)) if not re.fullmatch(NAME[2:], name[i:i + 1])]
        return 'name', rest[0] if rest else start
    if not re.fullmatch(rb'(%s([\t ]|%s)*)?' % (VISIBLE, VISIBLE), value) or value[-1:] in (b' ', b'\t'):
        edges = {i for i in (0, len(value) - 1) if value[i] in b' \t'}
        return 'value', min(edges | {i for i, octet in enumerate(value) if octet == 127 or octet < 32 and octet != 9})
    return None


# Values that no compression table may hold (section 7.1.3).
SENSITIVE = {b'authorization', b'proxy-authorization', b'cookie', b'set-cookie'}


def encode(name, value):
    pairs = [(n.encode(), v.encode()) for n, v in STATIC]
    if (name, value) in pairs:
        return integer(0xc0, 63, pairs.index((name, value)))
    names = [n for n, _ in pairs]
    never = name in SENSITIVE
    if name in names:
        return integer(0x50 | never << 5, 15, names.index(name)) + integer(0, 127, len(value)) + value
    return integer(0x20 | never << 4, 7, len(name)) + name + integer(0, 127, len(value)) + value


class Random:
    def __init__(self, seed):
        self.state = seed

    def below(self, limit):
        self.state = self.state * 48271 % 2147483647
        return self.state % limit


class Totals:
    def __init__(self):
        self.accepted = self.large = self.refused = self.resets = 0
        self.checksum = 1

    def mark(self, value):
        self.checksum = (self.checksum * 31 + value) % 1000003

    def octets(self, octets):
        for octet in octets:
            self.mark(octet)
        self.mark(256)

    def outcome(self, call, *args):
        try:
            result = call(*args)
        except TooLarge:
            self.large += 1
            self.mark(257)
            return None
        except Refused as error:
            if error.connection:
                self.refused += 1
            else:
                self.resets += 1
            self.mark(770 if error.connection else 771)
            return None
        self.accepted += 1
        return result

    def section(self, data, start=0, end=None, limits=(4096, 4096, 64)):
        fields = self.outcome(decode, data, start, len(data) if end is None else end, limits)
        if fields is not None:
            for part in (part for field in fields for part in field):
                self.octets(part)
            self.mark(258)

    def string(self, data, maximum=4096):
        text = self.outcome(unhuffman, data, maximum)
        if text is not None:
            self.octets(text)

    def field(self, name, value):
        problem = refusal(name, value)
        if problem is None:
            self.accepted += 1
            self.octets(encode(name, value))
        else:
            self.refused += 1
            self.mark(300 if problem[0] == 'name' else 301)
            self.mark(problem[1])

    def show(self, label):
        print(f'{label}: accepted={self.accepted} large={self.large} refused={self.refused} '
              f'resets={self.resets} checksum={self.checksum}')


def words(function):
    """The string arguments of all calls of a function of verify.slg."""
    calls = re.findall(r'^ +%s\((.*)\)$' % re.escape(function), SOURCE, re.M)
    return [re.findall(r'"((?:[^"\\]|\\.)*)"', call) for call in calls]


def readable(fields):
    return ''.join('[' + name.decode() + ': ' + value.decode() + ']' for name, value in fields)


def sections():
    for label, text in words('showSection'):
        try:
            print(f'{label}: {readable(decode(bytes.fromhex(text), 0, len(bytes.fromhex(text)), (4096, 4096, 64)))}')
        except TooLarge:
            print(f'{label}: too large')
        except Refused as error:
            print(f'{label}: error 512 of the {"connection" if error.connection else "stream"}')


def strings():
    for [text] in words('showString'):
        print('string: ' + unhuffman(bytes.fromhex(text), 4096).decode())


def static_table():
    totals = Totals()
    for index in range(400):
        totals.section(b'\0\0' + integer(0xc0, 63, index))
        totals.section(b'\0\0' + integer(0x50, 15, index) + b'\x01v')
        totals.section(b'\0\0' + integer(0x70, 15, index) + b'\0')
    totals.show('static table')


def huffman_code():
    totals = Totals()
    for symbol in range(256):
        for shift in range(8):
            totals.string(huffman(b'0' * shift + bytes([symbol, symbol]) + b'a'))
        totals.string(huffman(bytes([symbol]) + b'000000'))
    totals.show('code words')
    totals = Totals()
    for first in range(256):
        totals.string(bytes([first]))
        for second in range(256):
            totals.string(bytes([first, second]))
    totals.show('short strings')
    totals, random = Totals(), Random(7541)
    for _ in range(20000):
        length = random.below(24)
        ones = random.below(3)
        totals.string(bytes(255 if random.below(4) < ones else random.below(256) for _ in range(length)))
    totals.show('random strings')
    totals = Totals()
    text = huffman(b'a maximum of {~}\0 octets')
    for maximum in range(26):
        totals.string(text, maximum)
        totals.string(text[:-1], maximum)
    totals.show('string limits')


def base():
    return [bytes.fromhex(text) for [text] in words('changes! -> push')]


def changes():
    totals = Totals()
    for text in base():
        data = b'\xff\xc0\x01' + text + b'\xff\x00\xc1'
        for position in range(len(text)):
            for value in range(256):
                changed = bytearray(data)
                changed[position + 3] = value
                totals.section(bytes(changed), 3, 3 + len(text))
    totals.show('changed octets')
    totals = Totals()
    for text in base():
        data = b'\xff\xc0\x01' + text + b'\xff\x00\xc1'
        for end in range(len(text) + 1):
            totals.section(data, 3, 3 + end)
    totals.show('cut sections')


ALPHABET = bytes.fromhex(re.search(r'alphabet: -> Text => "([0-9a-f]*)"', SOURCE)[1])


def random_octets():
    totals, random = Totals(), Random(9204)
    for _ in range(40000):
        data = bytearray(b'\0\0' if random.below(20) else [random.below(256), random.below(256)])
        for _ in range(random.below(28)):
            data.append(ALPHABET[random.below(len(ALPHABET))])
        totals.section(bytes(data))
    totals.show('random octets')


def random_string(random):
    length = random.below(300) if random.below(32) == 0 else random.below(12)
    return bytes(random.below(256) if random.below(4) == 0 else 97 + random.below(26) for _ in range(length))


def random_literal(random, flags, mask):
    octets = random_string(random)
    if random.below(2):
        octets, flags = huffman(octets), flags + mask + 1
    return integer(flags, mask, len(octets)) + octets


def random_lines():
    """Field lines of all allowed forms. One octet is wrong in every eighth section."""
    totals, random = Totals(), Random(4504)
    for _ in range(20000):
        data = bytearray(b'\0\0')
        for _ in range(random.below(6)):
            form, never = random.below(4), random.below(2)
            if form == 0:
                data += integer(192, 63, random.below(99))
            elif form == 1:
                data += integer(80 + 32 * never, 15, random.below(99))
                data += random_literal(random, 0, 127)
            else:
                data += random_literal(random, 32 + 16 * never, 7)
                data += random_literal(random, 0, 127)
        if random.below(8) == 0:
            position = random.below(len(data))
            data[position] = random.below(256)
        totals.section(bytes(data))
    totals.show('random field lines')


def limits():
    for number, text in enumerate(base()):
        fields = decode(text, 0, len(text), (4096, 4096, 64))
        size = sum(len(name) + len(value) + 32 for name, value in fields)
        totals = Totals()
        for limit in range(len(text) + 2):
            totals.section(text, 0, len(text), (limit, 4096, 64))
        for limit in range(size + 2):
            totals.section(text, 0, len(text), (4096, limit, 64))
        for limit in range(len(fields) + 2):
            totals.section(text, 0, len(text), (4096, 4096, limit))
        assert totals.accepted == 6
        totals.show(f'limits {len(text)} {size} {len(fields)}')


def samples():
    totals = Totals()
    for [text] in words('samples! -> sample'):
        totals.section(bytes.fromhex(text))
    totals.show('sections of pylsqpack')


def encoder():
    for name, value in words('showEncoded'):
        problem = refusal(name.encode(), value.encode())
        print(f'{name}={value}: ' + (encode(name.encode(), value.encode()).hex() if problem is None else '%s refused at %d' % problem))
    totals = Totals()
    for name, value in STATIC:
        totals.field(name.encode(), value.encode())
        totals.field(name.encode(), b'other')
        totals.field(name.encode()[:-1] + b'0', value.encode())
    totals.show('static matches')
    totals = Totals()
    for length in (0, 1, 6, 7, 8, 126, 127, 128, 254, 255, 256, 300, 16510, 16511, 16512):
        totals.field(b'n' * max(length, 1), b'v' * length)
    totals.show('encoded lengths')
    totals = Totals()
    for octet in range(128):
        for position in range(3):
            changed = bytearray(b'abc')
            changed[position] = octet
            totals.field(bytes(changed), b'v')
            totals.field(b'n', bytes(changed))
    totals.show('checked octets')


def texts():
    octets = bytes.fromhex('0041497f80818f909fa0bfc0c1c2dfe0e1ecedeeeff0f1f3f4f5ff')
    totals, random = Totals(), Random(3629)
    cases = [bytes([first, second, 0x80, 0x80]) for first in range(256) for second in range(256)]
    cases += [bytes(octets[random.below(len(octets))] for _ in range(random.below(8))) for _ in range(30000)]
    for value in cases:
        try:
            value.decode()
            totals.accepted += 1
            totals.octets(value)
        except UnicodeDecodeError as error:
            totals.refused += 1
            totals.mark(error.start)
    totals.show('texts')


def lines(text):
    return [tuple(field.split('=', 1)) for field in text.split('|') if field]


def sensitive():
    for [text] in words('showSensitive'):
        print('sensitive: ' + ''.join(f'[{name}: {str(name.encode() in SENSITIVE).lower()}]' for name, _ in lines(text)))


def cookies():
    for [text] in words('showCookies'):
        fields = lines(text)
        values = [value for name, value in fields if name == 'cookie']
        joined = []
        for name, value in fields:
            if name != 'cookie':
                joined.append((name, value))
            elif values:
                joined.append((name, '; '.join(values)))
                values = []
        print('cookies: ' + ''.join(f'[{name}: {value}]' for name, value in joined))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    sections()
    strings()
    static_table()
    huffman_code()
    changes()
    random_octets()
    random_lines()
    limits()
    samples()
    encoder()
    texts()
    cookies()
    sensitive()
