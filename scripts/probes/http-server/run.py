"""Runs the plain HTTP server probe against raw clients.

usage: run.py <server executable> [fuzz seconds] [seed]

The expected answers come from an independent model of the request grammar and
of RFC 9112 sections 3.2, 6 and 9, so a case names only the octets that the
client sends. A request that the server cannot serve must get a complete answer
with a fitting status, also while the client still sends. STEPS and DRAINS hold
the cases in which the time matters: the 100 (Continue) response, input after
the answer, and clients that do not close. The fuzz part changes pipelined
requests at random, splits them at random places, closes the connection at
random times and gives every server other limits. Every server must end by
itself, so a run with a leak checker also covers the refused requests.
"""
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
import ipaddress, os, pathlib, random, re, shutil, socket, struct, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "http-chunk-octets"))
import model

EXE = os.path.abspath(sys.argv[1])
SECONDS = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0
SEED = int(sys.argv[3]) if len(sys.argv) > 3 else random.randrange(1 << 30)
ROOT = pathlib.Path(tempfile.mkdtemp(prefix="http-server-"))
WAIT = 20.0
# The limits of server.slg, and those that it reads from case.bin: the size of a
# head, of the receive buffer for content, of the content and of a chunk size line.
START, FIELDS, NAME, VALUE = 128, 16, 32, 128
Limits = namedtuple("Limits", "head receive body line")
USUAL = Limits(512, 48, 300, 40)
HEAD, BODY = USUAL.head, USUAL.body
# The connections of one server in the fuzz part.
ROUNDS = 100
# The time after which a server must have left a client that does not close.
HELD = 8.0
REQUEST_LINE = re.compile(b"(" + model.TOKEN + rb") ([\x21-\x7e]+) (HTTP/1\.[01])")
FIELD_LINE = re.compile(b"(" + model.TOKEN + b"):(" + model.TEXT + b")")
HOST = re.compile(rb"(?:\[([0-9A-Fa-f:]+)\]|(?:[-!$&'()*+,.0-9;=A-Z_a-z~]|%[0-9A-Fa-f]{2})*)(?::([0-9]*))?")
REASONS = {100: b"Continue", 200: b"OK", 304: b"Not Modified", 400: b"Bad Request", 413: b"Content Too Large",
           414: b"URI Too Long", 431: b"Request Header Fields Too Large"}
CHUNK_STATUS = {model.LIMIT: 413, model.TRAILERS: 431}


class Refused(Exception):
    """The server answers with one of these status codes and closes the connection."""


class Dropped(Exception):
    """The probe makes a mistake, and the server closes the connection at once."""


def valid_host(value):
    match = HOST.fullmatch(value)
    try:
        return bool(match and int(match[2] or 0) < 65536 and (match[1] is None or ipaddress.IPv6Address(match[1].decode())))
    except ValueError:
        return False


def parse_head(data, limit):
    """(method, target, version, fields, length), or None while octets are missing.
    The first line with a fault decides, and any of its faults can be the answer."""
    seen, at, lines = data[:limit], 0, []
    if seen[:2] == b"\r\n":
        at = 2
    while True:
        end = at
        while end < len(seen) and seen[end] not in b"\r\n":
            end += 1
        if end + 1 >= len(seen) and seen[end:] in (b"", b"\r"):
            if len(data) >= limit:
                raise Refused(431 if b"\n" in seen[2:] else 414)
            return None
        text, at = seen[at:end], end + 2
        faults = [400] * (seen[end:at] != b"\r\n")
        if not lines:
            first = REQUEST_LINE.fullmatch(text)
            faults += [400] * (not first) + [414] * (len(text) > START)
        elif text:
            name, _, value = text.partition(b":")
            faults += [400] * (not FIELD_LINE.fullmatch(text))
            faults += [431] * (len(lines) > FIELDS or len(name) > NAME or len(value.strip(b" \t")) > VALUE)
        if faults:
            raise Refused(*faults)
        if lines and not text:
            break
        lines.append(text)
    fields = [(line.split(b":", 1)[0].lower(), line.split(b":", 1)[1].strip(b" \t")) for line in lines[1:]]
    check_head(first[3], fields)
    return first[1], first[2], first[3], fields, at


def check_head(version, fields):
    """The faults for which a server must refuse a request whatever it asks for."""
    hosts, codings, lengths = (values(fields, name) for name in (b"host", b"transfer-encoding", b"content-length"))
    if len(hosts) > 1 or (version == b"HTTP/1.1" and not hosts) or not all(map(valid_host, hosts)):
        raise Refused(400)
    if codings and (lengths or not model.framed(codings)) or len(lengths) > 1 or not all(re.fullmatch(rb"[0-9]+", value) for value in lengths):
        raise Refused(400)
    if lengths and int(lengths[0]) >= 1 << 31:
        raise Refused(413)


