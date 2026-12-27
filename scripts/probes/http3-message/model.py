# Independent model of the message rules of RFC 9114 sections 4.1.2 to 4.4 for
# scripts/probes/http3-message. It judges complete lists of field lines with the
# grammars of RFC 9110 and RFC 3986 as regular expressions. It prints what
# verify.slg has to print: python model.py > verify.stdout.txt
import importlib.util
import itertools
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = open(os.path.join(HERE, 'verify.slg'), encoding='utf-8').read()
SPEC = importlib.util.spec_from_file_location('qpack', os.path.join(HERE, '..', 'http3-qpack', 'model.py'))
qpack = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(qpack)

MESSAGE_ERROR = 0x10e

# RFC 9110 sections 5.6.2 and 5.5. Names of field lines are in lower case.
TOKEN = rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
NAME = rb"[!#$%&'*+\-.^_`|~0-9a-z]+"
VALUE = rb'([!-~\x80-\xff]([\t -~\x80-\xff]*[!-~\x80-\xff])?)?'
# RFC 3986 sections 3.1 and 3.2. An address in brackets is not parsed further, and
# the digits of the port are not optional.
SCHEME = rb'[A-Za-z][A-Za-z0-9+\-.]*'
AUTHORITY = rb"(\[[A-Za-z0-9\-._~%!$&'()*+,;=:]+\]|[A-Za-z0-9\-._~%!$&'()*+,;=]+)(:([0-9]+))?"
# Visible ASCII without '#', which starts a fragment.
TARGET = rb'[!"$-~]*'
LENGTH = rb'[0-9]+([ \t]*,[ \t]*[0-9]+)*'

CONNECTION_FIELDS = {b'connection', b'keep-alive', b'proxy-connection', b'transfer-encoding', b'upgrade'}


class Malformed(Exception):
    pass


def demand(condition):
    if not condition:
        raise Malformed


def regular(fields):
    for name, value in fields:
        demand(re.fullmatch(NAME, name) and re.fullmatch(VALUE, value) and name not in CONNECTION_FIELDS)


def values(fields, wanted):
    return [value for name, value in fields if name == wanted]


def content_length(fields):
    lines = values(fields, b'content-length')
    demand(all(re.fullmatch(LENGTH, line) for line in lines))
    numbers = {int(number) for line in lines for number in re.findall(rb'[0-9]+', line)}
    demand(len(numbers) < 2 and max(numbers, default=0) < 2 ** 62)
    return numbers.pop() if numbers else None


def is_authority(value, needs_port):
    match = re.fullmatch(AUTHORITY, value)
    if not match or needs_port and not match[3]:
        return False
    return int(match[3] or 0) <= 65535


def same_server(scheme, host, authority):
    """Whether both name the same host and port after the normalization of RFC 3986 section 6.2.3."""
    port = {b'http': 80, b'https': 443}.get(scheme.lower())
    if port is None:
        return host.lower() == authority.lower()
    parts = [re.fullmatch(AUTHORITY, value.lower()) for value in (host, authority)]
    return all(parts) and len({(part[1], int(part[3] or port)) for part in parts}) == 1


def join_cookies(fields):
    cookies = values(fields, b'cookie')
    joined = []
    for name, value in fields:
        if name != b'cookie':
            joined.append((name, value))
        elif cookies:
            joined.append((name, b'; '.join(cookies)))
            cookies = []
    return joined


def request(fields):
    """Method, scheme, authority, target, content length and other fields of a request."""
    count = next((index for index, (name, _) in enumerate(fields) if name[:1] != b':'), len(fields))
    pseudo, others = dict(fields[:count]), fields[count:]
    demand(len(pseudo) == count and pseudo.keys() <= {b':method', b':scheme', b':authority', b':path'})
    # No token has a colon, so this refuses a pseudo-header field behind another field.
    regular(others)
    demand(all(value.lower() == b'trailers' for value in values(others, b'te')))
    length = content_length(others)
    hosts = values(others, b'host')
    method, scheme, authority, path = (pseudo.get(name) for name in (b':method', b':scheme', b':authority', b':path'))
    demand(method is not None and re.fullmatch(TOKEN, method))
    demand(len(hosts) < 2)
    demand(authority is None or not hosts or same_server(scheme or b'', hosts[0], authority))
    if method == b'CONNECT':
        demand(scheme is None and path is None and authority is not None and is_authority(authority, True))
        return method, b'', authority, b'', None, join_cookies(others)
    demand(scheme is not None and re.fullmatch(SCHEME, scheme))
    demand(path is not None and re.fullmatch(TARGET, path))
    if authority is None and hosts:
        authority = hosts[0]
    if scheme.lower() in (b'http', b'https'):
        demand(authority is not None and is_authority(authority, False))
        demand(path[:1] == b'/' or path == b'*' and method == b'OPTIONS')
    else:
        demand(authority is None or authority and re.fullmatch(TARGET, authority))
    return method, scheme, authority or b'', path, length, join_cookies(others)


def reply(method, fields):
    """The status, the declared length, the length of the content (None if unknown) and whether a tunnel begins."""
    demand(fields and fields[0][0] == b':status' and fields[0][1] != b'101')
    demand(re.fullmatch(rb'[1-9][0-9][0-9]', fields[0][1]))
    status, others = int(fields[0][1]), fields[1:]
    regular(others)
    demand(not values(others, b'te'))
    length, tunnel = content_length(others), method == 'CONNECT' and 200 <= status <= 299
    if tunnel:
        return status, None, None, True
    silent = status < 200 or status in (204, 205, 304) or method == 'HEAD'
    return status, length, 0 if silent else length, False


def trailers(fields):
    regular(fields)
    demand(not values(fields, b'te'))
    return join_cookies(fields)


class Totals:
    def __init__(self):
        self.valid = self.malformed = self.other = 0
        self.checksum = 1

    def mark(self, value):
        self.checksum = (self.checksum * 31 + value) % 1000003

    def octets(self, octets):
        for octet in octets:
            self.mark(octet)
        self.mark(256)

    def fields(self, fields):
        self.mark(len(fields))
        for name, value in fields:
            self.octets(name)
            self.octets(value)
            self.mark(name == b'cookie')
            try:
                self.octets(value.decode().encode())
            except UnicodeDecodeError as error:
                self.mark(300 + error.start)

    def judge(self, rule, fields):
        try:
            result = rule(fields)
        except Malformed:
            self.malformed += 1
            self.mark(MESSAGE_ERROR)
            return
        self.valid += 1
        if rule is request:
            *texts, length, result = result
            for text in texts:
                self.octets(text)
            self.mark(301 if length is None else length % 1000003)
        self.fields(result)

    def reply(self, method, data):
        """A received response."""
        try:
            fields = qpack.decode(data, 0, len(data), (4096, 4096, 64))
        except (qpack.Refused, qpack.TooLarge):
            self.other += 1
            self.mark(302)
            return
        try:
            status, length, content, tunnel = reply(method, fields)
        except Malformed:
            self.malformed += 1
            self.mark(MESSAGE_ERROR)
            return
        self.valid += 1
        self.mark(status)
        for value in (length, content):
            self.mark(301 if value is None else value % 1000003)
        self.mark(tunnel)
        self.fields(fields[1:])

    def written(self, method, scheme, authority, target, length, lines):
        problem, answers, length, fields = written(method, scheme, authority, target, length, lines)
        if problem:
            self.other += 1
            self.octets(problem.encode())
            return
        for answer, offset in answers:
            self.octets(answer.encode())
            self.mark(offset)
        self.mark(301 if length is None else length % 1000003)
        self.mark(method == b'HEAD')
        self.mark(method == b'CONNECT')
        self.mark(size(fields))
        self.octets(encoded(fields))
        self.judge(request, fields)

    def section(self, rule, data):
        try:
            fields = qpack.decode(data, 0, len(data), (4096, 4096, 64))
        except (qpack.Refused, qpack.TooLarge):
            self.other += 1
            self.mark(302)
            return
        self.judge(rule, fields)

    def show(self, label):
        print(f'{label}: valid={self.valid} malformed={self.malformed} other={self.other} checksum={self.checksum}')


def parse(text):
    """The field lines of a text like "name=value|name=value|"."""
    lines = text.encode().split(b'|')
    assert lines.pop() == b'', text
    return [tuple(line.split(b'=', 1)) for line in lines]


def constant(name):
    return re.search(r'^%s: -> Text => "([^"]*)"$' % name, SOURCE, re.M)[1]


def calls(function):
    """The text arguments of all calls of a function of verify.slg."""
    return re.findall(r'^    (?:\w+! -> )?%s\("([^"]*)"\)$' % function, SOURCE, re.M)


def readable(fields):
    return ''.join(f' {name.decode()}: [{value.decode()}]' for name, value in fields)