def values(fields, name):
    return [value for key, value in fields if key == name]


def persistent(version, fields):
    options = [part.strip(b" \t").lower() for value in values(fields, b"connection") for part in value.split(b",")]
    if b"close" in options or any(part and not re.fullmatch(model.TOKEN, part) for part in options):
        return False
    return version == b"HTTP/1.1" or (b"keep-alive" in options and not values(fields, b"transfer-encoding"))


def parse_body(data, fields, limits):
    """(content, length), or None while octets are missing."""
    if values(fields, b"transfer-encoding"):
        kind, position, content = model.decode(data, model.Limits(limits.body * 4, limits.body, limits.line, 64, 2))
        if kind == model.PARTIAL:
            return None
        if kind != model.COMPLETE:
            raise Refused(CHUNK_STATUS.get(kind, 400))
        return content, position
    size = int((values(fields, b"content-length") or [b"0"])[0])
    if size > limits.body:
        raise Refused(413)
    return (data[:size], size) if len(data) >= size else None


def expects(version, fields):
    """Whether the client may wait for a 100 (Continue) response."""
    parts = [part.strip(b" \t").lower() for value in values(fields, b"expect") for part in value.split(b",")]
    content = values(fields, b"transfer-encoding") or int((values(fields, b"content-length") or [b"0"])[0])
    return version == b"HTTP/1.1" and b"100-continue" in parts and bool(content)


def predict(data, limits=USUAL):
    """The answers to `data`, how the connection then goes on ("open", "closed",
    "dropped", or the position where the client has announced the end), and how
    many 100 (Continue) responses there can be. The answer to a refused request is
    the set of the fitting status codes."""
    answers, interim, size = [], 0, len(data)
    try:
        while True:
            parsed = parse_head(data, limits.head)
            if not parsed:
                return answers, "open", interim
            method, target, version, fields, used = parsed
            read = b"", 0
            if target != b"/now":
                interim += expects(version, fields)
                read = parse_body(data[used:], fields, limits)
            if not read:
                return answers, "open", interim
            content, length = read
            data = data[used + length:]
            if target == b"/early" or (method == b"CONNECT" and target != b"/same"):
                raise Dropped
            if target == b"/chunks" and (method == b"HEAD" or version == b"HTTP/1.0"):
                raise Dropped
            if target == (b"/get" if method == b"HEAD" else b"/head"):
                raise Dropped
            summary = b"%d %d" % (len(content), model.digest(1, content))
            empty = method == b"HEAD" or target == b"/same"
            answers.append((method, target, summary, b"" if empty else summary * (2 if target == b"/chunks" else 1)))
            if not persistent(version, fields):
                return answers, size - len(data) if data else "closed", interim
            if target in (b"/close", b"/now"):
                return answers, "closed", interim
    except Refused as refused:
        return [*answers, set(refused.args)], "closed", interim
    except Dropped:
        return answers, "dropped", interim


def fits(answers, wanted):
    """Whether the final responses in `answers` are the ones that `predict` names."""
    return len(answers) == len(wanted) and all(got in right if isinstance(right, set) else got == right for got, right in zip(answers, wanted))


class Server:
    """One run of the probe, which serves one connection after the other, and one
    more through a drain with `millis`."""

    def __init__(self, connections, verbose=1, millis=0, limits=USUAL):
        self.folder = pathlib.Path(tempfile.mkdtemp(dir=ROOT))
        (self.folder / "case.bin").write_bytes(struct.pack("<7I", *limits, connections, verbose, millis))
        self.process = subprocess.Popen([EXE], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=self.folder)
        first = self.process.stdout.readline()
        assert first.startswith("port="), first
        self.port = int(first[5:])

    def finish(self):
        try:
            output, _ = self.process.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            return ["hung"]
        return output.split("\n")[:-1] + ([f"exit {self.process.returncode}"] if self.process.returncode else [])

    def release(self):
        """Gives the server its last connections: the system may have dropped some
        that a client reset before the server took them."""
        end = time.monotonic() + 10
        while self.process.poll() is None and time.monotonic() < end:
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
            except OSError:
                pass
            time.sleep(0.02)