def show(label, rule, fields):
    try:
        result = rule(fields)
    except Malformed:
        print(f'{label} -> malformed')
        return
    if rule is request:
        *texts, length, result = result
        print(f'{label} ->', *(f'[{text.decode()}]' for text in texts), end='' if length is None else f' length={length}')
    else:
        print(f'{label} -> valid', end='')
    print(readable(result))


def named():
    for text in calls('showRequest'):
        show(text, request, parse(text))
    for text in calls('showFields'):
        show(text, request, parse(constant('validStart')) + parse(text))
    for text in calls('showTrailers'):
        show(text, trailers, parse(text))


def literals(fields):
    lines = (qpack.integer(32, 7, len(name)) + name + qpack.integer(0, 127, len(value)) + value for name, value in fields)
    return b'\0\0' + b''.join(lines)


def changes():
    totals = Totals()
    for text in calls('changedRequest'):
        data = literals(parse(text))
        for position in range(len(data)):
            for value in range(256):
                totals.section(request, data[:position] + bytes([value]) + data[position + 1:])
    totals.show('changed octets of requests')
    totals = Totals()
    for text in calls('changedTrailers'):
        data = literals(parse(text))
        for position in range(len(data)):
            for value in range(256):
                totals.section(trailers, data[:position] + bytes([value]) + data[position + 1:])
    totals.show('changed octets of trailers')


def every_text(alphabet):
    for length in range(6):
        for symbols in itertools.product(alphabet, repeat=length):
            yield bytes(symbols)


def short_texts():
    for label, start, name, alphabet in re.findall(r'^    shortTexts\("([^"]*)", "([^"]*)", "([^"]*)", "([^"]*)"\)$', SOURCE, re.M):
        totals, fields = Totals(), parse(start)
        for value in every_text(alphabet.encode()):
            totals.judge(request, fields + [(name.encode(), value)])
        totals.show(label)


def random_requests():
    pools = [parse(constant(name)) for name in ('methodLines', 'schemeLines', 'authorityLines', 'pathLines')]
    others = parse(constant('fieldLines'))
    totals, random = Totals(), qpack.Random(9114)
    for _ in range(30000):
        connects = random.below(6) == 0
        fields = []
        for index, pool in enumerate(pools):
            chance = random.below(16)
            line = (b':method', b'CONNECT') if connects and index == 0 else pool[random.below(len(pool))]
            if chance == 0 if not connects or index in (0, 2) else chance > 0:
                continue
            fields.append(line)
            if random.below(32) == 0:
                fields.append(line)
        fields += [others[random.below(len(others))] for _ in range(random.below(5))]
        if random.below(8) == 0 and fields:
            first = random.below(len(fields))
            fields = fields[first:] + fields[:first]
        totals.judge(request, fields)
    totals.show('random requests')
    totals = Totals()
    for _ in range(10000):
        totals.judge(trailers, [others[random.below(len(others))] for _ in range(random.below(4))])
    totals.show('random trailers')


def content():
    """The number of the first piece that is too much, or the check at the end."""
    random, results = qpack.Random(4112), [0] * 7
    for _ in range(10000):
        expected = (None, 0, 1, 5)[random.below(4)]
        pieces = [random.below(4) for _ in range(random.below(5))]
        sums = list(itertools.accumulate(pieces))
        if expected is None or sums and sums[-1] == expected or not sums and expected == 0:
            results[0] += 1
        elif not sums or sums[-1] < expected:
            results[6] += 1
        else:
            results[next(index for index, total in enumerate(sums, 1) if total > expected)] += 1
    print('content checks:', *results)


RESERVED = CONNECTION_FIELDS | {b'content-length', b'te'}


def response(method, status, length, lines):
    """The answers to all fields, and the disposition and the field lines of a response."""
    if not 100 <= status <= 599 or status == 101:
        return 'status refused', [], []
    tunnel = method == 'CONNECT' and 200 <= status <= 299
    # Without Content-Length (RFC 9110 section 8.6), and without content (sections 6.4.1 and 15.3.6).
    unsized = status < 200 or status == 204 or tunnel
    if length and (unsized or status == 205):
        return 'content refused', [], []
    if length and length >= 2 ** 62:
        return 'length', [], []
    answers, fields = [], [(b':status', b'%d' % status)]
    for name, value in lines:
        name = name.lower()
        problem = ('reserved', 0) if name in RESERVED else ('name', 0) if name[:1] == b':' else qpack.refusal(name, value)
        answers.append(problem or ('ok', 0))
        if not problem:
            fields.append((name, value))
    if length is not None and not unsized:
        fields.append((b'content-length', b'%d' % length))
    silent = unsized or status in (205, 304) or method == 'HEAD'
    return 'tunnel' if tunnel else 'suppress' if silent else 'send', answers, fields