class Client:
    """Reads the answers strictly. `end` tells why there are no more, and `interim`
    counts the 100 (Continue) responses."""

    def __init__(self, port):
        self.stream = socket.create_connection(("127.0.0.1", port), WAIT)
        self.stream.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.buffer, self.answers, self.interim, self.end = b"", [], 0, None

    def more(self):
        try:
            part = self.stream.recv(65536)
            self.end = None if part else "closed"
            self.buffer += part
        except socket.timeout:
            self.end = "silent"
        except OSError:
            self.end = "reset"
        return self.end is None

    def until(self, mark):
        while mark not in self.buffer:
            if not self.more():
                return None
        text, _, self.buffer = self.buffer.partition(mark)
        return text

    def exactly(self, size):
        while len(self.buffer) < size:
            if not self.more():
                return None
        text, self.buffer = self.buffer[:size], self.buffer[size:]
        return text

    def chunks(self):
        content = b""
        while True:
            size = self.until(b"\r\n")
            part = None if size is None else self.exactly(int(size, 16) + 2)
            if part is None:
                return None
            if part == b"\r\n":
                return content
            content += part[:-2]

    def answer(self):
        """Takes one response. False when the connection ended or lost its framing."""
        text = self.until(b"\r\n\r\n")
        if text is None:
            return False
        lines = text.split(b"\r\n")
        fields = dict(line.split(b": ", 1) for line in lines[1:] if b": " in line)
        status = re.fullmatch(rb"HTTP/1\.[01] ([0-9]{3}) (.*)", lines[0])
        code = int(status[1]) if status and REASONS.get(int(status[1])) == status[2] else 0
        if code == 100 and len(lines) == 1:
            self.interim += 1
            return True
        if code >= 400 and lines[1:] == [b"Content-Length: 0", b"Connection: close"]:
            self.answers.append(code)
            return True
        if code not in (200, 304) or not {b"X-Method", b"X-Target", b"X-Body"} <= set(fields):
            self.end = f"malformed head {text!r}"
            return False
        if fields[b"X-Method"] == b"HEAD" or code == 304:
            content = b""
        elif b"Transfer-Encoding" in fields:
            content = self.chunks()
        else:
            content = self.exactly(int(fields[b"Content-Length"]))
        if content is not None:
            self.answers.append((fields[b"X-Method"], fields[b"X-Target"], fields[b"X-Body"], content))
        return content is not None


def send(client, data, cuts, pause):
    """Sends `data` in the parts that end at `cuts`."""
    last = 0
    for at in [*cuts, len(data)]:
        if at > last:
            try:
                client.stream.sendall(data[last:at])
            except OSError:
                return
            last = at
            if pause:
                time.sleep(pause)


def exchange(port, data, cuts=(), pause=0.0, limits=USUAL):
    """True when the server answers `data` as the model says, else a report."""
    wanted, state, interim = predict(data, limits)
    client = Client(port)
    sender = threading.Thread(target=send, args=(client, data, cuts, pause), daemon=True)
    sender.start()
    while len(client.answers) < len(wanted) and client.answer():
        pass
    sender.join(WAIT)
    if state == "open" and client.end is None:
        # The server waits for more octets, so it is the client that ends.
        client.stream.shutdown(socket.SHUT_WR)
    while client.end is None and client.answer():
        pass
    client.stream.close()
    if client.end == "closed" and fits(client.answers, wanted) and not client.buffer and client.interim <= interim:
        return True
    # A connection that is dropped with unread octets ends with a reset, which can
    # take the end of the answers with it (RFC 9112 section 9.6). So does one on
    # which the client goes on after the end that it has announced.
    if (state == "dropped" or state in cuts) and client.end in ("closed", "reset") and fits(client.answers, wanted[:len(client.answers)]):
        return True
    return f"expected {wanted} {state}, got {client.answers} {client.end} interim={client.interim} rest={client.buffer!r}"


def request(method=b"GET", target=b"/a", version=b"HTTP/1.1", fields=(), content=b"", host=(b"Host: a.test",)):
    return b"\r\n".join([b" ".join((method, target, version)), *host, *fields]) + b"\r\n\r\n" + content


def fixed(method, target, content, version=b"HTTP/1.1", fields=()):
    return request(method, target, version, [*fields, b"Content-Length: %d" % len(content)], content)


def chunked(method, target, chunks, version=b"HTTP/1.1", coding=b"chunked", fields=()):
    return request(method, target, version, [*fields, b"Transfer-Encoding: " + coding], chunks)


def hosted(*hosts, version=b"HTTP/1.1"):
    """A request with these Host fields and a second request."""
    return request(version=version, fields=[KEEP], host=[b"Host:" + host for host in hosts]) + NEXT


KEEP = b"Connection: keep-alive"
EXPECT = b"Expect: 100-continue"
NEXT = request(target=b"/next")
CHUNKS = b"3\r\nabc\r\n0\r\n\r\n"
SHORT = b"GET /s HTTP/1.1\r\nHost:\r\n\r\n"
LONG = request(target=b"/long", fields=[b"X: " + b"y" * 120] * 3)
CASES = [
    ("pipelined", NEXT + fixed(b"POST", b"/b", b"hello") + chunked(b"PUT", b"/c", CHUNKS) + request(target=b"/chunks") + NEXT),
    ("HEAD", request(b"HEAD") + NEXT),
    ("head is another method", request(b"head") + NEXT),
    ("connect is another method", request(b"connect", b"a.test:80") + NEXT),
    ("chunks for head", request(b"head", b"/chunks") + NEXT),
    ("CONNECT", request(b"CONNECT", b"a.test:80") + NEXT),
    ("CONNECT answered like GET", request(b"CONNECT", b"/get") + NEXT),
    ("HEAD answered like GET", request(b"HEAD", b"/get") + NEXT),
    ("GET answered like GET", request(target=b"/get") + NEXT),
    ("GET answered like HEAD", request(target=b"/head") + NEXT),
    ("HEAD answered like HEAD", request(b"HEAD", b"/head") + NEXT),
    ("length without content", request(target=b"/same") + request(b"HEAD", b"/same") + NEXT),
    ("interim response as the answer", request(target=b"/early") + NEXT),
    ("close option at the end", NEXT + chunked(b"POST", b"/b", CHUNKS, fields=[b"Connection: close"])),
    ("close option", request(fields=[b"Connection: close"]) + NEXT),
    ("close option in a list", request(fields=[b"Connection: x, ,CLOSE,"]) + NEXT),
    ("close option in a second field", request(fields=[KEEP, b"Connection: close"]) + NEXT),
    ("close option and chunks", request(target=b"/chunks", fields=[b"Connection: close"]) + NEXT),
    ("malformed connection option", request(fields=[b"Connection: a b"]) + NEXT),
    ("HTTP/1.0 at the end", request(version=b"HTTP/1.0")),
    ("HTTP/1.0", request(version=b"HTTP/1.0") + NEXT),
    ("HTTP/1.0 with keep-alive", request(version=b"HTTP/1.0", fields=[KEEP]) + fixed(b"POST", b"/b", b"hello", b"HTTP/1.0", [KEEP]) + NEXT),
    ("HTTP/1.0 with a transfer coding", chunked(b"POST", b"/b", CHUNKS, b"HTTP/1.0", fields=[KEEP]) + NEXT),
    ("empty coding elements", chunked(b"POST", b"/b", CHUNKS, coding=b", chunked ,,") + NEXT),
    ("no coding", chunked(b"POST", b"/b", CHUNKS, coding=b" , ") + NEXT),
    ("unknown coding", chunked(b"POST", b"/b", CHUNKS, coding=b"gzip, chunked") + NEXT),
    ("chunked twice", chunked(b"POST", b"/b", CHUNKS, coding=b"chunked, chunked") + NEXT),
    ("coding in an earlier field", chunked(b"POST", b"/b", CHUNKS, fields=[b"Transfer-Encoding: gzip"]) + NEXT),
    ("two framings", chunked(b"POST", b"/b", CHUNKS, fields=[b"Content-Length: 3"]) + NEXT),
    ("spaced chunk extension", chunked(b"POST", b"/b", b'3\t; a = "\t" ;b\r\nabc\r\n0 ;c\r\n\r\n') + NEXT),
    ("malformed chunk extension", chunked(b"POST", b"/b", b"3;=\r\nabc\r\n0\r\n\r\n") + NEXT),
    ("bare line feed in a chunk line", chunked(b"POST", b"/b", b"3;a\nabc\r\n0\r\n\r\n") + NEXT),
    ("folded trailer", chunked(b"POST", b"/b", b"0\r\nA: b\r\n c\r\n\r\n") + NEXT),
    ("empty line before a request", fixed(b"POST", b"/b", b"hello") + b"\r\n" + NEXT),
    ("octets that are not text", chunked(b"POST", b"/b", CHUNKS) + b"\xbf"),
    ("content above the limit", fixed(b"POST", b"/b", b"x" * (BODY + 1)) + NEXT),
    ("chunks above the limit", chunked(b"POST", b"/b", b"96\r\n" + b"x" * 150 + b"\r\n97\r\n" + b"x" * 151 + b"\r\n0\r\n\r\n") + NEXT),
    ("length above every limit", request(b"POST", fields=[b"Content-Length: 99999999999999999999"]) + NEXT),
    ("length that is no number", request(b"POST", fields=[b"Content-Length: 99999999999999999999x"]) + NEXT),
    ("two lengths", request(b"POST", fields=[b"Content-Length: 3", b"Content-Length: 3"]) + b"abc" + NEXT),
    ("long length and a coding", chunked(b"POST", b"/b", CHUNKS, fields=[b"Content-Length: 99999999999999999999"]) + NEXT),
    ("malformed trailer", chunked(b"POST", b"/b", b"0\r\nA b\r\n\r\n") + NEXT),
    ("long trailers", chunked(b"POST", b"/b", b"0\r\nA: " + b"b" * 80 + b"\r\n\r\n") + NEXT),
    ("content that is not read", fixed(b"POST", b"/now", b"hello") + NEXT),
    ("content that is not read and too long", fixed(b"POST", b"/now", b"x" * (BODY + 1)) + NEXT),
    ("framing of content that is not read", chunked(b"POST", b"/now", CHUNKS, coding=b"gzip") + NEXT),
    ("no Host", hosted()),
    ("no Host in HTTP/1.0", hosted(version=b"HTTP/1.0")),
    ("empty Host", hosted(b"")),
    ("two Hosts", hosted(b"a.test", b"a.test")),
    ("two Hosts in HTTP/1.0", hosted(b"a.test", b"a.test", version=b"HTTP/1.0")),
    ("Host with a port", hosted(b" a%2e_~!$&'()*+,;=-9:0080")),
    ("Host with an empty port", hosted(b"\ta.test: ")),
    ("Host with a high port", hosted(b"a.test:65536")),
    ("Host with user information", hosted(b"u@a.test")),
    ("Host with a path", hosted(b"a.test/")),
    ("Host with a malformed escape", hosted(b"a%2")),
    ("invalid Host in HTTP/1.0", hosted(b"a b", version=b"HTTP/1.0")),
    ("Host with an IPv6 address", hosted(b"[2001:db8::1]:80")),
    ("Host with an open bracket", hosted(b"[::1")),
    ("Host with an IPv6 zone", hosted(b"[fe80::1%25a]")),
    ("Host that is not text", hosted(b"a\xff")),
    ("long target", request(target=b"/" + b"a" * START) + NEXT),
    ("target above the head limit", request(target=b"/" + b"a" * HEAD) + NEXT),
    ("empty line and a target above the head limit", b"\r\n" + request(target=b"/" + b"a" * HEAD) + NEXT),
    ("long field name", request(fields=[b"x" * (NAME + 1) + b": y"]) + NEXT),
    ("long field value", request(fields=[b"X: " + b"y" * (VALUE + 1)]) + NEXT),
    ("too many fields", request(fields=[b"X: y"] * FIELDS) + NEXT),
    ("space before the colon", request(fields=[b"X : y"]) + NEXT),
    ("another HTTP version", request(version=b"HTTP/2.0") + NEXT),
    ("head at the limit", LONG[:-2] + b"Y: " + b"z" * (HEAD - len(LONG) - 5) + b"\r\n\r\n" + NEXT),
    ("head above the limit", LONG[:-2] + b"Y: " + b"z" * (HEAD - len(LONG) - 4) + b"\r\n\r\n" + NEXT),
    # The request after the content arrives in the small buffer of the content,
    # and the head after it does not fit into that buffer.
    ("long head after a short one", fixed(b"POST", b"/b", b"hello") + SHORT + LONG, [len(fixed(b"POST", b"/b", b"hello")) - 2, len(fixed(b"POST", b"/b", b"hello") + SHORT)]),
]