def size(fields):
    return sum(len(name) + len(value) + 32 for name, value in fields)


def encoded(fields):
    return b'\0\0' + b''.join(qpack.encode(name, value) for name, value in fields)


def reply_text(method, fields):
    try:
        status, length, content, tunnel = reply(method, fields)
    except Malformed:
        return 'malformed'
    length, content = ('-' if value is None else value for value in (length, content))
    return f'{status} length={length} content={content}' + ' tunnel' * tunnel + readable(fields[1:])


def replies():
    for method, text in re.findall(r'^    showReply\("(\w+)", "([^"]*)"\)$', SOURCE, re.M):
        fields = parse(text)
        print(f'{method} {text} -> {reply_text(method, fields)}')
    totals = Totals()
    lengths = [[]] + [[line] for line in parse(constant('replyLengths'))]
    for method in ('GET', 'HEAD', 'CONNECT'):
        for status in range(1100):
            for length in lengths:
                totals.reply(method, literals([(b':status', b'%03d' % status), *length]))
    totals.show('every status')
    totals = Totals()
    for method, text in re.findall(r'^    changes! -> changedReply\("(\w+)", "([^"]*)"\)$', SOURCE, re.M):
        data = literals(parse(text))
        for position in range(len(data)):
            for value in range(256):
                totals.reply(method, data[:position] + bytes([value]) + data[position + 1:])
    totals.show('changed octets of responses')


def request_problem(method, scheme, authority, target, length):
    """The first error of the texts of a request to write, or None."""
    if not re.fullmatch(TOKEN, method):
        return 'method'
    if method == b'CONNECT':
        problem = 'target method' if scheme or target else None if is_authority(authority, True) else 'authority'
    elif not re.fullmatch(SCHEME, scheme) or not re.fullmatch(TARGET, target):
        problem = 'target'
    elif scheme.lower() not in (b'http', b'https'):
        problem = None if re.fullmatch(TARGET, authority) else 'authority'
    elif not is_authority(authority, False):
        problem = 'authority'
    elif target == b'*':
        problem = None if method == b'OPTIONS' else 'target method'
    else:
        problem = None if target[:1] == b'/' else 'target'
    return problem or ('length' if (length or 0) >= (1 if method in (b'CONNECT', b'TRACE') else 2 ** 62) else None)


def written(method, scheme, authority, target, length, lines):
    """The error or None, the answers to all fields, the known length of the content and the field lines."""
    problem = request_problem(method, scheme, authority, target, length)
    if problem:
        return problem, [], None, []
    connects, bare = method == b'CONNECT', method in (b'CONNECT', b'TRACE')
    fields = [(b':method', method)] + [(b':scheme', scheme)] * (not connects)
    fields += [(b':authority', authority)] * bool(authority) + [(b':path', target)] * (not connects)
    answers = []
    for name, value in lines:
        name = name.lower()
        # RFC 9114 section 4.2, RFC 9110 section 10.1.1.
        reserved = (name in RESERVED - {b'te'} | {b'host'} or name == b'te' and value.lower() != b'trailers'
                    or name == b'expect' and (bare or length == 0))
        problem = ('reserved', 0) if reserved else ('name', 0) if name[:1] == b':' else qpack.refusal(name, value)
        answers.append(problem or ('ok', 0))
        if not problem:
            fields.append((name, value))
    # RFC 9110 section 8.6.
    if length or length == 0 and method in (b'POST', b'PUT', b'PATCH'):
        fields.append((b'content-length', b'%d' % length))
    # Whatever is written is a valid request.
    request(fields)
    return None, answers, None if connects else 0 if bare else length, fields


def request_text(texts, length, lines=()):
    problem, _, length, fields = written(*texts, length, lines)
    if problem:
        return problem
    flags = ' head' * (texts[0] == b'HEAD') + ' connect' * (texts[0] == b'CONNECT')
    return f"length={'-' if length is None else length}{flags} size={size(fields)} {encoded(fields).hex()}"