MORE = b"x" * 60_000
WRONG = request(fields=[b"X : y"])
CLOSING = request(target=b"/close")
UNREAD = request(b"POST", b"/now", fields=[b"Content-Length: 60000"])
EXPECTING = request(b"POST", b"/b", fields=[EXPECT, b"Content-Length: 5"])
EXPECTING_10 = request(b"POST", b"/b", b"HTTP/1.0", [KEEP, EXPECT, b"Content-Length: 5"])
EXPECTING_LATE = request(b"POST", b"/b", fields=[b'Expect: a="b";c, ,100-CONTINUE', b"Transfer-Encoding: chunked"])
OTHER = request(b"POST", b"/b", fields=[b"Expect: 100-continued", b"Content-Length: 5"])
TOO_LONG = request(fields=[b"X: " + b"y" * 120] * 4)[:HEAD]
LAST = [("leave", 0), ("end", 0)]
# What a client does and sees: it can "send" octets, "wait" some seconds, get
# "nothing" for some seconds, get the "interim" response with this number, get the
# "answers" that `predict` names for these octets, "leave" by ending its side, see
# the "end" of the connection, or "hold" it, while it sends these octets again and
# again, until the server has left. The server must send no other response.
STEPS = [
    ("100 before the content", [("send", EXPECTING), ("interim", 1), ("send", b"hello"), ("answers", EXPECTING + b"hello"), *LAST]),
    ("100 before each content", [("send", EXPECTING), ("interim", 1), ("send", b"hello" + EXPECTING), ("interim", 2), ("send", b"hello"), ("answers", (EXPECTING + b"hello") * 2), *LAST]),
    ("100 before chunks", [("send", EXPECTING_LATE), ("interim", 1), ("send", CHUNKS), ("answers", EXPECTING_LATE + CHUNKS), *LAST]),
    ("no 100 for HTTP/1.0", [("send", EXPECTING_10), ("nothing", 0.3), ("send", b"hello"), ("answers", EXPECTING_10 + b"hello"), *LAST]),
    ("no 100 after the first content", [("send", EXPECTING + b"he"), ("nothing", 0.3), ("send", b"llo"), ("answers", EXPECTING + b"hello"), *LAST]),
    ("no 100 without content", [("send", request(fields=[EXPECT])), ("answers", request(fields=[EXPECT])), *LAST]),
    ("no 100 for another expectation", [("send", OTHER), ("nothing", 0.3), ("send", b"hello"), ("answers", OTHER + b"hello"), *LAST]),
    ("no 100 before the final answer", [("send", request(b"POST", b"/now", fields=[EXPECT, b"Content-Length: 5"])), ("answers", request(b"POST", b"/now")), ("end", 0)]),
    ("no 100 before a refusal", [("send", request(b"POST", fields=[EXPECT, b"Content-Length: 301"])), ("answers", request(b"POST", fields=[b"Content-Length: 301"])), ("end", 0)]),
    ("fields above the head limit after a longer head", [("send", LONG), ("answers", LONG), ("send", TOO_LONG), ("answers", LONG + TOO_LONG), ("end", 0)]),
    ("next request after the answer", [("send", CLOSING), ("wait", 0.002), ("send", NEXT), ("wait", 0.3), ("answers", CLOSING), ("end", 0)]),
    ("input after the answer", [("send", CLOSING + MORE), ("wait", 0.3), ("answers", CLOSING), ("end", 0)]),
    ("requests after the answer", [("send", CLOSING + NEXT * 1000), ("wait", 0.3), ("answers", CLOSING), ("end", 0)]),
    ("input after a refusal", [("send", WRONG + MORE), ("wait", 0.3), ("answers", WRONG), ("end", 0)]),
    ("input after a refused chunk", [("send", chunked(b"POST", b"/b", MORE)), ("wait", 0.3), ("answers", chunked(b"POST", b"/b", MORE)), ("end", 0)]),
    ("much content that is not read", [("send", UNREAD + MORE), ("wait", 0.3), ("answers", UNREAD), ("end", 0)]),
    ("client that stays after the answer", [("send", CLOSING + b"x"), ("answers", CLOSING), ("hold", b"")]),
    ("client that keeps its content back", [("send", UNREAD), ("answers", UNREAD), ("hold", b"")]),
    ("client that stays after a refusal", [("send", WRONG), ("answers", WRONG), ("hold", b"")]),
    ("client that goes on sending", [("send", WRONG), ("answers", WRONG), ("hold", b"x")]),
    ("client that sends without end", [("send", WRONG), ("answers", WRONG), ("hold", MORE)]),
]
# The same for a connection that a drain with this many milliseconds ends.
CHUNKED = request(target=b"/chunks")
DRAINS = [
    ("drained answer", 5000, [("send", NEXT), ("answers", NEXT), ("end", 0)]),
    ("drained chunks", 5000, [("send", CHUNKED), ("answers", CHUNKED), ("end", 0)]),
    ("next request after a drained answer", 5000, [("send", NEXT), ("wait", 0.002), ("send", NEXT), ("wait", 0.3), ("answers", NEXT), ("end", 0)]),
    ("input after a drained answer", 5000, [("send", NEXT + MORE), ("wait", 0.3), ("answers", NEXT), ("end", 0)]),
    ("input after drained chunks", 5000, [("send", CHUNKED + MORE), ("wait", 0.3), ("answers", CHUNKED), ("end", 0)]),
    ("client that stays after a drained answer", 800, [("send", NEXT + b"x"), ("answers", NEXT), ("hold", b"")]),
    ("client that stays after drained chunks", 800, [("send", CHUNKED + b"x"), ("answers", CHUNKED), ("hold", b"x")]),
]