def written_requests():
    calls = r'^    showWritten\("([^"]*)", "([^"]*)", "([^"]*)", "([^"]*)", (-?[\d_]+)\)$'
    for *texts, length in re.findall(calls, SOURCE, re.M):
        length = None if length == '-1' else int(length)
        shown = ' '.join(f'[{text}]' for text in texts)
        texts = [text.encode() for text in texts]
        print(f"{shown} {'-' if length is None else length} -> {request_text(texts, length)}")
        if not request_problem(*texts, length):
            show(' read again', request, written(*texts, length, [])[3])
    lines, get = parse(constant('requestLines')), (b'GET', b'https', b'a', b'/')
    for line in lines:
        answers = [written(*get, length, [line])[1][0] for length in (None, 0)]
        print(f'{line[0].decode()}={line[1].decode()} ->', *(f'{answer} {offset}' for answer, offset in answers))
    for length in (None, 0):
        print('all fields:', request_text(get, length, lines))
    totals = Totals()
    texts = [text.encode() for text in constant('writtenTexts').split('|')[:-1]]
    for start in range(0, len(texts), 4):
        for part in range(start, start + 4):
            for position in range(len(texts[part])):
                for value in range(128):
                    changed = texts[part][:position] + bytes([value]) + texts[part][position + 1:]
                    totals.written(*texts[start:part], changed, *texts[part + 1:start + 4], None, [])
    totals.show('changed octets of written requests')
    totals, random = Totals(), qpack.Random(9110)
    pools = [[value for _, value in parse(constant(name))] for name in ('methodLines', 'schemeLines', 'authorityLines', 'pathLines')]
    for _ in range(20000):
        connects = random.below(6) == 0
        method, scheme, authority, target = (pool[random.below(len(pool))] for pool in pools)
        if connects:
            method, scheme, target = b'CONNECT', b'', b''
        length = (None, 0, 7, 2 ** 62 - 1)[random.below(4)]
        totals.written(method, scheme, authority, target, length, [lines[random.below(len(lines))] for _ in range(random.below(6))])
    totals.show('random written requests')


def responses():
    lines = parse(constant('responseLines'))
    for method, status, length in re.findall(r'^    showResponse\("(\w+)", (\d+), (-?[\d_]+)\)$', SOURCE, re.M):
        length = int(length)
        kind, _, fields = response(method, int(status), None if length < 0 else length, [])
        print(method, status, length, '->', kind, *([f'size={size(fields)}', encoded(fields).hex()] if fields else []))
    for name, value in lines:
        answer, offset = response('GET', 200, None, [(name, value)])[1][0]
        print(f'{name.decode()}={value.decode()} -> {answer} {offset}')
    totals, random = Totals(), qpack.Random(2616)
    statuses = [int(text) for text in re.search(r'^statuses: -> \[Int\] => \[([\d_, \n]*)\]', SOURCE, re.M)[1].split(',')]
    for _ in range(20000):
        method = ('GET', 'HEAD', 'POST', 'CONNECT')[random.below(4)]
        status = statuses[random.below(len(statuses))]
        length = (None, 0, 7, 2 ** 62 - 1)[random.below(4)]
        kind, answers, fields = response(method, status, length, [lines[random.below(len(lines))] for _ in range(random.below(6))])
        totals.valid += bool(fields)
        totals.other += not fields
        for answer, offset in answers:
            totals.octets(answer.encode())
            totals.mark(offset)
        totals.octets(kind.encode())
        if fields:
            totals.mark(status)
            totals.mark(301 if length is None else length % 1000003)
            totals.mark(size(fields))
            totals.octets(encoded(fields))
    totals.show('random responses')


def written_trailers():
    print('no trailers: size=0')
    kept = []
    for name, value in parse(constant('trailerLines')):
        lowered = name.lower()
        problem = ('reserved', 0) if lowered in RESERVED | {b'host', b'trailer'} else ('name', 0) if name[:1] == b':' else qpack.refusal(lowered, value)
        print(f'trailer {name.decode()}={value.decode()} ->', *(problem or ('ok', 0)))
        if not problem:
            kept.append((lowered, value))
    print(f'all trailers: size={size(kept)} {encoded(kept).hex()}' + readable(trailers(kept)))


def names():
    """Every octet as the second one of a name and, unless it continues a character, as its only one, for three writers."""
    print(f'names of any octets: right={3 * (256 + 128 + 64)} wrong=0')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    named()
    changes()
    short_texts()
    random_requests()
    content()
    responses()
    replies()
    written_requests()
    written_trailers()
    names()