def hold(client, server, octets):
    """Keeps the connection until the server has left it. False when that takes too long."""
    end = time.monotonic() + HELD
    while server.process.poll() is None and time.monotonic() < end:
        send(client, octets, (), 0.0)
        time.sleep(0.005)
    return server.process.poll() is not None


def play(client, server, steps):
    """True when every step goes as described, else a report."""
    interim = 0
    for verb, value in steps:
        right = True
        if verb == "send":
            send(client, value, (), 0.0)
        elif verb == "wait":
            time.sleep(value)
        elif verb == "nothing":
            client.stream.settimeout(value)
            right = not client.answer() and client.end == "silent"
            client.stream.settimeout(WAIT)
        elif verb == "interim":
            interim = value
            while client.interim < value and client.answer():
                pass
        elif verb == "answers":
            wanted = predict(value)[0]
            while len(client.answers) < len(wanted) and client.answer():
                pass
            right = fits(client.answers, wanted)
        elif verb == "leave":
            client.stream.shutdown(socket.SHUT_WR)
        elif verb == "end":
            right = not client.answer() and client.end == "closed" and not client.buffer
        elif verb == "hold":
            right = hold(client, server, value)
        if not right or client.interim != interim:
            return f"at {verb} {value!r:.80}: got {client.answers} {client.end} interim={client.interim} rest={client.buffer!r:.80}"
    return True


def run_steps(case):
    label, *millis, steps = case
    server = Server(0, 1, millis[0]) if millis else Server(1)
    client = Client(server.port)
    report = play(client, server, steps)
    client.stream.close()
    output = server.finish()
    right = output == ["accepted", "drained", "done"] if millis else output[-1:] == ["done"]
    return [] if report is True and right else [f"{label}: {report}, output {output}"]


def run_case(case):
    label, data, *places = case
    server = Server(3 + len(places))
    ways = [((), 0.0), (range(1, len(data)), 0.0), ([1, len(data) // 2], 0.05), *((cuts, 0.3) for cuts in places)]
    failures = [f"{label}: {report} with {len(cuts)} cuts" for cuts, pause in ways for report in [exchange(server.port, data, cuts, pause)] if report is not True]
    output = server.finish()
    if output[-1:] != ["done"]:
        failures.append(f"{label}: output {output}")
    return failures


class Fuzz:
    """One client that sends changed requests for a while. Each of its servers ends
    after some connections and must leave no error behind."""

    def __init__(self, seed, seconds):
        self.random, self.seconds = random.Random(seed), seconds
        self.count = self.answers = self.early = self.rounds = 0
        self.slowest, self.server, self.limits = 0.0, None, USUAL

    def content(self):
        return bytes(self.random.choices(b"ab\r\n0;\xbf\x00", k=self.random.randrange(40)))

    def chunks(self, content):
        out = b""
        while content:
            size = self.random.randint(1, len(content))
            extension = self.random.choice([b"", b"", b";a", b' ;\ta = "\xe9\\"" ; b'])
            out += b"%x" % size + extension + b"\r\n" + content[:size] + b"\r\n"
            content = content[size:]
        return out + b"0" + self.random.choice([b"", b";z"]) + b"\r\n" + self.random.choice([b"", b"", b"A: b\r\n", b"A: b\r\n\tc\r\nD:\r\n"]) + b"\r\n"

    def one(self):
        """A valid request with a target of its own."""
        pick = self.random.choice
        self.count += 1
        target = pick([b"/%d" % self.count] * 16 + [b"/chunks", b"/close", b"/now", b"/get", b"/head", b"/same", b"/early", b"/" + b"l" * START])
        fields = pick([[], [], [], [KEEP], [EXPECT], [b"connection:close"], [b"X-Y: \xff, \x80"], [b"Connection: , x"], [b"X: " + b"v" * pick([VALUE, VALUE + 1])]])
        version = pick([b"HTTP/1.1"] * 6 + [b"HTTP/1.0"])
        method = pick([b"GET", b"HEAD", b"POST", b"PUT", b"head", b"connect", b"M"])
        way = self.random.randrange(4)
        if way == 0:
            host = pick([b"a.test"] * 3 + [b"", b"[::1]:80", b"[2001:db8::a:1]", b"a%41-_:8080", b"1.2.3.4:"])
            return request(method, target, version, fields, host=[b"Host: " + host])
        if way == 1:
            return fixed(method, target, self.content(), version, fields)
        return chunked(method, target, self.chunks(self.content()), version, pick([b"chunked"] * 6 + [b",Chunked, ", b"gzip, chunked"]), fields)

    def change(self, data):
        """Applies one small change."""
        at, pick = self.random.randrange(len(data)), self.random.choice
        way = self.random.randrange(6)
        octet = bytes([pick([self.random.randrange(256), *b"\r\n \t,;:=0aA\"\\\x00\x7f\x80\xbf\xff"])])
        end = min(len(data), at + self.random.randrange(1, 30))
        if way < 2:
            return data[:at] + octet + data[at + 1:]
        if way == 2:
            return data[:at] + octet + data[at:]
        if way == 3:
            return data[:at] + data[end:]
        if way == 4:
            return data[:end] + data[at:]
        return data[:at] + pick([b"\r\n", b"\r\n\r\n", b"0\r\n\r\n", b"chunked", b"HTTP/1.0", b"Content-Length: 3\r\n", b"Transfer-Encoding: chunked\r\n"]) + data[at:]

    def round(self):
        data = b"".join(self.one() for _ in range(self.random.randint(1, 6)))
        for _ in range(self.random.choice([0, 1, 1, 1, 2, 4])):
            data = self.change(data) or data
        cuts = sorted(self.random.randrange(len(data) + 1) for _ in range(self.random.choice([0, 1, 2, 5, 20])))
        pause = self.random.choice([0.0, 0.0, 0.0, 0.001])
        if self.random.randrange(4):
            self.answers += len(predict(data, self.limits)[0])
            return exchange(self.server.port, data, cuts, pause, self.limits), data, cuts
        # The client leaves at a random time. What it has got must be right.
        self.early += 1
        client = Client(self.server.port)
        send(client, data[:self.random.randrange(len(data) + 1)], cuts, pause)
        client.stream.settimeout(self.random.choice([0.001, 0.01, 0.05]))
        while client.answer():
            pass
        if self.random.randrange(2):
            client.stream.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
        client.stream.close()
        wanted = predict(data, self.limits)[0]
        right = fits(client.answers, wanted[:len(client.answers)]) and not str(client.end).startswith("malformed")
        return right or f"left early: expected {wanted}, got {client.answers} {client.end}", data, cuts

    def serve(self):
        """Uses up one server and returns what went wrong."""
        pick = self.random.choice
        self.limits = Limits(pick([140, 200, 512, 4000]), pick([1, 7, 48, 4000]), pick([5, 60, 300, 4000]), pick([2, 12, 40, 300]))
        self.server = Server(ROUNDS + 1, 0, limits=self.limits)
        failures = []
        for _ in range(ROUNDS):
            begin = time.monotonic()
            result, data, cuts = self.round()
            self.slowest = max(self.slowest, time.monotonic() - begin)
            self.rounds += 1
            if result is not True:
                failures.append(f"fuzz with {self.limits}: {result} for {data!r} cut at {list(cuts)}")
            if self.server.process.poll() is not None or len(failures) > 2:
                failures.append(f"fuzz: the server ended early or was wrong, last after {data!r}")
                break
        else:
            last = exchange(self.server.port, NEXT, limits=self.limits)
            if last is not True:
                failures.append(f"fuzz: last request: {last}")
        self.server.release()
        output = self.server.finish()
        return failures if output == ["done"] else [*failures, f"fuzz: output {output}"]

    def run(self):
        failures, end = [], time.monotonic() + self.seconds
        while time.monotonic() < end and not failures:
            failures = self.serve()
        return failures


def main():
    with ThreadPoolExecutor(8) as pool:
        failures = [failure for result in [*pool.map(run_case, CASES), *pool.map(run_steps, STEPS + DRAINS)] for failure in result]
    count = sum(3 + len(case) - 2 + 1 for case in CASES) + len(STEPS + DRAINS)
    if SECONDS > 0:
        print(f"seed {SEED}", flush=True)
        runs = [Fuzz(f"{SEED} {number}", SECONDS) for number in range(4)]
        with ThreadPoolExecutor(len(runs)) as pool:
            failures += [failure for result in pool.map(Fuzz.run, runs) for failure in result]
        rounds, answers, early = (sum(getattr(run, name) for run in runs) for name in ("rounds", "answers", "early"))
        count += rounds
        print(f"fuzz: {rounds} connections, {answers} answers compared, {early} left early, slowest {max(run.slowest for run in runs):.2f} s")
    for failure in failures:
        print(f"FAIL {failure}"[:1200])
    print(f"{count - len(failures)}/{count} passed")
    shutil.rmtree(ROOT, ignore_errors=True)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
